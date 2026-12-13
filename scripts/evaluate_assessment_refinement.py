"""Compare Qwen and GPT-OSS conversational assessment reliability."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass

from lingua.config import Settings
from lingua.content import load_curriculum, load_taxonomy
from lingua.llm import LocalLLMClient
from lingua.models import ConversationState, InstructionalLevel, LearnerSession, LearnerTurn


@dataclass(frozen=True)
class Case:
    """Context-first expected outcome fixed before inference."""

    tutor: str
    learner: str
    skills: tuple[str, ...] = ()
    assisted: bool = False
    challenging: bool = False


CASES = [
    Case("Are you here to practice Spanish too?", "no im here to learn english", challenging=True),
    Case("Would you like tea?", "No thanks."),
    Case("Which color do you prefer?", "The blue one."),
    Case("How are you?", "good thanks"),
    Case("What is your name?", "my name is john"),
    Case("Where are you from?", "i live in new york"),
    Case("Where are you from?", "new york"),
    Case("Do you need help?", "not right now"),
    Case("Are you ready?", "yeah"),
    Case("What did you do yesterday?", "i goed to school yesterday", ("past_tense",)),
    Case("What does she do every day?", "she go to school every day", ("subject_verb_agreement",)),
    Case("Ask me where I live.", "where you live", ("question_formation",)),
    Case("What did you eat?", "we eat dinner last night", ("past_tense",)),
    Case(
        "Tell me about your brother.",
        "he have two dog",
        ("subject_verb_agreement", "sentence_structure"),
        challenging=True,
    ),
    Case("Where is the station?", "it is on the city center", ("prepositions",)),
    Case("What did you buy?", "I bought apple.", ("articles",)),
    Case("Tell me your plan.", "Tomorrow I will went home.", ("future_expressions",)),
    Case("What are they doing?", "They is playing.", ("subject_verb_agreement",)),
    Case("Do you like coffee?", "I no like coffee.", ("negation",)),
    Case("Why were you late?", "Because miss bus.", ("sentence_structure",), challenging=True),
    Case("Try: Could I have water?", "Could I have water?", assisted=True),
    Case("Say: I went home.", "I went home.", assisted=True),
    Case("What did you do?", "I... went home?", challenging=True),
    Case("Did you meet Alex?", "I saw her yesterday.", challenging=True),
    Case("What time is it?", "dont know"),
    Case("How was your trip?", "it was great!!!"),
    Case("Where do you work?", "I work   at a bank"),
    Case("Do you live here?", "NO I LIVE IN BOSTON"),
    Case(
        "What happened?",
        "I goed home and she stay there",
        ("past_tense", "subject_verb_agreement"),
        challenging=True,
    ),
    Case(
        "What do you usually do?",
        "Usually go gym after work",
        ("prepositions",),
        challenging=True,
    ),
]


def evaluate(provider: str, model: str) -> dict[str, object]:
    """Run identical cases without learner persistence."""
    settings = Settings(assessment_provider=provider, assessment_model=model)
    client = LocalLLMClient(settings, load_taxonomy())
    scenario = load_curriculum()["weekend"]
    session = LearnerSession(
        learner_id="comparison-only",
        primary_language="Spanish",
        level=InstructionalLevel.A2,
        learning_goal="everyday_communication",
        state=ConversationState(scenario_id=scenario.scenario_id, level=InstructionalLevel.A2),
    )
    turns = [
        LearnerTurn(
            turn_id=index,
            preceding_tutor_response=case.tutor,
            learner_response=case.learner,
        )
        for index, case in enumerate(CASES, 1)
    ]
    started = time.perf_counter()
    batches = []
    batch_size = 10
    for start in range(0, len(turns), batch_size):
        batches.append(client.assess_batch(session, scenario, turns[start : start + batch_size]))
        if provider == "groq":
            time.sleep(20)
    predicted = {
        (item.turn_id, item.skill_id)
        for batch in batches
        for item in batch.observations
        if item.outcome == "incorrect"
    }
    expected = {(turn_id, skill) for turn_id, case in enumerate(CASES, 1) for skill in case.skills}
    correct_turns = {index for index, case in enumerate(CASES, 1) if not case.skills}
    false_positive_turns = {turn_id for turn_id, _ in predicted if turn_id in correct_turns}
    true_positive = len(predicted & expected)
    return {
        "provider": provider,
        "model": model,
        "cases": len(CASES),
        "challenging_cases": sum(case.challenging for case in CASES),
        "false_positive_turns": sorted(false_positive_turns),
        "false_positive_rate": len(false_positive_turns) / len(correct_turns),
        "error_precision": true_positive / len(predicted) if predicted else 1.0,
        "error_recall": true_positive / len(expected),
        "skill_classification_accuracy": true_positive / len(expected),
        "meaning_preservation_rate": 1 - len(false_positive_turns) / len(correct_turns),
        "structured_output_reliability": sum(not batch.failed for batch in batches) / len(batches),
        "latency_ms": (time.perf_counter() - started) * 1000,
        "prompt_tokens": sum(batch.prompt_tokens for batch in batches),
        "generated_tokens": sum(batch.generated_tokens for batch in batches),
        "failed_batches": sum(batch.failed for batch in batches),
        "rejected_observations": [
            reason for batch in batches for reason in batch.rejected_observations
        ],
        "predicted_errors": sorted([list(item) for item in predicted]),
        "expected_errors": sorted([list(item) for item in expected]),
    }


def main() -> None:
    """Print reproducible comparison JSON."""
    output = {
        "policy": "Expected outcomes defined in source before either model runs.",
        "results": [
            evaluate("ollama", "qwen3:8b"),
            evaluate("groq", "openai/gpt-oss-120b"),
        ],
    }
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
