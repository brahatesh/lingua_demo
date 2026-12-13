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


class LearningGoal(StrEnum):
    """Supported learner goals."""

    EVERYDAY_COMMUNICATION = "everyday_communication"
    TRAVEL = "travel"
    PROFESSIONAL_COMMUNICATION = "professional_communication"
    ACADEMIC_ENGLISH = "academic_english"
    SOCIAL_CONVERSATIONS = "social_conversations"


class ActivityType(StrEnum):
    """Available fictional structured lesson activity types."""

    FILL_IN_THE_BLANK = "fill_in_the_blank"
    SPEAKING = "speaking"
    TRANSLATION = "translation"


class InputModality(StrEnum):
    """Supported learner input sources."""

    TEXT = "text"
    VOICE = "voice"


class MasteryClassification(StrEnum):
    """Evidence-aware mastery labels."""

    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    NEEDS_IMPROVEMENT = "needs_improvement"
    DEVELOPING = "developing"
    PROFICIENT = "proficient"


class RecommendationClass(StrEnum):
    """Reason a lesson enters recommendations."""

    REMEDIATION = "remediation"
    REINFORCEMENT = "reinforcement"
    EXPLORATION = "exploration"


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
    closing_dialogue: str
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
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    input_modality: InputModality = InputModality.TEXT


class ConversationOutput(StrictModel):
    """Validated internal representation of plain conversational text."""

    tutor_response: str = Field(min_length=1)
    requested_termination: bool = False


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


class TranscriptCorrection(StrictModel):
    """One confirmed incorrect span prepared for safe transcript rendering."""

    turn_id: int = Field(ge=1)
    skill_id: str
    skill_name: str
    evidence: str = Field(min_length=1)
    correction: str = Field(min_length=1)
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    replacement_start: int | None = Field(default=None, ge=0)
    replacement_end: int | None = Field(default=None, ge=0)


class TranscriptTurnFeedback(StrictModel):
    """Validated corrections and optional deterministic rewrite for one learner turn."""

    turn_id: int = Field(ge=1)
    original_response: str = Field(min_length=1)
    input_modality: InputModality
    corrections: list[TranscriptCorrection] = Field(min_length=1)
    suggested_response: str | None = None


class LearnerProfile(StrictModel):
    """Persistent learner preferences."""

    learner_id: str
    display_name: str = Field(min_length=1)
    primary_language: str = Field(min_length=1)
    level: InstructionalLevel
    primary_goal: LearningGoal | None = None
    secondary_goals: list[LearningGoal] = Field(default_factory=list)
    created_at: datetime
    last_activity_at: datetime

    @model_validator(mode="after")
    def validate_goals(self) -> LearnerProfile:
        """Reject duplicated primary or secondary goals."""
        goals = [goal for goal in [self.primary_goal, *self.secondary_goals] if goal]
        if len(goals) != len(set(goals)):
            raise ValueError("learning goals must be unique")
        return self


class LessonDefinition(StrictModel):
    """Validated metadata for one fictional structured lesson."""

    lesson_id: str
    title: str
    description: str
    levels: list[InstructionalLevel] = Field(min_length=1)
    target_skills: dict[str, float]
    activity_types: list[ActivityType] = Field(min_length=1)
    duration_minutes: int = Field(gt=0)
    prerequisite_lessons: list[str] = Field(default_factory=list)
    translation_languages: list[str] = Field(default_factory=list)
    remedial_for_higher_levels: bool = False


class MasteryEvent(StrictModel):
    """One conservative independent event per learner turn and skill."""

    session_id: str
    turn_id: int
    skill_id: str
    outcome: ObservationOutcome
    observed_at: datetime


class SkillProfile(StrictModel):
    """Calculated evidence, mastery, recency, and priority for one skill."""

    skill_id: str
    name: str
    correct_events: int
    incorrect_events: int
    assisted_observations: int
    uncertain_observations: int
    eligible_events: int
    mastery: float | None
    classification: MasteryClassification
    weakness: float | None
    practice_need: float
    goal_relevance: float | None
    priority_score: float
    priority_components: dict[str, float]
    last_meaningful_practice_at: datetime | None
    representative_evidence: list[str]
    excluded_observations: int


class LessonRecommendation(StrictModel):
    """Deterministic lesson ranking result and explanation."""

    lesson: LessonDefinition
    recommendation_class: RecommendationClass
    score: float
    target_skills: list[str]
    explanation: str
    score_components: dict[str, float]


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
    model_input: list[dict[str, str]] = Field(default_factory=list)
    structured_output: str = ""
    failed: bool = False
    error: str | None = None


class ConversationState(StrictModel):
    """Small deterministic session state."""

    scenario_id: str
    level: InstructionalLevel
    learner_turns: list[LearnerTurn] = Field(default_factory=list)
    # Retained only so previously serialized sessions can still be loaded.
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
    session_id: str = ""
    architecture: str = "hybrid"
    conversation_provider: str = "groq"
    conversation_model: str = "openai/gpt-oss-120b"
    assessment_provider: str = "ollama"
    assessment_model: str = "qwen3:8b"
    personalized_focus: list[str] = Field(default_factory=list)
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
    transcript_feedback: list[TranscriptTurnFeedback]
    outcome_counts: dict[ObservationOutcome, int]
    representative_corrections: list[str]
    naturalness_suggestions: list[str]
    assessed_turn_ids: list[int]
    unassessed_turn_ids: list[int]
    assessment_complete: bool
    assessment_duration_ms: float
