"""Tests for deterministic conversation progression and adaptation."""

from lingua.config import Settings
from lingua.content import load_curriculum
from lingua.controller import ConversationController
from lingua.models import Assessment, ConversationState, InstructionalLevel


def make_assessment(
    status: str = "complete",
    relevance: str = "on_topic",
    action: str = "advance",
    assistance_required: bool = False,
) -> Assessment:
    return Assessment.model_validate(
        {
            "objective_status": status,
            "communication_clarity": "clear",
            "response_relevance": relevance,
            "assistance_required": assistance_required,
            "skill_observations": [],
            "suggested_action": action,
        }
    )


def test_advances_and_completes_final_stage() -> None:
    exercise = load_curriculum()["weekend"]
    state = ConversationState(exercise_id="weekend", level=InstructionalLevel.A2)
    controller = ConversationController(Settings())

    for expected_stage in range(1, 5):
        decision = controller.transition(state, exercise, make_assessment())
        assert decision.stage_after == expected_stage
        assert not state.completed
    controller.transition(state, exercise, make_assessment())

    assert state.completed
    assert len(state.completed_objectives) == 5


def test_retry_limit_does_not_mark_objective_complete() -> None:
    exercise = load_curriculum()["restaurant"]
    state = ConversationState(exercise_id="restaurant", level=InstructionalLevel.A1)
    controller = ConversationController(Settings())
    failure = make_assessment("not_demonstrated", action="retry")

    controller.transition(state, exercise, failure)
    controller.transition(state, exercise, failure)
    decision = controller.transition(state, exercise, failure)

    assert decision.stage_after == 1
    assert not state.completed_objectives
    assert exercise.stages[0].objective in state.uncompleted_objectives
    assert state.assistance_history


def test_difficulty_adapts_in_both_directions() -> None:
    exercise = load_curriculum()["shopping"]
    controller = ConversationController(Settings())
    strong = ConversationState(exercise_id="shopping", level=InstructionalLevel.B1)
    for _ in range(3):
        controller.transition(strong, exercise, make_assessment())
    assert strong.difficulty == "increased"

    struggling = ConversationState(exercise_id="shopping", level=InstructionalLevel.A1)
    failure = make_assessment("partial", action="provide_hint")
    controller.transition(struggling, exercise, failure)
    controller.transition(struggling, exercise, failure)
    assert struggling.difficulty == "reduced"


def test_off_topic_redirect_and_termination() -> None:
    exercise = load_curriculum()["directions"]
    state = ConversationState(exercise_id="directions", level=InstructionalLevel.A2)
    controller = ConversationController(Settings())

    decision = controller.transition(
        state, exercise, make_assessment("not_demonstrated", "off_topic", "advance")
    )
    assert decision.action == "redirect"
    assert state.stage_index == 0

    controller.terminate(state, exercise)
    assert state.completed and state.terminated_by_learner
    assert len(state.uncompleted_objectives) == 5


def test_off_topic_retry_limit_advances_without_false_completion() -> None:
    exercise = load_curriculum()["directions"]
    state = ConversationState(exercise_id="directions", level=InstructionalLevel.A1)
    controller = ConversationController(Settings())
    off_topic = make_assessment("not_demonstrated", "off_topic", "advance")

    controller.transition(state, exercise, off_topic)
    controller.transition(state, exercise, off_topic)
    decision = controller.transition(state, exercise, off_topic)

    assert decision.action == "advance"
    assert state.stage_index == 1
    assert exercise.stages[0].objective in state.uncompleted_objectives
    assert exercise.stages[0].objective not in state.completed_objectives
    assert state.assistance_history


def test_assistance_applies_only_to_next_response_and_recovery_increases_difficulty() -> None:
    exercise = load_curriculum()["shopping"]
    state = ConversationState(exercise_id="shopping", level=InstructionalLevel.A2)
    controller = ConversationController(Settings(increase_difficulty_after=2))

    decision = controller.transition(
        state,
        exercise,
        make_assessment("partial", action="retry", assistance_required=True),
    )
    assert decision.action == "provide_hint"
    assert state.assistance_for_next_response

    controller.transition(state, exercise, make_assessment())
    assert not state.assistance_for_next_response
    assert state.difficulty != "increased"

    controller.transition(state, exercise, make_assessment())
    decision = controller.transition(state, exercise, make_assessment())
    assert state.difficulty == "increased"
    assert decision.action == "challenge"
