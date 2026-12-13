"""Verify conversational assessment mechanics against the configured local model."""

import json

from lingua.config import Settings
from lingua.content import load_curriculum, load_taxonomy
from lingua.llm import LocalLLMClient
from lingua.models import ConversationState, LearnerSession, LearnerTurn

CASES = [
    "my name is john",
    "where are you from",
    "i live in new york",
    "hello how are you",
    "i goed to school yesterday",
    "she go to school every day",
    "where you live",
    "dont",
]


def main() -> None:
    """Run one structured assessment batch and print accepted and rejected observations."""
    settings = Settings(_env_file=None)
    taxonomy = load_taxonomy()
    client = LocalLLMClient(settings, taxonomy)
    turns = [
        LearnerTurn(
            turn_id=index,
            learner_response=response,
            preceding_tutor_response="Please answer naturally.",
        )
        for index, response in enumerate(CASES, start=1)
    ]
    session = LearnerSession(
        learner_id="assessment-refinement",
        primary_language="English",
        level="A2",
        learning_goal="social",
        state=ConversationState(scenario_id="introductions", level="A2", learner_turns=turns),
    )
    result = client.assess_batch(session, load_curriculum(taxonomy)["introductions"], turns)
    print(
        json.dumps(
            {
                "model": settings.assessment_model,
                "turns": CASES,
                "observations": [item.model_dump(mode="json") for item in result.observations],
                "rejected_observations": result.rejected_observations,
                "failed": result.failed,
                "error": result.error,
                "duration_ms": result.duration_ms,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
