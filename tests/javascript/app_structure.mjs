import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";

const html = readFileSync("src/lingua/static/index.html", "utf8");
const script = readFileSync("src/lingua/static/app.js", "utf8");
const styles = readFileSync("src/lingua/static/styles.css", "utf8");
const translations = readFileSync("src/lingua/static/i18n.js", "utf8");

test("frontend exposes required learner views", () => {
  for (const page of ["learn", "speak", "practice", "progress"]) {
    assert.match(html, new RegExp(`id="${page}"`));
  }
  assert.match(html, /id="conversation"/);
  assert.match(html, /<section id="review"/);
  assert.doesNotMatch(html, /id="review-dialog"/);
  assert.match(html, /id="switch-dialog"/);
});

test("frontend uses existing voice lifecycle and safe transcript rendering", () => {
  for (const route of [
    "voice/start",
    "voice/turn",
    "voice/text",
    "voice/playback-complete",
    "voice/end",
    "voice/status",
    "voice/recover",
    "voice/retry-audio",
  ]) {
    assert.match(script, new RegExp(route.replace("/", "\\/")));
  }
  assert.match(script, /createTranscriptRenderer/);
  assert.doesNotMatch(script, /messages\.innerHTML/);
});

test("new sessions establish identity before SSE and reset review telemetry", () => {
  const assignment = script.indexOf("state.sessionId = data.session_id;");
  const connection = script.indexOf("connectSessionEvents();", assignment);
  assert.ok(assignment >= 0 && connection > assignment);
  for (const reset of [
    "state.reviewAttempt = 1",
    "state.recoveryAttempts = 0",
    "state.reviewEvents = []",
    "state.seenEventIds.clear()",
    "state.factoryRecords.clear()",
  ]) {
    assert.match(script, new RegExp(reset.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")));
  }
});

test("desktop layout uses bounded target dimensions without global scaling", () => {
  assert.match(styles, /grid-template-columns:\s*232px/);
  assert.match(styles, /height:\s*68px/);
  assert.match(styles, /height:\s*100dvh/);
  assert.match(styles, /width:\s*clamp\(130px,\s*18vh,\s*154px\)/);
  assert.doesNotMatch(styles, /\bzoom\s*:/);
  assert.doesNotMatch(styles, /\.app-shell[^}]*transform:\s*scale/s);
});

test("conversation and review use constrained internal scroll regions", () => {
  assert.match(styles, /\.conversation-stage\s*{[^}]*height:\s*100%[^}]*min-height:\s*0/s);
  assert.match(styles, /\.conversation-stage:has\(> details\[open\]\)/);
  assert.match(styles, /\.conversation-stage > \.text-form\s*{\s*grid-row:\s*9/);
  assert.match(styles, /#transcript\[open\][^}]*grid-template-rows:\s*auto minmax\(0, 1fr\)/);
  assert.match(styles, /#transcript\[open\]::details-content[^}]*min-height:\s*0[^}]*overflow:\s*hidden/s);
  assert.match(styles, /#transcript ol[^}]*overflow-y:\s*auto/s);
  assert.match(styles, /\.review-content\s*{[^}]*height:\s*100%[^}]*min-height:\s*0[^}]*margin:\s*0 auto[^}]*overflow-y:\s*auto/s);
  assert.match(script, /scrollIntoView\(\{block: "nearest"\}\)/);
  assert.match(script, /voice\.messages\.scrollTop = 0/);
  assert.match(script, /voice\.caption\.scrollTop = 0/);
  assert.match(script, /content\.scrollTop = 0/);
});

test("decorative metrics are explicitly identified", () => {
  assert.match(html, /Illustrative UI data; not learner metrics/);
  assert.match(script, /learn\.illustrative/);
  assert.match(translations, /Illustrative UI only/);
});
