"""FastAPI learner interface and JSON transport for Lingua."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from lingua.app import ApplicationController, BrowserState
from lingua.config import ARCHITECTURES, Settings
from lingua.content import load_curriculum, load_taxonomy
from lingua.models import LearningGoal
from lingua.observability import configure_logging
from lingua.voice import VoiceSessionManager
from lingua.voice_server import install_voice_routes

STATIC_DIRECTORY = Path(__file__).with_name("static")


def build_app(controller: ApplicationController | None = None) -> FastAPI:
    """Build local FastAPI application without starting a server."""
    app_controller = controller or ApplicationController()
    states: dict[str, BrowserState] = {}

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        for state in list(states.values()):
            app_controller.close_state(state)

    app = FastAPI(title="Lingua", lifespan=lifespan)
    app.state.controller = app_controller
    app.state.browser_states = states
    install_voice_routes(app, app_controller, VoiceSessionManager())

    def state_for(browser_id: str) -> BrowserState:
        browser_id = browser_id.strip()
        if not browser_id:
            raise HTTPException(status_code=422, detail="Browser session identifier is required.")
        return states.setdefault(browser_id, BrowserState(browser_id=browser_id))

    def selected_state(browser_id: str) -> BrowserState:
        state = state_for(browser_id)
        if state.learner_id is None:
            raise HTTPException(status_code=409, detail="Select or create a learner first.")
        return state

    def call(action):
        try:
            return action()
        except KeyError as error:
            raise HTTPException(status_code=404, detail="Learner was not found.") from error
        except ValueError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIRECTORY / "index.html")

    @app.get("/static/transcript_rendering.js")
    async def transcript_renderer() -> FileResponse:
        return FileResponse(Path(__file__).with_name("transcript_rendering.js"))

    @app.get("/api/bootstrap")
    async def bootstrap(browser_id: str) -> dict[str, Any]:
        state = state_for(browser_id)
        learners = app_controller.list_learners()
        if state.learner_id is None and learners:
            call(lambda: app_controller.select_learner(state, learners[0].learner_id))
        return _bootstrap_payload(app_controller, state)

    @app.post("/api/profiles/select")
    async def select_profile(request: Request) -> dict[str, Any]:
        data = await request.json()
        state = state_for(str(data.get("browser_id", "")))
        learner = call(
            lambda: app_controller.select_learner(state, str(data.get("learner_id", "")))
        )
        return _profile_result(app_controller, state, learner)

    @app.post("/api/profiles")
    async def create_profile(request: Request) -> dict[str, Any]:
        data = await request.json()
        state = state_for(str(data.get("browser_id", "")))
        learner = call(
            lambda: app_controller.create_learner(
                state,
                str(data.get("display_name", "")),
                str(data.get("primary_language", "")),
                str(data.get("level", "A1")),
                data.get("primary_goal"),
                list(data.get("secondary_goals", [])),
            )
        )
        return _profile_result(app_controller, state, learner)

    @app.put("/api/profiles/current")
    async def update_profile(request: Request) -> dict[str, Any]:
        data = await request.json()
        state = selected_state(str(data.get("browser_id", "")))
        learner = call(
            lambda: app_controller.update_learner(
                state,
                str(data.get("display_name", "")),
                str(data.get("primary_language", "")),
                str(data.get("level", "A1")),
                data.get("primary_goal"),
                list(data.get("secondary_goals", [])),
            )
        )
        return _profile_result(app_controller, state, learner)

    @app.get("/api/dashboard")
    async def dashboard(browser_id: str) -> dict[str, Any]:
        return _dashboard_payload(app_controller, selected_state(browser_id))

    @app.put("/api/settings/architecture")
    async def update_architecture(request: Request) -> dict[str, Any]:
        data = await request.json()
        call(lambda: app_controller.set_architecture(str(data.get("architecture", ""))))
        return _architecture_payload(app_controller.settings)

    app.mount("/static", StaticFiles(directory=STATIC_DIRECTORY), name="static")
    return app


def main() -> None:
    """Launch local learner interface on configured loopback address."""
    try:
        import uvicorn
    except ImportError as error:
        raise RuntimeError("Install Phase 4 voice extras before launching Lingua.") from error
    settings = Settings()
    configure_logging(settings.log_level)
    uvicorn.run(
        build_app(ApplicationController(settings)),
        host=settings.ui_host,
        port=settings.ui_port,
    )


def _profile_result(controller, state, learner) -> dict[str, Any]:
    return {
        "learner": _learner_payload(learner),
        "dashboard": _dashboard_payload(controller, state),
    }


def _bootstrap_payload(controller: ApplicationController, state: BrowserState) -> dict[str, Any]:
    settings = controller.settings
    curriculum = load_curriculum()
    payload: dict[str, Any] = {
        "learners": [_learner_payload(item) for item in controller.list_learners()],
        "active_learner_id": state.learner_id,
        "goals": [
            {"value": goal.value, "label": goal.value.replace("_", " ").title()}
            for goal in LearningGoal
        ],
        "scenarios": [
            {
                "id": item.scenario_id,
                "title": item.title,
                "description": item.description,
                "character": _character_name(item.tutor_role),
                "target_skills": item.target_skills,
            }
            for item in curriculum.values()
        ],
        "voice": {
            "a1": settings.voice_a1_end_silence_seconds * 1000,
            "a2": settings.voice_a2_end_silence_seconds * 1000,
            "b1": settings.voice_b1_end_silence_seconds * 1000,
            "minimum": settings.audio_minimum_seconds * 1000,
            "maximum": settings.audio_maximum_seconds * 1000,
        },
        **_architecture_payload(settings),
        "speech_recognition_model": settings.speech_recognition_model,
        "speech_synthesis_model": settings.speech_synthesis_model,
    }
    if state.learner_id:
        payload["dashboard"] = _dashboard_payload(controller, state)
    return payload


def _dashboard_payload(controller: ApplicationController, state: BrowserState) -> dict[str, Any]:
    data = controller.dashboard(state)
    taxonomy = load_taxonomy()
    return {
        "learner": _learner_payload(data["learner"]),
        "summary": data["summary"],
        "skills": [
            {
                "id": item.skill_id,
                "name": item.name,
                "description": taxonomy[item.skill_id].description,
                "mastery": item.mastery,
                "classification": item.classification.value,
                "eligible_events": item.eligible_events,
                "correct_events": item.correct_events,
                "incorrect_events": item.incorrect_events,
                "practice_need": item.practice_need,
            }
            for item in data["skills"]
        ],
        "history": data["history"],
        "recommendations": [
            {
                "id": item.lesson.lesson_id,
                "title": item.lesson.title,
                "description": item.lesson.description,
                "duration_minutes": item.lesson.duration_minutes,
                "activity_types": [activity.value for activity in item.lesson.activity_types],
                "category": item.recommendation_class.value,
                "target_skills": [taxonomy[skill].name for skill in item.target_skills],
                "target_skill_ids": item.target_skills,
                "explanation": item.explanation,
            }
            for item in data["recommendations"]
        ],
    }


def _learner_payload(learner) -> dict[str, Any]:
    return {
        "id": learner.learner_id,
        "display_name": learner.display_name,
        "primary_language": learner.primary_language,
        "level": learner.level.value,
        "primary_goal": learner.primary_goal.value if learner.primary_goal else None,
        "secondary_goals": [goal.value for goal in learner.secondary_goals],
    }


def _character_name(role: str) -> str:
    return role.split(",", maxsplit=1)[0].split(" at ", maxsplit=1)[0]


def _privacy_text(provider: str) -> str:
    if provider == "groq":
        return (
            "Conversation text, level guidance, and compact skill priorities are sent to Groq. "
            "Audio, speech processing, assessment, and learner records stay local."
        )
    return "Conversation, audio, speech processing, assessment, and learner records stay local."


def _architecture_payload(settings: Settings) -> dict[str, Any]:
    """Describe active preset and all selectable architectures."""
    selected = ARCHITECTURES[settings.architecture]
    return {
        "architecture": settings.architecture,
        "architecture_label": selected["label"],
        "architectures": [{"id": key, **value} for key, value in ARCHITECTURES.items()],
        "provider": settings.conversation_provider,
        "model": settings.conversation_model,
        "assessment_provider": settings.assessment_provider,
        "assessment_model": settings.assessment_model,
        "privacy": selected["privacy"],
    }
