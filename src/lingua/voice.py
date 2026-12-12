"""Deterministic lifecycle for browser-managed half-duplex voice sessions."""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from enum import StrEnum


class VoiceState(StrEnum):
    """Observable states in one automatic voice interaction."""

    IDLE = "idle"
    CONNECTING = "connecting"
    TUTOR_SPEAKING = "tutor_speaking"
    LISTENING = "listening"
    LEARNER_SPEAKING = "learner_speaking"
    PROCESSING = "processing"
    ASSESSING = "assessing"
    COMPLETED = "completed"
    RECOVERABLE_ERROR = "recoverable_error"


@dataclass
class VoiceSession:
    """Server-authoritative audio lifecycle for one browser session."""

    browser_id: str
    session_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    state: VoiceState = VoiceState.IDLE
    muted: bool = False
    next_turn_id: int = 1
    accepted_events: set[str] = field(default_factory=set)
    finalization_started: bool = False
    awaiting_final_playback: bool = False
    feedback: dict[str, object] | None = None
    finalization_attempt: int = 0
    current_turn_event_id: str = "opening"
    current_turn_number: int = 0


class VoiceSessionManager:
    """Validate transitions and reject duplicate or stale browser events."""

    def __init__(self) -> None:
        """Create empty thread-safe lifecycle registry."""
        self._sessions: dict[str, VoiceSession] = {}
        self._lock = threading.RLock()

    def start(self, browser_id: str) -> VoiceSession:
        """Start a lifecycle only when no active session exists."""
        if not browser_id.strip():
            raise ValueError("Invalid browser identifier.")

        with self._lock:
            existing = self._sessions.get(browser_id)

            if existing is not None and existing.state not in {
                VoiceState.IDLE,
                VoiceState.COMPLETED,
            }:
                raise ValueError("End the active conversation before starting another.")

            session = VoiceSession(
                browser_id=browser_id,
                state=VoiceState.CONNECTING,
            )

            self._sessions[browser_id] = session

            return session

    def get(self, browser_id: str, session_id: str) -> VoiceSession:
        """Return current lifecycle or reject a stale callback."""
        with self._lock:
            session = self._sessions.get(browser_id)
            if session is None or session.session_id != session_id:
                raise ValueError("This voice event belongs to an inactive conversation.")
            return session

    def transition(
        self,
        browser_id: str,
        session_id: str,
        expected: set[VoiceState],
        target: VoiceState,
    ) -> VoiceSession:
        """Apply one valid state transition atomically."""
        with self._lock:
            session = self.get(browser_id, session_id)
            if session.state not in expected:
                raise ValueError(f"Voice event is not valid while state is {session.state.value}.")
            session.state = target
            return session

    def accept_turn(
        self,
        browser_id: str,
        session_id: str,
        event_id: str,
        *,
        is_audio: bool = True,
    ) -> int:
        """Reserve one learner turn before transcription and reject duplicates."""
        with self._lock:
            session = self.get(browser_id, session_id)
            if session.state not in {VoiceState.LISTENING, VoiceState.LEARNER_SPEAKING}:
                raise ValueError("Learner audio is not accepted in the current voice state.")
            if is_audio and session.muted:
                raise ValueError("Microphone is muted.")
            if event_id in session.accepted_events:
                raise ValueError("Duplicate learner audio event rejected.")
            session.accepted_events.add(event_id)
            turn_id = session.next_turn_id
            session.next_turn_id += 1
            session.current_turn_event_id = event_id
            session.current_turn_number = turn_id
            session.state = VoiceState.PROCESSING
            return turn_id

    def mute(self, browser_id: str, session_id: str, muted: bool) -> VoiceSession:
        """Store microphone mute state without changing conversation state."""
        with self._lock:
            session = self.get(browser_id, session_id)
            session.muted = muted
            return session

    def request_end(self, browser_id: str, session_id: str) -> VoiceSession:
        """Stop accepting audio immediately while pending processing settles."""
        with self._lock:
            session = self.get(browser_id, session_id)
            if session.state in {VoiceState.COMPLETED, VoiceState.ASSESSING}:
                return session
            session.state = VoiceState.ASSESSING
            return session

    def claim_finalization(self, browser_id: str, session_id: str, *, retry: bool = False) -> bool:
        """Atomically reserve one finalization task for initial work or retry."""
        with self._lock:
            session = self.get(browser_id, session_id)
            if session.feedback is not None:
                return False
            if session.finalization_started:
                return False
            if retry and session.state != VoiceState.RECOVERABLE_ERROR:
                return False
            if not retry and session.state != VoiceState.ASSESSING:
                return False
            session.finalization_started = True
            session.finalization_attempt += 1
            session.state = VoiceState.ASSESSING
            return True

    def finish_finalization(
        self, browser_id: str, session_id: str, feedback: dict[str, object]
    ) -> VoiceSession:
        """Atomically store successful feedback and close finalization lifecycle."""
        with self._lock:
            session = self.get(browser_id, session_id)
            session.feedback = feedback
            session.finalization_started = False
            session.state = VoiceState.COMPLETED
            return session

    def fail_finalization(self, browser_id: str, session_id: str) -> VoiceSession:
        """Expose retry only after active finalization task fails."""
        with self._lock:
            session = self.get(browser_id, session_id)
            session.finalization_started = False
            session.state = VoiceState.RECOVERABLE_ERROR
            return session

    def fail_processing(self, browser_id: str, session_id: str) -> VoiceSession:
        """Expose recoverable error unless termination already superseded processing."""
        with self._lock:
            session = self.get(browser_id, session_id)
            if session.state == VoiceState.PROCESSING:
                session.state = VoiceState.RECOVERABLE_ERROR
            return session

    def remove(self, browser_id: str) -> None:
        """Invalidate current lifecycle so late callbacks become stale."""
        with self._lock:
            self._sessions.pop(browser_id, None)
