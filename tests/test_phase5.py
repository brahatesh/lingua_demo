"""Phase 5 event-stream and AI Factory regression tests."""

import json

import pytest

from lingua.app import ApplicationController, BrowserState
from lingua.config import Settings
from lingua.events import SessionEventBroker, encode_sse
from lingua.llm import LocalLLMClient
from lingua.models import LearningGoal
from lingua.voice import VoiceSessionManager, VoiceState


def test_session_event_stream_replays_complete_events_and_closes() -> None:
    broker = SessionEventBroker()
    stream = broker.create("browser-a", "session-a")
    first = stream.publish("assessment_batch", {"turn_ids": [1, 2]})
    second = stream.publish("complete", {"persisted": True})

    assert stream.after(0) == [first, second]
    assert stream.after(first["id"]) == [second]
    assert stream.closed
    encoded = encode_sse(first)
    assert "event: assessment_batch" in encoded
    assert json.loads(encoded.split("data: ", 1)[1]) == {"turn_ids": [1, 2], "attempt": 1}


def test_session_event_broker_rejects_stale_or_cross_browser_access() -> None:
    broker = SessionEventBroker()
    broker.create("browser-a", "session-a")

    with pytest.raises(ValueError, match="unavailable"):
        broker.get("browser-b", "session-a")
    with pytest.raises(ValueError, match="unavailable"):
        broker.get("browser-a", "session-old")


def test_retry_reopens_stream_with_new_attempt_and_monotonic_ids() -> None:
    stream = SessionEventBroker().create("browser", "session")
    failed = stream.publish("failed", {"message": "temporary"})
    assert stream.closed

    stream.reopen()
    retry = stream.publish("retry_started", {})
    complete = stream.publish("complete", {"persisted": True})

    assert retry["id"] == failed["id"] + 1
    assert retry["data"]["attempt"] == 2
    assert complete["data"]["attempt"] == 2
    assert [event["type"] for event in stream.after(failed["id"])] == [
        "retry_started",
        "complete",
    ]


def test_finalization_claim_is_atomic_and_retryable() -> None:
    manager = VoiceSessionManager()
    lifecycle = manager.start("browser")
    lifecycle.state = VoiceState.ASSESSING

    assert manager.claim_finalization("browser", lifecycle.session_id)
    assert not manager.claim_finalization("browser", lifecycle.session_id)
    manager.fail_finalization("browser", lifecycle.session_id)
    assert manager.claim_finalization("browser", lifecycle.session_id, retry=True)
    assert not manager.claim_finalization("browser", lifecycle.session_id, retry=True)

    completed = manager.finish_finalization(
        "browser", lifecycle.session_id, {"assessment_complete": True}
    )
    assert completed.state == VoiceState.COMPLETED
    assert completed.feedback == {"assessment_complete": True}


def test_architecture_selection_persists_and_binds_new_session(tmp_path, monkeypatch) -> None:
    state_path = tmp_path / "architecture.json"
    settings = Settings(
        _env_file=None,
        database_path=str(tmp_path / "learners.db"),
        architecture_state_path=str(state_path),
    )
    controller = ApplicationController(settings)
    controller.set_architecture("cloud")

    restarted = ApplicationController(settings)
    assert restarted.settings.architecture == "cloud"
    assert restarted.settings.assessment_provider == "groq"

    state = BrowserState()
    restarted.create_learner(
        state,
        "Ana",
        "Spanish",
        "A2",
        LearningGoal.TRAVEL.value,
    )
    monkeypatch.setattr(LocalLLMClient, "check_model", lambda self: {})
    monkeypatch.setattr(restarted, "_synthesize", lambda text: (None, 0.0))
    restarted.start_conversation(state, "restaurant")

    assert state.session is not None
    assert state.session.architecture == "cloud"
    assert state.session.conversation_provider == "groq"
    assert state.session.assessment_provider == "groq"
    with pytest.raises(ValueError, match="End active conversation"):
        restarted.set_architecture("fully_local")


def test_architecture_presets_require_only_selected_providers(tmp_path) -> None:
    settings = Settings(
        _env_file=None,
        database_path=str(tmp_path / "learners.db"),
        architecture_state_path=str(tmp_path / "architecture.json"),
    )
    controller = ApplicationController(settings)

    controller.set_architecture("fully_local")
    assert controller.settings.conversation_provider == "ollama"
    assert controller.settings.assessment_provider == "ollama"
    assert controller.settings.groq_api_key is None

    controller.set_architecture("cloud")
    assert controller.settings.conversation_provider == "groq"
    assert controller.settings.assessment_provider == "groq"
