# Lingua — Project Instructions

## 1. Project objective

Build a local AI-powered English-learning prototype for an AI/ML for Leaders academic assignment.

The application provides structured adaptive English conversations, evaluates learner performance using a pretrained local LLM, maintains learner skill profiles, and recommends relevant structured lessons.

Conversational exercises follow predefined everyday topics and mandatory stages while adapting to the learner's instructional level and responses.

Structured lessons may include fill-in-the-blank, speaking and translation activities. Only lesson metadata and recommendations are within the implementation scope. Actual lesson execution is excluded.

## 2. Development environment

- Apple Silicon MacBook Air M5 with 24 GB unified memory.
- Native macOS execution.
- Use the existing Python virtual environment.
- Ollama for local LLM inference.
- Initial LLM: qwen3:8b.
- No paid inference APIs or cloud AI services.
- Python-first implementation.
- Maintain dependencies in pyproject.toml and record resolved dependency versions.

Verify the existing environment before making assumptions about installed software.

Do not recreate the virtual environment or initialize another Git repository unnecessarily.

## 3. Development roadmap

### Phase 1 — Conversational intelligence

- Local LLM integration.
- Structured outputs and validation.
- Predefined conversational curriculum.
- Skill taxonomy.
- Adaptive conversation controller.
- Dialogue generation.
- Conversational skill assessment.
- Terminal-based interface.
- Initial evaluation.

### Phase 2 — Learner personalization

- Persistent learner profiles.
- Skill observation history.
- Mastery estimation.
- Practice need estimation.
- Goal relevance.
- Structured lesson catalog.
- Personalized lesson recommendations.
- Cross-session adaptation.

### Phase 3 — Voice integration and application

- Local speech-to-text.
- Local text-to-speech.
- Graphical learner interface.
- Automatic end-to-end voice interaction.
- Performance dashboard.
- Lesson recommendations.
- Consolidated evaluation.

The core prototype must be assignment-ready at the end of Phase 3.

### Phase 4 — Optional AI Factory Mode

- Visualize actual automatic pipeline execution.
- Display model inputs and structured outputs.
- Display conversation state transitions.
- Display learner profile updates.
- Explain recommendation calculations.
- Display component execution timings.

AI Factory Mode is an optional enhancement and must not delay completion of the core prototype.

Only implement the currently authorized phase.

Do not begin subsequent phases without explicit user approval.

## 4. Architectural principles

- Keep the architecture simple, modular and maintainable.
- Separate business logic, model inference, data persistence and presentation.
- Prefer deterministic application logic for curriculum progression, learner modeling and recommendation ranking.
- Use the LLM for natural dialogue generation and contextual assessment.
- Validate structured LLM responses using explicit Pydantic schemas.
- Keep curriculum definitions, skill taxonomy and lesson metadata separate from application logic.
- Keep model names, prompts, thresholds and recommendation weights configurable.
- Use one shared application pipeline.
- All pipeline execution must be automatic.
- Introduce lightweight structured logging and component timing during implementation.
- Defer AI Factory visualization until Phase 4.
- Avoid unnecessary abstractions and speculative infrastructure.

## 5. Scope restrictions

- Do not train or fine-tune custom models.
- Do not download unnecessary datasets.
- Do not introduce agent frameworks, microservices, vector databases or complex infrastructure unless explicitly authorized.
- Do not implement actual fill-in-the-blank, speaking or translation lessons.
- Do not conduct extensive model comparisons or hyperparameter experiments.
- Do not implement manual step-by-step pipeline execution.
- Do not introduce features unrelated to the current phase.
- Prefer a working, understandable prototype over unnecessary optimization.
- Do not repeatedly redesign working components without a demonstrated need.

## 6. Code quality and formatting

All code must be readable, consistently formatted, appropriately documented and maintainable.

### Python standards

