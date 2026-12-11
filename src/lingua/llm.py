"""Shared Ollama boundary for structured assessment and tutor dialogue."""

import json
from typing import Any

import ollama
from pydantic import ValidationError

from lingua.assessment import AssessmentValidationError, validate_assessment
from lingua.config import Settings
from lingua.models import (
    Assessment,
    ControllerDecision,
    ExerciseDefinition,
    GeneratedAssessment,
    LearnerSession,
    SkillDefinition,
)
from lingua.observability import log_event, measured
from lingua.prompts import ASSESSMENT_SYSTEM_PROMPT, DIALOGUE_SYSTEM_PROMPT


class InferenceError(RuntimeError):
    """Recoverable local inference or structured-output failure."""


class LocalLLMClient:
    """Use one configured local model for assessment and dialogue."""

    def __init__(self, settings: Settings, taxonomy: dict[str, SkillDefinition]) -> None:
        """Create an Ollama client with configured host and timeout."""
        self.settings = settings
        self.taxonomy = taxonomy
        self.last_assessment_attempts = 0
        self.last_rejected_observations: tuple[str, ...] = ()
        self.last_assessment_usage: list[dict[str, int | float | None]] = []
        self.last_dialogue_usage: dict[str, int | float | None] = {}
        self.client = ollama.Client(
            host=settings.ollama_host,
            timeout=settings.request_timeout_seconds,
        )

    def assess(
        self,
        session: LearnerSession,
        exercise: ExerciseDefinition,
        learner_text: str,
    ) -> Assessment:
        """Assess one response with bounded structured-output retries."""
        assistance = session.state.assistance_for_next_response
        user_prompt = self._assessment_user_prompt(session, exercise, learner_text, assistance)
        schema = self.assessment_schema()
        last_error: Exception | None = None
        self.last_assessment_usage = []
        self.last_rejected_observations = ()
        for attempt in range(self.settings.structured_retries + 1):
            self.last_assessment_attempts = attempt + 1
            response: Any = None
            try:
                with measured("assessment", session.timings_ms):
                    response = self.client.chat(
                        model=self.settings.model,
                        messages=[
                            {"role": "system", "content": ASSESSMENT_SYSTEM_PROMPT},
                            {"role": "user", "content": user_prompt},
                        ],
                        format=schema,
                        think=False,
                        options={
                            "temperature": self.settings.assessment_temperature,
                            "num_ctx": self.settings.context_length,
                        },
                    )
                generated = GeneratedAssessment.model_validate_json(response.message.content)
                result = validate_assessment(generated, learner_text, self.taxonomy, assistance)
                self.last_rejected_observations = result.rejected_observations
                self.last_assessment_usage.append(self._response_metadata(response))
                self._log_response_metadata("assessment", response, attempt)
                return result.assessment
            except (
                ollama.ResponseError,
                ValidationError,
                AssessmentValidationError,
                ValueError,
            ) as error:
                last_error = error
                log_event(
                    "assessment_retry",
                    model=self.settings.model,
                    attempt=attempt + 1,
                    error=str(error),
                )
                self.last_assessment_usage.append(self._response_metadata(response))
                user_prompt += (
                    "\nYour previous output failed validation. Return only schema-valid JSON. "
                    f"Validation error: {error}"
                )
        raise InferenceError(
            f"assessment failed after {self.settings.structured_retries + 1} attempts: {last_error}"
        )

    def generate_dialogue(
        self,
        session: LearnerSession,
        exercise: ExerciseDefinition,
        decision: ControllerDecision,
    ) -> str:
        """Generate a concise tutor response constrained by controller decision."""
        stage_index = min(session.state.stage_index, len(exercise.stages) - 1)
        stage = exercise.stages[stage_index]
        history = session.messages[-self.settings.maximum_history_messages :]
        next_follow_ups = stage.follow_ups
        user_prompt = (
            f"Scenario: {exercise.scenario}\nTutor role: {exercise.tutor_role}\n"
            f"Level: {session.level.value}\nDifficulty: {decision.difficulty.value}\n"
            f"Level guidance: {exercise.level_guidance[session.level]}\n"
            f"Current objective: {stage.objective}\nRequired action: {decision.action.value}\n"
            f"Curriculum follow-ups: {json.dumps(next_follow_ups)}\n"
            f"Completion condition: {exercise.completion_condition}\n"
            f"Assistance instruction: {decision.assistance_instruction or 'none'}\n"
            f"Recent messages: {json.dumps([message.model_dump() for message in history])}"
        )
        try:
            with measured("dialogue_generation", session.timings_ms):
                response = self.client.chat(
                    model=self.settings.model,
                    messages=[
                        {"role": "system", "content": DIALOGUE_SYSTEM_PROMPT},
                        {"role": "user", "content": user_prompt},
                    ],
                    think=False,
                    options={
                        "temperature": self.settings.dialogue_temperature,
                        "num_ctx": self.settings.context_length,
                    },
                )
            content = response.message.content.strip()
            if not content:
                raise InferenceError("dialogue model returned empty text")
            self._log_response_metadata("dialogue", response, 0)
            self.last_dialogue_usage = self._response_metadata(response)
            return content
        except ollama.ResponseError as error:
            raise InferenceError(f"dialogue generation failed: {error}") from error

    def check_model(self) -> dict[str, Any]:
        """Verify service and configured model availability."""
        listed = self.client.list()
        names = {model.model for model in listed.models}
        if self.settings.model not in names:
            raise InferenceError(
                f"model {self.settings.model!r} is unavailable; installed models: {sorted(names)}"
            )
        return {"model": self.settings.model, "available_models": sorted(names)}

    def assessment_schema(self) -> dict[str, Any]:
        """Return model schema with skill identifiers constrained by taxonomy."""
        schema = GeneratedAssessment.model_json_schema()
        observation_schema = schema["$defs"]["GeneratedSkillObservation"]
        observation_schema["properties"]["skill_id"] = {
            "enum": list(self.taxonomy),
            "title": "Skill Id",
            "type": "string",
        }
        return schema

    def _assessment_user_prompt(
        self,
        session: LearnerSession,
        exercise: ExerciseDefinition,
        learner_text: str,
        assistance: bool,
    ) -> str:
        stage = exercise.stages[session.state.stage_index]
        history = session.messages[-self.settings.maximum_history_messages :]
        compact_skills = [
            {
                "skill_id": skill.skill_id,
                "description": skill.description,
                "guidance": skill.assessment_guidance,
            }
            for skill in self.taxonomy.values()
        ]
        return (
            f"Level: {session.level.value}\nScenario: {exercise.scenario}\n"
            f"Stage objective: {stage.objective}\n"
            f"Completion conditions: {stage.completion_conditions}\n"
            f"Target skills: {json.dumps(exercise.target_skills)}\n"
            f"Assistance was provided before this answer: {assistance}\n"
            f"All assessable skills: {json.dumps(compact_skills)}\n"
            f"Recent context: {json.dumps([message.model_dump() for message in history])}\n"
            f"Learner response: {json.dumps(learner_text)}"
        )

    @staticmethod
    def _log_response_metadata(component: str, response: Any, retry: int) -> None:
        log_event(
            "llm_response",
            component=component,
            model=getattr(response, "model", None),
            retry=retry,
            prompt_eval_count=getattr(response, "prompt_eval_count", None),
            eval_count=getattr(response, "eval_count", None),
            total_duration_ns=getattr(response, "total_duration", None),
        )

    @staticmethod
    def _response_metadata(response: Any) -> dict[str, int | float | None]:
        """Extract sanitized token and timing counters from one Ollama response."""
        if response is None:
            return {"prompt_tokens": None, "generated_tokens": None, "elapsed_ms": None}
        duration = getattr(response, "total_duration", None)
        return {
            "prompt_tokens": getattr(response, "prompt_eval_count", None),
            "generated_tokens": getattr(response, "eval_count", None),
            "elapsed_ms": duration / 1_000_000 if duration is not None else None,
        }
