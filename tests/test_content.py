"""Tests for authored taxonomy and curriculum."""

from lingua.content import load_curriculum, load_taxonomy
from lingua.models import InstructionalLevel


def test_content_loads_and_cross_references() -> None:
    taxonomy = load_taxonomy()
    curriculum = load_curriculum(taxonomy)

    assert len(taxonomy) == 21
    assert set(curriculum) == {
        "introductions",
        "restaurant",
        "weekend",
        "directions",
        "shopping",
    }
    assert all(len(exercise.stages) == 5 for exercise in curriculum.values())
    assert all(exercise.levels == set(InstructionalLevel) for exercise in curriculum.values())
