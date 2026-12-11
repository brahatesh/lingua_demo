"""Runtime settings loaded from environment variables."""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Independent conversation, assessment, and boundary settings."""

    model_config = SettingsConfigDict(env_prefix="LINGUA_", env_file=".env", extra="ignore")

    ollama_host: str = "http://127.0.0.1:11434"
    conversation_model: str = "qwen3:8b"
    conversation_temperature: float = Field(default=0.5, ge=0, le=2)
    conversation_thinking: bool = False
    conversation_context_length: int = Field(default=4096, ge=1024)
    conversation_timeout_seconds: float = Field(default=120, gt=0)
    conversation_retries: int = Field(default=1, ge=0, le=3)
    assessment_model: str = "qwen3:8b"
    assessment_temperature: float = Field(default=0.0, ge=0, le=2)
    assessment_thinking: bool = False
    assessment_context_length: int = Field(default=4096, ge=1024)
    assessment_timeout_seconds: float = Field(default=120, gt=0)
    assessment_retries: int = Field(default=2, ge=0, le=3)
    assessment_batch_size: int = Field(default=3, ge=1, le=10)
    minimum_turns_for_natural_conclusion: int = Field(default=5, ge=1)
    target_learner_turns: int = Field(default=10, ge=2)
    maximum_learner_turns: int = Field(default=15, ge=3)
    maximum_consecutive_off_topic: int = Field(default=3, ge=1)
    database_path: str = "lingua.db"
    mastery_window_size: int = Field(default=30, ge=1)
    mastery_minimum_evidence: int = Field(default=5, ge=1)
    mastery_needs_improvement_threshold: float = Field(default=0.60, ge=0, le=1)
    mastery_proficient_threshold: float = Field(default=0.80, ge=0, le=1)
    practice_exposure_target: int = Field(default=10, ge=1)
    practice_recency_days: float = Field(default=14.0, gt=0)
    practice_exposure_weight: float = Field(default=0.5, ge=0)
    practice_recency_weight: float = Field(default=0.5, ge=0)
    priority_weakness_weight: float = Field(default=0.60, ge=0)
    priority_practice_weight: float = Field(default=0.25, ge=0)
    priority_goal_weight: float = Field(default=0.15, ge=0)
    recommendation_count: int = Field(default=3, ge=1, le=10)
    personalized_focus_count: int = Field(default=3, ge=1, le=3)
    log_level: str = "WARNING"
    log_prompts: bool = False
    log_transcripts: bool = False
