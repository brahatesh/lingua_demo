"""Build safe transcript corrections from confirmed assessment evidence."""

from collections import defaultdict

from lingua.evidence import observation_key
from lingua.models import (
    LearnerTurn,
    ObservationOutcome,
    SkillDefinition,
    SkillObservation,
    TranscriptCorrection,
    TranscriptTurnFeedback,
)


def build_transcript_feedback(
    observations: list[SkillObservation],
    turns: list[LearnerTurn],
    taxonomy: dict[str, SkillDefinition],
    decisions: dict[tuple[int, str, int, int, str], str | None],
) -> list[TranscriptTurnFeedback]:
    """Create corrections without changing learner text or performing inference.

    Only mastery-eligible incorrect observations enter learner-facing feedback. Exact
    learner-turn association and evidence spans are checked again at this boundary.
    Overlapping spans retain individual mappings but do not produce a combined rewrite.
    """
    turns_by_id = {turn.turn_id: turn for turn in turns}
    turn_text = {turn_id: turn.learner_response for turn_id, turn in turns_by_id.items()}
    grouped: dict[int, list[SkillObservation]] = defaultdict(list)
    for observation in observations:
        text = turn_text.get(observation.turn_id)
        if (
            observation.outcome != ObservationOutcome.INCORRECT
            or not observation.correction
            or observation.skill_id not in taxonomy
            or decisions.get(observation_key(observation)) is not None
            or text is None
            or not 0 <= observation.start < observation.end <= len(text)
            or text[observation.start : observation.end] != observation.evidence
        ):
            continue
        grouped[observation.turn_id].append(observation)

    feedback: list[TranscriptTurnFeedback] = []
    for turn_id, items in sorted(grouped.items()):
        text = turn_text[turn_id]
        ordered = sorted(items, key=lambda item: (item.start, item.end, item.skill_id))
        overlaps = any(
            current.start < previous.end
            for previous, current in zip(ordered, ordered[1:], strict=False)
        )
        suggested = None if overlaps else _apply_corrections(text, ordered)
        corrections: list[TranscriptCorrection] = []
        offset_delta = 0
        for item in ordered:
            replacement_start = None if overlaps else item.start + offset_delta
            replacement_end = None if overlaps else replacement_start + len(item.correction or "")
            corrections.append(
                TranscriptCorrection(
                    turn_id=turn_id,
                    skill_id=item.skill_id,
                    skill_name=taxonomy[item.skill_id].name,
                    evidence=item.evidence,
                    correction=item.correction or "",
                    start=item.start,
                    end=item.end,
                    replacement_start=replacement_start,
                    replacement_end=replacement_end,
                )
            )
            if not overlaps:
                offset_delta += len(item.correction or "") - (item.end - item.start)
        feedback.append(
            TranscriptTurnFeedback(
                turn_id=turn_id,
                original_response=text,
                input_modality=turns_by_id[turn_id].input_modality,
                corrections=corrections,
                suggested_response=suggested,
            )
        )
    return feedback


def _apply_corrections(text: str, observations: list[SkillObservation]) -> str:
    """Apply ordered non-overlapping replacements using Python character offsets."""
    pieces: list[str] = []
    cursor = 0
    for observation in observations:
        pieces.extend((text[cursor : observation.start], observation.correction or ""))
        cursor = observation.end
    pieces.append(text[cursor:])
    return "".join(pieces)
