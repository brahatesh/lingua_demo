from datetime import UTC, datetime, timedelta

import pytest

from lingua.config import Settings
from lingua.content import load_goal_relevance, load_lessons, load_taxonomy
from lingua.database import LearnerDatabase
from lingua.evidence import aggregate_evidence, observation_key
from lingua.models import (
    ConversationState,
    InstructionalLevel,
    LearnerSession,
    LearnerTurn,
    LearningGoal,
    MasteryClassification,
    ObservationOutcome,
    SkillObservation,
    TerminationReason,
)
from lingua.personalization import PersonalizationEngine

NOW = datetime(2026, 1, 15, tzinfo=UTC)


def _database(tmp_path) -> LearnerDatabase:
    return LearnerDatabase(tmp_path / "learners.db")


def _observation(
    *,
    skill: str = "past_tense",
    outcome: ObservationOutcome = ObservationOutcome.INCORRECT,
    evidence: str = "goed",
    start: int = 2,
    end: int = 6,
    correction: str | None = "went",
) -> SkillObservation:
    return SkillObservation(
        turn_id=1,
        skill_id=skill,
        outcome=outcome,
        evidence=evidence,
        correction=correction if outcome == ObservationOutcome.INCORRECT else None,
        start=start,
        end=end,
    )


def _session(learner_id: str, session_id: str = "session-1") -> LearnerSession:
    turn = LearnerTurn(
        turn_id=1,
        learner_response="I goed home",
        preceding_tutor_response="What did you do?",
    )
    return LearnerSession(
        learner_id=learner_id,
        primary_language="Spanish",
        level=InstructionalLevel.A2,
        learning_goal=LearningGoal.TRAVEL.value,
        session_id=session_id,
        state=ConversationState(
            scenario_id="weekend",
            level=InstructionalLevel.A2,
            learner_turns=[turn],
            completed=True,
            termination_reason=TerminationReason.LEARNER_REQUEST,
            post_session_assessed=True,
        ),
        observations=[_observation()],
        started_at=NOW - timedelta(minutes=2),
        ended_at=NOW,
    )


def _engine(database: LearnerDatabase, **overrides) -> PersonalizationEngine:
    settings = Settings(**overrides)
    taxonomy = load_taxonomy()
    return PersonalizationEngine(
        settings,
        database,
        taxonomy,
        load_goal_relevance(taxonomy),
        load_lessons(taxonomy),
    )


def test_database_profiles_restart_isolation_and_foreign_keys(tmp_path):
    database = _database(tmp_path)
    first = database.create_learner(
        "Ana", "Spanish", "A2", LearningGoal.TRAVEL, learner_id="ana", now=NOW
    )
    database.create_learner(
        "Ben", "Hindi", "B1", LearningGoal.ACADEMIC_ENGLISH, learner_id="ben", now=NOW
    )
    assert database.connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert database.get_learner("ana") == first
    assert len(database.list_learners()) == 2
    database.close()

    reopened = _database(tmp_path)
    assert reopened.get_learner("ana").primary_goal == LearningGoal.TRAVEL
    assert reopened.recent_sessions("ben") == []


def test_session_finalization_is_idempotent_and_transactional(tmp_path):
    database = _database(tmp_path)
    learner = database.create_learner(
        "Ana", "Spanish", "A2", LearningGoal.TRAVEL, learner_id="ana", now=NOW
    )
    session = _session(learner.learner_id)
    decisions, events = aggregate_evidence(
        session.observations, session.state.learner_turns, session.session_id, NOW
    )
    arguments = {
        "assessment_complete": True,
        "assessed_turns": 1,
        "conversation_duration_ms": 1000,
        "assessment_duration_ms": 500,
        "now": NOW,
    }
    assert database.finalize_session(session, decisions, events, **arguments)
    assert not database.finalize_session(session, decisions, events, **arguments)
    assert len(database.mastery_events("ana", "past_tense", 30)) == 1

    invalid = _session("missing", "bad-session")
    bad_decisions, bad_events = aggregate_evidence(
        invalid.observations, invalid.state.learner_turns, invalid.session_id, NOW
    )
    with pytest.raises(RuntimeError, match="database transaction failed"):
        database.finalize_session(invalid, bad_decisions, bad_events, **arguments)
    count = database.connection.execute(
        "SELECT COUNT(*) FROM conversation_sessions WHERE session_id = ?", ("bad-session",)
    ).fetchone()[0]
    assert count == 0


