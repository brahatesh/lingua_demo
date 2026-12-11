"""Run small reproducible Phase 2 local-inference integration evaluation."""

import argparse
import json
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

from lingua.config import Settings
from lingua.database import LearnerDatabase
from lingua.models import LearningGoal
from lingua.service import TutorService

SESSIONS = [
    (
        "weekend",
        ["Last weekend I goed to a park.", "I see my friends there.", "We play football."],
    ),
    (
        "restaurant",
        ["I want soup please.", "Can I have a water?", "Where is the exit?"],
    ),
    (
        "directions",
        ["Excuse me, how I can reach the station?", "Is it near?", "Thank you for help."],
    ),
]


def run(output: Path) -> dict[str, object]:
    """Run three short sessions against configured local models and save sanitized evidence."""
    settings = Settings(minimum_turns_for_natural_conclusion=5)
    started = time.perf_counter()
    records: list[dict[str, object]] = []
    with tempfile.TemporaryDirectory() as directory:
        database_path = Path(directory) / "phase2-evaluation.db"
        database = LearnerDatabase(database_path)
        learner = database.create_learner(
            "Synthetic learner",
            "Spanish",
            "A2",
            LearningGoal.TRAVEL,
            [LearningGoal.EVERYDAY_COMMUNICATION],
            learner_id="synthetic-phase2",
        )
        service = TutorService(settings, database=database)
        service.llm.check_model()
        before = [
            item.model_dump(mode="json")
            for item in service.personalization.recommendations(learner)
        ]
        for scenario_id, learner_responses in SESSIONS:
            session = service.start_profile_session(learner, scenario_id)
            service.opening_message(session)
            calls = 0
            replies = []
            for response in learner_responses:
                replies.append(service.process_turn(session, response))
                calls += service.llm.last_conversation_attempts
            service.terminate(session)
            result = service.finalize_profile_session(session)
            records.append(
                {
                    "scenario_id": scenario_id,
                    "learner_turns": result.learner_turns,
                    "conversation_calls": calls,
                    "conversation_timings_ms": session.timings_ms.get("conversation", []),
                    "assessment_duration_ms": result.assessment_duration_ms,
                    "assessment_complete": result.assessment_complete,
                    "observations": len(result.observations),
                    "personalized_focus": session.personalized_focus,
                    "final_tutor_response": replies[-1],
                }
            )
            learner = database.get_learner(learner.learner_id)
        after_profiles = [
            item.model_dump(mode="json") for item in service.personalization.skill_profiles(learner)
        ]
        after = [
            item.model_dump(mode="json")
            for item in service.personalization.recommendations(learner)
        ]
        persisted_sessions = database.recent_sessions(learner.learner_id, 10)
        database.close()
        reopened = LearnerDatabase(database_path)
        restart_session_count = len(reopened.recent_sessions(learner.learner_id, 10))
        reopened.close()
    artifact = {
        "generated_at": datetime.now(UTC).isoformat(),
        "model": settings.conversation_model,
        "synthetic_data": True,
        "sessions": records,
        "before_recommendations": before,
        "after_skill_profiles": after_profiles,
        "after_recommendations": after,
        "persisted_session_count": len(persisted_sessions),
        "restart_session_count": restart_session_count,
        "total_duration_ms": (time.perf_counter() - started) * 1000,
    }
    output.write_text(json.dumps(artifact, indent=2), encoding="utf-8")
    return artifact


def main() -> None:
    """Parse output path and run evaluation."""
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("evaluation_results/phase2_local_integration.json"),
    )
    arguments = parser.parse_args()
    artifact = run(arguments.output)
    print(json.dumps(artifact, indent=2))


if __name__ == "__main__":
    main()
