"""Run mapped authored cases against post-session linguistic assessment."""

import json
from collections import Counter
from importlib.metadata import version
from importlib.resources import files
from statistics import mean, median

from pydantic import BaseModel, Field

from lingua.content import load_legacy_skill_mapping
from lingua.models import InstructionalLevel, LearnerTurn, ObservationOutcome
from lingua.service import TutorService


class ErrorExpectation(BaseModel):
    """One authored legacy error occurrence."""

    skill_id: str
    valid_corrections: set[str] = Field(default_factory=set)


class EvaluationCase(BaseModel):
    """Compatible view of historical authored cases."""

    case_id: str
    split: str
    exercise_id: str
    level: InstructionalLevel
    text: str
    error_skills: list[str] = Field(default_factory=list)
    valid_corrections: set[str] = Field(default_factory=set)
    error_occurrences: list[ErrorExpectation] = Field(default_factory=list)

    def errors(self) -> list[ErrorExpectation]:
        """Return occurrence labels from old and refined fixtures."""
        return self.error_occurrences or [
            ErrorExpectation(skill_id=item, valid_corrections=self.valid_corrections)
            for item in self.error_skills
        ]


def _ratio(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def load_cases(split: str = "evaluation") -> list[EvaluationCase]:
    """Load preserved historical fixtures without changing their labels."""
    raw: list[dict[str, object]] = []
    for name in ("evaluation_cases.json", "refinement_cases.json"):
        raw.extend(json.loads(files("lingua.data").joinpath(name).read_text()))
    return [case for item in raw if (case := EvaluationCase.model_validate(item)).split == split]


def run_evaluation(split: str = "evaluation") -> dict[str, object]:
    """Evaluate mapped errors, validity, grounding, corrections, coverage, and latency."""
    service = TutorService()
    service.llm.check_model()
    mapping = load_legacy_skill_mapping()
    true_positive = false_positive = false_negative = 0
    correction_valid = correction_total = 0
    valid_batches = rejected = prompt_tokens = generated_tokens = 0
    latencies: list[float] = []
    details: list[dict[str, object]] = []
    cases = load_cases(split)
    for case in cases:
        expected_items = case.errors()
        expected = Counter(mapping[item.skill_id] for item in expected_items)
        session = service.start_session(
            "evaluation", "not specified", case.level, "evaluation", case.exercise_id
        )
        session.state.learner_turns = [
            LearnerTurn(
                turn_id=1,
                learner_response=case.text,
                preceding_tutor_response="Please respond naturally in this scenario.",
            )
        ]
        service.terminate(session)
        service.assess_session(session)
        batch = session.assessment_batches[0]
        valid_batches += not batch.failed
        rejected += len(batch.rejected_observations)
        prompt_tokens += batch.prompt_tokens
        generated_tokens += batch.generated_tokens
        latencies.append(batch.duration_ms)
        predicted_items = [
            item for item in batch.observations if item.outcome == ObservationOutcome.INCORRECT
        ]
        predicted = Counter(item.skill_id for item in predicted_items)
        true_positive += sum((expected & predicted).values())
        false_positive += sum((predicted - expected).values())
        false_negative += sum((expected - predicted).values())
        for observation in predicted_items:
            candidates = [
                item for item in expected_items if mapping[item.skill_id] == observation.skill_id
            ]
            if not candidates:
                continue
            correction_total += 1
            normalized = (observation.correction or "").casefold()
            correction_valid += any(
                accepted.casefold() in normalized or normalized in accepted.casefold()
                for item in candidates
                for accepted in item.valid_corrections
            )
        details.append(
            {
                "case_id": case.case_id,
                "valid": not batch.failed,
                "expected_mapped_errors": list(expected.elements()),
                "predicted_errors": list(predicted.elements()),
                "observations": [item.model_dump(mode="json") for item in batch.observations],
                "rejected_observations": batch.rejected_observations,
                "latency_ms": batch.duration_ms,
            }
        )
    precision = _ratio(true_positive, true_positive + false_positive)
    recall = _ratio(true_positive, true_positive + false_negative)
    return {
        "model": service.settings.assessment_model,
        "ollama_client_version": version("ollama"),
        "split": split,
        "sample_count": len(cases),
        "structured_validity": {
            "numerator": valid_batches,
            "denominator": len(cases),
            "rate": _ratio(valid_batches, len(cases)),
        },
        "error_detection": {
            "true_positive": true_positive,
            "false_positive": false_positive,
            "false_negative": false_negative,
            "precision": precision,
            "recall": recall,
            "f1": _ratio(2 * precision * recall, precision + recall),
        },
        "correction_validity": {
            "numerator": correction_valid,
            "denominator": correction_total,
            "rate": _ratio(correction_valid, correction_total),
        },
        "rejected_observations": rejected,
        "coverage": {"assessed_turns": valid_batches, "total_turns": len(cases)},
        "usage": {"prompt_tokens": prompt_tokens, "generated_tokens": generated_tokens},
        "batch_latency_ms": {"mean": mean(latencies), "median": median(latencies)},
        "per_case": details,
        "limitations": [
            "Historical labels are development-exposed and mapped to broader categories.",
            "Broader-category agreement does not prove improved linguistic reasoning.",
            "No independent expert validation was performed.",
        ],
    }


def main() -> None:
    """Print machine-readable exposed evaluation results."""
    print(json.dumps(run_evaluation(), indent=2))


if __name__ == "__main__":
    main()
