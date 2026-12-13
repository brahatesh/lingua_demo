"""Tests for provider requests, native history, parsing, and assessment schemas."""

from types import SimpleNamespace

import pytest

from lingua.config import Settings
from lingua.content import load_curriculum, load_taxonomy
from lingua.llm import (
    ConversationValidationError,
    InferenceError,
    LocalLLMClient,
    parse_conversation_response,
)
from lingua.models import (
    ConversationState,
    InstructionalLevel,
    LearnerSession,
    LearnerTurn,
    Message,
)
from lingua.prompts import character_system_prompt, pacing_guidance


class FakeOllamaClient:
    """Return queued Ollama responses and capture calls."""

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


class FakeGroqCompletions:
    """Capture Groq chat-completion calls."""

    def __init__(self, contents: list[str]) -> None:
        self.contents = contents
        self.calls: list[dict[str, object]] = []

    def create(self, **kwargs: object) -> SimpleNamespace:
        self.calls.append(kwargs)
        content = self.contents[min(len(self.calls) - 1, len(self.contents) - 1)]
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
            usage=SimpleNamespace(prompt_tokens=12, completion_tokens=4),
        )


def make_session() -> LearnerSession:
    """Build one session whose latest learner message must appear once."""
    session = LearnerSession(
        learner_id="id",
        primary_language="Spanish",
        level=InstructionalLevel.A1,
        learning_goal="travel",
        personalized_focus=["question formation"],
        state=ConversationState(scenario_id="restaurant", level=InstructionalLevel.A1),
    )
    session.messages = [
        Message(role="tutor", content="Welcome"),
        Message(role="learner", content="A table please"),
    ]
    return session


def test_ollama_conversation_uses_native_history_and_plain_text() -> None:
    settings = Settings(conversation_provider="ollama")
    llm = LocalLLMClient(settings, load_taxonomy())
    fake = FakeOllamaClient(["Inside or outside?"])
    llm.ollama_conversation_client = fake  # type: ignore[assignment]

    result = llm.converse(make_session(), load_curriculum()["restaurant"])

    assert result.tutor_response == "Inside or outside?"
    assert len(fake.calls) == 1
    call = fake.calls[0]
    assert "format" not in call
    assert call["think"] is False
    assert [item["role"] for item in call["messages"]] == [  # type: ignore[index]
        "system",
        "assistant",
        "user",
    ]
    assert (
        sum(
            item["content"] == "A table please"
            for item in call["messages"]  # type: ignore[index]
        )
        == 1
    )


def test_groq_request_uses_supported_reasoning_controls() -> None:
    settings = Settings(groq_api_key="secret-test-key")
    llm = LocalLLMClient(settings, load_taxonomy())
    completions = FakeGroqCompletions(["Certainly. /end"])
    llm.groq_client = SimpleNamespace(  # type: ignore[assignment]
        chat=SimpleNamespace(completions=completions)
    )

    result = llm.converse(make_session(), load_curriculum()["restaurant"])

    assert result.requested_termination
    assert result.tutor_response == "Certainly."
    call = completions.calls[0]
    assert call["model"] == "openai/gpt-oss-120b"
    assert call["include_reasoning"] is False
    assert call["reasoning_effort"] == "low"
    assert call["stream"] is False
    assert "response_format" not in call
    assert "options" not in call


@pytest.mark.parametrize(
    ("raw", "spoken", "ended"),
    [
        ("Hello there.", "Hello there.", False),
        ("Goodbye!\n/end", "Goodbye!", True),
        ("Goodbye! /end", "Goodbye!", True),
        ("Goodbye!\n\n/end\n\n", "Goodbye!", True),
    ],
)
def test_conversation_response_parser(raw: str, spoken: str, ended: bool) -> None:
    result = parse_conversation_response(raw)
    assert result.tutor_response == spoken
    assert result.requested_termination is ended


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "/end",
        "Hello /end again",
        "Hello /end /end",
        "Hello/end",
        "Would you like anything else? /end",
    ],
)
def test_conversation_response_parser_rejects_invalid_output(raw: str) -> None:
    with pytest.raises(ConversationValidationError):
        parse_conversation_response(raw)


def test_invalid_conversation_output_retries_with_bound() -> None:
    settings = Settings(conversation_provider="ollama", conversation_retries=1)
    llm = LocalLLMClient(settings, load_taxonomy())
    fake = FakeOllamaClient(["/end", "Still invalid /end /end"])
    llm.ollama_conversation_client = fake  # type: ignore[assignment]

    with pytest.raises(InferenceError, match="after 2 attempts"):
        llm.converse(make_session(), load_curriculum()["restaurant"])
    assert len(fake.calls) == 2


def test_character_prompts_preserve_authored_personas_and_dynamic_guidance() -> None:
    curriculum = load_curriculum()
    for scenario in curriculum.values():
        prompt = character_system_prompt(scenario)
        assert scenario.tutor_role in prompt
        assert scenario.setting in prompt
        assert scenario.context["persona"]["biography"] in prompt

    llm = LocalLLMClient(Settings(conversation_provider="ollama"), load_taxonomy())
    system = llm._conversation_messages(make_session(), curriculum["restaurant"], None)[0][
        "content"
    ]
    assert "Proficiency level: A1" in system
    assert "question formation" in system
    assert "Learner turns: 0" in system
    assert curriculum["restaurant"].conclusion_guidance in system
    assert '"price": 12.5' in system


