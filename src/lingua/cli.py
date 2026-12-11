"""Terminal interface for scenario conversation and delayed feedback."""

import json

from lingua.config import Settings
from lingua.llm import InferenceError
from lingua.models import InstructionalLevel
from lingua.observability import configure_logging
from lingua.service import TutorService


def _choose(prompt: str, options: list[str]) -> str:
    """Prompt until user selects one listed option."""
    while True:
        print(f"\n{prompt}")
        for index, option in enumerate(options, start=1):
            print(f"  {index}. {option}")
        choice = input("> ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(options):
            return options[int(choice) - 1]
        print("Enter a listed number.")


def _print_summary(result_json: str) -> None:
    data = json.loads(result_json)
    print("\nSession summary")
    print(f"Scenario: {data['scenario_id']}")
    print(f"Level: {data['level']}")
    print(f"Learner turns: {data['learner_turns']}")
    print(f"Termination: {data['termination_reason']}")
    print(f"Linguistic observations: {data['outcome_counts']}")
    print(
        f"Assessment coverage: {len(data['assessed_turn_ids'])}/{data['learner_turns']} turns; "
        f"{data['assessment_duration_ms']:.0f} ms"
    )
    if data["representative_corrections"]:
        print("Representative corrections:")
        for correction in data["representative_corrections"]:
            print(f"  - {correction}")
    if data["naturalness_suggestions"]:
        print("Optional naturalness suggestions:")
        for suggestion in data["naturalness_suggestions"]:
            print(f"  - {suggestion}")
    if data["unassessed_turn_ids"]:
        print(f"Unassessed learner turns: {data['unassessed_turn_ids']}")


def main() -> None:
    """Run interactive local conversation and automatic final assessment."""
    settings = Settings()
    configure_logging(settings.log_level)
    service = TutorService(settings)
    print("Lingua — local English conversation practice")
    try:
        model_status = service.llm.check_model()
        print(f"Local models ready: {', '.join(model_status['models'])}")
    except InferenceError as error:
        raise SystemExit(f"Cannot start local inference: {error}") from error

    learner_id = input("Learner name or identifier: ").strip() or "learner"
    primary_language = input("Primary language: ").strip() or "not specified"
    level = InstructionalLevel(_choose("Instructional level", ["A1", "A2", "B1"]))
    goal = _choose(
        "Learning goal",
        ["Everyday conversation", "Travel", "Work or study", "Build confidence"],
    )
    scenarios = list(service.curriculum.values())
    title = _choose("Conversation scenario", [item.title for item in scenarios])
    scenario = next(item for item in scenarios if item.title == title)
    session = service.start_session(learner_id, primary_language, level, goal, scenario.scenario_id)
    print("\nCommands: /help, /quit")
    print(f"\nTutor: {service.opening_message(session)}")
    while not session.state.completed:
        learner_text = input("\nYou: ").strip()
        if not learner_text:
            print("Enter a response or /help.")
            continue
        if learner_text == "/help":
            print("Reply naturally. Use /quit to end and receive feedback.")
            continue
        if learner_text == "/quit":
            service.terminate(session)
            break
        try:
            print(f"Tutor: {service.process_turn(session, learner_text)}")
        except InferenceError as error:
            print(f"Local model error: {error}")
            print("Your response was retained. Retry or use /quit.")
    print("\nConversation concluded. Performing linguistic assessment...")
    result = service.result(session)
    _print_summary(result.model_dump_json())


if __name__ == "__main__":
    main()
