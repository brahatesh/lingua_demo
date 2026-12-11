"""Deterministic validation for model-produced learner assessments."""

import re
from collections.abc import Iterable
from dataclasses import dataclass

from lingua.models import (
    Assessment,
    GeneratedAssessment,
    ObservationOutcome,
    SkillDefinition,
    SkillObservation,
)


class AssessmentValidationError(ValueError):
    """Raised when an assessment violates grounding or taxonomy rules."""


@dataclass(frozen=True)
class ValidationResult:
    """Validated assessment plus observations rejected during grounding."""

    assessment: Assessment
    rejected_observations: tuple[str, ...]


def _grounded_span(text: str, evidence: str) -> tuple[int, int]:
    """Resolve a unique case-insensitive span, preferring whole-word matches."""
    matches = list(re.finditer(re.escape(evidence), text, flags=re.IGNORECASE))
    if not matches:
        raise AssessmentValidationError(f"evidence is not grounded: {evidence!r}")
    whole_word_matches = [
        match
        for match in matches
        if (match.start() == 0 or not text[match.start() - 1].isalnum())
        and (match.end() == len(text) or not text[match.end()].isalnum())
    ]
    candidates = whole_word_matches or matches
    if len(candidates) != 1:
        raise AssessmentValidationError(f"evidence span is ambiguous: {evidence!r}")
    match = candidates[0]
    return match.start(), match.end()


def validate_assessment(
    assessment: GeneratedAssessment,
    learner_text: str,
    taxonomy: dict[str, SkillDefinition],
    assistance_was_provided: bool,
) -> ValidationResult:
    """Validate and ground model observations.

    Args:
        assessment: Parsed model output.
        learner_text: Exact untrusted learner response.
        taxonomy: Supported skill definitions.
        assistance_was_provided: Whether current answer followed tutor assistance.

    Returns:
        Assessment with deterministic offsets plus rejected observation details.

    Raises:
        AssessmentValidationError: If top-level assessment data is invalid.

    """
    validated: list[SkillObservation] = []
    rejected: list[str] = []
    seen: set[tuple[str, int, int]] = set()
    for observation in assessment.skill_observations:
        if observation.skill_id not in taxonomy:
            rejected.append(f"unsupported skill identifier: {observation.skill_id}")
            continue
        try:
            start, end = _grounded_span(learner_text, observation.evidence)
        except AssessmentValidationError as error:
            rejected.append(str(error))
            continue
        key = (observation.skill_id, start, end)
        if key in seen:
            rejected.append(f"duplicate observation: {key}")
            continue
        seen.add(key)
        outcome = observation.outcome
        if assistance_was_provided and outcome == ObservationOutcome.CORRECT:
            outcome = ObservationOutcome.CORRECT_WITH_ASSISTANCE
        validated.append(
            SkillObservation(
                **observation.model_dump(exclude={"evidence", "outcome"}),
                evidence=learner_text[start:end],
                start=start,
                end=end,
                outcome=outcome,
            )
        )
    application_assessment = Assessment(
        **assessment.model_dump(exclude={"skill_observations"}),
        skill_observations=validated,
    )
    return ValidationResult(application_assessment, tuple(rejected))


def observation_counts(observations: Iterable[SkillObservation]) -> dict[ObservationOutcome, int]:
    """Count each supported observation outcome, including zero counts."""
    counts = dict.fromkeys(ObservationOutcome, 0)
    for observation in observations:
        counts[observation.outcome] += 1
    return counts
