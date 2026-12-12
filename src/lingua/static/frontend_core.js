export function requestIsCurrent(requestGeneration, requestSession, state) {
  return requestGeneration === state.generation &&
    requestSession === state.sessionId &&
    !["assessing", "completed"].includes(state.voiceState);
}

export function profilePayload(formValues, currentLearner = null) {
  const selectedGoals = formValues.secondary_goals;
  const secondaryGoals = Array.isArray(selectedGoals)
    ? selectedGoals
    : selectedGoals ? [selectedGoals] : currentLearner?.secondary_goals || [];
  return {...formValues, secondary_goals: secondaryGoals};
}

export function deduplicateTranscriptFeedback(groups = []) {
  return groups.map((group) => {
    const corrections = [];
    const seen = new Map();
    for (const correction of group.corrections || []) {
      const key = [correction.start, correction.end, correction.evidence, correction.correction].join("\u0000");
      const existing = seen.get(key);
      if (existing) {
        if (!existing.skill_names.includes(correction.skill_name)) {
          existing.skill_names.push(correction.skill_name);
          existing.skill_name = existing.skill_names.join(", ");
        }
        continue;
      }
      const copy = {...correction, skill_names: [correction.skill_name]};
      seen.set(key, copy);
      corrections.push(copy);
    }
    return {...group, corrections};
  });
}

export function correctionCount(groups = []) {
  return deduplicateTranscriptFeedback(groups).reduce((total, group) => total + group.corrections.length, 0);
}
