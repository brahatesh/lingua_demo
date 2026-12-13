"""Tests for batch assessment grounding and validation."""

from datetime import UTC, datetime

from lingua.assessment import validate_batch
from lingua.content import load_taxonomy
from lingua.evidence import aggregate_evidence
from lingua.models import GeneratedBatchAssessment, LearnerTurn
from lingua.transcript import build_transcript_feedback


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


def test_rejects_superficial_writing_mechanics_and_preserves_original_text() -> None:
    generated = GeneratedBatchAssessment.model_validate(
        {
            "observations": [
                {
                    "turn_id": 1,
                    "skill_id": "functional_communication",
                    "outcome": "incorrect",
                    "evidence": "my name is john",
                    "correction": "My name is John.",
                },
                {
                    "turn_id": 2,
                    "skill_id": "negation",
                    "outcome": "incorrect",
                    "evidence": "dont",
                    "correction": "don't",
                },
            ]
        }
    )

    observations, rejected = validate_batch(
        generated,
        [make_turn(1, "my name is john"), make_turn(2, "I dont know")],
        load_taxonomy(),
    )

    assert observations == []
    assert len(rejected) == 2
    assert all("superficial writing-mechanics correction excluded" in item for item in rejected)


def test_keeps_genuine_errors_when_correction_also_changes_formatting() -> None:
    generated = GeneratedBatchAssessment.model_validate(
        {
            "observations": [
                {
                    "turn_id": 1,
                    "skill_id": "past_tense",
                    "outcome": "incorrect",
                    "evidence": "i goed",
                    "correction": "I went",
                },
                {
                    "turn_id": 2,
                    "skill_id": "question_formation",
                    "outcome": "incorrect",
                    "evidence": "where you live",
                    "correction": "Where do you live?",
                },
            ]
        }
    )

    observations, rejected = validate_batch(
        generated,
        [make_turn(1, "i goed to school yesterday"), make_turn(2, "where you live")],
        load_taxonomy(),
    )

    assert rejected == []
    assert [(item.evidence, item.start, item.end) for item in observations] == [
        ("i goed", 0, 6),
        ("where you live", 0, 14),
    ]


def test_superficial_rejections_never_reach_transcript_or_mastery() -> None:
    learner_turn = make_turn(1, "hello how are you")
    generated = GeneratedBatchAssessment.model_validate(
        {
            "observations": [
                {
                    "turn_id": 1,
                    "skill_id": "sentence_structure",
                    "outcome": "incorrect",
                    "evidence": "hello how are you",
                    "correction": "Hello, how are you?",
                }
            ]
        }
    )
    observations, rejected = validate_batch(generated, [learner_turn], load_taxonomy())
    decisions, events = aggregate_evidence(
        observations, [learner_turn], "session", datetime(2026, 1, 1, tzinfo=UTC)
    )

    assert rejected
    assert build_transcript_feedback(observations, [learner_turn], load_taxonomy()) == []
    assert decisions == {}
    assert events == []
