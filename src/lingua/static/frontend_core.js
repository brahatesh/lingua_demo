export function requestIsCurrent(requestGeneration, requestSession, state) {
  return sessionIsCurrent(requestGeneration, requestSession, state) &&
    !["assessing", "completed"].includes(state.voiceState);
}

export function sessionIsCurrent(requestGeneration, requestSession, state) {
  return requestGeneration === state.generation && requestSession === state.sessionId;
}

export function sessionEventIsCurrent(eventType, requestGeneration, requestSession, state) {
  if (!sessionIsCurrent(requestGeneration, requestSession, state)) return false;
  if (eventType === "conversation_stage") return state.voiceState !== "completed";
  return ["assessing", "recoverable_error", "completed"].includes(state.voiceState);
}

export function assessmentCoverage(events = [], currentAttempt = 1) {
  const statusByTurn = new Map();
  let transcriptFeedback = [];
  for (const event of events) {
    if (event.type !== "assessment_batch" || (event.data.attempt || 1) > currentAttempt) continue;
    for (const turnId of event.data.turn_ids || []) {
      const previous = statusByTurn.get(turnId);
      if (!event.data.failed || previous !== "assessed") {
        statusByTurn.set(turnId, event.data.failed ? "failed" : "assessed");
      }
    }
    if (!event.data.failed && event.data.transcript_feedback) {
      transcriptFeedback = event.data.transcript_feedback;
    }
  }
  return {
    assessedTurnIds: [...statusByTurn.entries()]
      .filter(([, status]) => status === "assessed")
      .map(([turnId]) => turnId),
    failedTurnIds: [...statusByTurn.entries()]
      .filter(([, status]) => status === "failed")
      .map(([turnId]) => turnId),
    transcriptFeedback,
  };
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
