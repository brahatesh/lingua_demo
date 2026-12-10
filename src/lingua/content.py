"""Load and cross-validate taxonomy and curriculum JSON resources."""

import json
from importlib.resources import files

from pydantic import TypeAdapter

from lingua.models import ExerciseDefinition, SkillDefinition


class ContentError(ValueError):
    """Raised when authored curriculum content is inconsistent."""


def _load_json(name: str) -> object:
    resource = files("lingua.data").joinpath(name)
    return json.loads(resource.read_text(encoding="utf-8"))


def load_taxonomy() -> dict[str, SkillDefinition]:
    """Load taxonomy indexed by stable identifier.

    Returns:
        Validated skill definitions.

    Raises:
        ContentError: If identifiers are duplicated.

    """
    skills = TypeAdapter(list[SkillDefinition]).validate_python(_load_json("skills.json"))
    indexed = {skill.skill_id: skill for skill in skills}
    if len(indexed) != len(skills):
        raise ContentError("taxonomy contains duplicate skill identifiers")
    return indexed


def load_curriculum(
    taxonomy: dict[str, SkillDefinition] | None = None,
) -> dict[str, ExerciseDefinition]:
    """Load exercises and verify all target skills exist."""
    supported = taxonomy or load_taxonomy()
    exercises = TypeAdapter(list[ExerciseDefinition]).validate_python(_load_json("curriculum.json"))
    indexed = {exercise.exercise_id: exercise for exercise in exercises}
    if len(indexed) != len(exercises):
        raise ContentError("curriculum contains duplicate exercise identifiers")
    for exercise in exercises:
        unknown = set(exercise.target_skills) - supported.keys()
        if unknown:
            raise ContentError(f"{exercise.exercise_id} references unknown skills: {unknown}")
        stage_ids = [stage.stage_id for stage in exercise.stages]
        if len(stage_ids) != len(set(stage_ids)):
            raise ContentError(f"{exercise.exercise_id} contains duplicate stage identifiers")
    return indexed
