"""Tests for structured schemas and bounded conversation retries."""

from types import SimpleNamespace

from lingua.config import Settings
from lingua.content import load_curriculum, load_taxonomy
from lingua.llm import LocalLLMClient
from lingua.models import ConversationState, InstructionalLevel, LearnerSession, Message
from lingua.prompts import character_system_prompt, pacing_guidance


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
    system_prompt = " ".join(  # type: ignore[index]
        fake.calls[0]["messages"][0]["content"].split()
    )
    assert "server at Olive & Oak" in system_prompt
    assert "not as an English tutor" in system_prompt


def test_character_prompt_uses_dynamic_role_and_setting() -> None:
    scenario = load_curriculum()["introductions"]

    prompt = " ".join(character_system_prompt(scenario).split())

    assert scenario.tutor_role in prompt
    assert scenario.setting in prompt
    assert "declined or exhausted topics as resolved" in prompt
    assert "repeat the learner's name" in prompt


def test_pacing_guidance_thresholds() -> None:
    assert "Before ordinary minimum" in pacing_guidance(turns=4, minimum=5, target=10, maximum=15)
    assert "Minimum met" in pacing_guidance(turns=5, minimum=5, target=10, maximum=15)
    assert "Near target" in pacing_guidance(turns=8, minimum=5, target=10, maximum=15)
    assert "At or beyond target" in pacing_guidance(turns=10, minimum=5, target=10, maximum=15)
    maximum = pacing_guidance(turns=15, minimum=5, target=10, maximum=15)
    assert "set conversation_complete to true" in maximum
    assert "Ask no question" in maximum


def test_assessment_schema_constrains_turns_and_skills() -> None:
    taxonomy = load_taxonomy()
    schema = LocalLLMClient(Settings(), taxonomy).assessment_schema([4, 5, 6])
    item = schema["$defs"]["GeneratedObservation"]
    assert item["properties"]["turn_id"]["enum"] == [4, 5, 6]
    assert set(item["properties"]["skill_id"]["enum"]) == set(taxonomy)
    assert "start" not in item["properties"]
