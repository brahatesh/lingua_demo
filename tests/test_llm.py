"""Tests for malformed model output and bounded structured retries."""

from types import SimpleNamespace

import pytest

from lingua.config import Settings
from lingua.content import load_curriculum, load_taxonomy
from lingua.llm import InferenceError, LocalLLMClient
from lingua.models import ConversationState, InstructionalLevel, LearnerSession


class FakeOllamaClient:
    """Return queued message bodies without local inference."""

    def __init__(self, contents: list[str]) -> None:
        self.contents = contents
        self.calls = 0
        self.arguments: list[dict[str, object]] = []

    def chat(self, **kwargs: object) -> SimpleNamespace:
        self.arguments.append(kwargs)
        content = self.contents[min(self.calls, len(self.contents) - 1)]
        self.calls += 1
        return SimpleNamespace(message=SimpleNamespace(content=content), model="fake")


def make_session() -> LearnerSession:
    return LearnerSession(
        learner_id="test",
        primary_language="Spanish",
        level=InstructionalLevel.A1,
        learning_goal="conversation",
        state=ConversationState(exercise_id="introductions", level=InstructionalLevel.A1),
    )


def test_retries_malformed_output_then_succeeds() -> None:
    settings = Settings(structured_retries=1)
    client = LocalLLMClient(settings, load_taxonomy())
    valid = (
        '{"objective_status":"complete","communication_clarity":"clear",'
        '"response_relevance":"on_topic","assistance_required":false,'
        '"skill_observations":[],"suggested_action":"advance"}'
    )
    fake = FakeOllamaClient(["not json", valid])
    client.client = fake  # type: ignore[assignment]

    result = client.assess(make_session(), load_curriculum()["introductions"], "Hello")

    assert result.objective_status == "complete"
    assert fake.calls == 2
    assert client.last_assessment_attempts == 2

    schema = fake.arguments[0]["format"]
    assert isinstance(schema, dict)
    observation = schema["$defs"]["GeneratedSkillObservation"]  # type: ignore[index]
    skill_schema = observation["properties"]["skill_id"]
    assert set(skill_schema["enum"]) == set(load_taxonomy())
    assert "start" not in observation["properties"]
    assert "end" not in observation["properties"]
    messages = fake.arguments[0]["messages"]
    assert [message["role"] for message in messages] == ["system", "user"]
    user_prompt = messages[1]["content"]
    assert all(skill_id in user_prompt for skill_id in load_taxonomy())


def test_stops_after_bounded_retries() -> None:
    settings = Settings(structured_retries=2)
    client = LocalLLMClient(settings, load_taxonomy())
    fake = FakeOllamaClient(["not json"])
    client.client = fake  # type: ignore[assignment]

    with pytest.raises(InferenceError, match="after 3 attempts"):
        client.assess(make_session(), load_curriculum()["introductions"], "Hello")

    assert fake.calls == 3
