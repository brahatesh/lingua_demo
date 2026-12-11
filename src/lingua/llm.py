"""Ollama boundary for one-call conversation and post-session assessment."""

import json
import time
from typing import Any

import ollama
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
    """Bounded local inference or validation failure."""


class LocalLLMClient:
    """Run independent local conversation and assessment responsibilities."""

    def __init__(self, settings: Settings, taxonomy: dict[str, SkillDefinition]) -> None:
        """Create clients with separate timeouts."""
        self.settings = settings
        self.taxonomy = taxonomy
        self.conversation_client = ollama.Client(
            host=settings.ollama_host, timeout=settings.conversation_timeout_seconds
        )
        self.assessment_client = ollama.Client(
            host=settings.ollama_host, timeout=settings.assessment_timeout_seconds
        )
        self.last_conversation_attempts = 0
        self.last_conversation_usage: list[dict[str, int | float]] = []

    def converse(self, session: LearnerSession, scenario: ScenarioDefinition) -> ConversationOutput:
        """Generate one validated tutor response with bounded exceptional retries."""
        prompt = self._conversation_prompt(session, scenario)
        self.last_conversation_usage = []
        last_error: Exception | None = None
        for attempt in range(self.settings.conversation_retries + 1):
            response: Any = None
            try:
                with measured("conversation", session.timings_ms):
                    response = self.conversation_client.chat(
                        model=self.settings.conversation_model,
                        messages=[
                            {"role": "system", "content": character_system_prompt(scenario)},
                            {"role": "user", "content": prompt},
                        ],
                        format=ConversationOutput.model_json_schema(),
                        think=self.settings.conversation_thinking,
                        options={
                            "temperature": self.settings.conversation_temperature,
                            "num_ctx": self.settings.conversation_context_length,
                        },
                    )
                result = ConversationOutput.model_validate_json(response.message.content)
                self.last_conversation_attempts = attempt + 1
                self.last_conversation_usage.append(self._metadata(response))
                return result
            except (ollama.ResponseError, ValidationError, ValueError) as error:
                last_error = error
                self.last_conversation_usage.append(self._metadata(response))
                prompt += f"\nPrevious output invalid: {error}. Return only valid JSON."
        raise InferenceError(f"conversation failed after {attempt + 1} attempts: {last_error}")

    def assess_batch(
        self, session: LearnerSession, scenario: ScenarioDefinition, turns: list[LearnerTurn]
    ) -> AssessmentBatchResult:
        """Assess one post-session batch and retain partial-session progress on failure."""
        prompt = self._assessment_prompt(scenario, turns)
        schema = self.assessment_schema([turn.turn_id for turn in turns])
        started = time.perf_counter()
        usage: list[dict[str, int | float]] = []
        last_error: Exception | None = None
        for attempt in range(self.settings.assessment_retries + 1):
            response: Any = None
            try:
                with measured("post_session_assessment", session.timings_ms):
                    response = self.assessment_client.chat(
                        model=self.settings.assessment_model,
                        messages=[
                            {"role": "system", "content": ASSESSMENT_SYSTEM_PROMPT},
                            {"role": "user", "content": prompt},
                        ],
                        format=schema,
                        think=self.settings.assessment_thinking,
                        options={
                            "temperature": self.settings.assessment_temperature,
                            "num_ctx": self.settings.assessment_context_length,
                        },
                    )
                generated = GeneratedBatchAssessment.model_validate_json(response.message.content)
                observations, rejected = validate_batch(generated, turns, self.taxonomy)
                usage.append(self._metadata(response))
                return AssessmentBatchResult(
                    turn_ids=[turn.turn_id for turn in turns],
                    observations=observations,
                    naturalness_suggestions=generated.naturalness_suggestions,
                    rejected_observations=rejected,
                    attempts=attempt + 1,
                    duration_ms=(time.perf_counter() - started) * 1000,
                    prompt_tokens=sum(int(item["prompt_tokens"]) for item in usage),
                    generated_tokens=sum(int(item["generated_tokens"]) for item in usage),
                )
            except (ollama.ResponseError, ValidationError, ValueError) as error:
                last_error = error
                usage.append(self._metadata(response))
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
        """Verify both configured model identifiers are available."""
        names = {model.model for model in self.conversation_client.list().models}
        required = {self.settings.conversation_model, self.settings.assessment_model}
        if missing := required - names:
            raise InferenceError(f"models unavailable: {sorted(missing)}")
        return {"models": sorted(required), "available_models": sorted(names)}

    def _conversation_prompt(self, session: LearnerSession, scenario: ScenarioDefinition) -> str:
        # Sessions are capped at 15 learner turns, so full history safely preserves learner facts.
        history = session.messages
        pacing = pacing_guidance(
            turns=len(session.state.learner_turns),
            minimum=self.settings.minimum_turns_for_natural_conclusion,
            target=self.settings.target_learner_turns,
            maximum=self.settings.maximum_learner_turns,
        )
        focus = (
            "Create natural opportunities for these learner priorities without turning the "
            f"conversation into a grammar exercise: {session.personalized_focus}."
            if session.personalized_focus
            else "No established learner weakness; use scenario targets for exploratory practice."
        )
        return (
            f"Scenario: {json.dumps(scenario.model_dump(mode='json'))}\n"
            f"Level: {session.level.value}\n"
            f"Level guidance: {scenario.level_guidance[session.level]}\n"
            f"Learning goal: {session.learning_goal}\n"
            f"Personalized guidance: {focus}\n"
            f"Learner turns: {len(session.state.learner_turns)}\n"
            f"Pacing: {pacing}\n"
            f"Ordinary minimum: {self.settings.minimum_turns_for_natural_conclusion}; target: "
            f"{self.settings.target_learner_turns}; maximum: "
            f"{self.settings.maximum_learner_turns}. Never reveal these values.\nRecent history: "
            f"{json.dumps([message.model_dump() for message in history])}"
        )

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
