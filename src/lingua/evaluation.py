"""Run authored assessment cases against the configured local model."""

import json
from collections import Counter
from importlib.metadata import version
from importlib.resources import files
from statistics import mean, median

from pydantic import BaseModel, Field

from lingua.config import Settings
from lingua.llm import InferenceError
from lingua.models import InstructionalLevel, ObservationOutcome
from lingua.service import TutorService


class ErrorExpectation(BaseModel):
    """One authored error occurrence and accepted corrections."""

    skill_id: str
    valid_corrections: set[str] = Field(default_factory=set)


class EvaluationCase(BaseModel):
    """Authored expected behavior for one isolated learner response."""

    case_id: str
    split: str
    exercise_id: str
    level: InstructionalLevel
    stage_index: int
    text: str
    objective_complete: bool
    error_skills: list[str] = Field(default_factory=list)
    valid_corrections: set[str] = Field(default_factory=set)
    error_occurrences: list[ErrorExpectation] = Field(default_factory=list)
    success_skills: list[str] = Field(default_factory=list)
    success_opportunity_skills: list[str] = Field(default_factory=list)

    def expected_errors(self) -> list[ErrorExpectation]:
        """Return occurrence labels, retaining compatibility with exposed fixtures."""
        if self.error_occurrences:
            return self.error_occurrences
        return [
            ErrorExpectation(skill_id=skill_id, valid_corrections=self.valid_corrections)
            for skill_id in self.error_skills
        ]


