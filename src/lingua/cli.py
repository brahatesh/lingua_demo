"""Terminal interface for persistent personalized English practice."""

from lingua.config import Settings
from lingua.database import LearnerDatabase
from lingua.llm import InferenceError
from lingua.models import InstructionalLevel, LearnerProfile, LearningGoal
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


def _select_goal(prompt: str, *, optional: bool = False) -> LearningGoal | None:
    labels = [goal.value for goal in LearningGoal]
    if optional:
        labels.append("none")
    selected = _choose(prompt, labels)
    return None if selected == "none" else LearningGoal(selected)


def _create_profile(database: LearnerDatabase) -> LearnerProfile:
    name = input("Display name: ").strip() or "Learner"
    language = input("Primary language: ").strip() or "not specified"
    level = InstructionalLevel(
        _choose("Instructional level", [item.value for item in InstructionalLevel])
    )
    primary = _select_goal("Primary learning goal")
    secondary = _select_goal("Optional secondary goal", optional=True)
    return database.create_learner(name, language, level, primary, [secondary] if secondary else [])


def _select_profile(database: LearnerDatabase) -> LearnerProfile:
    profiles = database.list_learners()
    options = [f"{item.display_name} ({item.level.value})" for item in profiles]
    options.append("Create new learner")
    selected = _choose("Select learner", options)
    if selected == "Create new learner":
        return _create_profile(database)
    return profiles[options.index(selected)]


def _edit_profile(database: LearnerDatabase, learner: LearnerProfile) -> LearnerProfile:
    language = input(f"Primary language [{learner.primary_language}]: ").strip()
    level = InstructionalLevel(
        _choose("Instructional level", [item.value for item in InstructionalLevel])
    )
    primary = _select_goal("Primary learning goal", optional=True)
    secondary = _select_goal("Optional secondary goal", optional=True)
    return database.update_learner(
        learner.learner_id,
        primary_language=language or learner.primary_language,
        level=level,
        primary_goal=primary,
        secondary_goals=[secondary] if secondary else [],
    )


def _show_skills(service: TutorService, learner: LearnerProfile) -> None:
    print("\nSkill profile")
    for item in service.personalization.skill_profiles(learner):
        mastery = f"{item.mastery:.0%}" if item.mastery is not None else "insufficient evidence"
        print(
            f"- {item.name}: {mastery}; independent {item.eligible_events} "
            f"({item.correct_events} correct, {item.incorrect_events} incorrect); "
            f"assisted {item.assisted_observations}; practice need {item.practice_need:.0%}"
        )


def _show_recommendations(service: TutorService, learner: LearnerProfile) -> None:
    print("\nRecommended lessons")
    for item in service.personalization.recommendations(learner):
        lesson = item.lesson
        print(f"- {lesson.title} [{item.recommendation_class.value}]")
        print(f"  Levels: {', '.join(level.value for level in lesson.levels)}")
        print(f"  Skills: {', '.join(item.target_skills)}")
        print(f"  Activities: {', '.join(activity.value for activity in lesson.activity_types)}")
        print(f"  {item.explanation}")


def _run_conversation(service: TutorService, learner: LearnerProfile) -> None:
    scenarios = list(service.curriculum.values())
    title = _choose("Conversation scenario", [item.title for item in scenarios])
    scenario = next(item for item in scenarios if item.title == title)
    session = service.start_profile_session(learner, scenario.scenario_id)
    if service.settings.conversation_provider == "groq":
        print(
            "\nPrivacy: conversation text, level guidance, and compact skill priorities "
            "are sent to Groq. Audio, assessment, speech synthesis, and learner records stay local."
        )
    if session.personalized_focus:
        print(f"Practice focus: {', '.join(session.personalized_focus)}")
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
            print("Your response was not added. Retry or use /quit.")
    print("\nConversation concluded. Performing linguistic assessment...")
    result = service.finalize_profile_session(session)
    print(
        f"Assessment coverage: {len(result.assessed_turn_ids)}/{result.learner_turns}; "
        f"observations: {dict(result.outcome_counts)}"
    )
    for correction in result.representative_corrections:
        print(f"- {correction}")
    current = service.database.get_learner(learner.learner_id)
    _show_skills(service, current)
    _show_recommendations(service, current)


def main() -> None:
    """Run persistent multi-learner terminal application."""
    settings = Settings()
    configure_logging(settings.log_level)
    database = LearnerDatabase(settings.database_path)
    service = TutorService(settings, database=database)
    print("Lingua — personalized English practice")
    try:
        model_status = service.llm.check_model()
        print(
            f"Conversation ready: {model_status['conversation_provider']}/"
            f"{model_status['conversation_model']}; local assessment: "
            f"{model_status['assessment_model']}"
        )
        learner = _select_profile(database)
        while True:
            action = _choose(
                f"Main menu — {learner.display_name}",
                [
                    "Start a conversation",
                    "View my skill profile",
                    "View recommended lessons",
                    "View recent learning history",
                    "Edit profile",
                    "Switch learner",
                    "Exit",
                ],
            )
            if action == "Start a conversation":
                _run_conversation(service, learner)
                learner = database.get_learner(learner.learner_id)
            elif action == "View my skill profile":
                _show_skills(service, learner)
            elif action == "View recommended lessons":
                _show_recommendations(service, learner)
            elif action == "View recent learning history":
                for session in database.recent_sessions(learner.learner_id):
                    print(
                        f"- {session['ended_at']}: {session['scenario_id']} "
                        f"({session['assessed_turns']}/{session['total_turns']} assessed)"
                    )
            elif action == "Edit profile":
                learner = _edit_profile(database, learner)
            elif action == "Switch learner":
                learner = _select_profile(database)
            else:
                break
    except InferenceError as error:
        raise SystemExit(f"Cannot start inference: {error}") from error
    finally:
        database.close()


if __name__ == "__main__":
    main()
