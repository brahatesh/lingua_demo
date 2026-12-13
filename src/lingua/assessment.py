"""Ground, reject, and deduplicate post-session observations."""

import re
import unicodedata

from lingua.models import (
    GeneratedBatchAssessment,
    LearnerTurn,
    ObservationOutcome,
    SkillDefinition,
    SkillObservation,
)


def _grounded_span(text: str, evidence: str) -> tuple[int, int]:
    matches = list(re.finditer(re.escape(evidence), text, flags=re.IGNORECASE))
    whole = [
        match
        for match in matches
        if (match.start() == 0 or not text[match.start() - 1].isalnum())
        and (match.end() == len(text) or not text[match.end()].isalnum())
    ]
    candidates = whole or matches
    if len(candidates) != 1:
        reason = "not grounded" if not candidates else "ambiguous"
        raise ValueError(f"evidence is {reason}: {evidence!r}")
    return candidates[0].start(), candidates[0].end()


def _spoken_form(text: str) -> str:
    """Normalize writing mechanics while retaining conversational language content."""
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return "".join(character for character in normalized if character.isalnum())


def _is_superficial_correction(evidence: str, correction: str) -> bool:
    """Return whether a correction changes only case, punctuation, spacing, or formatting."""
    return _spoken_form(evidence) == _spoken_form(correction)


def validate_batch(
    generated: GeneratedBatchAssessment,
    turns: list[LearnerTurn],
    taxonomy: dict[str, SkillDefinition],
) -> tuple[list[SkillObservation], list[str]]:
    """Validate each observation against its own learner turn."""
    by_id = {turn.turn_id: turn for turn in turns}
    valid: list[SkillObservation] = []
    rejected: list[str] = []
    seen: set[tuple[int, str, int, int]] = set()
    for observation in generated.observations:
        turn = by_id.get(observation.turn_id)
        if turn is None:
            rejected.append(f"invalid turn_id: {observation.turn_id}")
            continue
        if observation.skill_id not in taxonomy:
            rejected.append(f"unsupported skill_id: {observation.skill_id}")
            continue
        try:
            start, end = _grounded_span(turn.learner_response, observation.evidence)
        except ValueError as error:
            rejected.append(f"turn {turn.turn_id}: {error}")
            continue
        grounded_evidence = turn.learner_response[start:end]
        if (
            observation.outcome == ObservationOutcome.INCORRECT
            and observation.correction is not None
            and _is_superficial_correction(grounded_evidence, observation.correction)
        ):
            rejected.append(
                f"turn {turn.turn_id}: superficial writing-mechanics correction excluded: "
                f"{grounded_evidence!r} -> {observation.correction!r}"
            )
            continue
        key = (turn.turn_id, observation.skill_id, start, end)
        if key in seen:
            rejected.append(f"duplicate observation: {key}")
            continue
        seen.add(key)
        valid.append(
            SkillObservation(
                **observation.model_dump(exclude={"evidence"}),
                evidence=grounded_evidence,
                start=start,
                end=end,
            )
        )
    return valid, rejected


def observation_counts(observations: list[SkillObservation]) -> dict[str, int]:
    """Count all supported outcomes, including zero counts."""
    counts = dict.fromkeys(("correct", "incorrect", "correct_with_assistance", "uncertain"), 0)
    for observation in observations:
        counts[observation.outcome.value] += 1
    return counts
