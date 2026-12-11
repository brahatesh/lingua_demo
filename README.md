# Lingua

Lingua is a local text-based English conversation tutor built for an AI/ML for Leaders assignment.
It provides five natural everyday scenarios at A1, A2, and B1. One local LLM call conducts each
learner turn. Detailed grounded linguistic assessment runs after conversation termination. Phase 2
adds persistent learner profiles, conservative skill estimates, practice priorities, and
deterministic recommendations from a catalog of fictional structured lessons.

## Requirements

- Native macOS with Python 3.12 or newer
- Existing project virtual environment
- Ollama running locally
- Ollama model `qwen3:8b`

All inference remains local. No cloud AI service is used.

## Installation

```bash
source .venv/bin/activate
python -m pip install -e '.[dev]'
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
```

Prompt and transcript logging remain disabled by default.

## Run

Start Ollama, then run:

```bash
ollama serve
lingua
```

Create or select a learner profile from the terminal menu. The menu supports conversations, skill
profiles, recommendations, recent history, preference editing, and learner switching. Use `/help`
or `/quit` during a conversation. `/quit` still triggers post-session assessment and persistence.

Learner databases remain local and are ignored by Git. Delete the configured database file to reset
all local learner profiles and history.

## Test and evaluate

```bash
python -m ruff check .
python -m ruff format --check .
python -m pytest
lingua-evaluate
python scripts/evaluate_conversations.py
python scripts/evaluate_phase2.py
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
- Voice and GUI belong to later phases.
