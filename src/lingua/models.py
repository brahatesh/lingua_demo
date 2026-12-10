"""Shared validated data models for curriculum, assessment, and sessions."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    """Base model that rejects unknown structured-output fields."""

    model_config = ConfigDict(extra="forbid")


class InstructionalLevel(StrEnum):
    """Supported instructional levels inspired by CEFR."""

    A1 = "A1"
    A2 = "A2"
    B1 = "B1"


class Difficulty(StrEnum):
    """Temporary difficulty relative to selected instructional level."""

    REDUCED = "reduced"
    STANDARD = "standard"
    INCREASED = "increased"


class ObjectiveStatus(StrEnum):
    """Assessment of current communication objective."""

    COMPLETE = "complete"
    PARTIAL = "partial"
    NOT_DEMONSTRATED = "not_demonstrated"
    UNCERTAIN = "uncertain"


class CommunicationClarity(StrEnum):
    """How readily the learner response can be understood."""

    CLEAR = "clear"
    UNDERSTANDABLE = "understandable"
    UNCLEAR = "unclear"


class ResponseRelevance(StrEnum):
    """Relationship of learner response to the scenario."""

    ON_TOPIC = "on_topic"
    PARTLY_ON_TOPIC = "partly_on_topic"
    OFF_TOPIC = "off_topic"


class ObservationOutcome(StrEnum):
    """Supported skill observation outcomes."""

    CORRECT = "correct"
    INCORRECT = "incorrect"
    CORRECT_WITH_ASSISTANCE = "correct_with_assistance"
    UNCERTAIN = "uncertain"


class ConversationAction(StrEnum):
    """Bounded actions available to the conversation controller."""

    ADVANCE = "advance"
    REQUEST_INFORMATION = "request_information"
    REPHRASE = "rephrase"
    PROVIDE_HINT = "provide_hint"
    RETRY = "retry"
    CHALLENGE = "challenge"
    REDIRECT = "redirect"
    COMPLETE = "complete"


class SkillDefinition(StrictModel):
    """One stable language skill in the taxonomy."""

    skill_id: str
    name: str
    parent_category: str
    description: str
    assessment_guidance: str
    correct_examples: list[str] = Field(default_factory=list)
    incorrect_examples: list[str] = Field(default_factory=list)


class SkillObservation(StrictModel):
    """Grounded observation of one skill opportunity."""

    skill_id: str
    outcome: ObservationOutcome
    evidence: str = Field(min_length=1)
    correction: str | None = None
    explanation: str | None = None
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_correction(self) -> SkillObservation:
        """Require corrections for errors and prohibit them for correct evidence."""
        if self.outcome == ObservationOutcome.INCORRECT and not self.correction:
            raise ValueError("incorrect observations require a correction")
        if (
            self.outcome
            in {
                ObservationOutcome.CORRECT,
                ObservationOutcome.CORRECT_WITH_ASSISTANCE,
            }
            and self.correction
        ):
            raise ValueError("correct observations cannot include a correction")
        return self


class Assessment(StrictModel):
    """Structured model assessment before deterministic validation."""

    objective_status: ObjectiveStatus
    communication_clarity: CommunicationClarity
    response_relevance: ResponseRelevance
    assistance_required: bool
    skill_observations: list[SkillObservation]
    suggested_action: ConversationAction


class StageDefinition(StrictModel):
    """One ordered curriculum stage."""

    stage_id: str
    objective: str
    completion_conditions: list[str]
    follow_ups: list[str]
    assistance: list[str]
    maximum_retries: int = Field(ge=0, le=5)


class ExerciseDefinition(StrictModel):
    """Validated conversational exercise."""

    exercise_id: str
    title: str
    description: str
    scenario: str
    tutor_role: str
    levels: set[InstructionalLevel]
    learning_objectives: list[str]
    target_skills: list[str]
    vocabulary: list[str]
    stages: Annotated[list[StageDefinition], Field(min_length=4, max_length=6)]
    level_guidance: dict[InstructionalLevel, str]
    completion_condition: str


class Message(StrictModel):
    """One tutor or learner message."""

    role: str
    content: str


class ConversationState(StrictModel):
    """Controller-owned mutable conversation state."""

    exercise_id: str
    level: InstructionalLevel
    stage_index: int = Field(default=0, ge=0)
    difficulty: Difficulty = Difficulty.STANDARD
    attempts: int = 0
    total_turns: int = 0
    completed_objectives: list[str] = Field(default_factory=list)
    uncompleted_objectives: list[str] = Field(default_factory=list)
    assistance_history: list[str] = Field(default_factory=list)
    recent_successes: list[bool] = Field(default_factory=list)
    completed: bool = False
    terminated_by_learner: bool = False


class LearnerSession(StrictModel):
    """Serializable in-memory Phase 1 learner session."""

    learner_id: str
    primary_language: str
    level: InstructionalLevel
    learning_goal: str
    state: ConversationState
    messages: list[Message] = Field(default_factory=list)
    observations: list[SkillObservation] = Field(default_factory=list)
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    timings_ms: dict[str, list[float]] = Field(default_factory=dict)


class ControllerDecision(StrictModel):
    """Validated deterministic state transition result."""

    action: ConversationAction
    stage_before: int
    stage_after: int
    difficulty: Difficulty
    assistance_instruction: str | None = None
    reason: str


class SessionResult(StrictModel):
    """End-of-conversation result without persistent mastery scoring."""

    exercise_id: str
    level: InstructionalLevel
    completed: bool
    terminated_by_learner: bool
    completed_objectives: list[str]
    uncompleted_objectives: list[str]
    learner_turns: int
    observations: list[SkillObservation]
    outcome_counts: dict[ObservationOutcome, int]
    representative_corrections: list[str]
    assistance_count: int
    timings_ms: dict[str, list[float]]
