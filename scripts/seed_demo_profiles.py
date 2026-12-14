"""Create an opt-in, reproducible synthetic Phase 3 demonstration database."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime, timedelta
from pathlib import Path

from lingua.database import LearnerDatabase
from lingua.evidence import aggregate_evidence
from lingua.models import (
    ConversationState,
    InstructionalLevel,
    LearnerSession,
    LearnerTurn,
    LearningGoal,
    ObservationOutcome,
    SkillObservation,
    TerminationReason,
)

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)


def _add_event(
    database: LearnerDatabase,
    learner_id: str,
    level: InstructionalLevel,
    index: int,
    skill_id: str,
    outcome: ObservationOutcome,
    observed_at: datetime,
) -> None:
    examples = {
        ("past_tense", ObservationOutcome.INCORRECT): ("I goed home", "goed", "went"),
        ("past_tense", ObservationOutcome.CORRECT): ("I went home", "I went home", None),
        ("present_tense", ObservationOutcome.CORRECT): (
            "I work every day",
            "I work every day",
            None,
        ),
        ("question_formation", ObservationOutcome.INCORRECT): (
            "Where the station is?",
            "Where the station is?",
            "Where is the station?",
        ),
    }
    learner_text, evidence, correction = examples[(skill_id, outcome)]
    start = learner_text.index(evidence)
    session_id = f"synthetic-{learner_id}-{index:02d}"
    turn = LearnerTurn(
        turn_id=1,
        learner_response=learner_text,
        preceding_tutor_response="What did you do yesterday?",
        created_at=observed_at,
    )
    observation = SkillObservation(
        turn_id=1,
        skill_id=skill_id,
        outcome=outcome,
        evidence=evidence,
        correction=correction,
        start=start,
        end=start + len(evidence),
    )
    session = LearnerSession(
        learner_id=learner_id,
        primary_language=database.get_learner(learner_id).primary_language,
        level=level,
        learning_goal="",
        session_id=session_id,
        state=ConversationState(
            scenario_id="weekend",
            level=level,
            learner_turns=[turn],
            completed=True,
            termination_reason=TerminationReason.LEARNER_REQUEST,
            post_session_assessed=True,
        ),
        observations=[observation],
        started_at=observed_at - timedelta(minutes=2),
        ended_at=observed_at,
    )
    decisions, events = aggregate_evidence(
        session.observations,
        session.state.learner_turns,
        session_id,
        observed_at,
    )
    database.finalize_session(
        session,
        decisions,
        events,
        assessment_complete=True,
        assessed_turns=1,
        conversation_duration_ms=120000,
        assessment_duration_ms=1500,
        now=observed_at,
    )


def seed(path: Path) -> None:
    """Create four clearly labeled synthetic profiles at a new path."""
    if path.exists():
        raise FileExistsError(f"refusing to overwrite existing database: {path}")
    database = LearnerDatabase(path)
    try:
        database.create_learner(
            "Synthetic A — New learner",
            "Spanish",
            "A1",
            LearningGoal.TRAVEL,
            learner_id="synthetic-new",
            now=NOW,
        )
        database.create_learner(
            "Synthetic B — Past-tense practice",
            "Hindi",
            "A2",
            LearningGoal.EVERYDAY_COMMUNICATION,
            learner_id="synthetic-past",
            now=NOW,
        )
        database.create_learner(
            "Synthetic C — Question practice",
            "Hindi",
            "A2",
            LearningGoal.TRAVEL,
            learner_id="synthetic-questions",
            now=NOW,
        )
        database.create_learner(
            "Synthetic D — Improving learner",
            "Spanish",
            "B1",
            LearningGoal.PROFESSIONAL_COMMUNICATION,
            learner_id="synthetic-improving",
            now=NOW,
        )
        for index in range(5):
            _add_event(
                database,
                "synthetic-past",
                InstructionalLevel.A2,
                index,
                "past_tense",
                ObservationOutcome.INCORRECT,
                NOW - timedelta(days=20 - index),
            )
            _add_event(
                database,
                "synthetic-past",
                InstructionalLevel.A2,
                10 + index,
                "present_tense",
                ObservationOutcome.CORRECT,
                NOW - timedelta(days=10 - index),
            )
            _add_event(
                database,
                "synthetic-questions",
                InstructionalLevel.A2,
                index,
                "question_formation",
                ObservationOutcome.INCORRECT,
                NOW - timedelta(days=8 - index),
            )
            _add_event(
                database,
                "synthetic-improving",
                InstructionalLevel.B1,
                index,
                "past_tense",
                ObservationOutcome.INCORRECT,
                NOW - timedelta(days=30 - index),
            )
        for index in range(8):
            _add_event(
                database,
                "synthetic-improving",
                InstructionalLevel.B1,
                10 + index,
                "past_tense",
                ObservationOutcome.CORRECT,
                NOW - timedelta(days=7 - index),
            )
    finally:
        database.close()


def main() -> None:
    """Parse explicit output path and create synthetic data once."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", type=Path, default=Path("lingua_demo.db"))
    arguments = parser.parse_args()
    seed(arguments.database)
    print(f"Created synthetic demonstration database: {arguments.database}")


if __name__ == "__main__":
    main()