- Follow PEP 8 naming and style conventions.
- Use four spaces for indentation.
- Use double quotes for strings where practical.
- Use a target line length of 100 characters.
- Use descriptive variable, function, class and module names.
- Use type hints for public functions and methods.
- Use appropriate data models rather than unstructured dictionaries where practical.
- Keep functions focused on a clearly defined responsibility.
- Prefer straightforward implementations over unnecessarily clever code.
- Avoid unnecessary global mutable state.
- Avoid duplicated logic.
- Remove unused imports, variables and dead code.
- Use pathlib for filesystem operations where appropriate.
- Handle errors explicitly and provide meaningful error messages.
- Avoid broad exception handling unless justified.

### Formatting and linting

Use Ruff as the project's formatter, linter and import sorter.

Configure Ruff centrally in pyproject.toml.

Enable appropriate rules covering:

- Python style.
- Unused imports and variables.
- Import sorting.
- Naming conventions.
- Modern Python syntax.
- Common programming bugs.
- Unnecessary complexity.
- Docstring conventions.

Use Google-style Python docstrings.

Do not suppress linting rules or add blanket noqa comments merely to pass checks.

Any necessary rule suppression must be narrowly scoped and justified.

Before completing a phase, execute:

```bash
python -m ruff check --fix .
python -m ruff format .
python -m ruff check .
python -m ruff format --check .
python -m pytest
```

All final linting, formatting and applicable test checks must pass before committing, unless an existing unrelated failure is explicitly documented.

### Comments and docstrings

- Include meaningful module-level docstrings.
- Document public classes and functions.
- Document parameters, return values and raised exceptions where appropriate.
- Explain important assumptions, algorithms and business rules.
- Explain non-obvious implementation decisions using inline comments.
- Explain the rationale behind mathematical formulas and configurable thresholds.
- Document model-specific behavior, limitations and fallback mechanisms.
- Document complex state transitions and validation logic.
- Keep comments synchronized with the implementation.
- Do not add redundant comments that merely restate obvious code.
- Do not leave misleading or obsolete comments.

Pay particular attention to documentation of:

- LLM prompting and structured output validation.
- Conversation progression and adaptation rules.
- Learner skill observations.
- Mastery and practice need calculations.
- Goal relevance calculations.
- Lesson eligibility and recommendation ranking.
- Speech processing and model integration.

## 7. Testing and verification

Use pytest for automated testing.

- Write tests for important business logic and edge cases.
- Use deterministic fixtures for recommendation and state-machine tests.
- Use mocked LLM responses for ordinary unit tests.
- Separate actual local model integration tests from deterministic unit tests.
- Test malformed structured responses and unavailable inference services.
- Test correct, incorrect, assisted and uncertain learner observations.
- Test insufficient evidence and cold-start learner profiles.
- Test conversation progression and termination conditions.
- Test lesson eligibility and ranking.
- Verify functionality using actual local inference where required by the phase.
- Do not claim a feature works solely because mocked tests pass.
- Never fabricate evaluation results, performance metrics or completed tests.
- Report actual measured results and known limitations.

Do not weaken meaningful tests simply to obtain passing results.

## 8. Internal development documentation

Maintain internal development documentation in:

`development_docs/`

This directory is intentionally excluded from Git.

Create and maintain the following Markdown files as appropriate:

- PROJECT_OVERVIEW.md — project objectives, requirements and scope.
- ROADMAP.md — development phases and completion gates.
- ARCHITECTURE.md — current implemented architecture and data flow.
- DECISIONS.md — important technical decisions and rationale.
- STATUS.md — current implementation status and remaining work.
- EVALUATION.md — evaluation methodology, actual results and limitations.

Maintain phase-specific documentation in:

- development_docs/phases/phase_01/
- development_docs/phases/phase_02/
- development_docs/phases/phase_03/
- development_docs/phases/phase_04/

Each authorized phase should contain:

- PLAN.md — implementation plan, requirements and acceptance criteria.
- PROGRESS.md — completed tasks, remaining tasks and blockers.
- REPORT.md — final implementation, verification and handover report.

