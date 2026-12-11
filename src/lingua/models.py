"""Validated models for scenarios, conversations, and linguistic assessment."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    """Reject unknown fields at every structured boundary."""

    model_config = ConfigDict(extra="forbid")


class InstructionalLevel(StrEnum):
    """Supported instructional levels."""

    A1 = "A1"
    A2 = "A2"
    B1 = "B1"


class ObservationOutcome(StrEnum):
    """Supported linguistic observation outcomes."""

    CORRECT = "correct"
    INCORRECT = "incorrect"
    CORRECT_WITH_ASSISTANCE = "correct_with_assistance"
    UNCERTAIN = "uncertain"


class TerminationReason(StrEnum):
    """Deterministic session termination reasons."""

    LEARNER_REQUEST = "learner_request"
    NATURAL_CONCLUSION = "natural_conclusion"
    MAXIMUM_TURNS = "maximum_turns"
    OFF_TOPIC_LIMIT = "off_topic_limit"


class SkillDefinition(StrictModel):
    """One broad linguistic assessment category."""

    skill_id: str
    name: str
    description: str
    assessment_guidance: str


class ScenarioDefinition(StrictModel):
    """Validated conversational environment and educational guidance."""

    scenario_id: str
    title: str
    description: str
    setting: str
    tutor_role: str
    learner_role: str
    context: dict[str, object]
    milestones: list[str] = Field(min_length=3)
    educational_objectives: list[str]
    target_skills: list[str]
    vocabulary: list[str] = Field(default_factory=list)
    level_guidance: dict[InstructionalLevel, str]
    opening_dialogue: str
    conclusion_guidance: str
    boundaries: list[str]


class Message(StrictModel):
    """One visible conversation message."""

    role: str
    content: str


class LearnerTurn(StrictModel):
    """Learner message plus preceding tutor context for later assessment."""

    turn_id: int = Field(ge=1)
    learner_response: str = Field(min_length=1)
    preceding_tutor_response: str = Field(min_length=1)


class ConversationOutput(StrictModel):
    """Minimal real-time structured tutor output."""

    on_topic: bool
    conversation_complete: bool
    tutor_response: str = Field(min_length=1)


class GeneratedObservation(StrictModel):
    """LLM observation before deterministic grounding."""

    turn_id: int
    skill_id: str
    outcome: ObservationOutcome
    evidence: str = Field(min_length=1)
    correction: str | None = None

    @model_validator(mode="after")
    def validate_correction(self) -> GeneratedObservation:
        """Require corrections only for genuine errors."""
        if self.outcome == ObservationOutcome.INCORRECT and not self.correction:
            raise ValueError("incorrect observations require a correction")
        if self.outcome != ObservationOutcome.INCORRECT and self.correction:
            raise ValueError("only incorrect observations may include a correction")
        return self


class GeneratedBatchAssessment(StrictModel):
    """Structured output for one learner-turn batch."""

    observations: list[GeneratedObservation]
    naturalness_suggestions: list[str] = Field(default_factory=list)


class SkillObservation(GeneratedObservation):
    """Grounded observation with Python-derived offsets."""

    start: int = Field(ge=0)
    end: int = Field(ge=0)


class AssessmentBatchResult(StrictModel):
    """Validated result and diagnostics for one assessment batch."""

    turn_ids: list[int]
    observations: list[SkillObservation]
    naturalness_suggestions: list[str]
    rejected_observations: list[str]
    attempts: int = Field(ge=1)
    duration_ms: float = Field(ge=0)
    prompt_tokens: int = Field(ge=0)
    generated_tokens: int = Field(ge=0)
    failed: bool = False
    error: str | None = None


class ConversationState(StrictModel):
    """Small deterministic session state."""

    scenario_id: str
    level: InstructionalLevel
    learner_turns: list[LearnerTurn] = Field(default_factory=list)
    consecutive_off_topic: int = Field(default=0, ge=0)
    completed: bool = False
    termination_reason: TerminationReason | None = None
    post_session_assessed: bool = False


class LearnerSession(StrictModel):
    """Serializable in-memory Phase 1 learner session."""

    learner_id: str
    primary_language: str
    level: InstructionalLevel
    learning_goal: str
    state: ConversationState
    messages: list[Message] = Field(default_factory=list)
    observations: list[SkillObservation] = Field(default_factory=list)
    naturalness_suggestions: list[str] = Field(default_factory=list)
    assessment_batches: list[AssessmentBatchResult] = Field(default_factory=list)
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    ended_at: datetime | None = None
    timings_ms: dict[str, list[float]] = Field(default_factory=dict)


class SessionResult(StrictModel):
    """Learner-facing summary without persistence or mastery scoring."""

    scenario_id: str
    level: InstructionalLevel
    learner_turns: int
    conversation_duration_ms: float
    termination_reason: TerminationReason
    observations: list[SkillObservation]
    outcome_counts: dict[ObservationOutcome, int]
    representative_corrections: list[str]
    naturalness_suggestions: list[str]
    assessed_turn_ids: list[int]
    unassessed_turn_ids: list[int]
    assessment_complete: bool
    assessment_duration_ms: float
