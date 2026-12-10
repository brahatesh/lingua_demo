"""Tests for shared automatic service pipeline and session results."""

from lingua.models import Assessment, ControllerDecision
from lingua.service import TutorService


class FakeLLM:
    """Deterministic LLM substitute for ordinary unit tests."""

    def assess(self, session: object, exercise: object, learner_text: str) -> Assessment:
        return Assessment.model_validate(
            {
                "objective_status": "complete",
                "communication_clarity": "clear",
                "response_relevance": "on_topic",
                "assistance_required": False,
                "skill_observations": [
                    {
                        "skill_id": "simple_present",
                        "outcome": "correct",
                        "evidence": learner_text,
                    }
                ],
                "suggested_action": "advance",
            }
        )

    def generate_dialogue(
        self, session: object, exercise: object, decision: ControllerDecision
    ) -> str:
        return f"Next action: {decision.action.value}"


def test_shared_pipeline_and_result() -> None:
    service = TutorService(llm=FakeLLM())  # type: ignore[arg-type]
    session = service.start_session(
        "learner-1", "Spanish", "A2", "Everyday conversation", "introductions"
    )
    service.opening_message(session)

    reply, assessment = service.process_turn(session, "Hello")
    result = service.result(session)

    assert reply == "Next action: advance"
    assert assessment.objective_status == "complete"
    assert session.state.stage_index == 1
    assert result.learner_turns == 1
    assert result.outcome_counts["correct"] == 1
    assert "state_transition" in result.timings_ms


def test_history_is_bounded_in_prompt_not_session() -> None:
    service = TutorService(llm=FakeLLM())  # type: ignore[arg-type]
    session = service.start_session("id", "French", "A1", "Travel", "directions")
    service.opening_message(session)
    for text in ["Excuse me", "Where is it?", "Thank you"]:
        service.process_turn(session, text)

    assert len(session.messages) == 7
