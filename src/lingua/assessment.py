"""Deterministic validation for model-produced learner assessments."""

from collections.abc import Iterable

from lingua.models import Assessment, ObservationOutcome, SkillDefinition, SkillObservation


class AssessmentValidationError(ValueError):
    """Raised when an assessment violates grounding or taxonomy rules."""


def _unique_span(text: str, evidence: str) -> tuple[int, int]:
    """Resolve one case-insensitive span while preserving original learner text."""
    normalized_text = text.casefold()
    normalized_evidence = evidence.casefold()
    start = normalized_text.find(normalized_evidence)
    if start < 0:
        raise AssessmentValidationError(f"evidence is not grounded: {evidence!r}")
    if normalized_text.find(normalized_evidence, start + 1) >= 0:
        raise AssessmentValidationError(f"evidence span is ambiguous: {evidence!r}")
    return start, start + len(evidence)


def validate_assessment(
    assessment: Assessment,
    learner_text: str,
    taxonomy: dict[str, SkillDefinition],
    assistance_was_provided: bool,
) -> Assessment:
    """Validate and ground model observations.

    Args:
        assessment: Parsed model output.
        learner_text: Exact untrusted learner response.
        taxonomy: Supported skill definitions.
        assistance_was_provided: Whether current answer followed tutor assistance.

    Returns:
        Copy with deterministic evidence offsets and assistance outcomes.

    Raises:
        AssessmentValidationError: If observations are unsupported, ungrounded, or duplicated.

    """
    validated: list[SkillObservation] = []
    seen: set[tuple[str, int, int]] = set()
    for observation in assessment.skill_observations:
        if observation.skill_id not in taxonomy:
            raise AssessmentValidationError(f"unsupported skill identifier: {observation.skill_id}")
        start, end = _unique_span(learner_text, observation.evidence)
        key = (observation.skill_id, start, end)
        if key in seen:
            raise AssessmentValidationError(f"duplicate observation: {key}")
        seen.add(key)
        outcome = observation.outcome
        if assistance_was_provided and outcome == ObservationOutcome.CORRECT:
            outcome = ObservationOutcome.CORRECT_WITH_ASSISTANCE
        validated.append(
            observation.model_copy(
                update={
                    "evidence": learner_text[start:end],
                    "start": start,
                    "end": end,
                    "outcome": outcome,
                }
            )
        )
    return assessment.model_copy(update={"skill_observations": validated})


def observation_counts(observations: Iterable[SkillObservation]) -> dict[ObservationOutcome, int]:
    """Count each supported observation outcome, including zero counts."""
    counts = dict.fromkeys(ObservationOutcome, 0)
    for observation in observations:
        counts[observation.outcome] += 1
    return counts
