"""Provider-aware conversation and post-session assessment boundaries."""

import json
import re
import time
from copy import deepcopy
from typing import Any

import httpx
import ollama
from groq import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    Groq,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
)
from pydantic import ValidationError

from lingua.assessment import validate_batch
from lingua.config import Settings
from lingua.models import (
    AssessmentBatchResult,
    ConversationOutput,
    GeneratedBatchAssessment,
    LearnerSession,
    LearnerTurn,
    ScenarioDefinition,
    SkillDefinition,
)
from lingua.observability import measured
from lingua.prompts import ASSESSMENT_SYSTEM_PROMPT, character_system_prompt, pacing_guidance


class InferenceError(RuntimeError):
    """Bounded provider inference or validation failure."""


class ConversationValidationError(ValueError):
    """Plain conversational output violates the control-marker protocol."""


def parse_conversation_response(content: str | None) -> ConversationOutput:
    """Parse spoken text and an optional exact trailing ``/end`` marker."""
    if not content or not content.strip():
        raise ConversationValidationError("conversation response is empty")
    normalized = content.rstrip()
    marker_matches = list(re.finditer(r"(?<!\S)/end(?!\S)", normalized))
    if len(marker_matches) > 1:
        raise ConversationValidationError("conversation response has duplicate /end markers")
    requested_termination = bool(marker_matches)
    if marker_matches:
        marker = marker_matches[0]
        if marker.end() != len(normalized):
            raise ConversationValidationError("/end must be the final token")
        spoken = normalized[: marker.start()].rstrip()
        if not spoken:
            raise ConversationValidationError("conversation response cannot contain only /end")
        if "?" in spoken:
            raise ConversationValidationError("final conversation response cannot ask a question")
    else:
        if "/end" in normalized:
            raise ConversationValidationError("conversation response has malformed /end marker")
        spoken = normalized
    return ConversationOutput(
        tutor_response=spoken,
        requested_termination=requested_termination,
    )


