"""Tests for batch assessment grounding and validation."""

from lingua.assessment import validate_batch
from lingua.content import load_taxonomy
from lingua.models import GeneratedBatchAssessment, LearnerTurn


def make_turn(turn_id: int, response: str) -> LearnerTurn:
    return LearnerTurn(
        turn_id=turn_id, learner_response=response, preceding_tutor_response="Tell me more."
    )


def test_dynamic_batch_grounding_and_deduplication() -> None:
    item = {
        "turn_id": 2,
        "skill_id": "past_tense",
        "outcome": "incorrect",
        "evidence": "goed",
        "correction": "went",
    }
    generated = GeneratedBatchAssessment.model_validate(
        {"observations": [item, item], "naturalness_suggestions": []}
    )
    observations, rejected = validate_batch(
        generated, [make_turn(1, "Hello"), make_turn(2, "I goed home")], load_taxonomy()
    )

    assert len(observations) == 1
    assert (observations[0].turn_id, observations[0].start, observations[0].end) == (2, 2, 6)
    assert "duplicate" in rejected[0]


def test_rejects_wrong_turn_and_ambiguous_evidence() -> None:
    generated = GeneratedBatchAssessment.model_validate(
        {
            "observations": [
                {"turn_id": 9, "skill_id": "vocabulary", "outcome": "correct", "evidence": "go"},
                {"turn_id": 1, "skill_id": "present_tense", "outcome": "correct", "evidence": "go"},
            ]
        }
    )
    observations, rejected = validate_batch(
        generated, [make_turn(1, "I go when friends go")], load_taxonomy()
    )

    assert not observations
    assert any("invalid turn_id" in item for item in rejected)
    assert any("ambiguous" in item for item in rejected)


def test_assisted_and_uncertain_outcomes_remain_distinct() -> None:
    generated = GeneratedBatchAssessment.model_validate(
        {
            "observations": [
                {
                    "turn_id": 1,
                    "skill_id": "functional_communication",
                    "outcome": "correct_with_assistance",
                    "evidence": "Could I have water?",
                },
                {
                    "turn_id": 2,
                    "skill_id": "articles",
                    "outcome": "uncertain",
                    "evidence": "coffee",
                },
            ]
        }
    )
    observations, _ = validate_batch(
        generated,
        [make_turn(1, "Could I have water?"), make_turn(2, "I like coffee")],
        load_taxonomy(),
    )
    assert [item.outcome.value for item in observations] == ["correct_with_assistance", "uncertain"]
