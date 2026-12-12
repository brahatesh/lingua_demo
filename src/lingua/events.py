"""Bounded session-scoped event streams for progressive UI updates."""

from __future__ import annotations

import json
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any


@dataclass
class SessionEventStream:
    """Store a bounded replayable event sequence for one voice session."""

    browser_id: str
    session_id: str
    events: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=200))
    next_id: int = 1
    closed: bool = False
    attempt: int = 1
    condition: threading.Condition = field(default_factory=threading.Condition)

    def publish(self, event_type: str, data: dict[str, Any]) -> dict[str, Any]:
        """Append one complete event and notify connected clients."""
        with self.condition:
            payload = {**data, "attempt": self.attempt}
            event = {"id": self.next_id, "type": event_type, "data": payload}
            self.next_id += 1
            self.events.append(event)
            if event_type in {"complete", "failed"}:
                self.closed = True
            self.condition.notify_all()
            return event

    def after(self, event_id: int) -> list[dict[str, Any]]:
        """Return retained events newer than event identifier."""
        with self.condition:
            return [event for event in self.events if event["id"] > event_id]

    def wait(self, event_id: int, timeout: float = 15.0) -> list[dict[str, Any]]:
        """Wait for newer events without holding broker registry lock."""
        with self.condition:
            available = [event for event in self.events if event["id"] > event_id]
            if available or self.closed:
                return available
            self.condition.wait(timeout)
            return [event for event in self.events if event["id"] > event_id]

    def reopen(self) -> None:
        """Allow a failed finalization stream to publish retry events."""
        with self.condition:
            self.attempt += 1
            self.closed = False

    @property
    def last_event_id(self) -> int:
        """Return latest published identifier without exposing deque internals."""
        with self.condition:
            return self.next_id - 1


class SessionEventBroker:
    """Own bounded streams and enforce browser/session isolation."""

    def __init__(self, maximum_streams: int = 32) -> None:
        """Create bounded stream registry."""
        self.maximum_streams = maximum_streams
        self._streams: dict[tuple[str, str], SessionEventStream] = {}
        self._lock = threading.Lock()

    def create(self, browser_id: str, session_id: str) -> SessionEventStream:
        """Create or return stream for exact browser and session pair."""
        key = (browser_id, session_id)
        with self._lock:
            stream = self._streams.get(key)
            if stream is None:
                stream = SessionEventStream(browser_id, session_id)
                self._streams[key] = stream
                while len(self._streams) > self.maximum_streams:
                    oldest = next(iter(self._streams))
                    if oldest == key:
                        break
                    self._streams.pop(oldest)
            return stream

    def get(self, browser_id: str, session_id: str) -> SessionEventStream:
        """Return exact stream or reject stale/cross-browser access."""
        with self._lock:
            stream = self._streams.get((browser_id, session_id))
        if stream is None:
            raise ValueError("Session event stream is unavailable.")
        return stream


def encode_sse(event: dict[str, Any]) -> str:
    """Serialize one event as an SSE record."""
    payload = json.dumps(event["data"], separators=(",", ":"), ensure_ascii=False)
    return f"id: {event['id']}\nevent: {event['type']}\ndata: {payload}\n\n"


def heartbeat_sse() -> str:
    """Return timestamped SSE comment to keep loopback connections alive."""
    return f": keepalive {time.time():.0f}\n\n"
