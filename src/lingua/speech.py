"""Local speech recognition, synthesis, and deterministic audio validation."""

from __future__ import annotations

import math
import re
import subprocess
import tempfile
import threading
import time
import wave
from array import array
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from lingua.config import Settings


class SpeechError(RuntimeError):
    """Raised for recoverable local speech pipeline failures."""


@dataclass(frozen=True)
class PreparedAudio:
    """Validated mono PCM audio and measured metadata."""

    path: Path
    duration_seconds: float
    preprocessing_ms: float
    rms: float


@dataclass(frozen=True)
class TranscriptionResult:
    """Recognized learner text and backend timing."""

    text: str
    duration_ms: float
    audio_duration_seconds: float
    preprocessing_ms: float


@dataclass(frozen=True)
class SynthesisResult:
    """Browser-playable tutor audio and backend timing."""

    path: Path
    duration_ms: float
    audio_duration_seconds: float
    sample_rate: int


class RecognitionBackend(Protocol):
    """Backend seam used by deterministic tests and MLX Whisper."""

    def transcribe(self, path: Path) -> str:
        """Return recognized text for prepared audio."""


class SynthesisBackend(Protocol):
    """Backend seam used by deterministic tests and MLX Audio."""

    def synthesize(self, text: str, voice: str, speed: float) -> tuple[list[float], int]:
        """Return mono samples and sample rate."""


class AudioPreprocessor:
    """Convert browser audio to validated 16-bit mono WAV without retaining source audio."""

    def __init__(self, settings: Settings) -> None:
        """Store audio limits and target sample rate."""
        self.settings = settings

    def prepare(self, source: str | Path | None) -> PreparedAudio:
        """Convert and validate one recording.

        Raises:
            SpeechError: If audio is missing, invalid, silent, too short, or too long.

        """
        if not source:
            raise SpeechError("No recording received. Record again or use text input.")
        input_path = Path(source)
        if not input_path.is_file() or input_path.stat().st_size == 0:
            raise SpeechError("Recording is empty or unavailable. Record again or use text input.")
        started = time.perf_counter()
        with tempfile.NamedTemporaryFile(
            prefix="lingua-input-", suffix=".wav", delete=False
        ) as handle:
            output_path = Path(handle.name)
        command = [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(input_path),
            "-ac",
            "1",
            "-ar",
            str(self.settings.audio_sample_rate),
            "-c:a",
            "pcm_s16le",
            str(output_path),
        ]
        try:
            subprocess.run(command, check=True, capture_output=True, timeout=20)
            duration, rms = _inspect_wave(output_path)
        except (OSError, subprocess.SubprocessError, wave.Error) as error:
            output_path.unlink(missing_ok=True)
            raise SpeechError(
                "Unsupported or invalid recording. Record again or use text input."
            ) from error
        if duration < self.settings.audio_minimum_seconds:
            output_path.unlink(missing_ok=True)
            raise SpeechError("Recording is too short. Speak a complete response and try again.")
        if duration > self.settings.audio_maximum_seconds:
            output_path.unlink(missing_ok=True)
            raise SpeechError(
                f"Recording exceeds {self.settings.audio_maximum_seconds:g} seconds. Try again."
            )
        if rms < self.settings.audio_silence_rms:
            output_path.unlink(missing_ok=True)
            raise SpeechError("No clear speech detected. Record again or use text input.")
        return PreparedAudio(
            path=output_path,
            duration_seconds=duration,
            preprocessing_ms=(time.perf_counter() - started) * 1000,
            rms=rms,
        )


class MLXWhisperBackend:
    """Lazy reusable MLX Whisper recognition backend."""

    def __init__(self, model_id: str) -> None:
        """Store verified Hugging Face model identifier without downloading it yet."""
        self.model_id = model_id

    def transcribe(self, path: Path) -> str:
        """Transcribe English speech without corrective prompting or cross-utterance context."""
        try:
            import mlx_whisper
        except ImportError as error:
            raise SpeechError(
                "mlx-whisper is not installed. Install the Phase 3 voice extras."
            ) from error
        result = mlx_whisper.transcribe(
            str(path),
            path_or_hf_repo=self.model_id,
            language="en",
            task="transcribe",
            temperature=0.0,
            condition_on_previous_text=False,
            initial_prompt=None,
            verbose=False,
        )
        return str(result.get("text", "")).strip()


