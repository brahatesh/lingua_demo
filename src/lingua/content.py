"""Load and cross-validate taxonomy, mappings, and scenarios."""

import json
from importlib.resources import files

from pydantic import TypeAdapter

from lingua.models import ScenarioDefinition, SkillDefinition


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
