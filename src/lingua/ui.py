"""Local Gradio learner interface for voice and text English practice."""

from __future__ import annotations

import os
from collections.abc import Sequence

from lingua.app import ApplicationController, BrowserState, TurnOutcome
from lingua.config import Settings
from lingua.models import LearningGoal, Message
from lingua.observability import configure_logging

CSS = """
.lingua-shell {max-width: 1180px; margin: 0 auto;}
.hero {padding: 1.2rem 1.4rem; border-radius: 16px; background: #143d59; color: white;}
.status {border-left: 4px solid #2a9d8f; padding-left: .8rem;}
.metric {text-align: center; border: 1px solid #d7e1e8; border-radius: 12px; padding: .7rem;}
"""


def build_app(controller: ApplicationController | None = None):
    """Build Gradio Blocks without launching a public server."""
    try:
        import gradio as gr
    except ImportError as error:
        raise RuntimeError("Gradio is not installed. Install the Phase 3 voice extras.") from error

    app_controller = controller or ApplicationController()
    scenarios = list(_scenario_catalog(app_controller).values())
    scenario_choices = [(item.title, item.scenario_id) for item in scenarios]
    goal_choices = [goal.value for goal in LearningGoal]

    with gr.Blocks(
        title="Lingua",
        analytics_enabled=False,
        delete_cache=(3600, 3600),
    ) as demo:
        browser_state = gr.State(BrowserState(), delete_callback=app_controller.close_state)
        gr.Markdown(
            "# Lingua\nLocal voice-based English practice with transparent progress.",
            elem_classes="hero",
        )
        active_learner = gr.Markdown("**Active learner:** Select or create a profile.")

        with gr.Tabs():
            with gr.Tab("Learn"):
                with gr.Row():
                    with gr.Column(scale=1):
                        scenario = gr.Dropdown(
                            scenario_choices,
                            value=scenario_choices[0][1],
                            label="Conversation scenario",
                        )
                        scenario_details = gr.Markdown(_scenario_text(scenarios[0]))
                        start = gr.Button("Start conversation", variant="primary")
                        end = gr.Button("End conversation", variant="stop")
                        status = gr.Markdown("Ready.", elem_classes="status")
                    with gr.Column(scale=2):
                        transcript = gr.Chatbot(label="Conversation", height=430)
                        tutor_audio = gr.Audio(
                            label="Tutor audio",
                            autoplay=True,
                            interactive=False,
                        )
                        replay = gr.Button("Replay tutor audio")
                        microphone = gr.Audio(
                            sources=["microphone"],
                            type="filepath",
                            label="Record a response; processing starts when recording stops",
                        )
                        with gr.Row():
                            text_input = gr.Textbox(
                                label="Text input fallback",
                                placeholder="Type what you want to say…",
                                scale=4,
                            )
                            send = gr.Button("Send", variant="primary", scale=1)
                feedback = gr.Markdown(visible=False)

            with gr.Tab("Progress"):
                refresh_progress = gr.Button("Refresh progress")
                progress_summary = gr.Markdown("Select a learner to view progress.")
                skill_table = gr.Dataframe(
                    headers=[
                        "Skill",
                        "Classification",
                        "Mastery",
                        "Correct",
                        "Incorrect",
                        "Assisted",
                        "Practice need",
                        "Last practice",
                    ],
                    interactive=False,
                    label="Skill profile",
                )
                history_table = gr.Dataframe(
                    headers=["Date", "Scenario", "Level", "Turns", "Assessed", "Termination"],
                    interactive=False,
                    label="Recent conversations",
                )

            with gr.Tab("Recommended Lessons"):
                refresh_lessons = gr.Button("Refresh recommendations")
                lesson_cards = gr.Markdown(
                    "Select a learner to view structured lesson recommendations."
                )
                gr.Markdown(
                    "_Lingua recommends lesson metadata only. This prototype does not deliver, "
                    "grade, or mark lessons complete._"
                )

            with gr.Tab("Profile"):
                refresh_profiles = gr.Button("Refresh learner list")
                learner_select = gr.Dropdown(label="Existing learners", choices=[])
                select_button = gr.Button("Select learner", variant="primary")
                with gr.Row():
                    display_name = gr.Textbox(label="Display name")
                    language = gr.Textbox(label="Primary language")
                    level = gr.Dropdown(["A1", "A2", "B1"], value="A1", label="Instructional level")
                with gr.Row():
                    primary_goal = gr.Dropdown(goal_choices, label="Primary learning goal")
                    secondary_goals = gr.Dropdown(
                        goal_choices,
                        multiselect=True,
                        label="Optional secondary goals",
                    )
                with gr.Row():
                    create = gr.Button("Create new learner", variant="primary")
                    save = gr.Button("Save selected profile")
                profile_status = gr.Markdown(
                    "Local profiles share this device only. Levels guide instruction; they are not "
                    "certified CEFR results."
                )

        def refresh_profile_choices():
            profiles = app_controller.list_learners()
            choices = [
                (f"{item.display_name} ({item.level.value})", item.learner_id) for item in profiles
            ]
            return gr.update(choices=choices, value=choices[0][1] if choices else None)

        def choose_learner(state: BrowserState, learner_id: str):
            learner = app_controller.select_learner(state, learner_id)
            return (
                state,
                _active_text(learner),
                learner.display_name,
                learner.primary_language,
                learner.level.value,
                learner.primary_goal.value if learner.primary_goal else None,
                [goal.value for goal in learner.secondary_goals],
                f"Selected **{learner.display_name}**.",
                [],
                None,
                gr.update(visible=False),
            )

        def create_profile(
            state: BrowserState,
            name: str,
            primary_language: str,
            learner_level: str,
            goal: str | None,
            other_goals: list[str],
        ):
            learner = app_controller.create_learner(
                state, name, primary_language, learner_level, goal, other_goals
            )
            return (
                state,
                _active_text(learner),
                f"Created **{learner.display_name}**.",
                refresh_profile_choices(),
            )

        def save_profile(
            state: BrowserState,
            name: str,
            primary_language: str,
            learner_level: str,
            goal: str | None,
            other_goals: list[str],
        ):
            learner = app_controller.update_learner(
                state, name, primary_language, learner_level, goal, other_goals
            )
            return state, _active_text(learner), f"Saved **{learner.display_name}**."

        def update_scenario(scenario_id: str):
            selected = next(item for item in scenarios if item.scenario_id == scenario_id)
            return _scenario_text(selected)

        def start_session(state: BrowserState, scenario_id: str):
            outcome = app_controller.start_conversation(state, scenario_id)
            return (
                state,
                _chat_messages(state.session.messages),
                outcome.audio_path,
                outcome.status,
                gr.update(value="", visible=False),
            )

        def submit_typed(state: BrowserState, text: str):
            outcome = app_controller.submit_text(state, text)
            return _turn_updates(gr, state, outcome) + ("",)

        def submit_recording(state: BrowserState, recording: str | None):
            outcome = app_controller.submit_voice(state, recording)
            return _turn_updates(gr, state, outcome) + (None,)

        def finish(state: BrowserState):
            data = app_controller.end_conversation(state)
            return (
                state,
                "Conversation complete.",
                gr.update(value=_feedback_text(data), visible=True),
            )

        def replay_last(state: BrowserState):
            return app_controller.replay_audio(state)

        def dashboard(state: BrowserState):
            data = app_controller.dashboard(state)
            return _progress_text(data), _skill_rows(data), _history_rows(data)

        def recommendations(state: BrowserState):
            return _recommendation_text(app_controller.dashboard(state)["recommendations"])

        demo.load(refresh_profile_choices, outputs=learner_select)
        refresh_profiles.click(refresh_profile_choices, outputs=learner_select)
        select_button.click(
            choose_learner,
            [browser_state, learner_select],
            [
                browser_state,
                active_learner,
                display_name,
                language,
                level,
                primary_goal,
                secondary_goals,
                profile_status,
                transcript,
                tutor_audio,
                feedback,
            ],
        )
        create.click(
            create_profile,
            [browser_state, display_name, language, level, primary_goal, secondary_goals],
            [browser_state, active_learner, profile_status, learner_select],
        )
        save.click(
            save_profile,
            [browser_state, display_name, language, level, primary_goal, secondary_goals],
            [browser_state, active_learner, profile_status],
        )
        scenario.change(update_scenario, scenario, scenario_details)
        start.click(
            start_session,
            [browser_state, scenario],
            [browser_state, transcript, tutor_audio, status, feedback],
        )
        send.click(
            submit_typed,
            [browser_state, text_input],
            [browser_state, transcript, tutor_audio, status, feedback, text_input],
            concurrency_limit=1,
        )
        text_input.submit(
            submit_typed,
            [browser_state, text_input],
            [browser_state, transcript, tutor_audio, status, feedback, text_input],
            concurrency_limit=1,
        )
        microphone.stop_recording(
            submit_recording,
            [browser_state, microphone],
            [browser_state, transcript, tutor_audio, status, feedback, microphone],
            concurrency_limit=1,
        )
        end.click(
            finish,
            browser_state,
            [browser_state, status, feedback],
            concurrency_limit=1,
        )
        replay.click(replay_last, browser_state, tutor_audio)
        refresh_progress.click(
            dashboard,
            browser_state,
            [progress_summary, skill_table, history_table],
        )
        refresh_lessons.click(recommendations, browser_state, lesson_cards)
    return demo


