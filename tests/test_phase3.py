from __future__ import annotations

import math
import sqlite3
import struct
import wave
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from lingua.app import ApplicationController, BrowserState
from lingua.config import Settings
from lingua.content import load_goal_relevance, load_lessons, load_taxonomy
from lingua.database import LearnerDatabase
from lingua.evidence import aggregate_evidence, observation_key
from lingua.llm import InferenceError, LocalLLMClient
from lingua.models import (
    ActivityType,
    AssessmentBatchResult,
    ConversationOutput,
    ConversationState,
    InstructionalLevel,
    LearnerSession,
    LearnerTurn,
    LearningGoal,
    LessonDefinition,
    ObservationOutcome,
    RecommendationClass,
    SkillObservation,
    TerminationReason,
)
from lingua.personalization import PersonalizationEngine
from lingua.service import TutorService
from lingua.speech import (
    AudioPreprocessor,
    PreparedAudio,
    SpeechError,
    SpeechRecognizer,
    SpeechSynthesizer,
    normalize_speech_text,
)
from lingua.ui import STATIC_DIRECTORY, build_app
from lingua.voice import VoiceSessionManager, VoiceState
from lingua.voice_server import _completion_payload, _feedback_payload

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)


class RecognitionBackend:
    def __init__(self, text: str = "I would like soup") -> None:
        self.text = text
        self.calls = 0

    def transcribe(self, path: Path) -> str:
        self.calls += 1
        assert path.exists()
        return self.text


class SynthesisBackend:
    def __init__(self) -> None:
        self.calls = 0

    def synthesize(self, text: str, voice: str, speed: float) -> tuple[list[float], int]:
        self.calls += 1
        assert text and voice == "af_heart" and speed == 1.0
        return [0.1, -0.1] * 1200, 24000


class PreparedAudioStub:
    def __init__(self, path: Path) -> None:
        self.path = path

    def prepare(self, source: str | Path | None) -> PreparedAudio:
        return PreparedAudio(self.path, 1.0, 2.0, 0.1)


def _write_wave(path: Path, seconds: float, amplitude: float = 0.2) -> None:
    sample_rate = 16000
    samples = [
        int(amplitude * 32767 * math.sin(2 * math.pi * 220 * index / sample_rate))
        for index in range(int(sample_rate * seconds))
    ]
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(sample_rate)
        output.writeframes(struct.pack(f"<{len(samples)}h", *samples))


def _engine(database: LearnerDatabase, **overrides) -> PersonalizationEngine:
    settings = Settings(**overrides)
    taxonomy = load_taxonomy()
    return PersonalizationEngine(
        settings,
        database,
        taxonomy,
        load_goal_relevance(taxonomy),
        load_lessons(taxonomy),
    )


def _insert_events(
    database: LearnerDatabase, learner_id: str, skill_id: str, outcomes: list[str]
) -> None:
    with database.connection:
        for index, outcome in enumerate(outcomes):
            session_id = f"{learner_id}-{skill_id}-{index}"
            observed = NOW - timedelta(days=index)
            database.connection.execute(
                """INSERT INTO conversation_sessions VALUES
                (?, ?, 'weekend', 'A2', ?, ?, 'learner_request', 1, 1, 1, 1, 1)""",
                (session_id, learner_id, observed.isoformat(), observed.isoformat()),
            )
            database.connection.execute(
                "INSERT INTO mastery_events VALUES (?, ?, 1, ?, ?, ?)",
                (learner_id, session_id, skill_id, outcome, observed.isoformat()),
            )


def test_configuration_relationship_validation():
    with pytest.raises(ValidationError, match="mastery thresholds"):
        Settings(
            mastery_needs_improvement_threshold=0.8,
            mastery_proficient_threshold=0.8,
        )
    with pytest.raises(ValidationError, match="mastery window"):
        Settings(mastery_window_size=4, mastery_minimum_evidence=5)
    with pytest.raises(ValidationError, match="conversation turn limits"):
        Settings(target_learner_turns=12, maximum_learner_turns=10)
    with pytest.raises(ValidationError, match="positive totals"):
        Settings(practice_exposure_weight=0, practice_recency_weight=0)


