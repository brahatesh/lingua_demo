"""Tests for single-call conversation and delayed batch assessment."""

import pytest

from lingua.config import Settings
from lingua.llm import InferenceError
from lingua.models import AssessmentBatchResult, ConversationOutput, SkillObservation
from lingua.service import TutorService


class FakeLLM:
    """Deterministic substitute tracking responsibility timing."""

    def __init__(self) -> None:
        self.conversation_calls = 0
        self.assessment_calls = 0
        self.fail_second_batch = False
        self.fail_all_batches = False
        self.output_complete = False
        self.responses: list[ConversationOutput] = []
        self.assessment_checks = 0

    def check_assessment_model(self) -> set[str]:
        self.assessment_checks += 1
        return {"qwen3:8b"}

    def converse(
        self,
        session: object,
        scenario: object,
        corrective_guidance: str | None = None,
    ) -> ConversationOutput:
        self.conversation_calls += 1
        if self.responses:
            return self.responses.pop(0)
        return ConversationOutput(
            tutor_response="That sounds good. What happened next?",
            requested_termination=self.output_complete,
        )

    def assess_batch(
        self, session: object, scenario: object, turns: list[object]
    ) -> AssessmentBatchResult:
        self.assessment_calls += 1
        ids = [turn.turn_id for turn in turns]  # type: ignore[attr-defined]
        failed = self.fail_all_batches or (self.fail_second_batch and self.assessment_calls == 2)
        observations = (
            []
            if failed
            else [
                SkillObservation(
                    turn_id=ids[0],
                    skill_id="vocabulary",
                    outcome="correct",
                    evidence="Hello",
                    start=0,
                    end=5,
                )
            ]
        )
        return AssessmentBatchResult(
            turn_ids=ids,
            observations=observations,
            naturalness_suggestions=[],
            rejected_observations=[],
            attempts=1,
            duration_ms=5,
            prompt_tokens=10,
            generated_tokens=5,
            failed=failed,
            error="failure" if failed else None,
        )


def test_one_call_per_turn_and_no_live_assessment() -> None:
    fake = FakeLLM()
    service = TutorService(llm=fake)  # type: ignore[arg-type]
    session = service.start_session("id", "Spanish", "A2", "travel", "restaurant")
    service.opening_message(session)
    service.process_turn(session, "Hello")
    service.process_turn(session, "Hello again")
    assert fake.conversation_calls == 2
    assert fake.assessment_calls == 0


def test_post_session_batches_and_partial_coverage() -> None:
    fake = FakeLLM()
    fake.fail_second_batch = True
    service = TutorService(Settings(assessment_batch_size=2), fake)  # type: ignore[arg-type]
    session = service.start_session("id", "Spanish", "A2", "travel", "restaurant")
    service.opening_message(session)
    for _ in range(4):
        service.process_turn(session, "Hello")
    service.terminate(session)
    result = service.result(session)

    assert fake.assessment_calls == 2
    assert fake.assessment_checks == 1
    assert result.assessed_turn_ids == [1, 2]
    assert result.unassessed_turn_ids == [3, 4]
    assert not result.assessment_complete
    assert result.assessment_duration_ms == 10


def test_completely_failed_assessment_keeps_all_turns_unassessed() -> None:
    fake = FakeLLM()
    fake.fail_all_batches = True
    service = TutorService(Settings(assessment_batch_size=1), fake)  # type: ignore[arg-type]
    session = service.start_session("id", "Spanish", "A2", "travel", "restaurant")
    service.opening_message(session)
    service.process_turn(session, "Hello")
    service.terminate(session)

    result = service.result(session)
    repeated = service.result(session)

    assert result.assessed_turn_ids == []
    assert result.unassessed_turn_ids == [1]
    assert not result.assessment_complete
    assert repeated == result
    assert fake.assessment_calls == 1