class LocalLLMClient:
    """Run provider-selected conversation and local assessment responsibilities."""

    def __init__(self, settings: Settings, taxonomy: dict[str, SkillDefinition]) -> None:
        """Create clients with separate timeouts."""
        self.settings = settings
        self.taxonomy = taxonomy
        self.ollama_conversation_client = ollama.Client(
            host=settings.ollama_host, timeout=settings.conversation_timeout_seconds
        )
        self.groq_client = (
            Groq(
                api_key=settings.groq_api_key.get_secret_value(),
                timeout=max(
                    settings.conversation_timeout_seconds,
                    settings.assessment_timeout_seconds,
                ),
                max_retries=0,
            )
            if settings.groq_api_key
            else None
        )
        self.assessment_client = ollama.Client(
            host=settings.ollama_host, timeout=settings.assessment_timeout_seconds
        )
        self.last_conversation_attempts = 0
        self.last_conversation_usage: list[dict[str, int | float | str | bool]] = []
        self.last_conversation_marker = False
        self.last_validation_failures = 0
        self.last_premature_termination_prevented = False
        self.last_conversation_messages: list[dict[str, str]] = []

    def converse(
        self,
        session: LearnerSession,
        scenario: ScenarioDefinition,
        corrective_guidance: str | None = None,
    ) -> ConversationOutput:
        """Generate one validated tutor response with bounded exceptional retries."""
        messages = self._conversation_messages(session, scenario, corrective_guidance)
        self.last_conversation_messages = [dict(message) for message in messages]
        self.last_conversation_usage = []
        self.last_validation_failures = 0
        last_error: Exception | None = None
        for attempt in range(self.settings.conversation_retries + 1):
            response: Any = None
            try:
                with measured("conversation", session.timings_ms):
                    response = self._conversation_request(messages)
                result = parse_conversation_response(self._conversation_content(response))
                self.last_conversation_attempts = attempt + 1
                self.last_conversation_marker = result.requested_termination
                self.last_conversation_usage.append(self._conversation_metadata(response))
                return result
            except ConversationValidationError as error:
                last_error = error
                self.last_validation_failures += 1
                self.last_conversation_usage.append(self._conversation_metadata(response))
                messages[0]["content"] += (
                    f"\n\nCorrection for this response: {error}. Return only valid spoken dialogue."
                )
            except ollama.ResponseError as error:
                if getattr(error, "status_code", None) == 404:
                    message = f"Ollama conversation model unavailable: {error}"
                    raise InferenceError(message) from error
                last_error = error
                self.last_conversation_usage.append(self._conversation_metadata(response))
            except (ConnectionError, httpx.HTTPError) as error:
                last_error = error
                self.last_conversation_usage.append(self._conversation_metadata(response))
            except (
                AuthenticationError,
                PermissionDeniedError,
                BadRequestError,
                NotFoundError,
            ) as error:
                raise InferenceError(self._provider_error(error)) from error
            except (APIConnectionError, APITimeoutError, RateLimitError, APIStatusError) as error:
                last_error = error
                self.last_conversation_usage.append(self._conversation_metadata(response))
        self.last_conversation_attempts = attempt + 1
        raise InferenceError(
            f"{self.settings.conversation_provider} conversation failed after "
            f"{attempt + 1} attempts: {self._provider_error(last_error)}"
        )

    def assess_batch(
        self, session: LearnerSession, scenario: ScenarioDefinition, turns: list[LearnerTurn]
    ) -> AssessmentBatchResult:
        """Assess one post-session batch and retain partial-session progress on failure."""
        prompt = self._assessment_prompt(scenario, turns)
        schema = self.assessment_schema([turn.turn_id for turn in turns])
        started = time.perf_counter()
        usage: list[dict[str, int | float]] = []
        last_error: Exception | None = None
        last_output = ""
        for attempt in range(self.settings.assessment_retries + 1):
            response: Any = None
            try:
                with measured("post_session_assessment", session.timings_ms):
                    response = self._assessment_request(prompt, schema)
                content = self._assessment_content(response)
                generated = GeneratedBatchAssessment.model_validate_json(content)
                last_output = content
                observations, rejected = validate_batch(generated, turns, self.taxonomy)
                usage.append(self._assessment_metadata(response))
                return AssessmentBatchResult(
                    turn_ids=[turn.turn_id for turn in turns],
                    observations=observations,
                    naturalness_suggestions=generated.naturalness_suggestions,
                    rejected_observations=rejected,
                    attempts=attempt + 1,
                    duration_ms=(time.perf_counter() - started) * 1000,
                    prompt_tokens=sum(int(item["prompt_tokens"]) for item in usage),
                    generated_tokens=sum(int(item["generated_tokens"]) for item in usage),
                    model_input=[
                        {"role": "system", "content": ASSESSMENT_SYSTEM_PROMPT},
                        {"role": "user", "content": prompt},
                    ],
                    structured_output=last_output,
                )
            except (
                ollama.ResponseError,
                ValidationError,
                ValueError,
                APIConnectionError,
                APITimeoutError,
                RateLimitError,
                APIStatusError,
            ) as error:
                last_error = error
                if response is not None:
                    last_output = str(self._assessment_content(response))
                usage.append(self._assessment_metadata(response))
                if isinstance(error, RateLimitError) and attempt < self.settings.assessment_retries:
                    time.sleep(min(2**attempt, 4))
                prompt += f"\nPrevious output invalid: {error}. Return only valid JSON."
        return AssessmentBatchResult(
            turn_ids=[turn.turn_id for turn in turns],
            observations=[],
            naturalness_suggestions=[],
            rejected_observations=[],
            attempts=attempt + 1,
            duration_ms=(time.perf_counter() - started) * 1000,
            prompt_tokens=sum(int(item["prompt_tokens"]) for item in usage),
            generated_tokens=sum(int(item["generated_tokens"]) for item in usage),
            model_input=[
                {"role": "system", "content": ASSESSMENT_SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            structured_output=last_output,
            failed=True,
            error=str(last_error),
        )

    def assessment_schema(self, turn_ids: list[int]) -> dict[str, Any]:
        """Constrain model output to actual turns and 12 current skills."""
        schema = GeneratedBatchAssessment.model_json_schema()
        observation = schema["$defs"]["GeneratedObservation"]
        observation["properties"]["turn_id"] = {"enum": turn_ids, "type": "integer"}
        observation["properties"]["skill_id"] = {"enum": list(self.taxonomy), "type": "string"}
        return schema

    def check_model(self) -> dict[str, object]:
        """Verify only providers and models required by selected architecture."""
        local_names: set[str] = set()
        local_required: set[str] = set()
        if self.settings.assessment_provider == "ollama":
            local_names = self.check_assessment_model()
            local_required.add(self.settings.assessment_model)
        if self.settings.conversation_provider == "ollama":
            local_required.add(self.settings.conversation_model)
            if self.settings.conversation_model not in local_names:
                raise InferenceError(
                    f"Ollama conversation model unavailable: {self.settings.conversation_model}. "
                    f"Run `ollama pull {self.settings.conversation_model}`."
                )
        groq_required = {
            model
            for provider, model in (
                (self.settings.conversation_provider, self.settings.conversation_model),
                (self.settings.assessment_provider, self.settings.assessment_model),
            )
            if provider == "groq"
        }
        if groq_required:
            client = self._require_groq_client()
            try:
                available_models = {model.id for model in client.models.list().data}

                missing = groq_required - available_models
                if missing:
                    raise InferenceError(f"Groq model unavailable: {', '.join(sorted(missing))}")
            except (
                AuthenticationError,
                PermissionDeniedError,
                BadRequestError,
                NotFoundError,
                APIStatusError,
            ) as error:
                raise InferenceError(self._provider_error(error)) from error
            except (APIConnectionError, APITimeoutError) as error:
                raise InferenceError(self._provider_error(error)) from error
        return {
            "conversation_provider": self.settings.conversation_provider,
            "conversation_model": self.settings.conversation_model,
            "assessment_provider": self.settings.assessment_provider,
            "assessment_model": self.settings.assessment_model,
            "local_models": sorted(local_required),
        }

    def check_assessment_model(self) -> set[str]:
        """Verify configured Ollama assessment model with actionable errors."""
        if self.settings.assessment_provider != "ollama":
            return set()
        try:
            local_names = {model.model for model in self.assessment_client.list().models}
        except (ConnectionError, httpx.HTTPError, ollama.ResponseError) as error:
            raise InferenceError(
                "Ollama assessment service is unavailable. Start Ollama and verify "
                "LINGUA_OLLAMA_HOST."
            ) from error
        if self.settings.assessment_model not in local_names:
            raise InferenceError(
                f"Ollama assessment model unavailable: {self.settings.assessment_model}. "
                f"Run `ollama pull {self.settings.assessment_model}`."
            )
        return local_names

    def _conversation_messages(
        self,
        session: LearnerSession,
        scenario: ScenarioDefinition,
        corrective_guidance: str | None,
    ) -> list[dict[str, str]]:
        """Build trusted guidance plus bounded native assistant/user history."""
        pacing = pacing_guidance(
            turns=len(session.state.learner_turns),
            minimum=self.settings.minimum_turns_for_natural_conclusion,
            target=self.settings.target_learner_turns,
            maximum=self.settings.maximum_learner_turns,
        )
        focus = (
            "Create natural opportunities for these learner priorities without turning the "
            f"conversation into a grammar exercise: {', '.join(session.personalized_focus)}."
            if session.personalized_focus
            else "No personalized skill priority is available."
        )
        dynamic = (
            f"\n# Current session guidance\n\n"
            f"Proficiency level: {session.level.value}\n"
            f"Level guidance: {scenario.level_guidance[session.level]}\n"
            f"Personalized skill priorities: {focus}\n"
            f"Learner turns: {len(session.state.learner_turns)}\n"
            f"Pacing: {pacing}\n"
            f"Conclusion guidance: {scenario.conclusion_guidance}\n"
        )
        if corrective_guidance:
            dynamic += f"Current-turn correction: {corrective_guidance}\n"
        system = character_system_prompt(scenario) + dynamic
        role_map = {"tutor": "assistant", "learner": "user"}
        history = [
            {"role": role_map[message.role], "content": message.content}
            for message in session.messages
        ]
        return [{"role": "system", "content": system}, *history]

    def _conversation_request(self, messages: list[dict[str, str]]) -> Any:
        """Call selected provider without silently falling back."""
        if self.settings.conversation_provider == "groq":
            client = self._require_groq_client()
            return client.chat.completions.create(
                model=self.settings.conversation_model,
                messages=messages,  # type: ignore[arg-type]
                temperature=self.settings.conversation_temperature,
                reasoning_effort=self.settings.conversation_reasoning_effort,
                include_reasoning=False,
                stream=False,
            )
        return self.ollama_conversation_client.chat(
            model=self.settings.conversation_model,
            messages=messages,
            think=self.settings.conversation_thinking,
            options={
                "temperature": self.settings.conversation_temperature,
                "num_ctx": self.settings.conversation_context_length,
            },
        )

    def _require_groq_client(self) -> Groq:
        if self.groq_client is None:
            raise InferenceError(
                "GROQ_API_KEY is required by selected AI architecture. Add it to .env, then retry."
            )
        return self.groq_client

    def _assessment_request(self, prompt: str, schema: dict[str, Any]) -> Any:
        """Call selected assessment provider with identical schema and no fallback."""
        messages = [
            {"role": "system", "content": ASSESSMENT_SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ]
        if self.settings.assessment_provider == "groq":
            strict_schema = self._groq_strict_schema(schema)
            return self._require_groq_client().chat.completions.create(
                model=self.settings.assessment_model,
                messages=messages,  # type: ignore[arg-type]
                temperature=self.settings.assessment_temperature,
                reasoning_effort=self.settings.conversation_reasoning_effort,
                include_reasoning=False,
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": "linguistic_assessment",
                        "schema": strict_schema,
                        "strict": True,
                    },
                },
                stream=False,
            )
        return self.assessment_client.chat(
            model=self.settings.assessment_model,
            messages=messages,
            format=schema,
            think=self.settings.assessment_thinking,
            options={
                "temperature": self.settings.assessment_temperature,
                "num_ctx": self.settings.assessment_context_length,
            },
        )

    @staticmethod
    def _groq_strict_schema(schema: dict[str, Any]) -> dict[str, Any]:
        """Make every object property required for Groq strict structured output."""
        strict = deepcopy(schema)

        def normalize(node: Any) -> None:
            if isinstance(node, dict):
                properties = node.get("properties")
                if isinstance(properties, dict):
                    node["required"] = list(properties)
                    node["additionalProperties"] = False
                for value in node.values():
                    normalize(value)
            elif isinstance(node, list):
                for value in node:
                    normalize(value)

        normalize(strict)
        return strict

    def _assessment_content(self, response: Any) -> str:
        if self.settings.assessment_provider == "groq":
            return response.choices[0].message.content or ""
        return response.message.content

    def _assessment_metadata(self, response: Any) -> dict[str, int | float]:
        if self.settings.assessment_provider == "groq":
            usage = getattr(response, "usage", None)
            return {
                "prompt_tokens": getattr(usage, "prompt_tokens", 0) or 0,
                "generated_tokens": getattr(usage, "completion_tokens", 0) or 0,
                "elapsed_ms": 0.0,
            }
        return self._metadata(response)

    def _conversation_content(self, response: Any) -> str | None:
        if self.settings.conversation_provider == "groq":
            return response.choices[0].message.content
        return response.message.content

    def _conversation_metadata(self, response: Any) -> dict[str, int | float | str | bool]:
        metadata: dict[str, int | float | str | bool] = {
            "provider": self.settings.conversation_provider,
            "model": self.settings.conversation_model,
            "prompt_tokens": 0,
            "generated_tokens": 0,
            "provider_inference_ms": 0.0,
        }
        if response is None:
            return metadata
        if self.settings.conversation_provider == "groq":
            usage = getattr(response, "usage", None)
            if usage:
                metadata["prompt_tokens"] = getattr(usage, "prompt_tokens", 0) or 0
                metadata["generated_tokens"] = getattr(usage, "completion_tokens", 0) or 0
            return metadata
        metadata.update(self._metadata(response))
        return metadata

    @staticmethod
    def _provider_error(error: Exception | None) -> str:
        if error is None:
            return "unknown provider error"
        if isinstance(error, AuthenticationError):
            return "Groq authentication failed; verify GROQ_API_KEY"
        if isinstance(error, RateLimitError):
            return "Groq rate limit exceeded"
        if isinstance(error, APITimeoutError):
            return "Groq request timed out"
        if isinstance(error, APIConnectionError):
            return "Groq service could not be reached"
        return str(error)

    def _assessment_prompt(self, scenario: ScenarioDefinition, turns: list[LearnerTurn]) -> str:
        skills = [skill.model_dump() for skill in self.taxonomy.values()]
        return (
            f"Scenario: {scenario.title}. Target skills: {scenario.target_skills}\n"
            f"Taxonomy: {json.dumps(skills)}\nTurns: "
            f"{json.dumps([turn.model_dump(mode='json') for turn in turns])}"
        )

    @staticmethod
    def _metadata(response: Any) -> dict[str, int | float]:
        if response is None:
            return {"prompt_tokens": 0, "generated_tokens": 0, "elapsed_ms": 0.0}
        duration = getattr(response, "total_duration", 0) or 0
        return {
            "prompt_tokens": getattr(response, "prompt_eval_count", 0) or 0,
            "generated_tokens": getattr(response, "eval_count", 0) or 0,
            "elapsed_ms": duration / 1_000_000,
        }
