"""Run five fixed end-to-end local-model conversation scenarios."""

import json
from statistics import mean, median
from time import perf_counter

from lingua.llm import InferenceError
from lingua.models import InstructionalLevel
from lingua.service import TutorService

SCENARIOS = [
    (
        "introductions",
        InstructionalLevel.A1,
        ["Hello!", "My name is Mia.", "I am from Peru.", "I like music.", "What about you?"],
    ),
    (
        "restaurant",
        InstructionalLevel.A2,
        [
            "A table for two, please.",
            "Water, please.",
            "I want pasta.",
            "No cheese, please.",
            "Could I have the bill?",
        ],
    ),
    (
        "weekend",
        InstructionalLevel.B1,
        [
            "It was excellent.",
            "I went hiking.",
            "I went with two friends on Saturday.",
            "Then we ate at a small cafe.",
            "I loved it because the view was beautiful.",
        ],
    ),
    (
        "directions",
        InstructionalLevel.A1,
        [
            "Excuse me.",
            "I don't know.",
            "I don't know.",
            "I don't know.",
            "I need the station.",
            "Go straight.",
            "Again, please?",
            "Is it next to the bank? Thank you.",
        ],
    ),
    (
        "shopping",
        InstructionalLevel.A2,
        [
            "My dog likes parks.",
            "I'm looking for a jacket.",
            "I need a blue medium.",
            "How much is it?",
            "Can I try it on?",
            "I'll take it, please.",
        ],
    ),
]


def main() -> None:
    """Execute scenarios and print sanitized adherence and termination results."""
    service = TutorService()
    results = []
    all_turn_latencies: list[float] = []
    total_prompt_tokens = 0
    total_generated_tokens = 0
    for exercise_id, level, responses in SCENARIOS:
        session = service.start_session(
            "evaluation", "not specified", level, "evaluation", exercise_id
        )
        service.opening_message(session)
        stages = [session.state.stage_index]
        failures = []
        turn_latencies = []
        for response in responses:
            if session.state.completed:
                break
            try:
                started = perf_counter()
                service.process_turn(session, response)
                turn_latencies.append((perf_counter() - started) * 1000)
                for usage in service.llm.last_assessment_usage:
                    total_prompt_tokens += int(usage["prompt_tokens"] or 0)
                    total_generated_tokens += int(usage["generated_tokens"] or 0)
                total_prompt_tokens += int(
                    service.llm.last_dialogue_usage.get("prompt_tokens") or 0
                )
                total_generated_tokens += int(
                    service.llm.last_dialogue_usage.get("generated_tokens") or 0
                )
            except InferenceError as error:
                failures.append(str(error))
            stages.append(session.state.stage_index)
        if not session.state.completed:
            service.terminate(session)
        summary = service.result(session)
        all_turn_latencies.extend(turn_latencies)
        bounded = all(
            after in {before, before + 1} for before, after in zip(stages, stages[1:], strict=False)
        )
        results.append(
            {
                "exercise_id": exercise_id,
                "level": level,
                "completed": summary.completed,
                "all_objectives_completed": not summary.uncompleted_objectives
                and len(summary.completed_objectives)
                == len(service.curriculum[exercise_id].stages),
                "terminated_by_learner": summary.terminated_by_learner,
                "learner_turns": summary.learner_turns,
                "stage_path": stages,
                "bounded_stage_transitions": bounded,
                "final_difficulty": session.state.difficulty,
                "assistance_count": summary.assistance_count,
                "inference_failures": failures,
                "mean_assessment_ms": (
                    sum(summary.timings_ms.get("assessment", []))
                    / len(summary.timings_ms.get("assessment", []))
                ),
                "mean_dialogue_ms": (
                    sum(summary.timings_ms.get("dialogue_generation", []))
                    / len(summary.timings_ms.get("dialogue_generation", []))
                ),
                "mean_complete_text_turn_ms": mean(turn_latencies),
            }
        )
    output = {
        "model": service.settings.model,
        "ollama_server_version": None,
        "inference_settings": {
            "assessment_temperature": service.settings.assessment_temperature,
            "dialogue_temperature": service.settings.dialogue_temperature,
            "think": False,
            "context_length": service.settings.context_length,
        },
        "usage": {
            "prompt_tokens": total_prompt_tokens,
            "generated_tokens": total_generated_tokens,
        },
        "complete_text_turn_latency_ms": {
            "mean": mean(all_turn_latencies),
            "median": median(all_turn_latencies),
        },
        "scenarios": results,
    }
    print(json.dumps(output, indent=2, default=str))


if __name__ == "__main__":
    main()
