"""Run bounded hybrid scenario conversations and retain sanitized metrics."""

import json
from pathlib import Path
from statistics import mean, median
from time import perf_counter

from lingua.models import InstructionalLevel
from lingua.service import TutorService

CASES = [
    (
        "introductions",
        InstructionalLevel.A1,
        [
            "Hello, I am Ana.",
            "I from Peru.",
            "I like music.",
            "What do you study?",
            "Nice meeting you.",
        ],
    ),
    (
        "restaurant",
        InstructionalLevel.A2,
        [
            "Is patio quiet?",
            "What vegetarian food do you have?",
            "What is in risotto?",
            "How much is it?",
            "I would like it and water.",
            "Card, please.",
        ],
    ),
    (
        "weekend",
        InstructionalLevel.B1,
        [
            "I goed hiking on Saturday.",
            "The trail was difficult but beautiful.",
            "What did you do?",
            "That market sounds interesting.",
            "I would go again.",
        ],
    ),
    (
        "directions",
        InstructionalLevel.A1,
        [
            "Where station?",
            "I don't understand.",
            "Clock Tower then east?",
            "Can I take bus?",
            "Thank you, goodbye.",
        ],
    ),
    (
        "shopping",
        InstructionalLevel.B1,
        [
            "Do you have a navy linen shirt in medium?",
            "How much does it cost?",
            "Where can I try it on?",
            "What is the return policy?",
            "I'll take it, thanks.",
        ],
    ),
]


def percentile_95(values: list[float]) -> float:
    """Return nearest-rank P95 for a nonempty sample."""
    return sorted(values)[max(0, int(0.95 * len(values) + 0.9999) - 1)]


def main() -> None:
    """Execute five scenarios and write sanitized measured output."""
    service = TutorService()
    service.llm.check_model()
    all_latencies: list[float] = []
    results: list[dict[str, object]] = []
    prompt_tokens = generated_tokens = assessment_ms = 0
    validation_failures = premature_attempts = prevented_terminations = 0
    for scenario_id, level, learner_responses in CASES:
        session = service.start_session(
            "evaluation", "not specified", level, "evaluation", scenario_id
        )
        opening = service.opening_message(session)
        transcript = [{"role": "tutor", "content": opening}]
        calls = 0
        for learner_text in learner_responses:
            if session.state.completed:
                break
            started = perf_counter()
            tutor_text = service.process_turn(session, learner_text)
            latency = (perf_counter() - started) * 1000
            all_latencies.append(latency)
            calls += service.llm.last_conversation_attempts
            validation_failures += service.llm.last_validation_failures
            if service.llm.last_premature_termination_prevented:
                premature_attempts += 1
                prevented_terminations += 1
            for usage in service.llm.last_conversation_usage:
                prompt_tokens += int(usage["prompt_tokens"])
                generated_tokens += int(usage["generated_tokens"])
            transcript.extend(
                [
                    {"role": "learner", "content": learner_text},
                    {"role": "tutor", "content": tutor_text},
                ]
            )
        if not session.state.completed:
            service.terminate(session)
        summary = service.result(session)
        assessment_ms += summary.assessment_duration_ms
        prompt_tokens += sum(batch.prompt_tokens for batch in session.assessment_batches)
        generated_tokens += sum(batch.generated_tokens for batch in session.assessment_batches)
        results.append(
            {
                "scenario_id": scenario_id,
                "level": level.value,
                "learner_turns": summary.learner_turns,
                "conversation_inference_calls": calls,
                "termination_reason": summary.termination_reason.value,
                "assessment_complete": summary.assessment_complete,
                "assessment_duration_ms": summary.assessment_duration_ms,
                "transcript": transcript,
                "observations": [item.model_dump(mode="json") for item in summary.observations],
            }
        )
    output = {
        "conversation_provider": service.settings.conversation_provider,
        "conversation_model": service.settings.conversation_model,
        "assessment_provider": "ollama",
        "assessment_model": service.settings.assessment_model,
        "conversation_latency_ms": {
            "mean": mean(all_latencies),
            "median": median(all_latencies),
            "p95": percentile_95(all_latencies),
        },
        "conversation_turns": len(all_latencies),
        "conversation_inference_calls": sum(
            int(item["conversation_inference_calls"]) for item in results
        ),
        "validation_failures": validation_failures,
        "premature_termination_attempts": premature_attempts,
        "premature_terminations_prevented": prevented_terminations,
        "post_session_assessment_duration_ms": assessment_ms,
        "usage": {"prompt_tokens": prompt_tokens, "generated_tokens": generated_tokens},
        "scenarios": results,
        "manual_review_required": [
            "Natural conclusion quality, level fit, repeated questions, and factual consistency "
            "require human transcript review.",
            "Question marks are not treated as a complete intent classifier.",
            "This evaluation does not measure learning effectiveness.",
        ],
    }
    target = Path("evaluation_results/phase3_hybrid_conversation_evaluation.json")
    target.write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
