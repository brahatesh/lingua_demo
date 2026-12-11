"""Runtime configuration loaded from environment variables."""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configurable inference, controller, and logging settings."""

    model_config = SettingsConfigDict(env_prefix="LINGUA_", env_file=".env", extra="ignore")

    model: str = "qwen3:8b"
    ollama_host: str = "http://127.0.0.1:11434"
    context_length: int = Field(default=4096, ge=1024)
    assessment_temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    dialogue_temperature: float = Field(default=0.5, ge=0.0, le=2.0)
    request_timeout_seconds: float = Field(default=120.0, gt=0)
    structured_retries: int = Field(default=2, ge=0, le=3)
    maximum_history_messages: int = Field(default=12, ge=4)
    recent_performance_window: int = Field(default=3, ge=2)
    increase_difficulty_after: int = Field(default=3, ge=2)
    reduce_difficulty_after: int = Field(default=2, ge=1)
    maximum_total_turns: int = Field(default=30, ge=5)
    log_level: str = "WARNING"
    log_prompts: bool = False
    log_transcripts: bool = False
