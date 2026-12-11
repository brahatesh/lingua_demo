"""Conservative deterministic evidence eligibility and mastery aggregation."""

from collections import defaultdict
from datetime import datetime

from lingua.models import (
    LearnerTurn,
    MasteryEvent,
    ObservationOutcome,
    SkillObservation,
)

TAXONOMY_PRECEDENCE = (
    "past_tense",
    "subject_verb_agreement",
    "articles",
    "prepositions",
    "question_formation",
    "negation",
    "present_tense",
    "sentence_structure",
    "functional_communication",
    "vocabulary",
)
SUPPORTED_SKILLS = {
    "present_tense",
    "past_tense",
    "continuous_tense",
    "future_expressions",
    "subject_verb_agreement",
    "articles",
    "prepositions",
    "question_formation",
    "sentence_structure",
    "negation",
    "vocabulary",
    "functional_communication",
}


def observation_key(observation: SkillObservation) -> tuple[int, str, int, int, str]:
    """Build stable persistence key for one validated observation."""
    return (
        observation.turn_id,
        observation.skill_id,
        observation.start,
        observation.end,
        observation.outcome.value,
    )


def aggregate_evidence(
    observations: list[SkillObservation],
    turns: list[LearnerTurn],
    session_id: str,
    observed_at: datetime,
) -> tuple[dict[tuple[int, str, int, int, str], str | None], list[MasteryEvent]]:
    """Classify raw observations and emit at most one independent event per turn and skill.

    Deterministic filtering cannot prove linguistic correctness. It blocks known inflation paths:
    assisted or uncertain outcomes, ungrounded spans, incidental positives, exact contradictions,
    and duplicate cross-category error labels.
    """
    turn_text = {turn.turn_id: turn.learner_response for turn in turns}
    decisions: dict[tuple[int, str, int, int, str], str | None] = {}
    candidates: list[SkillObservation] = []
    for observation in observations:
        key = observation_key(observation)
        text = turn_text.get(observation.turn_id)
        valid_offsets = (
            text is not None
            and 0 <= observation.start < observation.end <= len(text)
            and text[observation.start : observation.end] == observation.evidence
        )
        if observation.skill_id not in SUPPORTED_SKILLS:
            decisions[key] = "unsupported skill identifier"
        elif not valid_offsets:
            decisions[key] = "invalid learner-turn association or ungrounded evidence"
        elif observation.outcome == ObservationOutcome.CORRECT_WITH_ASSISTANCE:
            decisions[key] = "assisted observation"
        elif observation.outcome == ObservationOutcome.UNCERTAIN:
            decisions[key] = "uncertain observation"
        elif observation.outcome == ObservationOutcome.CORRECT and not _meaningful_positive(
            observation
        ):
            decisions[key] = "incidental positive evidence"
        else:
            decisions[key] = None
            candidates.append(observation)

    by_span: dict[tuple[int, int, int], list[SkillObservation]] = defaultdict(list)
    for observation in candidates:
        by_span[(observation.turn_id, observation.start, observation.end)].append(observation)
    for group in by_span.values():
        outcomes = {item.outcome for item in group}
        skills = {item.skill_id for item in group}
        if len(outcomes) > 1:
            for item in group:
                decisions[observation_key(item)] = "contradictory outcomes for same evidence span"
        elif len(skills) > 1 and outcomes == {ObservationOutcome.INCORRECT}:
            _resolve_cross_category(group, decisions)

    grouped: dict[tuple[int, str], list[SkillObservation]] = defaultdict(list)
    for observation in candidates:
        if decisions[observation_key(observation)] is None:
            grouped[(observation.turn_id, observation.skill_id)].append(observation)

    events: list[MasteryEvent] = []
    for (turn_id, skill_id), group in grouped.items():
        outcome = (
            ObservationOutcome.INCORRECT
            if any(item.outcome == ObservationOutcome.INCORRECT for item in group)
            else ObservationOutcome.CORRECT
        )
        events.append(
            MasteryEvent(
                session_id=session_id,
                turn_id=turn_id,
                skill_id=skill_id,
                outcome=outcome,
                observed_at=observed_at,
            )
        )
    return decisions, sorted(events, key=lambda item: (item.turn_id, item.skill_id))


def _meaningful_positive(observation: SkillObservation) -> bool:
    """Require construction-sized positive evidence, not isolated vocabulary."""
    words = observation.evidence.split()
    if observation.skill_id == "vocabulary":
        return len(words) >= 2
    return len(words) >= 2 or observation.skill_id in {
        "articles",
        "prepositions",
        "negation",
        "functional_communication",
    }


def _resolve_cross_category(
    group: list[SkillObservation],
    decisions: dict[tuple[int, str, int, int, str], str | None],
) -> None:
    corrections = {item.correction for item in group}
    ranked = [
        skill for skill in TAXONOMY_PRECEDENCE if any(item.skill_id == skill for item in group)
    ]
    if len(corrections) != 1 or not ranked:
        for item in group:
            decisions[observation_key(item)] = "unresolved cross-category duplicate"
        return
    winner = ranked[0]
    for item in group:
        if item.skill_id != winner:
            decisions[observation_key(item)] = (
                f"cross-category duplicate; precedence selected {winner}"
            )