def test_pacing_guidance_thresholds() -> None:
    assert "Do not initiate a farewell" in pacing_guidance(
        turns=4, minimum=5, target=10, maximum=15
    )
    assert "Continue naturally" in pacing_guidance(turns=5, minimum=5, target=10, maximum=15)
    assert "natural opportunity" in pacing_guidance(turns=8, minimum=5, target=10, maximum=15)
    assert "natural conclusion" in pacing_guidance(turns=10, minimum=5, target=10, maximum=15)
    maximum = pacing_guidance(turns=15, minimum=5, target=10, maximum=15)
    assert "append /end" in maximum
    assert "Do not ask another question" in maximum


def test_provider_defaults_and_missing_groq_key() -> None:
    assert Settings(_env_file=None).conversation_model == "openai/gpt-oss-120b"
    assert Settings(_env_file=None, conversation_provider="ollama").conversation_model == "qwen3:8b"
    with pytest.raises(InferenceError, match="GROQ_API_KEY"):
        LocalLLMClient(Settings(_env_file=None), load_taxonomy()).converse(
            make_session(), load_curriculum()["restaurant"]
        )


def test_groq_key_loads_from_unprefixed_dotenv_without_plaintext_dump(tmp_path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("GROQ_API_KEY=dotenv-secret\n", encoding="utf-8")

    settings = Settings(_env_file=env_file)

    assert settings.groq_api_key is not None
    assert settings.groq_api_key.get_secret_value() == "dotenv-secret"
    assert "dotenv-secret" not in repr(settings)


def test_provider_aware_model_check_does_not_query_groq_model_through_ollama() -> None:
    settings = Settings(groq_api_key="secret-test-key")
    llm = LocalLLMClient(settings, load_taxonomy())
    llm.assessment_client = SimpleNamespace(
        list=lambda: SimpleNamespace(models=[SimpleNamespace(model="qwen3:8b")])
    )
    llm.groq_client = SimpleNamespace(  # type: ignore[assignment]
        models=SimpleNamespace(
            list=lambda: SimpleNamespace(data=[SimpleNamespace(id="openai/gpt-oss-120b")])
        )
    )

    status = llm.check_model()

    assert status["conversation_model"] == "openai/gpt-oss-120b"
    assert status["local_models"] == ["qwen3:8b"]


def test_ollama_model_check_requires_conversation_and_assessment_models() -> None:
    settings = Settings(conversation_provider="ollama", conversation_model="other-model")
    llm = LocalLLMClient(settings, load_taxonomy())
    llm.assessment_client = SimpleNamespace(
        list=lambda: SimpleNamespace(models=[SimpleNamespace(model="qwen3:8b")])
    )

    with pytest.raises(InferenceError, match="other-model"):
        llm.check_model()


def test_assessment_model_check_has_actionable_missing_model_error() -> None:
    llm = LocalLLMClient(Settings(), load_taxonomy())
    llm.assessment_client = SimpleNamespace(list=lambda: SimpleNamespace(models=[]))

    with pytest.raises(InferenceError, match=r"ollama pull qwen3:8b"):
        llm.check_assessment_model()


def test_assessment_schema_constrains_turns_and_skills() -> None:
    taxonomy = load_taxonomy()
    schema = LocalLLMClient(Settings(), taxonomy).assessment_schema([4, 5, 6])
    item = schema["$defs"]["GeneratedObservation"]
    assert item["properties"]["turn_id"]["enum"] == [4, 5, 6]
    assert set(item["properties"]["skill_id"]["enum"]) == set(taxonomy)
    assert "start" not in item["properties"]


def test_groq_assessment_uses_strict_schema_and_usage() -> None:
    settings = Settings(
        _env_file=None,
        assessment_provider="groq",
        assessment_model="openai/gpt-oss-120b",
        groq_api_key="test-key",
    )
    llm = LocalLLMClient(settings, load_taxonomy())
    completions = FakeGroqCompletions(['{"observations":[],"naturalness_suggestions":[]}'])
    llm.groq_client = SimpleNamespace(  # type: ignore[assignment]
        chat=SimpleNamespace(completions=completions)
    )
    session = make_session()
    turn = LearnerTurn(
        turn_id=1,
        learner_response="no im here to learn english",
        preceding_tutor_response="Are you here to practice Spanish too?",
    )

    batch = llm.assess_batch(session, load_curriculum()["restaurant"], [turn])

    call = completions.calls[0]
    assert call["model"] == "openai/gpt-oss-120b"
    assert call["response_format"]["type"] == "json_schema"  # type: ignore[index]
    assert call["response_format"]["json_schema"]["strict"] is True  # type: ignore[index]
    assert batch.prompt_tokens == 12
    assert batch.generated_tokens == 4


def test_cloud_model_check_does_not_contact_ollama() -> None:
    settings = Settings(
        _env_file=None,
        conversation_provider="groq",
        assessment_provider="groq",
        conversation_model="openai/gpt-oss-120b",
        assessment_model="openai/gpt-oss-120b",
        groq_api_key="test-key",
    )
    llm = LocalLLMClient(settings, load_taxonomy())
    llm.assessment_client = SimpleNamespace(
        list=lambda: pytest.fail("Cloud architecture must not contact Ollama")
    )
    llm.groq_client = SimpleNamespace(  # type: ignore[assignment]
        models=SimpleNamespace(
            list=lambda: SimpleNamespace(data=[SimpleNamespace(id="openai/gpt-oss-120b")])
        )
    )

    status = llm.check_model()

    assert status["assessment_provider"] == "groq"
    assert status["local_models"] == []
