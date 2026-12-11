"""Compare three prompt variants with fixed scripts and actual local Qwen inference."""

import json
import re
from pathlib import Path
from statistics import mean, median
from time import perf_counter

import ollama

from lingua.config import Settings
from lingua.content import load_curriculum
from lingua.models import ConversationOutput, InstructionalLevel, Message
from lingua.prompts import (
    BASELINE_TUTOR_SYSTEM_PROMPT,
    character_system_prompt,
    pacing_guidance,
)

CASES = {
    "introductions": (
        InstructionalLevel.A2,
        [
            "Hi, I'm Priya. I'm from Chennai.",
            "Nothing in particular that I can think about.",
            "What do you enjoy doing?",
            "Hiking sounds peaceful.",
            "Nice meeting you.",
        ],
    ),
    "restaurant": (
        InstructionalLevel.A2,
        [
            "A window table, please.",
            "What vegetarian food do you have?",
            "The mushroom risotto, please, and still water.",
            "Can I pay by card?",
            "Thank you, goodbye.",
        ],
    ),
    "weekend": (
        InstructionalLevel.B1,
        [
            "I stayed home and read a novel.",
            "It was a mystery story, but I did not enjoy the ending.",
            "How was your weekend?",
            "The market sounds more lively than my weekend.",
            "Good talking to you.",
        ],
    ),
    "directions": (
        InstructionalLevel.A1,
        [
            "Central Station, please.",
            "Clock Tower, then two blocks east?",
            "Yes, I understand now.",
            "Thank you, goodbye.",
        ],
    ),
    "shopping": (
        InstructionalLevel.A2,
        [
            "I need a navy linen shirt in medium.",
            "How much is it?",
            "I will take it.",
            "Card, please.",
            "Thanks, goodbye.",
        ],
    ),
}

VARIANTS = ("A_tutor_first", "B_character_first", "C_character_first_dynamic_pacing")
GENERIC_PRAISE = re.compile(
    r"\b(great|excellent|wonderful|fantastic|good job|well done|that's (?:great|good))\b",
    re.IGNORECASE,
)


def user_prompt(scenario, level, history: list[Message], variant: str) -> str:
    """Build comparable context, adding pacing only for variant C."""
    turns = sum(message.role == "learner" for message in history)
    pacing = (
        pacing_guidance(turns=turns, minimum=5, target=10, maximum=15)
        if variant == "C_character_first_dynamic_pacing"
        else "Continue naturally and conclude at an appropriate endpoint."
    )
    return (
        f"Scenario: {json.dumps(scenario.model_dump(mode='json'))}\n"
        f"Level: {level.value}\nLevel guidance: {scenario.level_guidance[level]}\n"
        f"Pacing: {pacing}\nRecent history: "
        f"{json.dumps([message.model_dump() for message in history])}"
    )


def run_case(client, settings, scenario, level, learner_lines, variant):
    """Run one fixed-script conversation and retain transcript and basic diagnostics."""
    system = (
        BASELINE_TUTOR_SYSTEM_PROMPT
        if variant == "A_tutor_first"
        else character_system_prompt(scenario)
    )
    history = [Message(role="tutor", content=scenario.opening_dialogue)]
    latencies: list[float] = []
    responses: list[str] = []
    completed = False
    for learner_text in learner_lines:
        if completed:
            break
        history.append(Message(role="learner", content=learner_text))
        started = perf_counter()
        raw = client.chat(
            model=settings.conversation_model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user_prompt(scenario, level, history, variant)},
            ],
            format=ConversationOutput.model_json_schema(),
            think=settings.conversation_thinking,
            options={
                "temperature": settings.conversation_temperature,
                "num_ctx": settings.conversation_context_length,
            },
        )
        latencies.append((perf_counter() - started) * 1000)
        output = ConversationOutput.model_validate_json(raw.message.content)
        responses.append(output.tutor_response)
        history.append(Message(role="tutor", content=output.tutor_response))
        completed = output.conversation_complete
    questions = sum(response.count("?") for response in responses)
    praise = sum(bool(GENERIC_PRAISE.search(response)) for response in responses)
    return {
        "learner_turns": sum(message.role == "learner" for message in history),
        "model_completed": completed,
        "question_marks": questions,
        "generic_praise_hits": praise,
        "mean_latency_ms": mean(latencies),
        "median_latency_ms": median(latencies),
        "transcript": [message.model_dump() for message in history],
    }


def main() -> None:
    """Run controlled comparison and write sanitized transcripts and measured latency."""
    settings = Settings()
    curriculum = load_curriculum()
    client = ollama.Client(
        host=settings.ollama_host,
        timeout=settings.conversation_timeout_seconds,
    )
    available = {model.model for model in client.list().models}
    if settings.conversation_model not in available:
        raise RuntimeError(f"model unavailable: {settings.conversation_model}")
    runs = []
    for variant in VARIANTS:
        for scenario_id, (level, learner_lines) in CASES.items():
            result = run_case(
                client,
                settings,
                curriculum[scenario_id],
                level,
                learner_lines,
                variant,
            )
            runs.append({"variant": variant, "scenario_id": scenario_id, **result})
    output = {
        "model": settings.conversation_model,
        "temperature": settings.conversation_temperature,
        "method": "Fixed authored learner scripts; automated counts plus qualitative review.",
        "runs": runs,
        "limitations": [
            "Single generation per prompt variant and scenario.",
            "Automated counts do not establish human-rated naturalness or learning effectiveness.",
            "Fixed scripts continue independently of prior character wording.",
        ],
    }
    target = Path("evaluation_results/phase3_conversation_authenticity.json")
    target.write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
