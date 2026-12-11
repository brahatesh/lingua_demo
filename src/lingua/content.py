"""Load and cross-validate taxonomy, mappings, and scenarios."""

import json
from importlib.resources import files

from pydantic import TypeAdapter

from lingua.models import LearningGoal, LessonDefinition, ScenarioDefinition, SkillDefinition


class ContentError(ValueError):
    """Raised when authored content is inconsistent."""


def _load_json(name: str) -> object:
    return json.loads(files("lingua.data").joinpath(name).read_text(encoding="utf-8"))


def load_taxonomy() -> dict[str, SkillDefinition]:
    """Load current taxonomy indexed by stable identifier."""
    skills = TypeAdapter(list[SkillDefinition]).validate_python(_load_json("skills.json"))
    indexed = {skill.skill_id: skill for skill in skills}
    if len(indexed) != len(skills):
        raise ContentError("taxonomy contains duplicate skill identifiers")
    return indexed


def load_legacy_skill_mapping() -> dict[str, str]:
    """Load and validate all 21 legacy identifier mappings."""
    mapping = TypeAdapter(dict[str, str]).validate_python(_load_json("legacy_skill_mapping.json"))
    unknown = set(mapping.values()) - load_taxonomy().keys()
    if unknown:
        raise ContentError(f"legacy mapping references unknown skills: {unknown}")
    return mapping


def load_curriculum(
    taxonomy: dict[str, SkillDefinition] | None = None,
) -> dict[str, ScenarioDefinition]:
    """Load scenarios and validate target-skill references."""
    supported = taxonomy or load_taxonomy()
    scenarios = TypeAdapter(list[ScenarioDefinition]).validate_python(_load_json("curriculum.json"))
    indexed = {scenario.scenario_id: scenario for scenario in scenarios}
    if len(indexed) != len(scenarios):
        raise ContentError("curriculum contains duplicate scenario identifiers")
    for scenario in scenarios:
        unknown = set(scenario.target_skills) - supported.keys()
        if unknown:
            raise ContentError(f"{scenario.scenario_id} references unknown skills: {unknown}")
    return indexed


def load_goal_relevance(
    taxonomy: dict[str, SkillDefinition] | None = None,
) -> dict[str, dict[LearningGoal, float]]:
    """Load complete authored goal-skill relevance matrix."""
    supported = taxonomy or load_taxonomy()
    raw = TypeAdapter(dict[str, dict[LearningGoal, float]]).validate_python(
        _load_json("goal_relevance.json")
    )
    if set(raw) != set(supported):
        raise ContentError("goal relevance must cover every taxonomy skill exactly once")
    expected_goals = set(LearningGoal)
    for skill_id, values in raw.items():
        if set(values) != expected_goals:
            raise ContentError(f"goal relevance incomplete for {skill_id}")
        if any(value not in {0.0, 0.5, 1.0} for value in values.values()):
            raise ContentError(f"goal relevance has invalid value for {skill_id}")
    return raw


def load_lessons(
    taxonomy: dict[str, SkillDefinition] | None = None,
) -> dict[str, LessonDefinition]:
    """Load lesson catalog and validate identifiers, weights, and coverage."""
    supported = taxonomy or load_taxonomy()
    lessons = TypeAdapter(list[LessonDefinition]).validate_python(_load_json("lessons.json"))
    indexed = {lesson.lesson_id: lesson for lesson in lessons}
    if len(indexed) != len(lessons):
        raise ContentError("lesson catalog contains duplicate identifiers")
    coverage: set[str] = set()
    for lesson in lessons:
        unknown = set(lesson.target_skills) - set(supported)
        if unknown:
            raise ContentError(f"{lesson.lesson_id} references unknown skills: {unknown}")
        if not lesson.target_skills or any(weight <= 0 for weight in lesson.target_skills.values()):
            raise ContentError(f"{lesson.lesson_id} requires positive skill weights")
        missing_prerequisites = set(lesson.prerequisite_lessons) - set(indexed)
        if missing_prerequisites:
            raise ContentError(
                f"{lesson.lesson_id} has unknown prerequisites: {missing_prerequisites}"
            )
        coverage.update(lesson.target_skills)
    if coverage != set(supported):
        raise ContentError(f"lesson catalog lacks skill coverage: {set(supported) - coverage}")
    return indexed
