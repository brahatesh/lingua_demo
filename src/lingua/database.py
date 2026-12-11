"""Versioned SQLite persistence for local learner data."""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from lingua.models import (
    LearnerProfile,
    LearnerSession,
    LearningGoal,
    LessonRecommendation,
    MasteryEvent,
)

SCHEMA_VERSION = 2


def utc_now() -> datetime:
    """Return timezone-aware current UTC time."""
    return datetime.now(UTC)


def _timestamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


class LearnerDatabase:
    """Small parameterized SQLite repository with transactional session finalization."""

    def __init__(self, path: str | Path) -> None:
        """Open database and initialize schema."""
        self.path = str(path)
        self.connection = sqlite3.connect(self.path)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self._initialize()

    def close(self) -> None:
        """Close database connection."""
        self.connection.close()

    def _initialize(self) -> None:
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS schema_version (
                version INTEGER PRIMARY KEY
            );
            CREATE TABLE IF NOT EXISTS learners (
                learner_id TEXT PRIMARY KEY,
                display_name TEXT NOT NULL,
                primary_language TEXT NOT NULL,
                level TEXT NOT NULL CHECK (level IN ('A1', 'A2', 'B1')),
                created_at TEXT NOT NULL,
                last_activity_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS learner_goals (
                learner_id TEXT NOT NULL REFERENCES learners(learner_id) ON DELETE CASCADE,
                goal TEXT NOT NULL,
                is_primary INTEGER NOT NULL CHECK (is_primary IN (0, 1)),
                UNIQUE (learner_id, goal)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS one_primary_goal
                ON learner_goals(learner_id) WHERE is_primary = 1;
            CREATE TABLE IF NOT EXISTS conversation_sessions (
                session_id TEXT PRIMARY KEY,
                learner_id TEXT NOT NULL REFERENCES learners(learner_id),
                scenario_id TEXT NOT NULL,
                level TEXT NOT NULL,
                started_at TEXT NOT NULL,
                ended_at TEXT NOT NULL,
                termination_reason TEXT NOT NULL,
                assessment_complete INTEGER NOT NULL,
                assessed_turns INTEGER NOT NULL,
                total_turns INTEGER NOT NULL,
                conversation_duration_ms REAL NOT NULL,
                assessment_duration_ms REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS conversation_turns (
                session_id TEXT NOT NULL REFERENCES conversation_sessions(session_id)
                    ON DELETE CASCADE,
                turn_id INTEGER NOT NULL,
                learner_response TEXT NOT NULL,
                preceding_tutor_response TEXT NOT NULL,
                created_at TEXT NOT NULL,
                input_modality TEXT NOT NULL DEFAULT 'text'
                    CHECK (input_modality IN ('text', 'voice')),
                PRIMARY KEY (session_id, turn_id)
            );
            CREATE TABLE IF NOT EXISTS skill_observations (
                observation_id TEXT PRIMARY KEY,
                learner_id TEXT NOT NULL REFERENCES learners(learner_id),
                session_id TEXT NOT NULL REFERENCES conversation_sessions(session_id)
                    ON DELETE CASCADE,
                turn_id INTEGER NOT NULL,
                skill_id TEXT NOT NULL,
                outcome TEXT NOT NULL,
                evidence TEXT NOT NULL,
                correction TEXT,
                start_offset INTEGER NOT NULL,
                end_offset INTEGER NOT NULL,
                assessed_at TEXT NOT NULL,
                mastery_eligible INTEGER NOT NULL CHECK (mastery_eligible IN (0, 1)),
                exclusion_reason TEXT,
                UNIQUE (session_id, turn_id, skill_id, start_offset, end_offset, outcome)
            );
            CREATE TABLE IF NOT EXISTS mastery_events (
                learner_id TEXT NOT NULL REFERENCES learners(learner_id),
                session_id TEXT NOT NULL REFERENCES conversation_sessions(session_id)
                    ON DELETE CASCADE,
                turn_id INTEGER NOT NULL,
                skill_id TEXT NOT NULL,
                outcome TEXT NOT NULL CHECK (outcome IN ('correct', 'incorrect')),
                observed_at TEXT NOT NULL,
                PRIMARY KEY (session_id, turn_id, skill_id)
            );
            CREATE TABLE IF NOT EXISTS recommendation_history (
                learner_id TEXT NOT NULL REFERENCES learners(learner_id),
                generated_at TEXT NOT NULL,
                rank INTEGER NOT NULL,
                lesson_id TEXT NOT NULL,
                recommendation_class TEXT NOT NULL,
                score REAL NOT NULL,
                explanation TEXT NOT NULL,
                components_json TEXT NOT NULL,
                PRIMARY KEY (learner_id, generated_at, rank)
            );
            """
        )
        current = self.connection.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
        if current is None:
            self.connection.execute(
                "INSERT INTO schema_version(version) VALUES (?)", (SCHEMA_VERSION,)
            )
        elif current == 1:
            self.connection.execute(
                """ALTER TABLE conversation_turns ADD COLUMN input_modality TEXT NOT NULL
                DEFAULT 'text' CHECK (input_modality IN ('text', 'voice'))"""
            )
            self.connection.execute("INSERT INTO schema_version(version) VALUES (?)", (2,))
        elif current != SCHEMA_VERSION:
            raise RuntimeError(f"unsupported database schema version: {current}")
        self.connection.commit()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Commit all writes together or roll them back on failure."""
        try:
            with self.connection:
                yield self.connection
        except sqlite3.Error as error:
            raise RuntimeError(f"database transaction failed: {error}") from error

    def create_learner(
        self,
        display_name: str,
        primary_language: str,
        level: str,
        primary_goal: LearningGoal | None,
        secondary_goals: list[LearningGoal] | None = None,
        *,
        learner_id: str | None = None,
        now: datetime | None = None,
    ) -> LearnerProfile:
        """Create one independent learner profile."""
        profile = LearnerProfile(
            learner_id=learner_id or str(uuid.uuid4()),
            display_name=display_name,
            primary_language=primary_language,
            level=level,
            primary_goal=primary_goal,
            secondary_goals=secondary_goals or [],
            created_at=now or utc_now(),
            last_activity_at=now or utc_now(),
        )
        with self.transaction() as connection:
            connection.execute(
                "INSERT INTO learners VALUES (?, ?, ?, ?, ?, ?)",
                (
                    profile.learner_id,
                    profile.display_name,
                    profile.primary_language,
                    profile.level.value,
                    _timestamp(profile.created_at),
                    _timestamp(profile.last_activity_at),
                ),
            )
            self._replace_goals(connection, profile)
        return profile

    def update_learner(
        self,
        learner_id: str,
        *,
        display_name: str | None = None,
        primary_language: str,
        level: str,
        primary_goal: LearningGoal | None,
        secondary_goals: list[LearningGoal],
        now: datetime | None = None,
    ) -> LearnerProfile:
        """Update editable profile preferences."""
        existing = self.get_learner(learner_id)
        updated = LearnerProfile(
            **existing.model_dump(
                exclude={
                    "primary_language",
                    "display_name",
                    "level",
                    "primary_goal",
                    "secondary_goals",
                    "last_activity_at",
                }
            ),
            display_name=display_name or existing.display_name,
            primary_language=primary_language,
            level=level,
            primary_goal=primary_goal,
            secondary_goals=secondary_goals,
            last_activity_at=now or utc_now(),
        )
        with self.transaction() as connection:
            connection.execute(
                """UPDATE learners SET display_name = ?, primary_language = ?, level = ?,
                last_activity_at = ?
                WHERE learner_id = ?""",
                (
                    updated.display_name,
                    primary_language,
                    updated.level.value,
                    _timestamp(updated.last_activity_at),
                    learner_id,
                ),
            )
            connection.execute("DELETE FROM learner_goals WHERE learner_id = ?", (learner_id,))
            self._replace_goals(connection, updated)
        return updated

    @staticmethod
    def _replace_goals(connection: sqlite3.Connection, profile: LearnerProfile) -> None:
        goals = []
        if profile.primary_goal:
            goals.append((profile.learner_id, profile.primary_goal.value, 1))
        goals.extend((profile.learner_id, goal.value, 0) for goal in profile.secondary_goals)
        connection.executemany("INSERT INTO learner_goals VALUES (?, ?, ?)", goals)

    def get_learner(self, learner_id: str) -> LearnerProfile:
        """Load one learner and ordered goals."""
        row = self.connection.execute(
            "SELECT * FROM learners WHERE learner_id = ?", (learner_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"unknown learner: {learner_id}")
        goals = self.connection.execute(
            """SELECT goal, is_primary FROM learner_goals WHERE learner_id = ?
            ORDER BY is_primary DESC, goal""",
            (learner_id,),
        ).fetchall()
        primary = next((LearningGoal(item["goal"]) for item in goals if item["is_primary"]), None)
        secondary = [LearningGoal(item["goal"]) for item in goals if not item["is_primary"]]
        return LearnerProfile(
            learner_id=row["learner_id"],
            display_name=row["display_name"],
            primary_language=row["primary_language"],
            level=row["level"],
            primary_goal=primary,
            secondary_goals=secondary,
            created_at=datetime.fromisoformat(row["created_at"]),
            last_activity_at=datetime.fromisoformat(row["last_activity_at"]),
        )

    def list_learners(self) -> list[LearnerProfile]:
        """List profiles by recent activity."""
        rows = self.connection.execute(
            "SELECT learner_id FROM learners ORDER BY last_activity_at DESC, display_name"
        ).fetchall()
        return [self.get_learner(row["learner_id"]) for row in rows]

    def finalize_session(
        self,
        session: LearnerSession,
        eligible_observations: dict[tuple[int, str, int, int, str], str | None],
        mastery_events: list[MasteryEvent],
        *,
        assessment_complete: bool,
        assessed_turns: int,
        conversation_duration_ms: float,
        assessment_duration_ms: float,
        now: datetime | None = None,
    ) -> bool:
        """Persist one completed session exactly once; return whether inserted."""
        if (
            not session.state.completed
            or not session.state.termination_reason
            or not session.ended_at
        ):
            raise ValueError("cannot persist incomplete session")
        session_id = session.session_id or str(uuid.uuid4())
        session.session_id = session_id
        if self.connection.execute(
            "SELECT 1 FROM conversation_sessions WHERE session_id = ?", (session_id,)
        ).fetchone():
            return False
        assessed_at = now or utc_now()
        with self.transaction() as connection:
            connection.execute(
                "INSERT INTO conversation_sessions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    session_id,
                    session.learner_id,
                    session.state.scenario_id,
                    session.level.value,
                    _timestamp(session.started_at),
                    _timestamp(session.ended_at),
                    session.state.termination_reason.value,
                    int(assessment_complete),
                    assessed_turns,
                    len(session.state.learner_turns),
                    conversation_duration_ms,
                    assessment_duration_ms,
                ),
            )
            connection.executemany(
                """INSERT INTO conversation_turns
                (session_id, turn_id, learner_response, preceding_tutor_response, created_at,
                input_modality) VALUES (?, ?, ?, ?, ?, ?)""",
                [
                    (
                        session_id,
                        turn.turn_id,
                        turn.learner_response,
                        turn.preceding_tutor_response,
                        _timestamp(turn.created_at),
                        turn.input_modality.value,
                    )
                    for turn in session.state.learner_turns
                ],
            )
            for observation in session.observations:
                key = (
                    observation.turn_id,
                    observation.skill_id,
                    observation.start,
                    observation.end,
                    observation.outcome.value,
                )
                reason = eligible_observations.get(key)
                eligible = key in eligible_observations and reason is None
                connection.execute(
                    """INSERT INTO skill_observations VALUES
                    (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        str(uuid.uuid4()),
                        session.learner_id,
                        session_id,
                        observation.turn_id,
                        observation.skill_id,
                        observation.outcome.value,
                        observation.evidence,
                        observation.correction,
                        observation.start,
                        observation.end,
                        _timestamp(assessed_at),
                        int(eligible),
                        reason,
                    ),
                )
            connection.executemany(
                "INSERT INTO mastery_events VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (
                        session.learner_id,
                        event.session_id,
                        event.turn_id,
                        event.skill_id,
                        event.outcome.value,
                        _timestamp(event.observed_at),
                    )
                    for event in mastery_events
                ],
            )
            connection.execute(
                "UPDATE learners SET last_activity_at = ? WHERE learner_id = ?",
                (_timestamp(assessed_at), session.learner_id),
            )
        return True

    def mastery_events(self, learner_id: str, skill_id: str, limit: int) -> list[MasteryEvent]:
        """Load most recent independent events for one skill."""
        rows = self.connection.execute(
            """SELECT session_id, turn_id, skill_id, outcome, observed_at
            FROM mastery_events WHERE learner_id = ? AND skill_id = ?
            ORDER BY observed_at DESC, session_id DESC, turn_id DESC LIMIT ?""",
            (learner_id, skill_id, limit),
        ).fetchall()
        return [MasteryEvent(**dict(row)) for row in rows]

    def observation_summary(self, learner_id: str, skill_id: str) -> dict[str, object]:
        """Load raw outcome counts, meaningful recency, evidence, and exclusions."""
        rows = self.connection.execute(
            """SELECT outcome, evidence, assessed_at, mastery_eligible, exclusion_reason
            FROM skill_observations WHERE learner_id = ? AND skill_id = ?
            ORDER BY assessed_at DESC, observation_id DESC""",
            (learner_id, skill_id),
        ).fetchall()
        meaningful = [
            row
            for row in rows
            if row["mastery_eligible"]
            or (
                row["outcome"] == "correct_with_assistance"
                and row["exclusion_reason"] == "assisted observation"
            )
        ]
        return {
            "assisted": sum(row["outcome"] == "correct_with_assistance" for row in rows),
            "uncertain": sum(row["outcome"] == "uncertain" for row in rows),
            "last_meaningful": datetime.fromisoformat(meaningful[0]["assessed_at"])
            if meaningful
            else None,
            "evidence": [row["evidence"] for row in rows[:3]],
            "excluded": sum(not row["mastery_eligible"] for row in rows),
        }

    def save_recommendations(
        self,
        learner_id: str,
        recommendations: list[LessonRecommendation],
        *,
        generated_at: datetime | None = None,
    ) -> None:
        """Store one explainable recommendation snapshot."""
        timestamp = _timestamp(generated_at or utc_now())
        with self.transaction() as connection:
            connection.executemany(
                "INSERT INTO recommendation_history VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        learner_id,
                        timestamp,
                        rank,
                        item.lesson.lesson_id,
                        item.recommendation_class.value,
                        item.score,
                        item.explanation,
                        json.dumps(item.score_components, sort_keys=True),
                    )
                    for rank, item in enumerate(recommendations, start=1)
                ],
            )

    def recent_sessions(self, learner_id: str, limit: int = 5) -> list[dict[str, object]]:
        """Return compact learning history."""
        rows = self.connection.execute(
            """SELECT scenario_id, level, ended_at, termination_reason, assessment_complete,
            assessed_turns, total_turns FROM conversation_sessions WHERE learner_id = ?
            ORDER BY ended_at DESC LIMIT ?""",
            (learner_id, limit),
        ).fetchall()
        return [dict(row) for row in rows]

    def learner_statistics(self, learner_id: str) -> dict[str, int]:
        """Return unbounded stored conversation and independent-event totals."""
        conversations = self.connection.execute(
            "SELECT COUNT(*) FROM conversation_sessions WHERE learner_id = ?", (learner_id,)
        ).fetchone()[0]
        events = self.connection.execute(
            "SELECT COUNT(*) FROM mastery_events WHERE learner_id = ?", (learner_id,)
        ).fetchone()[0]
        return {
            "completed_conversations": int(conversations),
            "independent_mastery_events": int(events),
        }
