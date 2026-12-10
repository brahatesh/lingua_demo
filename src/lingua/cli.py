"""Readable terminal interface for Lingua Phase 1."""

import json

from lingua.config import Settings
from lingua.llm import InferenceError
from lingua.models import InstructionalLevel
from lingua.observability import configure_logging
from lingua.service import TutorService


def _choose(prompt: str, options: list[str]) -> str:
    """Prompt until the user selects a numbered option."""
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
    print(f"Completed: {data['completed']}")
    print(f"Learner turns: {data['learner_turns']}")
    print(f"Completed objectives: {len(data['completed_objectives'])}")
    print(f"Uncompleted objectives: {len(data['uncompleted_objectives'])}")
    print(f"Skill observations: {data['outcome_counts']}")
    if data["representative_corrections"]:
        print("Representative corrections:")
        for correction in data["representative_corrections"]:
            print(f"  - {correction}")


def main() -> None:
    """Run an interactive local conversation."""
    settings = Settings()
    configure_logging(settings.log_level)
    service = TutorService(settings)
    print("Lingua — local English conversation practice")
    try:
        model_status = service.llm.check_model()
        print(f"Local model ready: {model_status['model']}")
    except InferenceError as error:
        raise SystemExit(f"Cannot start local inference: {error}") from error

    learner_id = input("Learner name or identifier: ").strip() or "learner"
    primary_language = input("Primary language: ").strip() or "not specified"
    level = InstructionalLevel(_choose("Instructional level", ["A1", "A2", "B1"]))
    goal = _choose(
        "Learning goal",
        ["Everyday conversation", "Travel", "Work or study", "Build confidence"],
    )
    exercises = list(service.curriculum.values())
    title = _choose("Conversation exercise", [item.title for item in exercises])
    exercise = next(item for item in exercises if item.title == title)
    session = service.start_session(learner_id, primary_language, level, goal, exercise.exercise_id)
    print("\nCommands: /help, /assessment, /quit")
    print(f"\nTutor: {service.opening_message(session)}")
    last_assessment = None
    while not session.state.completed:
        learner_text = input("\nYou: ").strip()
        if not learner_text:
            print("Enter a response or /help.")
            continue
        if learner_text == "/help":
            print("Reply naturally. Use /assessment for last structured result or /quit to stop.")
            continue
        if learner_text == "/assessment":
            print(
                last_assessment.model_dump_json(indent=2)
                if last_assessment
                else "No assessment yet."
            )
            continue
        if learner_text == "/quit":
            service.terminate(session)
            break
        try:
            reply, last_assessment = service.process_turn(session, learner_text)
        except InferenceError as error:
            print(f"Local model error: {error}")
            print("Your response was not scored. Retry or use /quit.")
            continue
        print(f"Tutor: {reply}")
    result = service.result(session)
    _print_summary(result.model_dump_json())


if __name__ == "__main__":
    main()