def main() -> None:
    """Launch learner UI on loopback without public sharing."""
    os.environ.setdefault("GRADIO_ANALYTICS_ENABLED", "False")
    settings = Settings()
    configure_logging(settings.log_level)
    demo = build_app(ApplicationController(settings))
    demo.queue(default_concurrency_limit=1).launch(
        server_name=settings.ui_host,
        server_port=settings.ui_port,
        share=False,
        inbrowser=True,
        css=CSS,
    )


def _scenario_catalog(controller: ApplicationController):
    with controller._service() as service:
        return service.curriculum


def _scenario_text(scenario) -> str:
    skills = ", ".join(item.replace("_", " ") for item in scenario.target_skills)
    return f"### {scenario.title}\n{scenario.description}\n\n**Practice skills:** {skills}"


def _active_text(learner) -> str:
    return (
        f"**Active learner:** {learner.display_name} · {learner.level.value} · "
        f"{learner.primary_language}"
    )


def _chat_messages(messages: Sequence[Message]) -> list[dict[str, str]]:
    role_map = {"learner": "user", "tutor": "assistant"}
    return [{"role": role_map[item.role], "content": item.content} for item in messages]


def _turn_updates(gr, state: BrowserState, outcome: TurnOutcome):
    feedback = (
        gr.update(value=_feedback_text(outcome.feedback), visible=True)
        if outcome.feedback
        else gr.update(visible=False)
    )
    timing = ", ".join(
        f"{name.replace('_', ' ')} {value:.0f} ms" for name, value in outcome.timings_ms.items()
    )
    return (
        state,
        _chat_messages(state.session.messages),
        outcome.audio_path,
        f"{outcome.status} Backend timing: {timing}",
        feedback,
    )