class SpeechRecognizer:
    """Validate audio, serialize backend access, and return measured transcription."""

    def __init__(
        self,
        settings: Settings,
        backend: RecognitionBackend | None = None,
        preprocessor: AudioPreprocessor | None = None,
    ) -> None:
        """Build recognition component with injectable deterministic seams."""
        self.settings = settings
        self.backend = backend or MLXWhisperBackend(settings.speech_recognition_model)
        self.preprocessor = preprocessor or AudioPreprocessor(settings)
        self._lock = threading.Lock()

    def transcribe(self, source: str | Path | None) -> TranscriptionResult:
        """Recognize one validated recording and delete its normalized temporary copy."""
        prepared = self.preprocessor.prepare(source)
        started = time.perf_counter()
        try:
            with self._lock:
                text = self.backend.transcribe(prepared.path).strip()
        except SpeechError:
            raise
        except (OSError, RuntimeError, ValueError) as error:
            raise SpeechError(f"Local speech recognition failed: {error}") from error
        finally:
            prepared.path.unlink(missing_ok=True)
        if not text:
            raise SpeechError(
                "No meaningful speech was recognized. Record again or use text input."
            )
        return TranscriptionResult(
            text=text,
            duration_ms=(time.perf_counter() - started) * 1000,
            audio_duration_seconds=prepared.duration_seconds,
            preprocessing_ms=prepared.preprocessing_ms,
        )


class MLXKokoroBackend:
    """Lazy reusable MLX Audio Kokoro synthesis backend."""

    def __init__(self, model_id: str) -> None:
        """Store model identifier and defer model loading until first synthesis."""
        self.model_id = model_id
        self._model = None

    def synthesize(self, text: str, voice: str, speed: float) -> tuple[list[float], int]:
        """Generate American English speech with current upstream MLX Audio API."""
        try:
            from mlx_audio.tts.utils import load_model
        except ImportError as error:
            raise SpeechError(
                "mlx-audio is not installed. Install the Phase 3 voice extras."
            ) from error
        if self._model is None:
            self._model = load_model(self.model_id)
        chunks: list[float] = []
        sample_rate = 24000
        for result in self._model.generate(
            text=text,
            voice=voice,
            speed=speed,
            lang_code="a",
        ):
            chunks.extend(float(value) for value in result.audio.tolist())
            sample_rate = int(getattr(result, "sample_rate", sample_rate))
        return chunks, sample_rate


class SpeechSynthesizer:
    """Normalize tutor text, serialize Kokoro access, and write browser-playable WAV."""

    def __init__(self, settings: Settings, backend: SynthesisBackend | None = None) -> None:
        """Build synthesis component with lazy model reuse."""
        self.settings = settings
        self.backend = backend or MLXKokoroBackend(settings.speech_synthesis_model)
        self._lock = threading.Lock()

    def synthesize(self, tutor_text: str) -> SynthesisResult:
        """Generate speech from validated tutor wording without an LLM rewrite."""
        speech_text = normalize_speech_text(tutor_text)
        if not speech_text:
            raise SpeechError("Tutor response contains no speakable text.")
        started = time.perf_counter()
        try:
            with self._lock:
                samples, sample_rate = self.backend.synthesize(
                    speech_text, self.settings.speech_voice, self.settings.speech_speed
                )
        except SpeechError:
            raise
        except (OSError, RuntimeError, ValueError) as error:
            raise SpeechError(f"Local speech synthesis failed: {error}") from error
        if not samples or sample_rate <= 0:
            raise SpeechError("Local speech synthesis returned empty audio.")
        with tempfile.NamedTemporaryFile(
            prefix="lingua-tutor-", suffix=".wav", delete=False
        ) as handle:
            path = Path(handle.name)
        _write_wave(path, samples, sample_rate)
        return SynthesisResult(
            path=path,
            duration_ms=(time.perf_counter() - started) * 1000,
            audio_duration_seconds=len(samples) / sample_rate,
            sample_rate=sample_rate,
        )


def normalize_speech_text(text: str) -> str:
    """Apply small deterministic formatting changes while preserving response meaning."""
    normalized = re.sub(r"[*_`#]", "", text)
    normalized = re.sub(r"\$(\d+(?:\.\d{1,2})?)", r"\1 dollars", normalized)
    normalized = re.sub(r"\bDr\.", "Doctor", normalized)
    normalized = re.sub(r"\s+", " ", normalized)
    return normalized.strip()


def _inspect_wave(path: Path) -> tuple[float, float]:
    with wave.open(str(path), "rb") as recording:
        frames = recording.readframes(recording.getnframes())
        samples = array("h")
        samples.frombytes(frames)
        duration = recording.getnframes() / recording.getframerate()
    if not samples:
        return duration, 0.0
    square_mean = sum((value / 32768.0) ** 2 for value in samples) / len(samples)
    return duration, math.sqrt(square_mean)


def _write_wave(path: Path, samples: list[float], sample_rate: int) -> None:
    pcm = array("h", (round(max(-1.0, min(1.0, value)) * 32767) for value in samples))
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(sample_rate)
        output.writeframes(pcm.tobytes())
