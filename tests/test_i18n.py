"""Internationalization and supported-language regression tests."""

from pathlib import Path

import pytest

from lingua.app import ApplicationController, BrowserState
from lingua.config import Settings
from lingua.database import LearnerDatabase
from scripts.seed_demo_profiles import seed


def test_new_profiles_only_accept_supported_primary_languages(tmp_path: Path) -> None:
    controller = ApplicationController(Settings(database_path=str(tmp_path / "learners.db")))
    state = BrowserState()

    with pytest.raises(ValueError, match="Spanish or Hindi"):
        controller.create_learner(state, "Legacy", "French", "A1", None)

    learner = controller.create_learner(state, "Ana", "Spanish", "A1", None)
    assert learner.primary_language == "Spanish"


def test_legacy_language_is_preserved_until_explicitly_replaced(tmp_path: Path) -> None:
    settings = Settings(database_path=str(tmp_path / "learners.db"))
    database = LearnerDatabase(settings.database_path)
    legacy = database.create_learner("Legacy", "Tamil", "A2", None)
    database.close()
    controller = ApplicationController(settings)
    state = BrowserState()
    controller.select_learner(state, legacy.learner_id)

    unchanged = controller.update_learner(state, "Legacy", "Tamil", "A2", None)
    assert unchanged.primary_language == "Tamil"
    changed = controller.update_learner(state, "Legacy", "Hindi", "A2", None)
    assert changed.primary_language == "Hindi"


def test_demo_seed_uses_only_supported_languages_and_keeps_variety(tmp_path: Path) -> None:
    path = tmp_path / "demo.db"
    seed(path)
    database = LearnerDatabase(path)
    learners = database.list_learners()
    database.close()

    assert {learner.primary_language for learner in learners} == {"Spanish", "Hindi"}
    assert {learner.level.value for learner in learners} == {"A1", "A2", "B1"}
