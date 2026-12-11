"""Lightweight deterministic conversation boundary controller."""

import re
from datetime import UTC, datetime

from lingua.config import Settings
from lingua.models import ConversationOutput, LearnerSession, TerminationReason


class ConversationController:
    """Own termination boundaries while leaving conversation flow to the LLM."""

    TRANSACTIONAL_SCENARIOS = frozenset({"restaurant", "directions", "shopping"})

    def __init__(self, settings: Settings) -> None:
        """Store configurable session limits."""
        self.settings = settings

    def apply_output(self, session: LearnerSession, output: ConversationOutput) -> bool:
        """Apply conclusion signals; return whether response must be final."""
        state = session.state
        turns = len(state.learner_turns)
        if turns >= self.settings.maximum_learner_turns:
            self.complete(session, TerminationReason.MAXIMUM_TURNS)
        elif output.requested_termination and (
            turns >= self.settings.minimum_turns_for_natural_conclusion
            or state.scenario_id in self.TRANSACTIONAL_SCENARIOS
        ):
            self.complete(session, TerminationReason.NATURAL_CONCLUSION)
        return state.completed

    @staticmethod
    def complete(session: LearnerSession, reason: TerminationReason) -> None:
        """Mark one session complete exactly once."""
        if session.state.completed:
            return
        session.state.completed = True
        session.state.termination_reason = reason
        session.ended_at = datetime.now(UTC)

    def terminate(self, session: LearnerSession) -> None:
        """Honor explicit learner termination immediately."""
        self.complete(session, TerminationReason.LEARNER_REQUEST)

    @staticmethod
    def is_explicit_termination(learner_text: str) -> bool:
        """Recognize clear natural stop requests without treating ordinary farewells as commands."""
        patterns = (
            r"\b(?:i (?:need|have) to|let me|please) stop\b",
            r"\b(?:end|stop) (?:the |this )?conversation\b",
            r"\b(?:i am|i'm) done\b",
            r"^(?:/quit|quit|exit)$",
            r"\b(?:quit|exit) (?:the |this )?(?:conversation|session)\b",
        )
        normalized = learner_text.casefold()
        return any(re.search(pattern, normalized) for pattern in patterns)

    @staticmethod
    def is_contextual_farewell(learner_text: str) -> bool:
        """Recognize unambiguous farewells without treating ordinary thanks as termination."""
        normalized = " ".join(learner_text.casefold().strip().split())
        patterns = (
            r"^(?:goodbye|bye|bye-bye|see you|see you later)[.!]*$",
            r"^(?:thanks|thank you),? (?:goodbye|bye|see you)[.!]*$",
            r"^(?:nice|good) (?:meeting|talking to) you[.!]*$",
            r"^(?:i(?:'ve| have) got to go|i must go)[.!]*$",
        )
        return any(re.search(pattern, normalized) for pattern in patterns)

    @staticmethod
    def response_is_farewell(response: str) -> bool:
        """Identify clear farewell language for premature-marker recovery."""
        normalized = " ".join(response.casefold().strip().split())
        patterns = (
            r"\b(?:goodbye|bye-bye|see you(?: later| around)?)\b",
            r"\b(?:nice|lovely|good) (?:meeting|talking|chatting)(?: with| to)? you\b",
            r"\bhave a (?:good|great|lovely|nice) (?:day|evening|weekend|journey)\b",
        )
        return any(re.search(pattern, normalized) for pattern in patterns)
