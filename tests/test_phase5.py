"""Phase 5 event-stream and AI Factory regression tests."""

import json

import pytest

from lingua.events import SessionEventBroker, encode_sse
from lingua.ui import STATIC_DIRECTORY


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
    assert json.loads(encoded.split("data: ", 1)[1]) == {"turn_ids": [1, 2]}


def test_session_event_broker_rejects_stale_or_cross_browser_access() -> None:
    broker = SessionEventBroker()
    broker.create("browser-a", "session-a")

    with pytest.raises(ValueError, match="unavailable"):
        broker.get("browser-b", "session-a")
    with pytest.raises(ValueError, match="unavailable"):
        broker.get("browser-a", "session-old")


def test_factory_ui_has_persistent_toggle_and_progressive_review_contract() -> None:
    index = (STATIC_DIRECTORY / "index.html").read_text()
    script = (STATIC_DIRECTORY / "app.js").read_text()
    styles = (STATIC_DIRECTORY / "styles.css").read_text()

    assert 'id="conversation-factory"' in index
    assert 'id="review-factory"' in index
    assert 'localStorage.getItem("lingua-factory-mode")' in script
    assert "new EventSource(url)" in script
    assert "assessment_batch" in script
    assert "Assessment pending" in script
    assert '#review-back").disabled = true' in script
    assert "grid-template-columns: minmax(0, 45fr)" in styles
    assert ".factory-body" in styles and "overflow: auto" in styles