def _feedback_text(data: dict[str, object]) -> str:
    result = data["result"]
    corrections = (
        "\n".join(f"- {item}" for item in result.representative_corrections) or "- None identified"
    )
    suggestions = "\n".join(f"- {item}" for item in result.naturalness_suggestions) or "- None"
    coverage = f"{len(result.assessed_turn_ids)}/{result.learner_turns}"
    lessons = ", ".join(item.lesson.title for item in data["recommendations"])
    return (
        "## Session feedback\n"
        f"**Scenario:** {result.scenario_id} · **Level:** {result.level.value} · "
        f"**Turns:** {result.learner_turns} · **Assessment coverage:** {coverage}\n\n"
        f"**Genuine assessed corrections**\n{corrections}\n\n"
        f"**Optional naturalness suggestions**\n{suggestions}\n\n"
        f"**Recommended next lessons:** {lessons or 'No eligible lessons available.'}\n\n"
        "Only assessed turns contribute evidence. Transcript assessment does not measure "
        "pronunciation."
    )


def _progress_text(data: dict[str, object]) -> str:
    summary = data["summary"]
    return (
        "### Progress overview\n"
        f"**{summary['completed_conversations']}** conversations · "
        f"**{summary['independent_mastery_events']}** independent events · "
        f"**{summary['skills_with_sufficient_evidence']}** skills with sufficient evidence · "
        f"**{summary['skills_needing_improvement']}** skills needing improvement\n\n"
        "Mastery estimates are provisional learning signals, not certified proficiency."
    )


def _skill_rows(data: dict[str, object]) -> list[list[object]]:
    return [
        [
            item.name,
            item.classification.value.replace("_", " ").title(),
            f"{item.mastery:.0%}" if item.mastery is not None else "Insufficient evidence",
            item.correct_events,
            item.incorrect_events,
            item.assisted_observations,
            f"{item.practice_need:.0%}",
            item.last_meaningful_practice_at.isoformat()
            if item.last_meaningful_practice_at
            else "Never",
        ]
        for item in data["skills"]
    ]


def _history_rows(data: dict[str, object]) -> list[list[object]]:
    return [
        [
            item["ended_at"],
            item["scenario_id"],
            item["level"],
            item["total_turns"],
            f"{item['assessed_turns']}/{item['total_turns']}",
            item["termination_reason"],
        ]
        for item in data["history"]
    ]


def _recommendation_text(recommendations: Sequence) -> str:
    if not recommendations:
        return "No eligible lesson recommendations are available."
    cards = []
    for item in recommendations:
        lesson = item.lesson
        activities = ", ".join(
            activity.value.replace("_", " ") for activity in lesson.activity_types
        )
        cards.append(
            f"### {lesson.title}\n"
            f"**{item.recommendation_class.value.title()}** · "
            f"{', '.join(level.value for level in lesson.levels)} · "
            f"{lesson.duration_minutes} min\n\n"
            f"{lesson.description}\n\n"
            f"**Skills:** {', '.join(skill.replace('_', ' ') for skill in item.target_skills)}  \n"
            f"**Activities:** {activities}  \n"
            f"{item.explanation}"
        )
    return "\n\n---\n\n".join(cards)


if __name__ == "__main__":
    main()
