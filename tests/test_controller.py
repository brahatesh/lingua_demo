"""Tests for deterministic conversation boundaries."""

from lingua.config import Settings
from lingua.controller import ConversationController
from lingua.models import (
    ConversationOutput,
    ConversationState,
    InstructionalLevel,
    LearnerSession,
    LearnerTurn,
)


def make_session(turns: int = 0) -> LearnerSession:
    session = LearnerSession(
        learner_id="id",
        primary_language="French",
        level=InstructionalLevel.A2,
        learning_goal="conversation",
        state=ConversationState(scenario_id="restaurant", level=InstructionalLevel.A2),
    )
    session.state.learner_turns = [
        LearnerTurn(turn_id=index, learner_response="Yes", preceding_tutor_response="Continue?")
        for index in range(1, turns + 1)
    ]
    return session


def output(on_topic: bool = True, complete: bool = False) -> ConversationOutput:
    return ConversationOutput(
        on_topic=on_topic, conversation_complete=complete, tutor_response="Please continue."
    )


def test_premature_conclusion_is_not_accepted() -> None:
    session = make_session(4)
    session.state.scenario_id = "introductions"
    controller = ConversationController(Settings(minimum_turns_for_natural_conclusion=5))
    assert not controller.apply_output(session, output(complete=True))


def test_transactional_conclusion_can_finish_before_minimum() -> None:
    session = make_session(2)
    controller = ConversationController(Settings(minimum_turns_for_natural_conclusion=5))

    assert controller.apply_output(session, output(complete=True))
    assert session.state.termination_reason == "natural_conclusion"


def test_natural_maximum_and_off_topic_boundaries() -> None:
    controller = ConversationController(
        Settings(
            target_learner_turns=6,
            maximum_learner_turns=6,
            maximum_consecutive_off_topic=2,
        )
    )
    natural = make_session(5)
    controller.apply_output(natural, output(complete=True))
    assert natural.state.termination_reason == "natural_conclusion"

    maximum = make_session(6)
    controller.apply_output(maximum, output())
    assert maximum.state.termination_reason == "maximum_turns"

    off_topic = make_session(2)
    controller.apply_output(off_topic, output(on_topic=False))
    controller.apply_output(off_topic, output(on_topic=False))
    assert off_topic.state.termination_reason == "off_topic_limit"


def test_explicit_termination_is_immediate() -> None:
    session = make_session(1)
    ConversationController(Settings()).terminate(session)
    assert session.state.completed
    assert session.state.termination_reason == "learner_request"


def test_exit_in_scenario_question_does_not_terminate() -> None:
    assert not ConversationController.is_explicit_termination("Where is the exit?")
    assert ConversationController.is_explicit_termination("Exit this conversation")


def test_contextual_farewell_is_specific() -> None:
    assert ConversationController.is_contextual_farewell("Thanks, goodbye!")
    assert ConversationController.is_contextual_farewell("Nice meeting you.")
    assert not ConversationController.is_contextual_farewell("Thank you")
