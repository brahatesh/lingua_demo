"""Tests for scenario and taxonomy resources."""

from lingua.content import load_curriculum, load_legacy_skill_mapping, load_taxonomy
from lingua.models import InstructionalLevel


def test_content_loads_and_cross_references() -> None:
    taxonomy = load_taxonomy()
    scenarios = load_curriculum(taxonomy)
    mapping = load_legacy_skill_mapping()

    assert len(taxonomy) == 12
    assert len(mapping) == 21
    assert set(scenarios) == {"introductions", "restaurant", "weekend", "directions", "shopping"}
    assert all(set(item.level_guidance) == set(InstructionalLevel) for item in scenarios.values())
    assert mapping["irregular_past_tense"] == "past_tense"
    assert mapping["forms_of_be"] == "subject_verb_agreement"


def test_authoritative_scenario_context_is_present() -> None:
    scenarios = load_curriculum()
    restaurant = scenarios["restaurant"].context
    directions = scenarios["directions"].context
    shopping = scenarios["shopping"].context

    assert restaurant["menu"] and restaurant["payment"]
    assert "Central Station" in directions["landmarks"]
    assert shopping["products"] and shopping["returns"]
