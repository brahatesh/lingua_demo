"""Run reproducible local Phase 3 speech and complete-pipeline evaluation."""

from __future__ import annotations

import json
import re
import tempfile
import time
import wave
from pathlib import Path

from lingua.config import Settings
from lingua.database import LearnerDatabase
from lingua.models import InstructionalLevel, LearnerTurn, LearningGoal
from lingua.service import TutorService
from lingua.speech import SpeechError, SpeechRecognizer, SpeechSynthesizer

UTTERANCES = [
    "Hello, my name is Ana.",
    "I would like a bowl of soup, please.",
    "How much does the sandwich cost?",
    "Where is the nearest train station?",
    "I goed to the museum yesterday.",
    "She work in a small office.",
    "Can you tell me where the exit is?",
    "No, I don't need a receipt.",
    "We are meeting our friends at seven thirty.",
    "I have two coffees and one tea, please.",
    "What did you do last weekend?",
    "The blue shirt costs twenty five dollars.",
    "I am looking for platform number four.",
    "Yesterday I cook dinner and watch a movie.",
    "Could you say that again more slowly?",
]


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z]+(?:'[a-z]+)?|\d+", text.casefold())


def _alignment(reference: str, hypothesis: str) -> tuple[int, int, int]:
    ref = _words(reference)
    hyp = _words(hypothesis)
    table = [[(0, 0, 0, 0) for _ in range(len(hyp) + 1)] for _ in range(len(ref) + 1)]
    for row in range(1, len(ref) + 1):
        table[row][0] = (row, 0, row, 0)
    for column in range(1, len(hyp) + 1):
        table[0][column] = (column, 0, 0, column)
    for row in range(1, len(ref) + 1):
        for column in range(1, len(hyp) + 1):
            if ref[row - 1] == hyp[column - 1]:
                cost, substitutions, deletions, insertions = table[row - 1][column - 1]
                table[row][column] = (cost, substitutions, deletions, insertions)
                continue
            candidates = [
                _increment(table[row - 1][column - 1], 0),
                _increment(table[row - 1][column], 1),
                _increment(table[row][column - 1], 2),
            ]
            table[row][column] = min(candidates)
    _, substitutions, deletions, insertions = table[-1][-1]
    return substitutions, deletions, insertions


def _increment(item: tuple[int, int, int, int], kind: int) -> tuple[int, int, int, int]:
    values = list(item)
    values[0] += 1
    values[kind + 1] += 1
    return tuple(values)


def _audio_metadata(path: Path) -> tuple[float, int]:
    with wave.open(str(path), "rb") as recording:
        return recording.getnframes() / recording.getframerate(), recording.getframerate()


def main() -> None:
    """Evaluate synthetic speech plumbing, assessment impact, and complete local sessions."""
    output = Path("evaluation_results/phase3_local_voice.json")
    output.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="lingua-phase3-") as directory:
        settings = Settings(database_path=str(Path(directory) / "evaluation.db"))
        recognizer = SpeechRecognizer(settings)
        synthesizer = SpeechSynthesizer(settings)
        speech_results = []
        totals = {"substitutions": 0, "deletions": 0, "insertions": 0, "words": 0}
        grammar_preserved = []
        for reference in UTTERANCES:
            synthesis = synthesizer.synthesize(reference)
            audio_duration, sample_rate = _audio_metadata(synthesis.path)
            transcription = recognizer.transcribe(synthesis.path)
            synthesis.path.unlink(missing_ok=True)
            substitutions, deletions, insertions = _alignment(reference, transcription.text)
            totals["substitutions"] += substitutions
            totals["deletions"] += deletions
            totals["insertions"] += insertions
            totals["words"] += len(_words(reference))
            if reference in {UTTERANCES[4], UTTERANCES[5], UTTERANCES[13]}:
                grammar_preserved.append(
                    {
                        "reference": reference,
                        "transcript": transcription.text,
                        "exact_normalized_match": _words(reference) == _words(transcription.text),
                    }
                )
            speech_results.append(
                {
                    "reference": reference,
                    "transcript": transcription.text,
                    "substitutions": substitutions,
                    "deletions": deletions,
                    "insertions": insertions,
                    "audio_seconds": audio_duration,
                    "sample_rate": sample_rate,
                    "synthesis_ms": synthesis.duration_ms,
                    "preprocessing_ms": transcription.preprocessing_ms,
                    "recognition_ms": transcription.duration_ms,
                }
            )

        database = LearnerDatabase(settings.database_path)
        service = TutorService(settings, database=database)
        assessment_impact = []
        for index, item in enumerate(grammar_preserved, start=1):
            comparison = {"reference": item["reference"], "transcript": item["transcript"]}
            for label, text in (
                ("reference_observations", item["reference"]),
                ("transcript_observations", item["transcript"]),
            ):
                turn = LearnerTurn(
                    turn_id=1,
                    learner_response=text,
                    preceding_tutor_response="What did you do?",
                )
                comparison_session = service.start_session(
                    f"impact-{index}",
                    "Synthetic",
                    InstructionalLevel.A2,
                    "",
                    "weekend",
                )
                batch = service.llm.assess_batch(
                    comparison_session,
                    service.curriculum["weekend"],
                    [turn],
                )
                comparison[label] = [
                    observation.model_dump(mode="json") for observation in batch.observations
                ]
            assessment_impact.append(comparison)
        learner = database.create_learner(
            "Synthetic voice evaluation learner",
            "Spanish",
            "A2",
            LearningGoal.EVERYDAY_COMMUNICATION,
            learner_id="phase3-evaluation",
        )
        sessions = []
        conversational_calls = 0
        for scenario_id, learner_lines in [
            ("restaurant", ["I want soup please", "How much it cost"]),
            ("weekend", ["I goed to museum", "I watch a movie"]),
        ]:
            session = service.start_profile_session(learner, scenario_id)
            opening = service.opening_message(session)
            opening_audio = synthesizer.synthesize(opening)
            opening_audio.path.unlink(missing_ok=True)
            turn_results = []
            for line in learner_lines:
                learner_audio = synthesizer.synthesize(line)
                recognized = recognizer.transcribe(learner_audio.path)
                learner_audio.path.unlink(missing_ok=True)
                started = time.perf_counter()
                tutor_text = service.process_turn(session, recognized.text)
                conversation_ms = (time.perf_counter() - started) * 1000
                conversational_calls += 1
                tutor_audio = synthesizer.synthesize(tutor_text)
                turn_results.append(
                    {
                        "reference": line,
                        "recognized": recognized.text,
                        "tutor": tutor_text,
                        "recognition_ms": recognized.duration_ms,
                        "conversation_ms": conversation_ms,
                        "synthesis_ms": tutor_audio.duration_ms,
                        "backend_audio_ready_ms": (
                            recognized.preprocessing_ms
                            + recognized.duration_ms
                            + conversation_ms
                            + tutor_audio.duration_ms
                        ),
                    }
                )
                tutor_audio.path.unlink(missing_ok=True)
            text_started = time.perf_counter()
            conversation_timings_before = len(session.timings_ms.get("conversation", []))
            text_reply = service.process_turn(session, "Thank you, please end the conversation")
            text_ms = (time.perf_counter() - text_started) * 1000
            conversational_calls += (
                len(session.timings_ms.get("conversation", [])) - conversation_timings_before
            )
            if not session.state.completed:
                service.terminate(session)
            post_started = time.perf_counter()
            result = service.finalize_profile_session(session)
            post_ms = (time.perf_counter() - post_started) * 1000
            sessions.append(
                {
                    "scenario": scenario_id,
                    "voice_turns": turn_results,
                    "text_fallback": {
                        "learner": "Thank you, please end the conversation",
                        "tutor": text_reply,
                        "conversation_ms": text_ms,
                    },
                    "assessment_complete": result.assessment_complete,
                    "assessment_ms": result.assessment_duration_ms,
                    "post_session_total_ms": post_ms,
                    "component_timings_ms": session.timings_ms,
                }
            )
        persisted = len(database.recent_sessions(learner.learner_id, limit=10))
        recommendations = [
            item.model_dump(mode="json")
            for item in service.personalization.recommendations(
                database.get_learner(learner.learner_id)
            )
        ]
        database.close()
        reopened = LearnerDatabase(settings.database_path)
        persisted_after_restart = len(reopened.recent_sessions(learner.learner_id, limit=10))
        reopened.close()

        silence_path = Path(directory) / "silence.wav"
        with wave.open(str(silence_path), "wb") as silence:
            silence.setnchannels(1)
            silence.setsampwidth(2)
            silence.setframerate(settings.audio_sample_rate)
            silence.writeframes(b"\x00\x00" * settings.audio_sample_rate)
        try:
            recognizer.transcribe(silence_path)
            silence_rejected = False
        except SpeechError:
            silence_rejected = True

        errors = totals["substitutions"] + totals["deletions"] + totals["insertions"]
        artifact = {
            "environment": {
                "speech_recognition_runtime": "mlx-whisper",
                "speech_recognition_model": settings.speech_recognition_model,
                "speech_synthesis_runtime": "mlx-audio",
                "speech_synthesis_model": settings.speech_synthesis_model,
                "voice": settings.speech_voice,
                "all_speech_samples_synthetic": True,
                "human_accent_recordings_available": False,
            },
            "speech": {
                "sample_count": len(speech_results),
                "results": speech_results,
                "totals": totals,
                "wer": errors / totals["words"],
                "intentional_grammar_errors": grammar_preserved,
                "assessment_impact": assessment_impact,
                "silence_rejected": silence_rejected,
            },
            "pipeline": {
                "sessions": sessions,
                "voice_turns": sum(len(item["voice_turns"]) for item in sessions),
                "text_fallback_turns": len(sessions),
                "conversation_calls": conversational_calls,
                "persisted_sessions": persisted,
                "persisted_after_restart": persisted_after_restart,
                "recommendations": recommendations,
                "browser_playback_onset_measured": False,
            },
        }
        output.write_text(json.dumps(artifact, indent=2), encoding="utf-8")
        print(json.dumps(artifact, indent=2))


if __name__ == "__main__":
    main()