def test_empty_validated_observations_do_not_change_recommendations(tmp_path):
    database = _database(tmp_path)
    learner = database.create_learner(
        "Ana", "Spanish", "A2", LearningGoal.TRAVEL, learner_id="ana", now=NOW
    )
    engine = _engine(database)
    before = engine.recommendations(learner, now=NOW)
    session = _session(learner.learner_id, "mechanics-only")
    session.observations = []
    decisions, events = aggregate_evidence([], session.state.learner_turns, session.session_id, NOW)

    database.finalize_session(
        session,
        decisions,
        events,
        assessment_complete=True,
        assessed_turns=1,
        conversation_duration_ms=1000,
        assessment_duration_ms=500,
        now=NOW,
    )
    after = engine.recommendations(database.get_learner("ana"), now=NOW)

    assert database.mastery_events("ana", "past_tense", 30) == []
    assert [(item.lesson.lesson_id, item.score) for item in after] == [
        (item.lesson.lesson_id, item.score) for item in before
    ]


def test_evidence_filtering_and_conservative_aggregation():
    turn = LearnerTurn(
        turn_id=1,
        learner_response="I goed home and I visited friends",
        preceding_tutor_response="What did you do?",
    )
    observations = [
        _observation(),
        _observation(skill="vocabulary"),
        _observation(
            skill="past_tense",
            outcome=ObservationOutcome.CORRECT,
            evidence="I visited friends",
            start=16,
            end=33,
            correction=None,
        ),
        _observation(
            skill="sentence_structure",
            outcome=ObservationOutcome.CORRECT_WITH_ASSISTANCE,
            evidence="I visited friends",
            start=16,
            end=33,
            correction=None,
        ),
        _observation(
            skill="present_tense",
            outcome=ObservationOutcome.UNCERTAIN,
            evidence="I",
            start=0,
            end=1,
            correction=None,
        ),
    ]
    decisions, events = aggregate_evidence(observations, [turn], "session", NOW)
    assert decisions[observation_key(observations[1])].startswith("cross-category duplicate")
    assert decisions[observation_key(observations[3])] == "assisted observation"
    assert decisions[observation_key(observations[4])] == "uncertain observation"
    assert [(item.skill_id, item.outcome) for item in events] == [
        ("past_tense", ObservationOutcome.INCORRECT)
    ]


def test_same_span_contradiction_excluded():
    turn = LearnerTurn(
        turn_id=1,
        learner_response="I went home",
        preceding_tutor_response="What did you do?",
    )
    correct = _observation(
        outcome=ObservationOutcome.CORRECT,
        evidence="I went home",
        start=0,
        end=11,
        correction=None,
    )
    incorrect = _observation(evidence="I went home", start=0, end=11, correction="I went home.")
    decisions, events = aggregate_evidence([correct, incorrect], [turn], "session", NOW)
    assert not events
    assert all("contradictory" in reason for reason in decisions.values())