def test_diversification_stays_inside_priority_class(tmp_path):
    database = LearnerDatabase(tmp_path / "test.db")
    learner = database.create_learner(
        "Ana", "Spanish", "A2", LearningGoal.TRAVEL, learner_id="ana", now=NOW
    )
    _insert_events(database, "ana", "past_tense", ["incorrect"] * 5)
    _insert_events(database, "ana", "articles", ["incorrect"] * 5)
    recommendations = _engine(database, recommendation_count=6).recommendations(learner, now=NOW)
    classes = [item.recommendation_class for item in recommendations]
    assert classes == sorted(
        classes,
        key=lambda item: {
            RecommendationClass.REMEDIATION: 0,
            RecommendationClass.REINFORCEMENT: 1,
            RecommendationClass.EXPLORATION: 2,
        }[item],
    )
    first_exploration = next(
        (index for index, item in enumerate(classes) if item == RecommendationClass.EXPLORATION),
        len(classes),
    )
    assert all(item == RecommendationClass.REMEDIATION for item in classes[:first_exploration])


def test_lesson_translation_language_and_mixed_activity_eligibility(tmp_path):
    database = LearnerDatabase(tmp_path / "test.db")
    learner = database.create_learner("Ana", "French", "A2", None, learner_id="ana", now=NOW)
    engine = _engine(database)
    translation_only = LessonDefinition(
        lesson_id="translation-only",
        title="Translation only",
        description="Synthetic eligibility fixture",
        levels=[InstructionalLevel.A2],
        target_skills={"articles": 1.0},
        activity_types=[ActivityType.TRANSLATION],
        duration_minutes=10,
        translation_languages=["Spanish"],
    )
    mixed = translation_only.model_copy(
        update={
            "lesson_id": "mixed",
            "activity_types": [ActivityType.TRANSLATION, ActivityType.SPEAKING],
        }
    )
    assert not engine._eligible(translation_only, learner)
    assert engine._eligible(mixed, learner)


def test_invalid_observation_does_not_update_meaningful_recency(tmp_path):
    database = LearnerDatabase(tmp_path / "test.db")
    learner = database.create_learner("Ana", "Spanish", "A1", None, learner_id="ana", now=NOW)
    with database.connection:
        database.connection.execute(
            """INSERT INTO conversation_sessions VALUES
            ('s', 'ana', 'weekend', 'A1', ?, ?, 'learner_request', 1, 1, 1, 1, 1)""",
            (NOW.isoformat(), NOW.isoformat()),
        )
        database.connection.execute(
            """INSERT INTO skill_observations VALUES
            ('o', 'ana', 's', 1, 'past_tense', 'incorrect', 'goed', 'went', 2, 6, ?, 0,
            'invalid learner-turn association or ungrounded evidence')""",
            (NOW.isoformat(),),
        )
    profile = next(
        item
        for item in _engine(database).skill_profiles(learner, now=NOW)
        if item.skill_id == "past_tense"
    )
    assert profile.last_meaningful_practice_at is None
    assert profile.practice_need == 1.0


def test_evidence_rejects_unknown_skill_and_invalid_offsets():
    turn = LearnerTurn(
        turn_id=1,
        learner_response="I went home",
        preceding_tutor_response="What happened?",
    )
    unknown = SkillObservation(
        turn_id=1,
        skill_id="unknown",
        outcome=ObservationOutcome.CORRECT,
        evidence="I went home",
        start=0,
        end=11,
    )
    invalid = unknown.model_copy(update={"skill_id": "past_tense", "start": 9, "end": 2})
    decisions, events = aggregate_evidence([unknown, invalid], [turn], "s", NOW)
    assert decisions[observation_key(unknown)] == "unsupported skill identifier"
    assert "invalid learner-turn" in decisions[observation_key(invalid)]
    assert not events


