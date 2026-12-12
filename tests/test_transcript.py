"""Tests for deterministic learner transcript correction construction."""

from lingua.content import load_taxonomy
from lingua.models import LearnerTurn, ObservationOutcome, SkillObservation
from lingua.transcript import build_transcript_feedback


def turn(turn_id: int, text: str) -> LearnerTurn:
    """Create one compact learner-turn fixture."""
    return LearnerTurn(
        turn_id=turn_id,
        learner_response=text,
        preceding_tutor_response="Tell me more.",
    )


def observation(
    turn_id: int,
    skill_id: str,
    evidence: str,
    correction: str | None,
    start: int,
    end: int,
    outcome: ObservationOutcome = ObservationOutcome.INCORRECT,
) -> SkillObservation:
    """Create one grounded observation fixture."""
    return SkillObservation(
        turn_id=turn_id,
        skill_id=skill_id,
        outcome=outcome,
        evidence=evidence,
        correction=correction,
        start=start,
        end=end,
    )


def feedback(turns: list[LearnerTurn], observations: list[SkillObservation]):
    """Build learner-facing transcript feedback."""
    return build_transcript_feedback(observations, turns, load_taxonomy())


def test_single_error_keeps_original_and_builds_suggestion() -> None:
    learner_turn = turn(1, "I goed to London.")
    result = feedback([learner_turn], [observation(1, "past_tense", "goed", "went", 2, 6)])

    assert learner_turn.learner_response == "I goed to London."
    assert result[0].original_response == learner_turn.learner_response
    assert result[0].suggested_response == "I went to London."
    assert result[0].corrections[0].skill_name == "Past tense usage"
    replacement_span = (
        result[0].corrections[0].replacement_start,
        result[0].corrections[0].replacement_end,
    )
    assert replacement_span == (
        2,
        6,
    )


def test_multiple_variable_length_errors_and_independent_turns() -> None:
    turns = [
        turn(1, "We visited a museum and buyed books."),
        turn(2, "She go home."),
    ]
    observations = [
        observation(1, "articles", "a", "an", 11, 12),
        observation(1, "past_tense", "buyed", "bought", 24, 29),
        observation(2, "subject_verb_agreement", "go", "goes", 4, 6),
    ]

    result = feedback(turns, observations)

    assert [item.turn_id for item in result] == [1, 2]
    assert result[0].suggested_response == "We visited an museum and bought books."
    assert [(item.replacement_start, item.replacement_end) for item in result[0].corrections] == [
        (11, 13),
        (25, 31),
    ]
    assert result[1].suggested_response == "She goes home."


def test_unicode_emoji_punctuation_and_contraction_offsets() -> None:
    text = "🙂 I don't goed, yesterday."
    result = feedback(
        [turn(1, text)],
        [observation(1, "past_tense", "goed", "go", 10, 14)],
    )

    assert result[0].suggested_response == "🙂 I don't go, yesterday."
    assert result[0].corrections[0].start == 10
    assert result[0].corrections[0].replacement_end == 12


def test_correct_uncertain_invalid_and_contradictory_observations_are_omitted() -> None:
    learner_turn = turn(1, "I goed home")
    observations = [
        observation(1, "past_tense", "goed", None, 2, 6, ObservationOutcome.CORRECT),
        observation(1, "vocabulary", "home", None, 7, 11, ObservationOutcome.UNCERTAIN),
        observation(1, "past_tense", "bad", "went", 20, 23),
        observation(1, "past_tense", "goed", "went", 2, 6),
        observation(1, "vocabulary", "goed", "traveled", 2, 6),
    ]

    assert feedback([learner_turn], observations) == []


def test_overlapping_corrections_keep_mappings_but_skip_combined_sentence() -> None:
    learner_turn = turn(1, "I goed home")
    observations = [
        observation(1, "past_tense", "goed", "went", 2, 6),
        observation(1, "sentence_structure", "goed home", "went home", 2, 11),
    ]

    result = feedback([learner_turn], observations)

    assert result[0].suggested_response is None
    assert len(result[0].corrections) == 2
    assert all(item.replacement_start is None for item in result[0].corrections)


def test_distinct_same_skill_errors_are_not_limited_by_mastery_policy() -> None:
    learner_turn = turn(1, "I goed home and buyed food")
    observations = [
        observation(1, "past_tense", "goed", "went", 2, 6),
        observation(1, "past_tense", "buyed", "bought", 16, 21),
    ]

    result = feedback([learner_turn], observations)

    assert result[0].suggested_response == "I went home and bought food"
    assert [item.evidence for item in result[0].corrections] == ["goed", "buyed"]


def test_exact_duplicates_are_removed_and_conflicting_corrections_are_excluded() -> None:
    learner_turn = turn(1, "I goed home")
    duplicate = observation(1, "past_tense", "goed", "went", 2, 6)
    conflict = observation(1, "sentence_structure", "goed", "had gone", 2, 6)

    assert len(feedback([learner_turn], [duplicate, duplicate])[0].corrections) == 1
    assert feedback([learner_turn], [duplicate, conflict]) == []


def test_html_like_text_remains_plain_payload_content() -> None:
    learner_turn = turn(1, "I <script>goed</script> home")
    result = feedback([learner_turn], [observation(1, "past_tense", "goed", "<b>went</b>", 10, 14)])
    payload = result[0].model_dump(mode="json")

    assert payload["original_response"] == learner_turn.learner_response
    assert payload["suggested_response"] == "I <script><b>went</b></script> home"
