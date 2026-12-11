"""Run one actual local audio turn through the automatic voice HTTP transport."""

from __future__ import annotations

import argparse
import json
import tempfile
import time
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from lingua.app import ApplicationController, BrowserState
from lingua.config import Settings
from lingua.voice import VoiceSessionManager
from lingua.voice_server import install_voice_routes


def evaluate(output_path: Path) -> dict[str, object]:
    """Exercise transport, actual speech models, Qwen turn, and final assessment."""
    with tempfile.TemporaryDirectory(prefix="lingua-voice-evaluation-") as directory:
        settings = Settings(database_path=str(Path(directory) / "evaluation.db"))
        controller = ApplicationController(settings)
        state = BrowserState()
        learner = controller.create_learner(
            state,
            "Synthetic voice evaluator",
            "English",
            "A2",
            "travel",
        )
        learner_audio = controller.synthesizer.synthesize("I would like a table for two, please.")
        app = FastAPI()
        install_voice_routes(app, controller, VoiceSessionManager())
        client = TestClient(app)

        start_time = time.perf_counter()
        start_response = client.post(
            "/api/voice/start",
            json={"browser_id": state.browser_id, "scenario_id": "restaurant"},
        )
        start_ms = (time.perf_counter() - start_time) * 1000
        start_response.raise_for_status()
        opening = start_response.json()
        session_id = opening["session_id"]
        listening = client.post(
            "/api/voice/playback-complete",
            json={"browser_id": state.browser_id, "session_id": session_id},
        )
        listening.raise_for_status()

        turn_time = time.perf_counter()
        with learner_audio.path.open("rb") as audio_file:
            turn_response = client.post(
                "/api/voice/turn",
                data={
                    "browser_id": state.browser_id,
                    "session_id": session_id,
                    "event_id": "evaluation-turn-1",
                },
                files={"audio": ("learner.wav", audio_file, "audio/wav")},
            )
        transport_turn_ms = (time.perf_counter() - turn_time) * 1000
        turn_response.raise_for_status()
        turn = turn_response.json()
        client.post(
            "/api/voice/playback-complete",
            json={"browser_id": state.browser_id, "session_id": session_id},
        ).raise_for_status()

        end_time = time.perf_counter()
        end_response = client.post(
            "/api/voice/end",
            json={"browser_id": state.browser_id, "session_id": session_id},
        )
        assessment_ms = (time.perf_counter() - end_time) * 1000
        end_response.raise_for_status()
        result = {
            "learner_id": learner.learner_id,
            "transport": "loopback HTTP multipart with browser Web Audio lifecycle",
            "start_status": opening["state"],
            "post_opening_state": listening.json()["state"],
            "recognized_text": turn["transcript"],
            "turn_status": turn["state"],
            "final_status": end_response.json()["state"],
            "opening_transport_and_synthesis_ms": round(start_ms, 1),
            "turn_transport_total_ms": round(transport_turn_ms, 1),
            "backend_timings_ms": {key: round(value, 1) for key, value in turn["timings"].items()},
            "finalization_transport_total_ms": round(assessment_ms, 1),
            "normal_conversation_turns": 1,
            "notes": [
                "Synthetic Kokoro learner audio; no human microphone sample.",
                "Browser playback onset and playback-to-listening delay are not measured here.",
            ],
        }
        learner_audio.path.unlink(missing_ok=True)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> None:
    """Parse output path and run local integration evaluation."""
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("evaluation_results/phase3_voice_refinement.json"),
    )
    arguments = parser.parse_args()
    print(json.dumps(evaluate(arguments.output), indent=2))


if __name__ == "__main__":
    main()
