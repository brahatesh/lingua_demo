# Lingua

Lingua is a local, text-based adaptive English conversation tutor built for an AI/ML for Leaders
academic assignment. Phase 1 provides five predefined everyday scenarios at A1, A2, and B1,
structured local-LLM assessment, deterministic conversation progression, temporary difficulty
adaptation, and session summaries.

## Requirements

- Native macOS with Python 3.12 or newer
- Ollama running locally
- Ollama model `qwen3:8b`

All inference remains local. No cloud AI service is used.

## Installation

Use the existing virtual environment:

```bash
source .venv/bin/activate
python -m pip install -e '.[dev]'
ollama pull qwen3:8b
```

## Configuration

Settings use `LINGUA_` environment variables. Defaults include:

```text
LINGUA_MODEL=qwen3:8b
LINGUA_OLLAMA_HOST=http://127.0.0.1:11434
LINGUA_CONTEXT_LENGTH=4096
LINGUA_ASSESSMENT_TEMPERATURE=0.0
LINGUA_DIALOGUE_TEMPERATURE=0.5
LINGUA_REQUEST_TIMEOUT_SECONDS=120
LINGUA_STRUCTURED_RETRIES=2
LINGUA_LOG_LEVEL=WARNING
LINGUA_LOG_PROMPTS=false
LINGUA_LOG_TRANSCRIPTS=false
```

Prompt and transcript logging stay disabled by default.

## Run

Start Ollama, then run:

```bash
ollama serve
lingua
```

Within a conversation, use `/help`, `/assessment`, or `/quit`.

## Test

```bash
python -m ruff check .
python -m ruff format --check .
python -m pytest
```

Run authored local-model evaluation with:

```bash
lingua-evaluate
python scripts/evaluate_conversations.py
```

## Known limitations

- Instructional levels guide content but are not certified CEFR assessments.
- Model assessment quality depends on local `qwen3:8b` behavior.
- Fresh holdout error detection remains limited: 60.0% precision and 42.9% recall.
- Phase 1 stores sessions only in memory.
- Lesson recommendations, voice, and GUI belong to later phases.
