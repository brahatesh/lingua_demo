"""Deterministic conversation state transitions and difficulty adaptation."""

from lingua.config import Settings
from lingua.models import (
    Assessment,
    ControllerDecision,
    ConversationAction,
    ConversationState,
    Difficulty,
    ExerciseDefinition,
    ObjectiveStatus,
    ResponseRelevance,
)

HELP_ACTIONS = {ConversationAction.PROVIDE_HINT, ConversationAction.REPHRASE}


class ConversationController:
    """Own all conversation progression and bounded adaptation."""

    def __init__(self, settings: Settings) -> None:
        """Initialize controller with threshold settings."""
        self.settings = settings

    def transition(
        self,
        state: ConversationState,
        exercise: ExerciseDefinition,
        assessment: Assessment,
    ) -> ControllerDecision:
        """Apply one assessment to state and return validated next action."""
        if state.completed:
            raise ValueError("cannot transition a completed conversation")
        before = state.stage_index
        stage = exercise.stages[before]
        state.total_turns += 1
        successful = assessment.objective_status == ObjectiveStatus.COMPLETE
        response_was_assisted = state.assistance_for_next_response
        state.assistance_for_next_response = False
        independent_success = successful and not response_was_assisted
        state.recent_successes.append(independent_success)
        window = self.settings.recent_performance_window
        state.recent_successes = state.recent_successes[-window:]

        if state.total_turns >= self.settings.maximum_total_turns:
            self._record_uncompleted(state, stage.objective)
            state.completed = True
            return self._decision(
                state, before, ConversationAction.COMPLETE, "maximum turns reached"
            )

        if assessment.response_relevance == ResponseRelevance.OFF_TOPIC:
            state.attempts += 1
            self._adapt_difficulty(state)
            if state.attempts > stage.maximum_retries:
                self._record_uncompleted(state, stage.objective)
                state.attempts = 0
                instruction = stage.assistance[0] if stage.assistance else None
                self._record_assistance(state, instruction or "objective not demonstrated")
                if before == len(exercise.stages) - 1:
                    state.completed = True
                    return self._decision(
                        state,
                        before,
                        ConversationAction.COMPLETE,
                        "final off-topic retry limit reached",
                        instruction,
                    )
                state.stage_index += 1
                return self._decision(
                    state,
                    before,
                    ConversationAction.ADVANCE,
                    "off-topic retry limit reached without independent completion",
                    instruction,
                )
            return self._decision(
                state, before, ConversationAction.REDIRECT, "response is off topic"
            )

        if successful:
            self._record_completed(state, stage.objective)
            state.attempts = 0
            last_stage = before == len(exercise.stages) - 1
            if last_stage:
                state.completed = True
                action = ConversationAction.COMPLETE
                reason = "final objective completed"
            else:
                state.stage_index += 1
                self._adapt_difficulty(state)
                action = self._success_action(state)
                reason = "communication objective completed"
            if last_stage:
                self._adapt_difficulty(state)
            return self._decision(state, before, action, reason)

        state.attempts += 1
        self._adapt_difficulty(state)
        if state.attempts > stage.maximum_retries:
            self._record_uncompleted(state, stage.objective)
            state.attempts = 0
            if before == len(exercise.stages) - 1:
                state.completed = True
                return self._decision(
                    state, before, ConversationAction.COMPLETE, "final retry limit reached"
                )
            state.stage_index += 1
            instruction = stage.assistance[0] if stage.assistance else None
            self._record_assistance(state, instruction or "objective not demonstrated")
            return self._decision(
                state,
                before,
                ConversationAction.ADVANCE,
                "retry limit reached without independent completion",
                instruction,
            )

        action = self._bounded_failure_action(assessment.suggested_action)
        if assessment.assistance_required and stage.assistance:
            action = ConversationAction.PROVIDE_HINT
        instruction = stage.assistance[0] if action in HELP_ACTIONS and stage.assistance else None
        if instruction:
            self._record_assistance(state, instruction)
        return self._decision(state, before, action, "objective needs more evidence", instruction)

    def terminate(self, state: ConversationState, exercise: ExerciseDefinition) -> None:
        """Terminate on explicit learner request and record remaining objectives."""
        for stage in exercise.stages[state.stage_index :]:
            self._record_uncompleted(state, stage.objective)
        state.completed = True
        state.terminated_by_learner = True

    def _adapt_difficulty(self, state: ConversationState) -> None:
        recent = state.recent_successes
        if len(recent) >= self.settings.increase_difficulty_after and all(
            recent[-self.settings.increase_difficulty_after :]
        ):
            state.difficulty = Difficulty.INCREASED
        elif len(recent) >= self.settings.reduce_difficulty_after and not any(
            recent[-self.settings.reduce_difficulty_after :]
        ):
            state.difficulty = Difficulty.REDUCED
        elif recent and recent[-1]:
            state.difficulty = Difficulty.STANDARD

    @staticmethod
    def _bounded_failure_action(suggested: ConversationAction) -> ConversationAction:
        allowed = {
            ConversationAction.REQUEST_INFORMATION,
            ConversationAction.REPHRASE,
            ConversationAction.PROVIDE_HINT,
            ConversationAction.RETRY,
        }
        return suggested if suggested in allowed else ConversationAction.RETRY

    def _success_action(self, state: ConversationState) -> ConversationAction:
        if state.difficulty == Difficulty.INCREASED:
            return ConversationAction.CHALLENGE
        return ConversationAction.ADVANCE

    @staticmethod
    def _record_completed(state: ConversationState, objective: str) -> None:
        if objective not in state.completed_objectives:
            state.completed_objectives.append(objective)

    @staticmethod
    def _record_uncompleted(state: ConversationState, objective: str) -> None:
        if objective not in state.uncompleted_objectives:
            state.uncompleted_objectives.append(objective)

    @staticmethod
    def _record_assistance(state: ConversationState, instruction: str) -> None:
        """Record cumulative help and mark only the next learner response assisted."""
        state.assistance_history.append(instruction)
        state.assistance_for_next_response = True

    @staticmethod
    def _decision(
        state: ConversationState,
        before: int,
        action: ConversationAction,
        reason: str,
        assistance_instruction: str | None = None,
    ) -> ControllerDecision:
        return ControllerDecision(
            action=action,
            stage_before=before,
            stage_after=state.stage_index,
            difficulty=state.difficulty,
            assistance_instruction=assistance_instruction,
            reason=reason,
        )
