import assert from "node:assert/strict";
import test from "node:test";

import {
  correctionCount,
  deduplicateTranscriptFeedback,
  profilePayload,
  requestIsCurrent,
} from "../../src/lingua/static/frontend_core.js";

test("stale and completed voice responses are rejected", () => {
  const active = {generation: 4, sessionId: "session-2", voiceState: "processing"};
  assert.equal(requestIsCurrent(4, "session-2", active), true);
  assert.equal(requestIsCurrent(3, "session-2", active), false);
  assert.equal(requestIsCurrent(4, "session-1", active), false);
  assert.equal(requestIsCurrent(4, "session-2", {...active, voiceState: "assessing"}), false);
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