def test_schema_migration_and_actual_turn_timestamp(tmp_path):
    path = tmp_path / "old.db"
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE schema_version (version INTEGER PRIMARY KEY);
        INSERT INTO schema_version VALUES (1);
        CREATE TABLE conversation_turns (
            session_id TEXT NOT NULL, turn_id INTEGER NOT NULL, learner_response TEXT NOT NULL,
            preceding_tutor_response TEXT NOT NULL, created_at TEXT NOT NULL,
            PRIMARY KEY (session_id, turn_id));
        """
    )
    connection.commit()
    connection.close()
    database = LearnerDatabase(path)
    columns = [
        row[1] for row in database.connection.execute("PRAGMA table_info(conversation_turns)")
    ]
    assert "input_modality" in columns
    assert database.connection.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == 2

    fresh = LearnerDatabase(tmp_path / "fresh.db")
    fresh.create_learner("Ana", "Spanish", "A2", None, learner_id="ana", now=NOW)
    turn_time = NOW - timedelta(seconds=12)
    turn = LearnerTurn(
        turn_id=1,
        learner_response="I went home",
        preceding_tutor_response="What happened?",
        created_at=turn_time,
    )
    session = LearnerSession(
        learner_id="ana",
        primary_language="Spanish",
        level=InstructionalLevel.A2,
        learning_goal="",
        session_id="s",
        state=ConversationState(
            scenario_id="weekend",
            level=InstructionalLevel.A2,
            learner_turns=[turn],
            completed=True,
            termination_reason=TerminationReason.LEARNER_REQUEST,
            post_session_assessed=True,
        ),
        started_at=NOW - timedelta(minutes=1),
        ended_at=NOW,
    )
    fresh.finalize_session(
        session,
        {},
        [],
        assessment_complete=False,
        assessed_turns=0,
        conversation_duration_ms=60000,
        assessment_duration_ms=0,
        now=NOW,
    )
    stored = fresh.connection.execute(
        "SELECT created_at FROM conversation_turns WHERE session_id = 's'"
    ).fetchone()[0]
    assert datetime.fromisoformat(stored) == turn_time


def test_snapshot_failure_preserves_persisted_session(tmp_path, monkeypatch):
    database = LearnerDatabase(tmp_path / "test.db")
    learner = database.create_learner("Ana", "Spanish", "A2", None, learner_id="ana", now=NOW)
    service = TutorService(Settings(), database=database)
    session = service.start_profile_session(learner, "weekend")
    service.opening_message(session)
    service.terminate(session)
    session.state.post_session_assessed = True

    def fail_snapshot(*args, **kwargs):
        raise RuntimeError("snapshot unavailable")

    monkeypatch.setattr(database, "save_recommendations", fail_snapshot)
    service.finalize_profile_session(session)
    assert len(database.recent_sessions("ana")) == 1
    service.finalize_profile_session(session)
    assert len(database.recent_sessions("ana")) == 1


def test_audio_preprocessing_recognition_synthesis_and_errors(tmp_path):
    valid = tmp_path / "valid.wav"
    silence = tmp_path / "silence.wav"
    short = tmp_path / "short.wav"
    _write_wave(valid, 0.5)
    _write_wave(silence, 0.5, amplitude=0)
    _write_wave(short, 0.1)
    settings = Settings(audio_minimum_seconds=0.25, audio_maximum_seconds=1.0)
    prepared = AudioPreprocessor(settings).prepare(valid)
    assert prepared.duration_seconds == pytest.approx(0.5, abs=0.01)
    prepared.path.unlink()
    with pytest.raises(SpeechError, match="No clear speech"):
        AudioPreprocessor(settings).prepare(silence)
    with pytest.raises(SpeechError, match="too short"):
        AudioPreprocessor(settings).prepare(short)
    with pytest.raises(SpeechError, match="No recording"):
        AudioPreprocessor(settings).prepare(None)

    normalized = tmp_path / "normalized.wav"
    _write_wave(normalized, 0.5)
    recognition_backend = RecognitionBackend()
    recognizer = SpeechRecognizer(
        settings,
        recognition_backend,
        PreparedAudioStub(normalized),
    )
    result = recognizer.transcribe(valid)
    assert result.text == "I would like soup"
    assert recognition_backend.calls == 1
    assert not normalized.exists()

    synthesis_backend = SynthesisBackend()
    synthesis = SpeechSynthesizer(settings, synthesis_backend).synthesize("It costs $5.")
    assert synthesis.path.exists()
    assert synthesis.audio_duration_seconds == pytest.approx(0.1)
    assert normalize_speech_text("**Dr. Lee** charges $5.") == "Doctor Lee charges 5 dollars."
    synthesis.path.unlink()


def test_application_text_fallback_replay_boundaries_and_persistence(tmp_path, monkeypatch):
    settings = Settings(database_path=str(tmp_path / "app.db"))
    synthesis_backend = SynthesisBackend()
    controller = ApplicationController(
        settings,
        synthesizer=SpeechSynthesizer(settings, synthesis_backend),
    )
    state = BrowserState()
    learner = controller.create_learner(
        state,
        "Ana",
        "Spanish",
        "A2",
        LearningGoal.TRAVEL.value,
    )

    calls = {"conversation": 0, "assessment": 0}

    def converse(self, session, scenario, corrective_guidance=None):
        calls["conversation"] += 1
        return ConversationOutput(tutor_response="What would you like to order?")

    def assess(self, session, scenario, turns):
        calls["assessment"] += 1
        return AssessmentBatchResult(
            turn_ids=[turn.turn_id for turn in turns],
            observations=[],
            naturalness_suggestions=[],
            rejected_observations=[],
            attempts=1,
            duration_ms=1,
            prompt_tokens=1,
            generated_tokens=1,
        )

    monkeypatch.setattr(LocalLLMClient, "converse", converse)
    monkeypatch.setattr(LocalLLMClient, "assess_batch", assess)
    monkeypatch.setattr(LocalLLMClient, "check_assessment_model", lambda self: {"qwen3:8b"})
    monkeypatch.setattr(LocalLLMClient, "check_model", lambda self: {})
    opening = controller.start_conversation(state, "restaurant")
    assert opening.audio_path
    outcome = controller.submit_text(state, "I want soup")
    assert outcome.transcript == "I want soup"
    assert calls == {"conversation": 1, "assessment": 0}
    previous_synthesis_calls = synthesis_backend.calls
    assert controller.replay_audio(state) == outcome.audio_path
    assert synthesis_backend.calls == previous_synthesis_calls
    Path(outcome.audio_path).unlink()
    assert Path(controller.replay_audio(state)).exists()
    assert synthesis_backend.calls == previous_synthesis_calls + 1
    assert calls["conversation"] == 1
    feedback = controller.end_conversation(state)
    assert feedback["result"].assessment_complete
    assert calls["assessment"] == 1
    assert controller.end_conversation(state) is feedback
    assert calls["assessment"] == 1
    assert controller.dashboard(state)["summary"]["completed_conversations"] == 1
    with pytest.raises(ValueError, match="End the active conversation"):
        active = BrowserState(learner_id=learner.learner_id, session=state.session)
        active.session.state.completed = False
        controller.select_learner(active, learner.learner_id)

    restarted = ApplicationController(settings)
    assert len(restarted.list_learners()) == 1
    restarted_state = BrowserState()
    restarted.select_learner(restarted_state, learner.learner_id)
    assert restarted.dashboard(restarted_state)["summary"]["completed_conversations"] == 1


def test_application_provider_failure_restores_turn_and_busy_state(tmp_path, monkeypatch):
    settings = Settings(database_path=str(tmp_path / "failure.db"))
    controller = ApplicationController(
        settings,
        synthesizer=SpeechSynthesizer(settings, SynthesisBackend()),
    )
    state = BrowserState()
    controller.create_learner(state, "Ana", "Spanish", "A2", LearningGoal.TRAVEL.value)
    monkeypatch.setattr(LocalLLMClient, "check_model", lambda self: {})
    controller.start_conversation(state, "restaurant")

    def fail(self, session, scenario, corrective_guidance=None):
        raise InferenceError("provider unavailable")

    monkeypatch.setattr(LocalLLMClient, "converse", fail)

    with pytest.raises(InferenceError, match="provider unavailable"):
        controller.submit_text(state, "A table, please")

    assert not state.busy
    assert state.session is not None
    assert state.session.state.learner_turns == []
    assert len(state.session.messages) == 1


def test_automatic_completion_feedback_is_idempotent_and_keeps_turn_id(tmp_path, monkeypatch):
    settings = Settings(database_path=str(tmp_path / "automatic.db"))
    controller = ApplicationController(
        settings,
        synthesizer=SpeechSynthesizer(settings, SynthesisBackend()),
    )
    state = BrowserState()
    controller.create_learner(state, "Ana", "Spanish", "A2", LearningGoal.TRAVEL.value)
    monkeypatch.setattr(LocalLLMClient, "check_model", lambda self: {})
    controller.start_conversation(state, "restaurant")
    calls = {"conversation": 0, "assessment": 0}

    def converse(self, session, scenario, corrective_guidance=None):
        calls["conversation"] += 1
        return ConversationOutput(
            tutor_response="Thank you. Enjoy your meal.",
            requested_termination=True,
        )

    def assess(self, session, scenario, turns):
        calls["assessment"] += 1
        return AssessmentBatchResult(
            turn_ids=[1],
            observations=[
                SkillObservation(
                    turn_id=1,
                    skill_id="past_tense",
                    outcome="incorrect",
                    evidence="goed",
                    correction="went",
                    start=2,
                    end=6,
                )
            ],
            naturalness_suggestions=[],
            rejected_observations=[],
            attempts=1,
            duration_ms=1,
            prompt_tokens=1,
            generated_tokens=1,
        )

    monkeypatch.setattr(LocalLLMClient, "converse", converse)
    monkeypatch.setattr(LocalLLMClient, "assess_batch", assess)
    monkeypatch.setattr(LocalLLMClient, "check_assessment_model", lambda self: {"qwen3:8b"})

    outcome = controller.submit_text(state, "I goed home", defer_finalization=True)
    first = controller.finalize_completed(state)
    second = controller.finalize_completed(state)

    assert outcome.conversation_completed
    assert outcome.learner_turn_id == 1
    assert first is second
    assert calls == {"conversation": 1, "assessment": 1}
    assert first["result"].transcript_feedback[0].suggested_response == "I went home"
    payload = _feedback_payload(first)
    assert payload["assessed_turn_ids"] == [1]
    assert payload["unassessed_turn_ids"] == []
    assert payload["transcript_feedback"][0]["turn_id"] == 1


def test_fastapi_application_builds():
    fastapi = pytest.importorskip("fastapi")
    application = build_app()

    assert isinstance(application, fastapi.FastAPI)
    paths = {route.path for route in application.routes}
    assert {"/", "/api/bootstrap", "/api/dashboard", "/api/voice/start"} <= paths
    script = (STATIC_DIRECTORY / "app.js").read_text()
    assert "messages.innerHTML" not in script
    assert "textContent" in script
    assert "replaceChildren()" in script


def test_voice_lifecycle_rejects_duplicate_stale_and_playback_audio():
    manager = VoiceSessionManager()
    lifecycle = manager.start("browser")
    manager.transition(
        "browser",
        lifecycle.session_id,
        {VoiceState.CONNECTING},
        VoiceState.TUTOR_SPEAKING,
    )
    with pytest.raises(ValueError, match="not accepted"):
        manager.accept_turn("browser", lifecycle.session_id, "early")
    manager.transition(
        "browser",
        lifecycle.session_id,
        {VoiceState.TUTOR_SPEAKING},
        VoiceState.LISTENING,
    )
    assert manager.accept_turn("browser", lifecycle.session_id, "event-1") == 1
    lifecycle.state = VoiceState.LISTENING
    with pytest.raises(ValueError, match="Duplicate"):
        manager.accept_turn("browser", lifecycle.session_id, "event-1")

    # Starting another conversation while one is active must fail.
    with pytest.raises(ValueError, match="End the active conversation"):
        manager.start("browser")

    # End the existing conversation before starting another.
    manager.request_end("browser", lifecycle.session_id)

    manager.transition(
        "browser",
        lifecycle.session_id,
        {VoiceState.ASSESSING},
        VoiceState.COMPLETED,
    )
    lifecycle.feedback = {"turns": 1}
    assert manager.request_end("browser", lifecycle.session_id) is lifecycle
    assert _completion_payload(lifecycle)["feedback"] == {"turns": 1}

    # A completed conversation can now be replaced.
    replacement = manager.start("browser")
    with pytest.raises(ValueError, match="inactive conversation"):
        manager.get("browser", lifecycle.session_id)
    assert replacement.state == VoiceState.CONNECTING


def test_voice_lifecycle_mute_and_single_active_turn():
    manager = VoiceSessionManager()
    lifecycle = manager.start("browser")
    lifecycle.state = VoiceState.LISTENING
    manager.mute("browser", lifecycle.session_id, True)
    with pytest.raises(ValueError, match="muted"):
        manager.accept_turn("browser", lifecycle.session_id, "muted")
    manager.mute("browser", lifecycle.session_id, False)
    manager.accept_turn("browser", lifecycle.session_id, "accepted")
    with pytest.raises(ValueError, match="not accepted"):
        manager.accept_turn("browser", lifecycle.session_id, "concurrent")


def test_voice_end_request_blocks_pending_and_future_audio():
    manager = VoiceSessionManager()
    lifecycle = manager.start("browser")
    lifecycle.state = VoiceState.LISTENING
    manager.accept_turn("browser", lifecycle.session_id, "pending")
    manager.request_end("browser", lifecycle.session_id)
    assert lifecycle.state == VoiceState.ASSESSING
    with pytest.raises(ValueError, match="not accepted"):
        manager.accept_turn("browser", lifecycle.session_id, "late")
