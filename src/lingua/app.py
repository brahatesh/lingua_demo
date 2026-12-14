"""Thread-safe learner application logic shared by Gradio callbacks."""

from __future__ import annotations

import json
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lingua.config import ARCHITECTURES, Settings, architecture_settings, architecture_state_path
from lingua.database import LearnerDatabase
from lingua.models import (
    InputModality,
    LearnerProfile,
    LearnerSession,
    LearningGoal,
    MasteryClassification,
)
from lingua.service import TutorService
from lingua.speech import SpeechError, SpeechRecognizer, SpeechSynthesizer

SUPPORTED_PRIMARY_LANGUAGES = {"Spanish", "Hindi"}


@dataclass
class BrowserState:
    """Mutable state isolated to one browser session."""

    browser_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    learner_id: str | None = None
    session: LearnerSession | None = None
    busy: bool = False
    last_audio: str | None = None
    last_tutor_text: str | None = None
    finalized_session_id: str | None = None
    final_feedback: dict[str, object] | None = None


@dataclass(frozen=True)
class TurnOutcome:
    """One completed UI turn with timings and optional session feedback."""

    transcript: str
    tutor_response: str
    audio_path: str | None
    status: str
    timings_ms: dict[str, float]
    feedback: dict[str, object] | None = None
    conversation_completed: bool = False
    learner_turn_id: int | None = None
    factory: dict[str, object] = field(default_factory=dict)