### Documentation workflow

At the beginning of a phase:

1. Read AGENTS.md.
2. Read STATUS.md and relevant existing development documentation.
3. Review the previous phase's REPORT.md, if available.
4. Create or update the current phase's PLAN.md.
5. Implement only the authorized phase.

During implementation:

- Update PROGRESS.md after meaningful milestones.
- Update STATUS.md to reflect actual project progress.
- Update ARCHITECTURE.md when the architecture changes.
- Record significant technical decisions in DECISIONS.md.
- Record actual evaluation results in EVALUATION.md.
- Document blockers and unresolved issues.

At the end of a phase:

- Complete REPORT.md.
- Update STATUS.md.
- Verify that documentation matches the actual implementation.
- Record remaining limitations and recommended next steps.

### Documentation quality

- Use clear Markdown headings and tables where useful.
- Keep documentation concise and actionable.
- Avoid unnecessarily lengthy plans or reports.
- Avoid duplicating information between documents.
- Reference existing documentation rather than repeating it.
- Clearly distinguish proposed, implemented and verified functionality.
- Record actual technical decisions and measurable results.
- Do not generate detailed implementation plans for unauthorized future phases.
- Do not treat documentation updates as a substitute for implementation or testing.

Internal development documentation must remain available locally between Codex conversations.

Do not force-add the ignored development_docs directory to Git.

## 9. Public repository documentation

Maintain a concise README.md in the Git repository containing:

- Project overview.
- Implemented functionality.
- System requirements.
- Installation instructions.
- Configuration instructions.
- Application execution instructions.
- Testing instructions.
- Known limitations.

Update README.md as the implemented application evolves.

Commit reproducible evaluation scripts, authored test fixtures and sanitized final evaluation results where appropriate.

Keep detailed internal plans and development notes in development_docs instead of cluttering the public repository.

## 10. Data and privacy

- Use authored or synthetic evaluation examples initially.
- Do not commit model weights, caches or virtual environments.
- Do not commit credentials or secrets.
- Do not commit private learner data, recordings or sensitive prompts and traces.
- Keep local learner databases excluded from Git.
- Commit only sanitized evaluation results and reproducible test fixtures.
- Keep all application inference local.
- Make detailed prompt and transcript logging optional and disabled by default.
- Do not expose the application publicly without explicit authorization.

## 11. Development workflow

- Work incrementally within the authorized phase.
- Inspect existing code and configuration before modifying them.
- Make reasonable implementation decisions without unnecessary clarification.
- Avoid repeated experimentation when a straightforward solution meets the project requirements.
- Do not overwrite or discard existing user changes.
- Maintain readable, focused code changes.
- Run relevant tests and verification checks.
- Report actual results and known limitations.
- Use descriptive Conventional Commits.
- Commit and push completed phase changes to the development branch.
- Verify the remote commit and report working-tree status.
- Do not force-push or merge branches without explicit authorization.
- Stop at the phase boundary and wait for explicit approval before proceeding.

## 12. Phase completion requirements

Before declaring a phase complete:

- Verify all authorized functionality.
- Run applicable deterministic and integration tests.
- Run final Ruff linting and formatting checks.
- Verify that the application can be executed using documented instructions.
- Update public and internal documentation.
- Record actual evaluation results.
- Verify that private data and ignored files are not staged.
- Commit and push authorized changes.
- Verify the remote commit.
- Report the final working-tree status.

## 13. Final phase reporting

Provide a concise completion report containing:

- Implemented functionality.
- How to run the application.
- Tests and actual results.
- Linting and formatting results.
- Relevant measured evaluation metrics.
- Important design decisions.
- Known limitations and unverified assumptions.
- Files or configuration requiring user attention.
- Internal phase report location.
- Commit SHA and remote branch.
- Working-tree status.

Do not generate redundant documentation or large intermediate reports.

After completing the authorized phase, stop and await explicit user approval.