def _ratio(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def load_cases(split: str = "evaluation") -> list[EvaluationCase]:
    """Load authored cases from baseline and refinement fixtures."""
    case_data: list[dict[str, object]] = []
    for name in ("evaluation_cases.json", "refinement_cases.json"):
        path = files("lingua.data").joinpath(name)
        case_data.extend(json.loads(path.read_text()))
    cases = [EvaluationCase.model_validate(item) for item in case_data]
    return [case for case in cases if case.split == split]


def _correction_matches(correction: str | None, expected: set[str]) -> bool:
    """Compare one correction only with its associated authored error."""
    if not correction or not expected:
        return False
    normalized = correction.casefold()
    return any(
        authored.casefold() in normalized or normalized in authored.casefold()
        for authored in expected
    )


def run_evaluation(split: str = "evaluation") -> dict[str, object]:
    """Run local assessment and report conditional and end-to-end metrics."""
    settings = Settings()
    service = TutorService(settings)
    service.llm.check_model()
    cases = load_cases(split)
    true_positive = false_positive = false_negative = 0
    conditional_false_negative = 0
    correction_valid = correction_total = 0
    false_alert_cases = correct_cases = 0
    objective_correct = objective_denominator = 0
    first_attempt_valid = eventual_valid = 0
    rejected_count = invalid_skill_count = predicted_observation_count = 0
    success_true_positive = success_false_positive = success_false_negative = 0
    case_latencies: list[float] = []
    prompt_tokens = generated_tokens = 0
    per_case: list[dict[str, object]] = []

    for case in cases:
        expected = case.expected_errors()
        expected_counts = Counter(item.skill_id for item in expected)
        session = service.start_session(
            "evaluation", "not specified", case.level, "evaluation", case.exercise_id
        )
        session.state.stage_index = case.stage_index
        try:
            assessment = service.llm.assess(
                session, service.curriculum[case.exercise_id], case.text
            )
        except InferenceError as error:
            false_negative += sum(expected_counts.values())
            per_case.append(
                {
                    "case_id": case.case_id,
                    "valid": False,
                    "expected_errors": list(expected_counts.elements()),
                    "error": str(error),
                }
            )
            case_latencies.append(sum(session.timings_ms.get("assessment", [])))
            continue

        eventual_valid += 1
        first_attempt_valid += service.llm.last_assessment_attempts == 1
        objective_denominator += 1
        objective_correct += (
            assessment.objective_status.value == "complete"
        ) == case.objective_complete
        rejected = service.llm.last_rejected_observations
        rejected_count += len(rejected)
        invalid_skill_count += sum("unsupported skill identifier" in item for item in rejected)
        predicted_errors = [
            item
            for item in assessment.skill_observations
            if item.outcome == ObservationOutcome.INCORRECT
        ]
        predicted_counts = Counter(item.skill_id for item in predicted_errors)
        predicted_observation_count += len(assessment.skill_observations) + len(rejected)
        matched = expected_counts & predicted_counts
        case_tp = sum(matched.values())
        case_fp = sum((predicted_counts - expected_counts).values())
        case_fn = sum((expected_counts - predicted_counts).values())
        true_positive += case_tp
        false_positive += case_fp
        false_negative += case_fn
        conditional_false_negative += case_fn

        if not expected:
            correct_cases += 1
            false_alert_cases += bool(predicted_errors)

        remaining = list(expected)
        for observation in predicted_errors:
            match_index = next(
                (
                    index
                    for index, expectation in enumerate(remaining)
                    if expectation.skill_id == observation.skill_id
                ),
                None,
            )
            if match_index is None:
                continue
            expectation = remaining.pop(match_index)
            correction_total += 1
            correction_valid += _correction_matches(
                observation.correction, expectation.valid_corrections
            )

        if case.success_opportunity_skills:
            expected_success = Counter(case.success_skills)
            predicted_success = Counter(
                item.skill_id
                for item in assessment.skill_observations
                if item.outcome
                in {ObservationOutcome.CORRECT, ObservationOutcome.CORRECT_WITH_ASSISTANCE}
                and item.skill_id in case.success_opportunity_skills
            )
            success_true_positive += sum((expected_success & predicted_success).values())
            success_false_positive += sum((predicted_success - expected_success).values())
            success_false_negative += sum((expected_success - predicted_success).values())

        latency = sum(session.timings_ms.get("assessment", []))
        case_latencies.append(latency)
        for usage in service.llm.last_assessment_usage:
            prompt_tokens += int(usage["prompt_tokens"] or 0)
            generated_tokens += int(usage["generated_tokens"] or 0)
        per_case.append(
            {
                "case_id": case.case_id,
                "valid": True,
                "attempts": service.llm.last_assessment_attempts,
                "expected_errors": list(expected_counts.elements()),
                "predicted_errors": list(predicted_counts.elements()),
                "rejected_observations": list(rejected),
                "objective_correct": (assessment.objective_status.value == "complete")
                == case.objective_complete,
                "latency_ms": latency,
            }
        )

    precision_denominator = true_positive + false_positive
    conditional_recall_denominator = true_positive + conditional_false_negative
    end_to_end_recall_denominator = true_positive + false_negative
    precision = _ratio(true_positive, precision_denominator)
    conditional_recall = _ratio(true_positive, conditional_recall_denominator)
    end_to_end_recall = _ratio(true_positive, end_to_end_recall_denominator)
    success_precision_denominator = success_true_positive + success_false_positive
    success_recall_denominator = success_true_positive + success_false_negative
    return {
        "model": settings.model,
        "ollama_client_version": version("ollama"),
        "ollama_server_version": None,
        "inference_settings": {
            "assessment_temperature": settings.assessment_temperature,
            "think": False,
            "context_length": settings.context_length,
            "structured_retries": settings.structured_retries,
        },
        "split": split,
        "sample_count": len(cases),
        "first_attempt_structured_validity": {
            "numerator": first_attempt_valid,
            "denominator": len(cases),
            "rate": _ratio(first_attempt_valid, len(cases)),
        },
        "eventual_structured_validity": {
            "numerator": eventual_valid,
            "denominator": len(cases),
            "rate": _ratio(eventual_valid, len(cases)),
        },
        "invalid_skill_identifier_rate": {
            "numerator": invalid_skill_count,
            "denominator": predicted_observation_count,
            "rate": _ratio(invalid_skill_count, predicted_observation_count),
        },
        "rejected_observation_count": rejected_count,
        "conditional_error_detection": {
            "true_positive": true_positive,
            "false_positive": false_positive,
            "false_negative": conditional_false_negative,
            "precision": precision,
            "recall": conditional_recall,
            "f1": _ratio(2 * precision * conditional_recall, precision + conditional_recall),
        },
        "end_to_end_error_detection": {
            "true_positive": true_positive,
            "false_positive": false_positive,
            "false_negative": false_negative,
            "precision": precision,
            "recall": end_to_end_recall,
            "f1": _ratio(2 * precision * end_to_end_recall, precision + end_to_end_recall),
        },
        "successful_skill_observations": {
            "true_positive": success_true_positive,
            "false_positive": success_false_positive,
            "false_negative": success_false_negative,
            "precision": _ratio(success_true_positive, success_precision_denominator),
            "recall": _ratio(success_true_positive, success_recall_denominator),
        },
        "correct_response_false_alert_rate": {
            "numerator": false_alert_cases,
            "denominator": correct_cases,
            "rate": _ratio(false_alert_cases, correct_cases),
        },
        "correction_validity": {
            "numerator": correction_valid,
            "denominator": correction_total,
            "rate": _ratio(correction_valid, correction_total),
        },
        "objective_accuracy": {
            "numerator": objective_correct,
            "denominator": objective_denominator,
            "rate": _ratio(objective_correct, objective_denominator),
        },
        "usage": {"prompt_tokens": prompt_tokens, "generated_tokens": generated_tokens},
        "assessment_latency_ms": {
            "mean": mean(case_latencies) if case_latencies else None,
            "median": median(case_latencies) if case_latencies else None,
        },
        "per_case": per_case,
    }


def main() -> None:
    """Run fixed exposed evaluation split and print machine-readable results."""
    print(json.dumps(run_evaluation(), indent=2))


if __name__ == "__main__":
    main()
