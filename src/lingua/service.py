"""Shared automatic application pipeline for terminal and evaluation use."""

from lingua.assessment import observation_counts
from lingua.config import Settings
from lingua.content import load_curriculum, load_taxonomy
from lingua.controller import ConversationController
from lingua.llm import LocalLLMClient
from lingua.models import (
    Assessment,
    ConversationState,
    ExerciseDefinition,
    InstructionalLevel,
    LearnerSession,
    Message,
    SessionResult,
)
from lingua.observability import log_event, measured


class TutorService:
    """Run the shared assess-transition-generate pipeline."""

    def __init__(self, settings: Settings | None = None, llm: LocalLLMClient | None = None) -> None:
        """Load content and initialize application components."""
        self.settings = settings or Settings()
        self.taxonomy = load_taxonomy()
        self.curriculum = load_curriculum(self.taxonomy)
        self.controller = ConversationController(self.settings)
        self.llm = llm or LocalLLMClient(self.settings, self.taxonomy)

    def start_session(
        self,
        learner_id: str,
        primary_language: str,
        level: InstructionalLevel,
        learning_goal: str,
        exercise_id: str,
    ) -> LearnerSession:
        """Create an in-memory learner session."""
        level = InstructionalLevel(level)
        exercise = self.curriculum[exercise_id]
        if level not in exercise.levels:
            raise ValueError(f"{exercise_id} does not support {level.value}")
        return LearnerSession(
            learner_id=learner_id,
            primary_language=primary_language,
            level=level,
            learning_goal=learning_goal,
            state=ConversationState(exercise_id=exercise_id, level=level),
        )

    def opening_message(self, session: LearnerSession) -> str:
        """Return deterministic opening for the selected scenario."""
        exercise = self._exercise(session)
        openings = {
            "introductions": "Hello! Nice to meet you. How would you greet me?",
            "restaurant": "Welcome! How can I help you with a table today?",
            "weekend": "Hi! How was your weekend?",
            "directions": "Hello. You look like you need help. What can I do for you?",
            "shopping": "Hello! What are you looking for today?",
        }
        text = openings[exercise.exercise_id]
        session.messages.append(Message(role="tutor", content=text))
        return text

    def process_turn(self, session: LearnerSession, learner_text: str) -> tuple[str, Assessment]:
        """Automatically assess, transition, and generate one tutor turn."""
        if session.state.completed:
            raise ValueError("conversation is already complete")
        exercise = self._exercise(session)
        session.messages.append(Message(role="learner", content=learner_text))
        assessment = self.llm.assess(session, exercise, learner_text)
        session.observations.extend(assessment.skill_observations)
        with measured("state_transition", session.timings_ms):
            decision = self.controller.transition(session.state, exercise, assessment)
        log_event(
            "state_transition",
            exercise_id=exercise.exercise_id,
            stage_before=decision.stage_before,
            stage_after=decision.stage_after,
            action=decision.action,
            difficulty=decision.difficulty,
        )
        reply = self.llm.generate_dialogue(session, exercise, decision)
        session.messages.append(Message(role="tutor", content=reply))
        return reply, assessment

    def terminate(self, session: LearnerSession) -> None:
        """Honor an explicit learner termination command."""
        self.controller.terminate(session.state, self._exercise(session))

    def result(self, session: LearnerSession) -> SessionResult:
        """Create the structured Phase 1 session summary."""
        exercise = self._exercise(session)
        known = set(session.state.completed_objectives) | set(session.state.uncompleted_objectives)
        uncompleted = list(session.state.uncompleted_objectives)
        if session.state.completed:
            uncompleted.extend(
                stage.objective for stage in exercise.stages if stage.objective not in known
            )
        corrections = [
            f"{observation.evidence} -> {observation.correction}"
            for observation in session.observations
            if observation.correction
        ][:5]
        result = SessionResult(
            exercise_id=exercise.exercise_id,
            level=session.level,
            completed=session.state.completed,
            terminated_by_learner=session.state.terminated_by_learner,
            completed_objectives=session.state.completed_objectives,
            uncompleted_objectives=uncompleted,
            learner_turns=sum(message.role == "learner" for message in session.messages),
            observations=session.observations,
            outcome_counts=observation_counts(session.observations),
            representative_corrections=corrections,
            assistance_count=len(session.state.assistance_history),
            timings_ms=session.timings_ms,
        )
        log_event("session_completion", **result.model_dump(mode="json", exclude={"observations"}))
        return result

    def _exercise(self, session: LearnerSession) -> ExerciseDefinition:
        return self.curriculum[session.state.exercise_id]
