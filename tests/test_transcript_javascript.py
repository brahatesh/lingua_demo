"""Exercise browser transcript rendering with real Python correction payloads."""

import json
import subprocess
from pathlib import Path

from lingua.content import load_taxonomy
from lingua.models import LearnerTurn, ObservationOutcome, SkillObservation
from lingua.transcript import build_transcript_feedback


def test_javascript_renderer_accepts_overlapping_python_payload() -> None:
    """Render nested correction spans emitted by transcript feedback builder."""
    learner_turn = LearnerTurn(
        turn_id=1,
        learner_response="I goed home",
        preceding_tutor_response="Tell me more.",
    )
    observations = [
        SkillObservation(
            turn_id=1,
            skill_id="past_tense",
            outcome=ObservationOutcome.INCORRECT,
            evidence="goed",
            correction="went",
            start=2,
            end=6,
        ),
        SkillObservation(
            turn_id=1,
            skill_id="sentence_structure",
            outcome=ObservationOutcome.INCORRECT,
            evidence="goed home",
            correction="went home",
            start=2,
            end=11,
        ),
    ]
    payload = build_transcript_feedback(
        observations,
        [learner_turn],
        load_taxonomy(),
    )[0].model_dump(mode="json")
    script = Path(__file__).parent / "javascript" / "transcript_rendering.mjs"

    completed = subprocess.run(
        ["node", str(script), "--stdin-payload"],
        input=json.dumps(payload),
        capture_output=True,
        check=False,
        text=True,
        timeout=10,
    )

    assert completed.returncode == 0, completed.stderr
    assert "JavaScript tests passed" in completed.stdout
