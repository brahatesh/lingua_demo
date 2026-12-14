"""Regression tests for FastAPI learner interface transport."""

from fastapi.testclient import TestClient

from lingua.app import ApplicationController
from lingua.config import Settings
from lingua.database import LearnerDatabase
from lingua.models import LearningGoal
from lingua.ui import build_app


def test_bootstrap_selects_existing_profile_and_returns_real_dashboard(tmp_path):
    settings = Settings(database_path=str(tmp_path / "lingua.db"))
    database = LearnerDatabase(settings.database_path)
    learner = database.create_learner("Alex", "Spanish", "A2", LearningGoal.TRAVEL)
    database.close()

    with TestClient(build_app(ApplicationController(settings))) as client:
        response = client.get("/api/bootstrap", params={"browser_id": "browser-one"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["active_learner_id"] == learner.learner_id
    assert payload["dashboard"]["learner"]["display_name"] == "Alex"
    assert len(payload["scenarios"]) == 5
    assert payload["dashboard"]["summary"]["completed_conversations"] == 0
    assert all(skill["mastery"] is None for skill in payload["dashboard"]["skills"])


def test_profile_create_update_switch_and_recommendations(tmp_path):
    controller = ApplicationController(Settings(database_path=str(tmp_path / "lingua.db")))
    with TestClient(build_app(controller)) as client:
        first = client.post(
            "/api/profiles",
            json={
                "browser_id": "browser-two",
                "display_name": "Jamie",
                "primary_language": "Spanish",
                "level": "A1",
                "primary_goal": "travel",
                "secondary_goals": ["professional_communication", "social_conversations"],
            },
        )
        assert first.status_code == 200
        first_id = first.json()["learner"]["id"]
        assert first.json()["dashboard"]["recommendations"]

        updated = client.put(
            "/api/profiles/current",
            json={
                "browser_id": "browser-two",
                "display_name": "Jamie Lee",
                "primary_language": "Spanish",
                "level": "A2",
                "primary_goal": "travel",
                "secondary_goals": ["professional_communication", "social_conversations"],
            },
        )
        assert updated.status_code == 200
        assert updated.json()["learner"]["level"] == "A2"
        assert updated.json()["learner"]["secondary_goals"] == [
            "professional_communication",
            "social_conversations",
        ]

        second = client.post(
            "/api/profiles",
            json={
                "browser_id": "browser-two",
                "display_name": "Morgan",
                "primary_language": "Hindi",
                "level": "B1",
            },
        )
        assert second.status_code == 200
        switched = client.post(
            "/api/profiles/select",
            json={"browser_id": "browser-two", "learner_id": first_id},
        )
        assert switched.status_code == 200
        assert switched.json()["learner"]["display_name"] == "Jamie Lee"


def test_index_serves_modular_frontend(tmp_path):
    app = build_app(ApplicationController(Settings(database_path=str(tmp_path / "lingua.db"))))
    with TestClient(app) as client:
        index = client.get("/")
        script = client.get("/static/app.js")
        styles = client.get("/static/styles.css")

    assert index.status_code == 200
    assert '<section id="learn"' in index.text
    assert script.status_code == 200
    assert styles.status_code == 200
