"""Deterministic learner skill modeling and structured lesson recommendations."""

from __future__ import annotations

import math
from datetime import UTC, datetime

from lingua.config import Settings
from lingua.database import LearnerDatabase
from lingua.models import (
    ActivityType,
    LearnerProfile,
    LearningGoal,
    LessonDefinition,
    LessonRecommendation,
    MasteryClassification,
    ObservationOutcome,
    RecommendationClass,
    ScenarioDefinition,
    SkillDefinition,
    SkillProfile,
)


class PersonalizationEngine:
    """Calculate transparent profiles, priorities, recommendations, and session focus."""

    def __init__(
        self,
        settings: Settings,
        database: LearnerDatabase,
        taxonomy: dict[str, SkillDefinition],
        goal_relevance: dict[str, dict[LearningGoal, float]],
        lessons: dict[str, LessonDefinition],
    ) -> None:
        """Store validated dependencies and scoring configuration."""
        self.settings = settings
        self.database = database
        self.taxonomy = taxonomy
        self.goal_relevance = goal_relevance
        self.lessons = lessons
        self._validate_weights()

    def skill_profiles(
        self, learner: LearnerProfile, *, now: datetime | None = None
    ) -> list[SkillProfile]:
        """Calculate all 12 skill profiles from recent independent events."""
        current = (now or datetime.now(UTC)).astimezone(UTC)
        return [self._skill_profile(learner, skill, current) for skill in self.taxonomy.values()]

    def _skill_profile(
        self, learner: LearnerProfile, skill: SkillDefinition, now: datetime
    ) -> SkillProfile:
        events = self.database.mastery_events(
            learner.learner_id, skill.skill_id, self.settings.mastery_window_size
        )
        summary = self.database.observation_summary(learner.learner_id, skill.skill_id)
        correct = sum(event.outcome == ObservationOutcome.CORRECT for event in events)
        incorrect = sum(event.outcome == ObservationOutcome.INCORRECT for event in events)
        count = correct + incorrect
        estimate = (correct + 1) / (count + 2)
        sufficient = count >= self.settings.mastery_minimum_evidence
        if not sufficient:
            classification = MasteryClassification.INSUFFICIENT_EVIDENCE
            mastery = None
            weakness = None
        elif estimate < self.settings.mastery_needs_improvement_threshold:
            classification = MasteryClassification.NEEDS_IMPROVEMENT
            mastery = estimate
            weakness = 1 - estimate
        elif estimate < self.settings.mastery_proficient_threshold:
            classification = MasteryClassification.DEVELOPING
            mastery = estimate
            weakness = 1 - estimate
        else:
            classification = MasteryClassification.PROFICIENT
            mastery = estimate
            weakness = 1 - estimate
        exposure = max(0.0, 1 - count / self.settings.practice_exposure_target)
        last_practice = summary["last_meaningful"]
        if last_practice is None:
            recency = 1.0
        else:
            elapsed_days = max(0.0, (now - last_practice.astimezone(UTC)).total_seconds() / 86400)
            recency = 1 - math.exp(-elapsed_days / self.settings.practice_recency_days)
        practice_need = _weighted_average(
            [
                (exposure, self.settings.practice_exposure_weight),
                (recency, self.settings.practice_recency_weight),
            ]
        )
        goal_score = self._goal_score(learner, skill.skill_id)
        priority_inputs = [(practice_need, self.settings.priority_practice_weight, "practice_need")]
        if weakness is not None:
            priority_inputs.append((weakness, self.settings.priority_weakness_weight, "weakness"))
        if goal_score is not None:
            priority_inputs.append(
                (goal_score, self.settings.priority_goal_weight, "goal_relevance")
            )
        denominator = sum(weight for _, weight, _ in priority_inputs)
        components = {name: value * weight / denominator for value, weight, name in priority_inputs}
        return SkillProfile(
            skill_id=skill.skill_id,
            name=skill.name,
            correct_events=correct,
            incorrect_events=incorrect,
            assisted_observations=int(summary["assisted"]),
            uncertain_observations=int(summary["uncertain"]),
            eligible_events=count,
            mastery=mastery,
            classification=classification,
            weakness=weakness,
            practice_need=min(1.0, max(0.0, practice_need)),
            goal_relevance=goal_score,
            priority_score=sum(components.values()),
            priority_components=components,
            last_meaningful_practice_at=last_practice,
            representative_evidence=list(summary["evidence"]),
            excluded_observations=int(summary["excluded"]),
        )

    def _goal_score(self, learner: LearnerProfile, skill_id: str) -> float | None:
        weighted: list[tuple[float, float]] = []
        if learner.primary_goal:
            weighted.append((self.goal_relevance[skill_id][learner.primary_goal], 2.0))
        weighted.extend(
            (self.goal_relevance[skill_id][goal], 1.0) for goal in learner.secondary_goals
        )
        return _weighted_average(weighted) if weighted else None

    def recommendations(
        self,
        learner: LearnerProfile,
        *,
        now: datetime | None = None,
        count: int | None = None,
    ) -> list[LessonRecommendation]:
        """Filter, score, classify, diversify, and explain eligible lessons."""
        profiles = {item.skill_id: item for item in self.skill_profiles(learner, now=now)}
        ranked: list[tuple[int, float, str, LessonRecommendation]] = []
        for lesson in self.lessons.values():
            if not self._eligible(lesson, learner):
                continue
            total_weight = sum(lesson.target_skills.values())
            score = (
                sum(
                    weight * profiles[skill_id].priority_score
                    for skill_id, weight in lesson.target_skills.items()
                )
                / total_weight
            )
            lesson_profiles = [profiles[skill_id] for skill_id in lesson.target_skills]
            category = _recommendation_class(lesson_profiles)
            category_focus = [
                skill_id
                for skill_id in lesson.target_skills
                if (
                    category != RecommendationClass.REMEDIATION
                    or profiles[skill_id].classification == MasteryClassification.NEEDS_IMPROVEMENT
                )
            ]
            focus = max(
                category_focus,
                key=lambda skill_id: (
                    profiles[skill_id].priority_score * lesson.target_skills[skill_id],
                    skill_id,
                ),
            )
            recommendation = LessonRecommendation(
                lesson=lesson,
                recommendation_class=category,
                score=score,
                target_skills=list(lesson.target_skills),
                explanation=self._explanation(learner, profiles[focus], lesson, category),
                score_components={
                    skill_id: profiles[skill_id].priority_score * weight / total_weight
                    for skill_id, weight in lesson.target_skills.items()
                },
            )
            class_rank = {
                RecommendationClass.REMEDIATION: 0,
                RecommendationClass.REINFORCEMENT: 1,
                RecommendationClass.EXPLORATION: 2,
            }[category]
            ranked.append((class_rank, -score, lesson.lesson_id, recommendation))
        ranked.sort(key=lambda item: item[:3])
        return _diversify_by_class(
            [item[3] for item in ranked], count or self.settings.recommendation_count
        )

    def conversation_focus(
        self, learner: LearnerProfile, scenario: ScenarioDefinition, *, now: datetime | None = None
    ) -> list[str]:
        """Select compact scenario-relevant skills before a conversation starts."""
        profiles = {item.skill_id: item for item in self.skill_profiles(learner, now=now)}
        relevant = [profiles[skill_id] for skill_id in scenario.target_skills]
        established = [
            item
            for item in relevant
            if item.classification == MasteryClassification.NEEDS_IMPROVEMENT
        ]
        pool = established or relevant
        pool.sort(key=lambda item: (-item.priority_score, item.skill_id))
        return [item.skill_id for item in pool[: self.settings.personalized_focus_count]]

    def _eligible(self, lesson: LessonDefinition, learner: LearnerProfile) -> bool:
        level_order = {"A1": 0, "A2": 1, "B1": 2}
        level_eligible = learner.level in lesson.levels or (
            lesson.remedial_for_higher_levels
            and any(
                level_order[level.value] < level_order[learner.level.value]
                for level in lesson.levels
            )
        )
        if not level_eligible:
            return False
        language_independent = any(
            activity != ActivityType.TRANSLATION for activity in lesson.activity_types
        )
        translation_available = (
            ActivityType.TRANSLATION in lesson.activity_types
            and learner.primary_language.casefold()
            in {language.casefold() for language in lesson.translation_languages}
        )
        return language_independent or translation_available

    def _explanation(
        self,
        learner: LearnerProfile,
        profile: SkillProfile,
        lesson: LessonDefinition,
        category: RecommendationClass,
    ) -> str:
        if category == RecommendationClass.EXPLORATION:
            reason = (
                "Exploratory practice: "
                f"fewer than {self.settings.mastery_minimum_evidence} independent "
                f"{profile.name} observations are available; practice need "
                f"{profile.practice_need:.0%}."
            )
        else:
            reason = (
                f"{profile.name}: {profile.correct_events} correct and "
                f"{profile.incorrect_events} incorrect independent events; "
                f"classification {profile.classification.value}."
            )
        goal = (
            f" Supports {learner.primary_goal.value}."
            if learner.primary_goal
            and self.goal_relevance[profile.skill_id][learner.primary_goal] > 0
            else ""
        )
        return f"{reason}{goal} Appropriate for {learner.level.value}: {lesson.title}."

    def _validate_weights(self) -> None:
        groups = (
            (self.settings.practice_exposure_weight, self.settings.practice_recency_weight),
            (
                self.settings.priority_weakness_weight,
                self.settings.priority_practice_weight,
                self.settings.priority_goal_weight,
            ),
        )
        if any(sum(group) <= 0 for group in groups):
            raise ValueError("scoring weight groups must have positive totals")


def _weighted_average(values: list[tuple[float, float]]) -> float:
    denominator = sum(weight for _, weight in values)
    if denominator <= 0:
        raise ValueError("cannot calculate weighted average with zero total weight")
    return sum(value * weight for value, weight in values) / denominator


def _recommendation_class(profiles: list[SkillProfile]) -> RecommendationClass:
    if any(item.classification == MasteryClassification.NEEDS_IMPROVEMENT for item in profiles):
        return RecommendationClass.REMEDIATION
    if any(item.classification != MasteryClassification.INSUFFICIENT_EVIDENCE for item in profiles):
        return RecommendationClass.REINFORCEMENT
    return RecommendationClass.EXPLORATION


def _diversify_by_class(
    ranked: list[LessonRecommendation], count: int
) -> list[LessonRecommendation]:
    selected: list[LessonRecommendation] = []
    for category in RecommendationClass:
        covered: set[str] = set()
        remaining = [item for item in ranked if item.recommendation_class == category]
        while remaining and len(selected) < count:
            diverse = next(
                (item for item in remaining if set(item.target_skills) - covered), remaining[0]
            )
            selected.append(diverse)
            covered.update(diverse.target_skills)
            remaining.remove(diverse)
    return selected