class ApplicationController:
    """Coordinate per-browser state without duplicating service or scoring logic."""

    def __init__(
        self,
        settings: Settings | None = None,
        recognizer: SpeechRecognizer | None = None,
        synthesizer: SpeechSynthesizer | None = None,
    ) -> None:
        """Create local application resources and serialized model access."""
        base_settings = settings or Settings()
        self.settings = self._load_architecture(base_settings)
        self.recognizer = recognizer or SpeechRecognizer(self.settings)
        self.synthesizer = synthesizer or SpeechSynthesizer(self.settings)
        self._locks: dict[str, threading.Lock] = {}
        self._registry_lock = threading.Lock()
        self._inference_lock = threading.Lock()
        self._states: dict[str, BrowserState] = {}

    def list_learners(self) -> list[LearnerProfile]:
        """List profiles using a callback-scoped SQLite connection."""
        with self._database() as database:
            return database.list_learners()

    def select_learner(
        self,
        state: BrowserState,
        learner_id: str | None,
    ) -> LearnerProfile:
        """Select one profile when no conversation is active."""
        if not learner_id or not learner_id.strip():
            raise ValueError("Select a valid learner first.")
        with self._state_lock(state):
            if state.session and not state.session.state.completed:
                raise ValueError("End the active conversation before switching learner.")
            with self._database() as database:
                learner = database.get_learner(learner_id)
            self._clear_audio(state)
            state.learner_id = learner_id
            state.session = None
            self._register_state(state)
            return learner

    def create_learner(
        self,
        state: BrowserState,
        display_name: str,
        primary_language: str,
        level: str,
        primary_goal: str | None,
        secondary_goals: list[str] | None = None,
    ) -> LearnerProfile:
        """Create and select one local learner profile."""
        with self._state_lock(state):
            if state.session and not state.session.state.completed:
                raise ValueError("End the active conversation before creating another learner.")
            language = primary_language.strip()
            if language not in SUPPORTED_PRIMARY_LANGUAGES:
                raise ValueError("Primary language must be Spanish or Hindi.")
            with self._database() as database:
                learner = database.create_learner(
                    display_name.strip() or "Learner",
                    language,
                    level,
                    LearningGoal(primary_goal) if primary_goal else None,
                    [LearningGoal(goal) for goal in secondary_goals or []],
                )
            state.learner_id = learner.learner_id
            state.session = None
            self._register_state(state)
            return learner

    def update_learner(
        self,
        state: BrowserState,
        display_name: str,
        primary_language: str,
        level: str,
        primary_goal: str | None,
        secondary_goals: list[str] | None = None,
    ) -> LearnerProfile:
        """Update selected learner preferences."""
        learner_id = self._require_learner(state)
        with self._state_lock(state):
            if state.session and not state.session.state.completed:
                raise ValueError("End the active conversation before editing the profile.")
            with self._database() as database:
                current = database.get_learner(learner_id)
                language = primary_language.strip()
                if (
                    language not in SUPPORTED_PRIMARY_LANGUAGES
                    and language != current.primary_language
                ):
                    raise ValueError("Primary language must be Spanish or Hindi.")
                learner = database.update_learner(
                    learner_id,
                    display_name=display_name.strip() or "Learner",
                    primary_language=language or current.primary_language,
                    level=level,
                    primary_goal=LearningGoal(primary_goal) if primary_goal else None,
                    secondary_goals=[LearningGoal(goal) for goal in secondary_goals or []],
                )
            return learner

    def start_conversation(self, state: BrowserState, scenario_id: str) -> TurnOutcome:
        """Start selected scenario and synthesize its authored opening message."""
        learner_id = self._require_learner(state)
        with self._state_lock(state):
            if state.session and not state.session.state.completed:
                raise ValueError("End the active conversation before starting another.")
            with self._service() as service:
                service.llm.check_model()
                learner = service.database.get_learner(learner_id)
                state.session = service.start_profile_session(learner, scenario_id)
                opening = service.opening_message(state.session)
            state.finalized_session_id = None
            state.final_feedback = None
            audio_path, synthesis_ms = self._synthesize(opening)
            self._replace_audio(state, audio_path)
            state.last_tutor_text = opening
            return TurnOutcome(
                transcript="",
                tutor_response=opening,
                audio_path=audio_path,
                status="Ready for your response.",
                timings_ms={"speech_synthesis": synthesis_ms},
                factory={
                    "input_modality": "authored_opening",
                    "provider": "authored",
                    "model": "none",
                    "generated_output": opening,
                    "skill_priorities": state.session.personalized_focus,
                    "turn_count": 0,
                    "termination": None,
                },
            )

    def submit_text(
        self,
        state: BrowserState,
        text: str,
        *,
        defer_finalization: bool = False,
        emit: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> TurnOutcome:
        """Process typed text through the same conversational service as voice input."""
        learner_text = text.strip()
        if not learner_text:
            raise ValueError("Enter a response or record your voice.")
        return self._process_turn(
            state,
            learner_text,
            InputModality.TEXT,
            {},
            defer_finalization=defer_finalization,
            emit=emit,
        )

    def submit_voice(
        self,
        state: BrowserState,
        audio_path: str | None,
        *,
        defer_finalization: bool = False,
        emit: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> TurnOutcome:
        """Transcribe one recording, then use the shared conversational service."""
        with self._state_lock(state):
            expected_session_id = self._require_session(state).session_id
        recognition = self.recognizer.transcribe(audio_path)
        timings = {
            "audio_preprocessing": recognition.preprocessing_ms,
            "speech_recognition": recognition.duration_ms,
        }
        if emit:
            emit(
                "transcription_complete",
                {"transcript": recognition.text, "timings_ms": timings},
            )
        return self._process_turn(
            state,
            recognition.text,
            InputModality.VOICE,
            timings,
            defer_finalization=defer_finalization,
            expected_session_id=expected_session_id,
            emit=emit,
        )

    def state_for(self, browser_id: str) -> BrowserState:
        """Return a registered browser state for local voice transport callbacks."""
        with self._registry_lock:
            state = self._states.get(browser_id)
        if state is None:
            raise ValueError("Browser session is unavailable. Select the learner again.")
        return state

    def finalize_completed(
        self,
        state: BrowserState,
        emit: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> dict[str, object]:
        """Finalize a completed conversation after final tutor playback."""
        with self._state_lock(state):
            session = self._require_session(state)
            if not session.state.completed:
                raise ValueError("Conversation has not ended.")
            return self._finalize(state, session, emit)

    def end_conversation(self, state: BrowserState) -> dict[str, object]:
        """Terminate, assess, persist, and summarize one active conversation."""
        with self._state_lock(state):
            session = self._require_session(state)
            if not session.state.completed:
                with self._service_for_session(session) as service:
                    service.terminate(session)
            return self._finalize(state, session)

    def terminate_conversation(self, state: BrowserState) -> None:
        """Terminate active conversation without starting post-session work."""
        with self._state_lock(state):
            session = self._require_session(state)
            if not session.state.completed:
                with self._service_for_session(session) as service:
                    service.terminate(session)

    def replay_audio(self, state: BrowserState) -> str:
        """Return or regenerate tutor audio without conversation inference."""
        if state.last_audio and Path(state.last_audio).exists():
            return state.last_audio
        if not state.last_tutor_text:
            raise SpeechError("No tutor response is available to synthesize.")
        result = self.synthesizer.synthesize(state.last_tutor_text)
        self._replace_audio(state, str(result.path))
        return str(result.path)

    def dashboard(self, state: BrowserState) -> dict[str, object]:
        """Return calculated summary, all skills, history, and recommendations."""
        learner_id = self._require_learner(state)
        with self._service() as service:
            learner = service.database.get_learner(learner_id)
            profiles = service.personalization.skill_profiles(learner)
            history = service.database.recent_sessions(learner_id, limit=10)
            statistics = service.database.learner_statistics(learner_id)
            recommendations = service.personalization.recommendations(learner)
            sufficient = sum(item.mastery is not None for item in profiles)
            needs_improvement = sum(
                item.classification == MasteryClassification.NEEDS_IMPROVEMENT for item in profiles
            )
            return {
                "learner": learner,
                "summary": {
                    **statistics,
                    "skills_with_sufficient_evidence": sufficient,
                    "skills_needing_improvement": needs_improvement,
                },
                "skills": profiles,
                "history": history,
                "recommendations": recommendations,
            }

    def close_state(self, state: BrowserState) -> None:
        """Remove temporary tutor audio and lock registry entry."""
        self._clear_audio(state)
        with self._registry_lock:
            self._locks.pop(state.browser_id, None)
            self._states.pop(state.browser_id, None)

    def _process_turn(
        self,
        state: BrowserState,
        learner_text: str,
        modality: InputModality,
        timings: dict[str, float],
        *,
        defer_finalization: bool = False,
        expected_session_id: str | None = None,
        emit: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> TurnOutcome:
        with self._state_lock(state):
            session = self._require_session(state)
            if expected_session_id is not None and session.session_id != expected_session_id:
                raise ValueError("The original conversation is no longer active.")

            if session.state.completed:
                raise ValueError("The conversation has already ended.")
            if state.busy:
                raise ValueError("Previous response is still processing.")
            state.busy = True
            started = time.perf_counter()
            try:
                inference_started = time.perf_counter()
                with self._inference_lock, self._service_for_session(session) as service:
                    tutor_response = service.process_turn(
                        session, learner_text, input_modality=modality
                    )
                    factory = {
                        "input_modality": modality.value,
                        "architecture": session.architecture,
                        "provider": session.conversation_provider,
                        "model": session.conversation_model,
                        "usage": service.llm.last_conversation_usage,
                        "model_input": service.llm.last_conversation_messages,
                        "generated_output": tutor_response,
                        "skill_priorities": session.personalized_focus,
                        "turn_count": len(session.state.learner_turns),
                        "termination": session.state.termination_reason.value
                        if session.state.termination_reason
                        else None,
                    }
                timings["conversation_inference_and_application"] = (
                    time.perf_counter() - inference_started
                ) * 1000
                if emit:
                    emit(
                        "inference_complete",
                        {"factory": factory, "timings_ms": dict(timings)},
                    )
                audio_path, synthesis_ms = self._synthesize(tutor_response)
                timings["speech_synthesis"] = synthesis_ms
                if emit:
                    emit(
                        "synthesis_complete",
                        {
                            "available": audio_path is not None,
                            "timings_ms": dict(timings),
                        },
                    )
                self._replace_audio(state, audio_path)
                state.last_tutor_text = tutor_response
                feedback = (
                    self._finalize(state, session)
                    if session.state.completed and not defer_finalization
                    else None
                )
                timings["total_backend"] = (time.perf_counter() - started) * 1000
                status = "Conversation complete." if feedback else "Ready for your response."
                return TurnOutcome(
                    transcript=learner_text,
                    tutor_response=tutor_response,
                    audio_path=audio_path,
                    status=status,
                    timings_ms=timings,
                    feedback=feedback,
                    conversation_completed=session.state.completed,
                    learner_turn_id=session.state.learner_turns[-1].turn_id,
                    factory=factory,
                )
            finally:
                state.busy = False

    def _finalize(
        self,
        state: BrowserState,
        session: LearnerSession,
        emit: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> dict[str, object]:
        if state.finalized_session_id == session.session_id and state.final_feedback is not None:
            return state.final_feedback
        started = time.perf_counter()
        with self._inference_lock, self._service_for_session(session) as service:
            learner_before = service.database.get_learner(session.learner_id)
            profiles_before = service.personalization.skill_profiles(learner_before)
            result = service.finalize_profile_session(session, emit)
            learner = service.database.get_learner(session.learner_id)
            profiles = service.personalization.skill_profiles(learner)
            priorities = sorted(
                profiles,
                key=lambda item: (
                    -item.priority_score,
                    item.skill_id,
                ),
            )[:3]
            recommendations = service.personalization.recommendations(learner)
        if emit:
            before = {item.skill_id: item for item in profiles_before}
            emit(
                "profile_complete",
                {
                    "skills": [
                        {
                            "skill_id": item.skill_id,
                            "name": item.name,
                            "previous_mastery": before[item.skill_id].mastery,
                            "updated_mastery": item.mastery,
                            "previous_evidence": before[item.skill_id].eligible_events,
                            "updated_evidence": item.eligible_events,
                            "priority_score": item.priority_score,
                            "priority_components": item.priority_components,
                        }
                        for item in profiles
                        if (
                            item.eligible_events != before[item.skill_id].eligible_events
                            or item.mastery != before[item.skill_id].mastery
                        )
                    ]
                },
            )
            emit(
                "recommendations_complete",
                {
                    "recommendations": [
                        {
                            "id": item.lesson.lesson_id,
                            "title": item.lesson.title,
                            "category": item.recommendation_class.value,
                            "score": item.score,
                            "score_components": item.score_components,
                            "target_skills": item.target_skills,
                            "explanation": item.explanation,
                        }
                        for item in recommendations
                    ]
                },
            )
        feedback = {
            "result": result,
            "priorities": priorities,
            "recommendations": recommendations,
            "total_post_session_ms": (time.perf_counter() - started) * 1000,
        }
        state.finalized_session_id = session.session_id
        state.final_feedback = feedback
        return feedback

    def _synthesize(self, text: str) -> tuple[str | None, float]:
        try:
            result = self.synthesizer.synthesize(text)
        except SpeechError:
            return None, 0.0
        return str(result.path), result.duration_ms

    def _replace_audio(self, state: BrowserState, audio_path: str | None) -> None:
        self._clear_audio(state)
        state.last_audio = audio_path

    @staticmethod
    def _clear_audio(state: BrowserState) -> None:
        if state.last_audio:
            Path(state.last_audio).unlink(missing_ok=True)
            state.last_audio = None

    def _state_lock(self, state: BrowserState) -> threading.Lock:
        with self._registry_lock:
            return self._locks.setdefault(state.browser_id, threading.Lock())

    def _register_state(self, state: BrowserState) -> None:
        with self._registry_lock:
            self._states[state.browser_id] = state

    def _require_learner(self, state: BrowserState) -> str:
        if not state.learner_id:
            raise ValueError("Select or create a learner first.")
        return state.learner_id

    @staticmethod
    def _require_session(state: BrowserState) -> LearnerSession:
        if not state.session:
            raise ValueError("Start a conversation first.")
        return state.session

    def _database(self) -> _DatabaseContext:
        return _DatabaseContext(self.settings.database_path)

    def _service(self) -> _ServiceContext:
        return _ServiceContext(self.settings)

    def _service_for_session(self, session: LearnerSession) -> _ServiceContext:
        bound = self.settings.model_copy(
            update={
                "architecture": session.architecture,
                "conversation_provider": session.conversation_provider,
                "conversation_model": session.conversation_model,
                "assessment_provider": session.assessment_provider,
                "assessment_model": session.assessment_model,
            }
        )
        return _ServiceContext(bound)

    def set_architecture(self, architecture: str) -> dict[str, str]:
        """Persist architecture for later sessions without changing active sessions."""
        if architecture not in ARCHITECTURES:
            raise ValueError("Select a valid AI architecture.")
        with self._registry_lock:
            active = any(
                state.session is not None and not state.session.state.completed
                for state in self._states.values()
            )
        if active:
            raise ValueError("End active conversation before changing AI architecture.")
        updated = architecture_settings(self.settings, architecture)
        updated_path = architecture_state_path(updated)
        updated_path.write_text(json.dumps({"architecture": architecture}), encoding="utf-8")
        self.settings = updated
        return ARCHITECTURES[architecture]

    @staticmethod
    def _load_architecture(settings: Settings) -> Settings:
        path = architecture_state_path(settings)
        architecture = settings.architecture
        if path.exists():
            try:
                stored = json.loads(path.read_text(encoding="utf-8"))
                architecture = str(stored.get("architecture", architecture))
            except (OSError, ValueError, TypeError):
                pass
        return architecture_settings(settings, architecture)


class _DatabaseContext:
    def __init__(self, path: str) -> None:
        self.database = LearnerDatabase(path)

    def __enter__(self) -> LearnerDatabase:
        return self.database

    def __exit__(self, *_: object) -> None:
        self.database.close()


class _ServiceContext:
    def __init__(self, settings: Settings) -> None:
        self.database = LearnerDatabase(settings.database_path)
        self.service = TutorService(settings, database=self.database)

    def __enter__(self) -> TutorService:
        return self.service

    def __exit__(self, *_: object) -> None:
        self.database.close()