def _insert_events(
    database: LearnerDatabase,
    learner_id: str,
    skill_id: str,
    outcomes: list[str],
    *,
    start: datetime = NOW,
) -> None:
    with database.connection:
        for index, outcome in enumerate(outcomes):
            session_id = f"{learner_id}-{skill_id}-{index}"
            observed = start - timedelta(days=index)
            database.connection.execute(
                """INSERT INTO conversation_sessions VALUES
                (?, ?, 'weekend', 'A2', ?, ?, 'learner_request', 1, 1, 1, 1, 1)""",
                (session_id, learner_id, observed.isoformat(), observed.isoformat()),
            )
            database.connection.execute(
                "INSERT INTO mastery_events VALUES (?, ?, 1, ?, ?, ?)",
                (learner_id, session_id, skill_id, outcome, observed.isoformat()),
            )


def test_mastery_smoothing_threshold_window_recency_and_goal_scores(tmp_path):
    database = _database(tmp_path)
    learner = database.create_learner(
        "Ana",
        "Spanish",
        "A2",
        LearningGoal.TRAVEL,
        [LearningGoal.SOCIAL_CONVERSATIONS],
        learner_id="ana",
        now=NOW,
    )
    _insert_events(database, "ana", "past_tense", ["correct", "correct", "incorrect"])
    engine = _engine(database)
    profile = next(
        item for item in engine.skill_profiles(learner, now=NOW) if item.skill_id == "past_tense"
    )
    assert profile.classification == MasteryClassification.INSUFFICIENT_EVIDENCE
    assert profile.mastery is None
    assert profile.eligible_events == 3
    assert profile.goal_relevance == pytest.approx((2 * 0.5 + 1.0) / 3)

    _insert_events(
        database,
        "ana",
        "question_formation",
        ["correct"] * 25 + ["incorrect"] * 10,
    )
    question = next(
        item
        for item in engine.skill_profiles(learner, now=NOW)
        if item.skill_id == "question_formation"
    )
    assert question.eligible_events == 30
    assert question.mastery == pytest.approx(26 / 32)
    assert question.classification == MasteryClassification.PROFICIENT

    cold = next(
        item for item in engine.skill_profiles(learner, now=NOW) if item.skill_id == "articles"
    )
    assert cold.practice_need == 1.0
    assert cold.mastery is None


def test_recommendations_are_level_safe_goal_sensitive_and_reproducible(tmp_path):
    database = _database(tmp_path)
    learner = database.create_learner(
        "Ana", "Spanish", "A2", LearningGoal.TRAVEL, learner_id="ana", now=NOW
    )
    _insert_events(database, "ana", "past_tense", ["incorrect"] * 5)
    engine = _engine(database)
    first = engine.recommendations(learner, now=NOW)
    second = engine.recommendations(learner, now=NOW)
    assert [item.model_dump() for item in first] == [item.model_dump() for item in second]
    assert first[0].recommendation_class.value == "remediation"
    assert "past_tense" in first[0].target_skills
    assert all(
        InstructionalLevel.B1 not in item.lesson.levels
        or InstructionalLevel.A2 in item.lesson.levels
        for item in first
    )
    assert "5 incorrect" in first[0].explanation


def test_assisted_practice_updates_recency_without_mastery(tmp_path):
    database = _database(tmp_path)
    learner = database.create_learner("Ana", "Spanish", "A1", None, learner_id="ana", now=NOW)
    with database.connection:
        database.connection.execute(
            """INSERT INTO conversation_sessions VALUES
            ('s', 'ana', 'introductions', 'A1', ?, ?, 'learner_request', 1, 1, 1, 1, 1)""",
            (NOW.isoformat(), NOW.isoformat()),
        )
        database.connection.execute(
            """INSERT INTO skill_observations VALUES
            ('o', 'ana', 's', 1, 'present_tense', 'correct_with_assistance', 'I am Ana',
            NULL, 0, 8, ?, 0, 'assisted observation')""",
            (NOW.isoformat(),),
        )
    profile = next(
        item
        for item in _engine(database).skill_profiles(learner, now=NOW)
        if item.skill_id == "present_tense"
    )
    assert profile.eligible_events == 0
    assert profile.assisted_observations == 1
    assert profile.practice_need == pytest.approx(0.5)
