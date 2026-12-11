"""Tests for single-call conversation and delayed batch assessment."""

from lingua.config import Settings
from lingua.models import AssessmentBatchResult, ConversationOutput, SkillObservation
from lingua.service import TutorService


class FakeLLM:
    """Deterministic substitute tracking responsibility timing."""

    def __init__(self) -> None:
        self.conversation_calls = 0
        self.assessment_calls = 0
        self.fail_second_batch = False
        self.output_complete = False
        self.on_topic = True

    def converse(self, session: object, scenario: object) -> ConversationOutput:
        self.conversation_calls += 1
        return ConversationOutput(
            on_topic=self.on_topic,
            conversation_complete=self.output_complete,
            tutor_response="That sounds good. What happened next?",
        )

    def assess_batch(
        self, session: object, scenario: object, turns: list[object]
    ) -> AssessmentBatchResult:
        self.assessment_calls += 1
        ids = [turn.turn_id for turn in turns]  # type: ignore[attr-defined]
        failed = self.fail_second_batch and self.assessment_calls == 2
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
    assert result.assessed_turn_ids == [1, 2]
    assert result.unassessed_turn_ids == [3, 4]
    assert not result.assessment_complete
    assert result.assessment_duration_ms == 10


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
    fake.on_topic = False
    service = TutorService(
        Settings(minimum_turns_for_natural_conclusion=5, maximum_consecutive_off_topic=1),
        fake,  # type: ignore[arg-type]
    )
    session = service.start_session("id", "Spanish", "A2", "travel", "restaurant")
    service.opening_message(session)
    reply = service.process_turn(session, "unrelated")

    assert session.state.completed
    assert "keep talking" not in reply


def test_social_premature_conclusion_uses_natural_fallback() -> None:
    fake = FakeLLM()
    fake.output_complete = True
    service = TutorService(llm=fake)  # type: ignore[arg-type]
    session = service.start_session("id", "Spanish", "A2", "social", "introductions")
    service.opening_message(session)

    reply = service.process_turn(session, "I am Ana.")

    assert not session.state.completed
    assert "practice" not in reply.casefold()
    assert "milestone" not in reply.casefold()
    assert reply == "It's been nice meeting you. I'm from Bristol, by the way."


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
