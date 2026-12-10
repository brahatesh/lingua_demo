"""Run fixed authored assessment cases against the configured local model."""

import json
from dataclasses import dataclass
from importlib.resources import files
from statistics import mean

from pydantic import BaseModel, Field

from lingua.config import Settings
from lingua.llm import InferenceError
from lingua.models import InstructionalLevel, ObservationOutcome
from lingua.service import TutorService


class EvaluationCase(BaseModel):
    """Authored expected behavior for one isolated learner response."""

    case_id: str
    split: str
    exercise_id: str
    level: InstructionalLevel
    stage_index: int
    text: str
    objective_complete: bool
    error_skills: set[str]
    valid_corrections: set[str] = Field(default_factory=set)


@dataclass
class Counts:
    """Mutable binary classification counts."""

    true_positive: int = 0
    false_positive: int = 0
    false_negative: int = 0


def _ratio(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def load_cases(split: str = "evaluation") -> list[EvaluationCase]:
    """Load the immutable authored case split."""
    path = files("lingua.data").joinpath("evaluation_cases.json")
    cases = [EvaluationCase.model_validate(item) for item in json.loads(path.read_text())]
    return [case for case in cases if case.split == split]


def run_evaluation(split: str = "evaluation") -> dict[str, object]:
    """Run local model assessment and calculate transparent occurrence metrics."""
    service = TutorService(Settings())
    service.llm.check_model()
    cases = load_cases(split)
    detection = Counts()
    correction_total = 0
    correction_valid = 0
    correct_false_alert_cases = 0
    objective_correct = 0
    first_attempt_valid = 0
    eventual_valid = 0
    latencies: list[float] = []
    failures: list[dict[str, str]] = []

    for case in cases:
        session = service.start_session(
            "evaluation", "not specified", case.level, "evaluation", case.exercise_id
        )
        session.state.stage_index = case.stage_index
        try:
            assessment = service.llm.assess(
                session, service.curriculum[case.exercise_id], case.text
            )
        except InferenceError as error:
            failures.append({"case_id": case.case_id, "error": str(error)})
            continue
        eventual_valid += 1
        first_attempt_valid += service.llm.last_assessment_attempts == 1
        latencies.extend(session.timings_ms.get("assessment", []))
        predicted = {
            item.skill_id
            for item in assessment.skill_observations
            if item.outcome == ObservationOutcome.INCORRECT
        }
        detection.true_positive += len(predicted & case.error_skills)
        detection.false_positive += len(predicted - case.error_skills)
        detection.false_negative += len(case.error_skills - predicted)
        correct_false_alert_cases += not case.error_skills and bool(predicted)
        objective_correct += (assessment.objective_status == "complete") == case.objective_complete
        for observation in assessment.skill_observations:
            if observation.outcome != ObservationOutcome.INCORRECT:
                continue
            correction_total += 1
            normalized = (observation.correction or "").casefold()
            correction_valid += any(
                expected.casefold() in normalized or normalized in expected.casefold()
                for expected in case.valid_corrections
            )

    precision = _ratio(detection.true_positive, detection.true_positive + detection.false_positive)
    recall = _ratio(detection.true_positive, detection.true_positive + detection.false_negative)
    return {
        "split": split,
        "sample_count": len(cases),
        "valid_count": eventual_valid,
        "first_attempt_structured_validity": _ratio(first_attempt_valid, len(cases)),
        "eventual_structured_validity": _ratio(eventual_valid, len(cases)),
        "error_detection_precision": precision,
        "error_detection_recall": recall,
        "error_detection_f1": _ratio(2 * precision * recall, precision + recall),
        "correct_response_false_alert_rate": _ratio(
            correct_false_alert_cases,
            sum(not case.error_skills for case in cases),
        ),
        "valid_correction_rate": _ratio(correction_valid, correction_total),
        "objective_accuracy": _ratio(objective_correct, eventual_valid),
        "mean_assessment_latency_ms": mean(latencies) if latencies else None,
        "failures": failures,
    }


def main() -> None:
    """Run fixed evaluation split and print machine-readable results."""
    print(json.dumps(run_evaluation(), indent=2))


if __name__ == "__main__":
    main()
