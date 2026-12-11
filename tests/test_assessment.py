"""Tests for structured assessment validation."""

import pytest
from pydantic import ValidationError

from lingua.assessment import validate_assessment
from lingua.content import load_taxonomy
from lingua.models import GeneratedAssessment, ObservationOutcome


def assessment_data(observations: list[dict[str, object]]) -> dict[str, object]:
    return {
        "objective_status": "complete",
        "communication_clarity": "understandable",
        "response_relevance": "on_topic",
        "assistance_required": False,
        "skill_observations": observations,
        "suggested_action": "advance",
    }


def test_grounding_resolves_offsets_and_assistance() -> None:
    learner_text = "I went to the store."
    assessment = GeneratedAssessment.model_validate(
        assessment_data(
            [{"skill_id": "irregular_past_tense", "outcome": "correct", "evidence": "went"}]
        )
    )

    result = validate_assessment(assessment, learner_text, load_taxonomy(), True).assessment

    observation = result.skill_observations[0]
    assert (observation.start, observation.end) == (2, 6)
    assert observation.outcome == ObservationOutcome.CORRECT_WITH_ASSISTANCE


@pytest.mark.parametrize("evidence", ["visited", "go"])
def test_rejects_ungrounded_or_ambiguous_evidence(evidence: str) -> None:
    learner_text = "I go when my friends go."
    assessment = GeneratedAssessment.model_validate(
        assessment_data(
            [{"skill_id": "simple_present", "outcome": "correct", "evidence": evidence}]
        )
    )

    result = validate_assessment(assessment, learner_text, load_taxonomy(), False)

    assert len(result.rejected_observations) == 1


def test_rejects_unknown_skill_and_duplicates() -> None:
    unknown = GeneratedAssessment.model_validate(
        assessment_data([{"skill_id": "invented", "outcome": "correct", "evidence": "I"}])
    )
    result = validate_assessment(unknown, "I agree", load_taxonomy(), False)
    assert "unsupported" in result.rejected_observations[0]

    item = {"skill_id": "simple_present", "outcome": "correct", "evidence": "work"}
    duplicate = GeneratedAssessment.model_validate(assessment_data([item, item]))
    result = validate_assessment(duplicate, "I work", load_taxonomy(), False)
    assert "duplicate" in result.rejected_observations[0]


def test_incorrect_observation_requires_correction() -> None:
    with pytest.raises(ValidationError):
        GeneratedAssessment.model_validate(
            assessment_data(
                [{"skill_id": "simple_past", "outcome": "incorrect", "evidence": "visit"}]
            )
        )


def test_whole_word_grounding_resolves_substring_ambiguity() -> None:
    assessment = GeneratedAssessment.model_validate(
        assessment_data(
            [
                {
                    "skill_id": "indefinite_articles",
                    "outcome": "incorrect",
                    "evidence": "an",
                    "correction": "a",
                }
            ]
        )
    )

    result = validate_assessment(assessment, "I want an soup.", load_taxonomy(), False)

    observation = result.assessment.skill_observations[0]
    assert (observation.start, observation.end) == (7, 9)
    assert not result.rejected_observations
