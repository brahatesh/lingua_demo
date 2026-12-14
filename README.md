# Lingua

Lingua is a voice and text English-learning prototype for an AI/ML for Leaders assignment.
Five everyday scenarios support A1, A2, and B1 instructional levels. Settings select Fully local,
Hybrid, or Cloud LLM architecture without restarting Lingua. Hybrid remains default.
Persistent profiles, conservative skill estimates, progress, and deterministic structured lesson
recommendations appear in a responsive FastAPI-served learner application and remain available in
the terminal app. Optional AI Factory Mode shows actual conversation and assessment pipeline data.
Learner-facing navigation supports English, Spanish, and Hindi. English remains the learning and
conversation language.

## Requirements

- Apple Silicon macOS with Python 3.12 or newer (verified with Python 3.15.2)
- Existing project virtual environment
- Homebrew `ffmpeg` and `espeak-ng`
- Ollama with `qwen3:8b` for Fully local or Hybrid
- Groq API key for Hybrid or Cloud LLMs

Whisper, Kokoro, SQLite, mastery, recommendations, and raw audio remain local in every architecture.
Settings shows task-specific providers and privacy disclosure before a conversation starts.

## Installation

```bash
brew install ffmpeg espeak-ng
source .venv/bin/activate
python -m pip install -e '.[dev,voice]'
python -m spacy download en_core_web_sm
ollama pull qwen3:8b
```

## Configuration

Copy `.env.example` to `.env`, add `GROQ_API_KEY`, and keep `.env` untracked. Settings use
`LINGUA_` environment variables except Groq's standard key name. Important defaults:

```text
LINGUA_CONVERSATION_PROVIDER=groq
LINGUA_CONVERSATION_MODEL=openai/gpt-oss-120b
LINGUA_CONVERSATION_TEMPERATURE=0.5
LINGUA_CONVERSATION_REASONING_EFFORT=low
GROQ_API_KEY=
LINGUA_ASSESSMENT_PROVIDER=ollama
LINGUA_ASSESSMENT_MODEL=qwen3:8b
LINGUA_ASSESSMENT_TEMPERATURE=0.0
LINGUA_ASSESSMENT_THINKING=false
LINGUA_ASSESSMENT_BATCH_SIZE=3
LINGUA_MINIMUM_TURNS_FOR_NATURAL_CONCLUSION=8
LINGUA_TARGET_LEARNER_TURNS=10
LINGUA_MAXIMUM_LEARNER_TURNS=15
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

For entirely local conversation generation:

```dotenv
LINGUA_CONVERSATION_PROVIDER=ollama
LINGUA_CONVERSATION_MODEL=qwen3:8b
```

Provider errors never trigger automatic fallback to another provider.

Settings offers three persistent presets:

- Fully local: Ollama Qwen3 8B for conversation and assessment. No Groq key required.
- Hybrid: Groq GPT-OSS 120B conversation and Ollama Qwen3 8B assessment. Default.
- Cloud LLMs: Groq GPT-OSS 120B for both tasks. Ollama not required.

Changes apply to subsequent sessions. Active sessions retain their original providers and models.

New profiles select Spanish or Hindi as their primary language. Lingua follows that language by
default. Settings can override the interface to English immediately; the choice persists in browser
storage. Profile switches update the interface unless the English override is active. Existing
profiles with other primary-language values remain unchanged and use English until explicitly
updated. Tutor dialogue, learner text, corrections, model prompts, and AI Factory content remain
English.

## Run

Start Ollama, then launch local learner UI:

```bash
ollama serve
lingua-ui
```

The UI binds to loopback. Use the top-left avatar to create, select, or edit a learner. Learn shows
personalized recommendations, Speak contains all five scenarios, Practice groups actual lesson
recommendations, and Progress presents stored statistics and evidence-aware mastery. XP, streak,
and weekly-goal elements are labeled illustrative and are not persisted.

Choose a scenario on Speak and allow microphone access. Local browser voice
activity detection automatically submits speech after a level-aware pause. Tutor playback is
automatic, and listening resumes only after the browser reports playback completion. Mute, End
Conversation, captions/transcript, playback recovery, and typed fallback remain available. Progress
and Recommended Lessons refresh when their tabs open. Active conversations fit within one desktop
viewport, and browser refresh attempts to synchronize any current server session. After local
assessment, a dedicated review page shows the complete chronological transcript and marks confirmed
error spans with deterministic suggested corrections.
The review opens immediately after final tutor playback. Assessment batches then add validated
corrections progressively. Back to Learning remains disabled until persistence completes. Failed
finalization provides a bounded retry without repeating completed assessment or persistence work.

Enable AI Factory Mode in Settings. The conversation and review screens then use independent learner
and technical panels. Factory cards show actual models, inputs, validated outputs, stage timings,
controller decisions, mastery changes, recommendation calculations, and persistence status. Typed
turns explicitly skip capture and speech recognition. The preference stays in browser storage and
is disabled by default. Conversation boundaries use the same session event stream as review.
Connection recovery and bounded retry do not repeat successful assessment batches.
Overlapping errors share one safe highlight while retaining each individual correction below it.
Processed voice transcripts are preserved and cannot be edited retroactively. If recognition is
wrong, use text input for the intended next response; do not use text input to improve spoken grammar.

The first voice use downloads model weights into the normal Hugging Face cache. No weights enter the
repository. Raw recordings use temporary files and are deleted.

Run the existing terminal application with `lingua`. Use `/help` or `/quit` during a conversation.

Learner databases remain local and are ignored by Git. Delete the configured database file to reset
all local learner profiles and history.

Create four opt-in synthetic demonstration profiles in a separate database:

```bash
python scripts/seed_demo_profiles.py --database lingua_demo.db
LINGUA_DATABASE_PATH=lingua_demo.db lingua-ui
```

The script refuses to overwrite an existing database. Every seeded profile is labeled synthetic.
Seeded learners use Spanish or Hindi only, include both languages, and retain varied A1-B1 levels,
goals, conversation histories, mastery evidence, and recommendations.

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
python scripts/evaluate_assessment_refinement.py
node tests/javascript/i18n.mjs
node tests/javascript/i18n_layout.mjs
```

