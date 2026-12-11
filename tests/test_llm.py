"""Tests for structured schemas and bounded conversation retries."""

from types import SimpleNamespace

from lingua.config import Settings
from lingua.content import load_curriculum, load_taxonomy
from lingua.llm import LocalLLMClient
from lingua.models import ConversationState, InstructionalLevel, LearnerSession, Message


class FakeClient:
    """Return queued model bodies and capture calls."""

    def __init__(self, contents: list[str]) -> None:
        self.contents = contents
        self.calls: list[dict[str, object]] = []

    def chat(self, **kwargs: object) -> SimpleNamespace:
        self.calls.append(kwargs)
        content = self.contents[min(len(self.calls) - 1, len(self.contents) - 1)]
        return SimpleNamespace(
            message=SimpleNamespace(content=content),
            total_duration=1_000_000,
            prompt_eval_count=10,
            eval_count=5,
        )


def make_session() -> LearnerSession:
    session = LearnerSession(
        learner_id="id",
        primary_language="Spanish",
        level=InstructionalLevel.A1,
        learning_goal="travel",
        state=ConversationState(scenario_id="restaurant", level=InstructionalLevel.A1),
    )
    session.messages = [
        Message(role="tutor", content="Welcome"),
        Message(role="learner", content="A table please"),
    ]
    return session


def test_conversation_uses_one_call_and_minimal_schema() -> None:
    llm = LocalLLMClient(Settings(), load_taxonomy())
    fake = FakeClient(
        ['{"on_topic":true,"conversation_complete":false,"tutor_response":"Inside or outside?"}']
    )
    llm.conversation_client = fake  # type: ignore[assignment]
    result = llm.converse(make_session(), load_curriculum()["restaurant"])

    assert result.on_topic and len(fake.calls) == 1
    assert set(fake.calls[0]["format"]["properties"]) == {  # type: ignore[index]
        "on_topic",
        "conversation_complete",
        "tutor_response",
    }
    assert [item["role"] for item in fake.calls[0]["messages"]] == [  # type: ignore[index]
        "system",
        "user",
    ]


def test_assessment_schema_constrains_turns_and_skills() -> None:
    taxonomy = load_taxonomy()
    schema = LocalLLMClient(Settings(), taxonomy).assessment_schema([4, 5, 6])
    item = schema["$defs"]["GeneratedObservation"]
    assert item["properties"]["turn_id"]["enum"] == [4, 5, 6]
    assert set(item["properties"]["skill_id"]["enum"]) == set(taxonomy)
    assert "start" not in item["properties"]
