"""Runtime settings and selectable inference architecture presets."""

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Independent conversation, assessment, and boundary settings."""

    model_config = SettingsConfigDict(env_prefix="LINGUA_", env_file=".env", extra="ignore")

    ollama_host: str = "http://127.0.0.1:11434"
    conversation_provider: Literal["groq", "ollama"] = "groq"
    conversation_model: str = ""
    conversation_temperature: float = Field(default=0.5, ge=0, le=2)
    conversation_reasoning_effort: Literal["low", "medium", "high"] = "low"
    conversation_thinking: bool = False
    conversation_context_length: int = Field(default=4096, ge=1024)
    conversation_timeout_seconds: float = Field(default=120, gt=0)
    conversation_retries: int = Field(default=1, ge=0, le=3)
    assessment_provider: Literal["groq", "ollama"] = "ollama"
    assessment_model: str = "qwen3:8b"
    assessment_temperature: float = Field(default=0.0, ge=0, le=2)
    assessment_thinking: bool = False
    assessment_context_length: int = Field(default=4096, ge=1024)
    assessment_timeout_seconds: float = Field(default=120, gt=0)
    assessment_retries: int = Field(default=2, ge=0, le=3)
    assessment_batch_size: int = Field(default=3, ge=1, le=10)
    minimum_turns_for_natural_conclusion: int = Field(default=8, ge=1)
    target_learner_turns: int = Field(default=10, ge=2)
    maximum_learner_turns: int = Field(default=15, ge=3)
    groq_api_key: SecretStr | None = Field(default=None, validation_alias="GROQ_API_KEY")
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
    speech_recognition_model: str = "mlx-community/whisper-small.en-mlx"
    speech_synthesis_model: str = "mlx-community/Kokoro-82M-bf16"
    speech_voice: str = "af_heart"
    speech_speed: float = Field(default=1.0, ge=0.75, le=1.25)
    audio_sample_rate: int = Field(default=16000, ge=8000, le=48000)
    audio_maximum_seconds: float = Field(default=30.0, gt=0, le=120)
    audio_minimum_seconds: float = Field(default=0.25, ge=0.05)
    audio_silence_rms: float = Field(default=0.003, ge=0, le=1)
    voice_a1_end_silence_seconds: float = Field(default=1.8, ge=0.5, le=5)
    voice_a2_end_silence_seconds: float = Field(default=1.4, ge=0.5, le=5)
    voice_b1_end_silence_seconds: float = Field(default=1.0, ge=0.5, le=5)
    voice_preroll_seconds: float = Field(default=0.3, ge=0, le=1)
    ui_host: str = "127.0.0.1"
    ui_port: int = Field(default=7860, ge=1024, le=65535)
    log_level: str = "WARNING"
    log_prompts: bool = False
    log_transcripts: bool = False
    architecture: Literal["fully_local", "hybrid", "cloud"] = "hybrid"
    architecture_state_path: str = ".lingua-architecture.json"

    @model_validator(mode="after")
    def validate_relationships(self) -> "Settings":
        """Reject individually valid values that form unsafe calculations or limits."""
        if not self.conversation_model.strip():
            default_model = (
                "openai/gpt-oss-120b" if self.conversation_provider == "groq" else "qwen3:8b"
            )
            object.__setattr__(self, "conversation_model", default_model)
        if self.mastery_needs_improvement_threshold >= self.mastery_proficient_threshold:
            raise ValueError("mastery thresholds must be strictly increasing")
        if self.mastery_minimum_evidence > self.mastery_window_size:
            raise ValueError("minimum mastery evidence cannot exceed mastery window size")
        if not (
            self.minimum_turns_for_natural_conclusion
            <= self.target_learner_turns
            <= self.maximum_learner_turns
        ):
            raise ValueError(
                "conversation turn limits must be ordered minimum <= target <= maximum"
            )
        if self.audio_minimum_seconds >= self.audio_maximum_seconds:
            raise ValueError("audio minimum duration must be less than maximum duration")
        practice_total = self.practice_exposure_weight + self.practice_recency_weight
        priority_total = (
            self.priority_weakness_weight
            + self.priority_practice_weight
            + self.priority_goal_weight
        )
        if practice_total <= 0 or priority_total <= 0:
            raise ValueError("scoring weight groups must have positive totals")
        return self


ARCHITECTURES: dict[str, dict[str, str]] = {
    "fully_local": {
        "label": "Fully local",
        "conversation_provider": "ollama",
        "conversation_model": "qwen3:8b",
        "assessment_provider": "ollama",
        "assessment_model": "qwen3:8b",
        "privacy": (
            "Conversation, assessment, audio, speech processing, and learner records stay local."
        ),
    },
    "hybrid": {
        "label": "Hybrid",
        "conversation_provider": "groq",
        "conversation_model": "openai/gpt-oss-120b",
        "assessment_provider": "ollama",
        "assessment_model": "qwen3:8b",
        "privacy": (
            "Conversation text is sent to Groq. Assessment, audio, speech processing, and "
            "learner records stay local."
        ),
    },
    "cloud": {
        "label": "Cloud LLMs",
        "conversation_provider": "groq",
        "conversation_model": "openai/gpt-oss-120b",
        "assessment_provider": "groq",
        "assessment_model": "openai/gpt-oss-120b",
        "privacy": (
            "Conversation text and assessment transcripts are sent to Groq. Audio, speech "
            "processing, and learner records stay local."
        ),
    },
}


def architecture_settings(settings: Settings, architecture: str) -> Settings:
    """Return settings with one validated architecture preset applied."""
    if architecture not in ARCHITECTURES:
        raise ValueError(f"Unknown AI architecture: {architecture}")
    preset = ARCHITECTURES[architecture]
    return settings.model_copy(
        update={
            "architecture": architecture,
            "conversation_provider": preset["conversation_provider"],
            "conversation_model": preset["conversation_model"],
            "assessment_provider": preset["assessment_provider"],
            "assessment_model": preset["assessment_model"],
        }
    )


def architecture_state_path(settings: Settings) -> Path:
    """Resolve local architecture preference path."""
    return Path(settings.architecture_state_path).expanduser()
