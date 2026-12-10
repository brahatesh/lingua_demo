"""Tests for structured assessment validation."""

import pytest
from pydantic import ValidationError

from lingua.assessment import AssessmentValidationError, validate_assessment
from lingua.content import load_taxonomy
from lingua.models import Assessment, ObservationOutcome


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
    assessment = Assessment.model_validate(
        assessment_data(
            [{"skill_id": "irregular_past_tense", "outcome": "correct", "evidence": "went"}]
        )
    )

    result = validate_assessment(assessment, learner_text, load_taxonomy(), True)

    observation = result.skill_observations[0]
    assert (observation.start, observation.end) == (2, 6)
    assert observation.outcome == ObservationOutcome.CORRECT_WITH_ASSISTANCE


@pytest.mark.parametrize("evidence", ["visited", "go"])
def test_rejects_ungrounded_or_ambiguous_evidence(evidence: str) -> None:
    learner_text = "I go when my friends go."
    assessment = Assessment.model_validate(
        assessment_data(
            [{"skill_id": "simple_present", "outcome": "correct", "evidence": evidence}]
        )
    )

    with pytest.raises(AssessmentValidationError):
        validate_assessment(assessment, learner_text, load_taxonomy(), False)


def test_rejects_unknown_skill_and_duplicates() -> None:
    unknown = Assessment.model_validate(
        assessment_data([{"skill_id": "invented", "outcome": "correct", "evidence": "I"}])
    )
    with pytest.raises(AssessmentValidationError, match="unsupported"):
        validate_assessment(unknown, "I agree", load_taxonomy(), False)

    item = {"skill_id": "simple_present", "outcome": "correct", "evidence": "work"}
    duplicate = Assessment.model_validate(assessment_data([item, item]))
    with pytest.raises(AssessmentValidationError, match="duplicate"):
        validate_assessment(duplicate, "I work", load_taxonomy(), False)


def test_incorrect_observation_requires_correction() -> None:
    with pytest.raises(ValidationError):
        Assessment.model_validate(
            assessment_data(
                [{"skill_id": "simple_past", "outcome": "incorrect", "evidence": "visit"}]
            )
        )
