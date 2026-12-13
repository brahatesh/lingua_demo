import assert from "node:assert/strict";
import test from "node:test";

import {
  assessmentCoverage,
  correctionCount,
  deduplicateTranscriptFeedback,
  profilePayload,
  requestIsCurrent,
  sessionEventIsCurrent,
  sessionIsCurrent,
} from "../../src/lingua/static/frontend_core.js";

test("stale and completed voice responses are rejected", () => {
  const active = {generation: 4, sessionId: "session-2", voiceState: "processing"};
  assert.equal(requestIsCurrent(4, "session-2", active), true);
  assert.equal(requestIsCurrent(3, "session-2", active), false);
  assert.equal(requestIsCurrent(4, "session-1", active), false);
  assert.equal(requestIsCurrent(4, "session-2", {...active, voiceState: "assessing"}), false);
});

test("assessment events use session identity while conversation responses keep lifecycle guard", () => {
  const assessing = {generation: 4, sessionId: "session-2", voiceState: "assessing"};
  assert.equal(requestIsCurrent(4, "session-2", assessing), false);
  assert.equal(sessionIsCurrent(4, "session-2", assessing), true);
  assert.equal(sessionEventIsCurrent("assessment_batch", 4, "session-2", assessing), true);
  assert.equal(sessionEventIsCurrent("complete", 4, "session-2", assessing), true);
  assert.equal(sessionEventIsCurrent("failed", 4, "session-2", assessing), true);
  assert.equal(sessionEventIsCurrent("complete", 4, "session-2", {...assessing, voiceState: "recoverable_error"}), true);
  assert.equal(sessionEventIsCurrent("complete", 3, "session-2", assessing), false);
  assert.equal(sessionEventIsCurrent("complete", 4, "session-old", assessing), false);
});

test("assessment coverage deduplicates turns and successful retry supersedes failure", () => {
  const events = [
    {type: "assessment_batch", data: {attempt: 1, turn_ids: [1, 2], failed: false, transcript_feedback: [{turn_id: 1}]}},
    {type: "assessment_batch", data: {attempt: 1, turn_ids: [3], failed: true}},
    {type: "assessment_batch", data: {attempt: 2, turn_ids: [2, 3], failed: false, transcript_feedback: [{turn_id: 3}]}},
  ];
  assert.deepEqual(assessmentCoverage(events, 2), {
    assessedTurnIds: [1, 2, 3],
    failedTurnIds: [],
    transcriptFeedback: [{turn_id: 3}],
  });
});

test("profile updates retain goals and accept explicit replacements", () => {
  const learner = {secondary_goals: ["travel", "career"]};
  assert.deepEqual(profilePayload({display_name: "Alex"}, learner).secondary_goals, ["travel", "career"]);
  assert.deepEqual(profilePayload({secondary_goals: ["social"]}, learner).secondary_goals, ["social"]);
  assert.deepEqual(profilePayload({secondary_goals: []}, learner).secondary_goals, []);
});

test("review deduplicates identical corrections and retains skill labels", () => {
  const feedback = [{
    turn_id: 7,
    corrections: [
      {start: 2, end: 6, evidence: "goed", correction: "went", skill_name: "Past tense"},
      {start: 2, end: 6, evidence: "goed", correction: "went", skill_name: "Verb forms"},
      {start: 10, end: 14, evidence: "a car", correction: "the car", skill_name: "Articles"},
    ],
  }];
  const deduplicated = deduplicateTranscriptFeedback(feedback);
  assert.equal(correctionCount(feedback), 2);
  assert.equal(deduplicated[0].corrections[0].skill_name, "Past tense, Verb forms");
  assert.equal(deduplicated[0].corrections[1].skill_name, "Articles");
});
