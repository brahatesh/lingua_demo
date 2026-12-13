"""Shared scenario conversation and post-session assessment pipeline."""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from lingua.assessment import observation_counts
from lingua.config import Settings
from lingua.content import (
    load_curriculum,
    load_goal_relevance,
    load_lessons,
    load_taxonomy,
)
from lingua.controller import ConversationController
from lingua.database import LearnerDatabase
from lingua.evidence import aggregate_evidence
from lingua.llm import InferenceError, LocalLLMClient
from lingua.models import (
    ConversationState,
    InputModality,
    InstructionalLevel,
    LearnerProfile,
    LearnerSession,
    LearnerTurn,
    Message,
    ScenarioDefinition,
    SessionResult,
)
from lingua.observability import log_event, measured
from lingua.personalization import PersonalizationEngine
from lingua.transcript import build_transcript_feedback


class TutorService:
    """Run one-call learner turns and delayed batch assessment."""

    def __init__(
        self,
        settings: Settings | None = None,
        llm: LocalLLMClient | None = None,
        database: LearnerDatabase | None = None,
    ) -> None:
        """Load content and initialize boundaries."""
        self.settings = settings or Settings()
        self.taxonomy = load_taxonomy()
        self.curriculum = load_curriculum(self.taxonomy)
        self.lessons = load_lessons(self.taxonomy)
        self.goal_relevance = load_goal_relevance(self.taxonomy)
        self.controller = ConversationController(self.settings)
        self.llm = llm or LocalLLMClient(self.settings, self.taxonomy)
        self.database = database
        self.personalization = (
            PersonalizationEngine(
                self.settings,
                database,
                self.taxonomy,
                self.goal_relevance,
                self.lessons,
            )
            if database
            else None
        )

    def start_session(
        self,
        learner_id: str,
        primary_language: str,
        level: InstructionalLevel,
        learning_goal: str,
        scenario_id: str,
    ) -> LearnerSession:
        """Create an in-memory session."""
        normalized_level = InstructionalLevel(level)
        if scenario_id not in self.curriculum:
            raise ValueError(f"unknown scenario: {scenario_id}")
        return LearnerSession(
            learner_id=learner_id,
            primary_language=primary_language,
            level=normalized_level,
            learning_goal=learning_goal,
            session_id=str(uuid.uuid4()),
            architecture=self.settings.architecture,
            conversation_provider=self.settings.conversation_provider,
            conversation_model=self.settings.conversation_model,
            assessment_provider=self.settings.assessment_provider,
            assessment_model=self.settings.assessment_model,
            state=ConversationState(scenario_id=scenario_id, level=normalized_level),
        )

    def start_profile_session(self, learner: LearnerProfile, scenario_id: str) -> LearnerSession:
        """Create a session with compact priorities calculated before inference."""
        session = self.start_session(
            learner.learner_id,
            learner.primary_language,
            learner.level,
            learner.primary_goal.value if learner.primary_goal else "",
            scenario_id,
        )
        if self.personalization:
            session.personalized_focus = self.personalization.conversation_focus(
                learner, self.curriculum[scenario_id]
            )
        return session

    def opening_message(self, session: LearnerSession) -> str:
        """Return authored scenario opening without inference."""
        text = self._scenario(session).opening_dialogue
        session.messages.append(Message(role="tutor", content=text))
        return text

    def process_turn(
        self,
        session: LearnerSession,
        learner_text: str,
        *,
        input_modality: InputModality = InputModality.TEXT,
    ) -> str:
        """Process one learner turn using exactly one successful conversation call."""
        if session.state.completed:
            raise ValueError("conversation is already complete")
        preceding = session.messages[-1].content
        turn = LearnerTurn(
            turn_id=len(session.state.learner_turns) + 1,
            learner_response=learner_text,
            preceding_tutor_response=preceding,
            input_modality=input_modality,
        )
        session.state.learner_turns.append(turn)
        session.messages.append(Message(role="learner", content=learner_text))
        if self.controller.is_explicit_termination(
            learner_text
        ) or self.controller.is_contextual_farewell(learner_text):
            self.controller.terminate(session)
            reply = self._scenario(session).closing_dialogue
            session.messages.append(Message(role="tutor", content=reply))
            return reply
        try:
            output = self.llm.converse(session, self._scenario(session))
            turn_attempts = getattr(self.llm, "last_conversation_attempts", 1)
            turn_usage = list(getattr(self.llm, "last_conversation_usage", []))
            validation_failures = getattr(self.llm, "last_validation_failures", 0)
            premature = (
                output.requested_termination
                and len(session.state.learner_turns)
                < self.settings.minimum_turns_for_natural_conclusion
                and session.state.scenario_id not in self.controller.TRANSACTIONAL_SCENARIOS
            )
            if premature and self.controller.response_is_farewell(output.tutor_response):
                output = self.llm.converse(
                    session,
                    self._scenario(session),
                    corrective_guidance=(
                        "The conversation cannot end yet. Continue from the latest learner "
                        "message without a farewell or /end marker."
                    ),
                )
                turn_attempts += getattr(self.llm, "last_conversation_attempts", 1)
                turn_usage.extend(getattr(self.llm, "last_conversation_usage", []))
                validation_failures += getattr(self.llm, "last_validation_failures", 0)
                if output.requested_termination or self.controller.response_is_farewell(
                    output.tutor_response
                ):
                    raise InferenceError("corrective conversation response still ends prematurely")
            elif premature:
                output = output.model_copy(update={"requested_termination": False})
            self.llm.last_conversation_attempts = turn_attempts
            self.llm.last_conversation_usage = turn_usage
            self.llm.last_premature_termination_prevented = premature
        except InferenceError:
            # No model output exists, so restore the pre-turn state for a safe retry.
            session.messages.pop()
            session.state.learner_turns.pop()
            raise
        final = self.controller.apply_output(session, output)
        if final and (not output.requested_termination or "?" in output.tutor_response):
            reply = self._boundary_closing(session)
        else:
            reply = output.tutor_response
        session.messages.append(Message(role="tutor", content=reply))
        log_event(
            "conversation_turn",
            scenario_id=session.state.scenario_id,
            turn_id=turn.turn_id,
            provider=session.conversation_provider,
            model=session.conversation_model,
            attempts=getattr(self.llm, "last_conversation_attempts", 1),
            termination_marker=output.requested_termination,
            controller_approved_termination=session.state.completed,
            validation_failures=validation_failures,
            completed=session.state.completed,
        )
        return reply

    def terminate(self, session: LearnerSession) -> None:
        """Honor explicit learner termination without conversation inference."""
        self.controller.terminate(session)

    def assess_session(
        self,
        session: LearnerSession,
        emit: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> None:
        """Run assessment only after termination, preserving successful batches."""
        if not session.state.completed:
            raise ValueError("cannot assess an active conversation")
        if session.state.post_session_assessed:
            return
        turns = session.state.learner_turns
        size = self.settings.assessment_batch_size
        # A retry resumes after retained complete batches. It never repeats inference.
        first_unprocessed = len(session.assessment_batches) * size
        if first_unprocessed < len(turns):
            self.llm.check_assessment_model()
        for start in range(first_unprocessed, len(turns), size):
            batch_turns = turns[start : start + size]
            batch = self.llm.assess_batch(session, self._scenario(session), batch_turns)
            session.assessment_batches.append(batch)
            if not batch.failed:
                session.observations.extend(batch.observations)
                session.naturalness_suggestions.extend(batch.naturalness_suggestions)
            if emit:
                emit(
                    "assessment_batch",
                    {
                        "batch_index": len(session.assessment_batches),
                        "turn_ids": batch.turn_ids,
                        "failed": batch.failed,
                        "error": batch.error,
                        "duration_ms": batch.duration_ms,
                        "architecture": session.architecture,
                        "provider": session.assessment_provider,
                        "model": session.assessment_model,
                        "prompt_tokens": batch.prompt_tokens,
                        "generated_tokens": batch.generated_tokens,
                        "attempts": batch.attempts,
                        "model_input": batch.model_input,
                        "structured_output": batch.structured_output,
                        "observations": [
                            item.model_dump(mode="json") for item in batch.observations
                        ],
                        "transcript_feedback": [
                            item.model_dump(mode="json")
                            for item in build_transcript_feedback(
                                session.observations,
                                session.state.learner_turns,
                                self.taxonomy,
                            )
                        ],
                        "rejected": batch.rejected_observations,
                        "naturalness_suggestions": batch.naturalness_suggestions,
                    },
                )
        session.state.post_session_assessed = True

    def result(
        self,
        session: LearnerSession,
        emit: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> SessionResult:
        """Build coverage-aware session summary after assessment."""
        if not session.state.completed or session.state.termination_reason is None:
            raise ValueError("session is not complete")
        if not session.state.post_session_assessed:
            self.assess_session(session, emit)
        assessed = sorted(
            turn_id
            for batch in session.assessment_batches
            if not batch.failed
            for turn_id in batch.turn_ids
        )
        all_turns = [turn.turn_id for turn in session.state.learner_turns]
        ended = session.ended_at or datetime.now(UTC)
        result = SessionResult(
            scenario_id=session.state.scenario_id,
            level=session.level,
            learner_turns=len(all_turns),
            conversation_duration_ms=(ended - session.started_at).total_seconds() * 1000,
            termination_reason=session.state.termination_reason,
            observations=session.observations,
            transcript_feedback=build_transcript_feedback(
                session.observations,
                session.state.learner_turns,
                self.taxonomy,
            ),
            outcome_counts=observation_counts(session.observations),
            representative_corrections=[
                f"{item.evidence} -> {item.correction}"
                for item in session.observations
                if item.correction
            ][:5],
            naturalness_suggestions=session.naturalness_suggestions[:5],
            assessed_turn_ids=assessed,
            unassessed_turn_ids=sorted(set(all_turns) - set(assessed)),
            assessment_complete=len(assessed) == len(all_turns),
            assessment_duration_ms=sum(batch.duration_ms for batch in session.assessment_batches),
        )
        log_event(
            "session_completion",
            **result.model_dump(mode="json", exclude={"observations", "transcript_feedback"}),
        )
        return result

    def finalize_profile_session(
        self,
        session: LearnerSession,
        emit: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> SessionResult:
        """Assess and transactionally persist a profile session exactly once."""
        if not self.database or not self.personalization:
            raise RuntimeError("profile persistence is not configured")
        result = self.result(session, emit)
        if emit:
            emit(
                "validation_complete",
                {
                    "accepted": len(session.observations),
                    "rejected": sum(
                        len(batch.rejected_observations) for batch in session.assessment_batches
                    ),
                    "assessment_complete": result.assessment_complete,
                },
            )
        observed_at = session.ended_at or datetime.now(UTC)
        with measured("evidence_aggregation", session.timings_ms):
            decisions, events = aggregate_evidence(
                session.observations,
                session.state.learner_turns,
                session.session_id,
                observed_at,
            )
        if emit:
            emit(
                "evidence_complete",
                {
                    "decisions": [
                        {"observation_key": list(key), "exclusion_reason": reason}
                        for key, reason in decisions.items()
                    ],
                    "mastery_events": [item.model_dump(mode="json") for item in events],
                },
            )
        with measured("database_persistence", session.timings_ms):
            inserted = self.database.finalize_session(
                session,
                decisions,
                events,
                assessment_complete=result.assessment_complete,
                assessed_turns=len(result.assessed_turn_ids),
                conversation_duration_ms=result.conversation_duration_ms,
                assessment_duration_ms=result.assessment_duration_ms,
                now=observed_at,
            )
        if inserted:
            learner = self.database.get_learner(session.learner_id)
            with measured("recommendation_calculation", session.timings_ms):
                recommendations = self.personalization.recommendations(learner, now=observed_at)
            try:
                self.database.save_recommendations(
                    learner.learner_id, recommendations, generated_at=observed_at
                )
            except RuntimeError as error:
                # Session and mastery writes already committed. A later view recalculates current
                # recommendations, so snapshot failure must not misreport lost learner evidence.
                log_event(
                    "recommendation_snapshot_failed",
                    learner_id=learner.learner_id,
                    session_id=session.session_id,
                    error=str(error),
                )
        if emit:
            emit(
                "persistence_complete",
                {
                    "inserted": inserted,
                    "timings_ms": session.timings_ms,
                },
            )
        return result

    def _scenario(self, session: LearnerSession) -> ScenarioDefinition:
        return self.curriculum[session.state.scenario_id]

    def _boundary_closing(self, session: LearnerSession) -> str:
        """Return authored in-character closure for deterministic boundaries."""
        return self._scenario(session).closing_dialogue