Live progressive-review acceptance selects architecture through `LINGUA_ARCHITECTURE`:

```bash
LINGUA_ARCHITECTURE=fully_local \
  node tests/javascript/progressive_review_live.mjs
```

## Known limitations

- Instructional levels guide language but are not certified CEFR assessments.
- Conversation quality depends on selected provider model. Transactional completion partly depends
  on model interpretation; Python still enforces session boundaries.
- Groq-backed conversation requires network availability and sends bounded text context off-device.
- Cloud assessment sends bounded tutor context and learner transcript batches to Groq.
- Thirty-case comparison found Qwen precision 58.3%, recall 46.7%, and zero false-positive turns;
  GPT-OSS precision 77.8%, recall 93.3%, and 11.8% false-positive turns. Hybrid remains recommended
  because false mastery evidence is costlier than missed corrections in this prototype.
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
  not measure pronunciation and can affect mastery evidence. Inline corrections apply to recognized
  text and are not exhaustive proof that an assessed response is otherwise error-free.
- Speech evaluation currently uses synthetic Kokoro audio. No varied-accent human recordings or
  human listening study were available.
- Browser microphone permissions, autoplay, and physical speaker playback require manual checks.
- AI Factory telemetry is session-scoped and retained only in a bounded in-memory buffer. Restarting
  the server removes active event recovery data.
- Character avatars are lightweight authored SVG illustrations, not production artwork.
- Browser voice activity detection uses fixed engineering thresholds. It is not a clinical or
  empirically optimized detector and may need adjustment for unusually noisy rooms.
- Character-first prompting does not guarantee topic memory or factual consistency on every model
  generation. Review retained evaluation transcripts.
- Lesson activities and completion remain intentionally outside scope.