def test_natural_explicit_stop_skips_conversation_inference() -> None:
    fake = FakeLLM()
    service = TutorService(llm=fake)  # type: ignore[arg-type]
    session = service.start_session("id", "Spanish", "A2", "travel", "restaurant")
    service.opening_message(session)
    reply = service.process_turn(session, "Please stop this conversation.")

    assert fake.conversation_calls == 0
    assert session.state.termination_reason == "learner_request"
    assert reply == "Thank you for visiting Olive & Oak. Have a lovely day!"


def test_contextual_farewell_uses_character_closing_without_inference() -> None:
    fake = FakeLLM()
    service = TutorService(llm=fake)  # type: ignore[arg-type]
    session = service.start_session("id", "Spanish", "A2", "social", "introductions")
    service.opening_message(session)

    reply = service.process_turn(session, "Nice meeting you.")

    assert fake.conversation_calls == 0
    assert session.state.termination_reason == "learner_request"
    assert reply == "It was lovely meeting you. Goodbye!"


def test_controller_final_state_beats_premature_model_conclusion() -> None:
    fake = FakeLLM()
    fake.output_complete = True
    service = TutorService(
        Settings(minimum_turns_for_natural_conclusion=5),
        fake,  # type: ignore[arg-type]
    )
    session = service.start_session("id", "Spanish", "A2", "travel", "restaurant")
    service.opening_message(session)
    reply = service.process_turn(session, "unrelated")

    assert session.state.completed
    assert "keep talking" not in reply


def test_social_premature_farewell_uses_corrective_inference() -> None:
    fake = FakeLLM()
    fake.responses = [
        ConversationOutput(
            tutor_response="It was nice chatting with you. Goodbye!",
            requested_termination=True,
        ),
        ConversationOutput(tutor_response="Bristol is lively. What is your city like?"),
    ]
    service = TutorService(llm=fake)  # type: ignore[arg-type]
    session = service.start_session("id", "Spanish", "A2", "social", "introductions")
    service.opening_message(session)

    reply = service.process_turn(session, "I am Ana.")

    assert not session.state.completed
    assert fake.conversation_calls == 2
    assert reply == "Bristol is lively. What is your city like?"
    assert session.messages[-1].content == reply


def test_premature_marker_on_valid_continuation_is_stripped_without_retry() -> None:
    fake = FakeLLM()
    fake.responses = [
        ConversationOutput(
            tutor_response="Bristol has a lively arts scene.",
            requested_termination=True,
        )
    ]
    service = TutorService(llm=fake)  # type: ignore[arg-type]
    session = service.start_session("id", "Spanish", "A2", "social", "introductions")
    service.opening_message(session)

    reply = service.process_turn(session, "I am Ana.")

    assert fake.conversation_calls == 1
    assert not session.state.completed
    assert reply == "Bristol has a lively arts scene."
    assert "/end" not in session.messages[-1].content


def test_failed_premature_correction_rolls_back_learner_turn() -> None:
    fake = FakeLLM()
    fake.responses = [
        ConversationOutput(
            tutor_response="It was nice chatting with you. Goodbye!",
            requested_termination=True,
        ),
        ConversationOutput(
            tutor_response="Have a lovely day!",
            requested_termination=True,
        ),
    ]
    service = TutorService(llm=fake)  # type: ignore[arg-type]
    session = service.start_session("id", "Spanish", "A2", "social", "introductions")
    opening = service.opening_message(session)

    with pytest.raises(InferenceError, match="still ends prematurely"):
        service.process_turn(session, "I am Ana.")

    assert session.state.learner_turns == []
    assert [message.content for message in session.messages] == [opening]


def test_maximum_turn_uses_character_closing_without_question() -> None:
    fake = FakeLLM()
    service = TutorService(
        Settings(
            minimum_turns_for_natural_conclusion=2,
            target_learner_turns=2,
            maximum_learner_turns=3,
        ),
        fake,  # type: ignore[arg-type]
    )
    session = service.start_session("id", "Spanish", "A2", "social", "introductions")
    service.opening_message(session)

    for learner_text in ("I'm Ana.", "I live nearby.", "I enjoy music."):
        reply = service.process_turn(session, learner_text)

    assert session.state.termination_reason == "maximum_turns"
    assert reply == "It was lovely meeting you. Goodbye!"
    assert "?" not in reply
