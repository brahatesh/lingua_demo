# Lingua

Lingua is a local voice and text English-learning prototype for an AI/ML for Leaders assignment.
Five everyday scenarios support A1, A2, and B1 instructional levels. One local Qwen call conducts
each normal learner turn. Detailed grounded assessment runs only after conversation termination.
Persistent profiles, conservative skill estimates, progress, and deterministic structured lesson
recommendations appear in a Gradio learner application and remain available in the terminal app.

## Requirements

- Apple Silicon macOS with Python 3.12 or newer (verified with Python 3.15.2)
- Existing project virtual environment
- Homebrew `ffmpeg` and `espeak-ng`
- Ollama running locally
- Ollama model `qwen3:8b`

All inference remains local. No cloud AI service is used.

## Installation

```bash
brew install ffmpeg espeak-ng
source .venv/bin/activate
python -m pip install -e '.[dev,voice]'
python -m spacy download en_core_web_sm
ollama pull qwen3:8b
```

## Configuration

Settings use `LINGUA_` environment variables. Important defaults:

```text
LINGUA_CONVERSATION_MODEL=qwen3:8b
LINGUA_CONVERSATION_TEMPERATURE=0.5
LINGUA_CONVERSATION_THINKING=false
LINGUA_ASSESSMENT_MODEL=qwen3:8b
LINGUA_ASSESSMENT_TEMPERATURE=0.0
LINGUA_ASSESSMENT_THINKING=false
LINGUA_ASSESSMENT_BATCH_SIZE=3
LINGUA_MINIMUM_TURNS_FOR_NATURAL_CONCLUSION=5
LINGUA_TARGET_LEARNER_TURNS=10
LINGUA_MAXIMUM_LEARNER_TURNS=15
LINGUA_MAXIMUM_CONSECUTIVE_OFF_TOPIC=3
LINGUA_DATABASE_PATH=lingua.db
LINGUA_MASTERY_WINDOW_SIZE=30
LINGUA_MASTERY_MINIMUM_EVIDENCE=5
LINGUA_RECOMMENDATION_COUNT=3
LINGUA_SPEECH_RECOGNITION_MODEL=mlx-community/whisper-small.en-mlx
LINGUA_SPEECH_SYNTHESIS_MODEL=mlx-community/Kokoro-82M-bf16
LINGUA_SPEECH_VOICE=af_heart
LINGUA_AUDIO_MAXIMUM_SECONDS=30
LINGUA_UI_HOST=127.0.0.1
LINGUA_UI_PORT=7860
```

Prompt and transcript logging remain disabled by default.

## Run

Start Ollama, then launch local learner UI:

```bash
ollama serve
lingua-ui
```

The UI binds to loopback and disables public sharing. Use Profile to create or select a learner.
Choose a scenario, press Start Conversation once, and allow microphone access. Local browser voice
activity detection automatically submits speech after a level-aware pause. Tutor playback is
automatic, and listening resumes only after the browser reports playback completion. Mute, End
Conversation, captions/transcript, playback recovery, and typed fallback remain available. Progress
and Recommended Lessons refresh when their tabs open.
Processed voice transcripts are preserved and cannot be edited retroactively. If recognition is
wrong, use text input for the intended next response; do not use text input to improve spoken grammar.

The first voice use downloads model weights into the normal Hugging Face cache. No weights enter the
repository. Normal inference then remains local. Raw recordings use temporary files and are deleted.

Run the existing terminal application with `lingua`. Use `/help` or `/quit` during a conversation.

Learner databases remain local and are ignored by Git. Delete the configured database file to reset
all local learner profiles and history.

Create four opt-in synthetic demonstration profiles in a separate database:

```bash
python scripts/seed_demo_profiles.py --database lingua_demo.db
LINGUA_DATABASE_PATH=lingua_demo.db lingua-ui
```

The script refuses to overwrite an existing database. Every seeded profile is labeled synthetic.

## Test and evaluate

```bash
python -m ruff check .
python -m ruff format --check .
python -m pytest
lingua-evaluate
python scripts/evaluate_conversations.py
python scripts/evaluate_phase2.py
python scripts/evaluate_phase3.py
python scripts/evaluate_voice_refinement.py
python scripts/evaluate_conversation_authenticity.py
```

## Known limitations

- Instructional levels guide language but are not certified CEFR assessments.
- Linguistic quality depends on local `qwen3:8b` behavior.
- Historical benchmark labels map into broader categories; improved agreement does not prove
  improved linguistic reasoning.
- Mastery uses assessor observations and deterministic filters; it is provisional, not certified
  linguistic or CEFR measurement.
- Goal relevance and lesson weights are curriculum assumptions, not learned coefficients.
- Lesson activities and completion tracking are not implemented. Recommendations cover metadata
  only, so prerequisite completion is not inferred.
- Deterministic evidence filtering limits known inflation paths but cannot guarantee linguistic
  correctness.
- Whisper may normalize learner grammar or misrecognize accented speech. Transcript assessment does
  not measure pronunciation and can affect mastery evidence.
- Speech evaluation currently uses synthetic Kokoro audio. No varied-accent human recordings or
  human listening study were available.
- Browser microphone permissions, autoplay, and physical speaker playback require manual checks.
- Browser voice activity detection uses fixed engineering thresholds. It is not a clinical or
  empirically optimized detector and may need adjustment for unusually noisy rooms.
- Character-first prompting reduces rigid interview behavior but does not guarantee topic memory or
  factual consistency on every Qwen generation. Review retained evaluation transcripts.
- Lesson activities and completion remain intentionally outside scope.
