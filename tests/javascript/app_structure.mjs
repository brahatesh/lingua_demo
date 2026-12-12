import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";

const html = readFileSync("src/lingua/static/index.html", "utf8");
const script = readFileSync("src/lingua/static/app.js", "utf8");
const styles = readFileSync("src/lingua/static/styles.css", "utf8");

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

test("desktop layout uses bounded target dimensions without global scaling", () => {
  assert.match(styles, /grid-template-columns:\s*232px/);
  assert.match(styles, /height:\s*68px/);
  assert.match(styles, /height:\s*100dvh/);
  assert.match(styles, /width:\s*clamp\(130px,\s*18vh,\s*154px\)/);
  assert.doesNotMatch(styles, /\bzoom\s*:/);
  assert.doesNotMatch(styles, /\.app-shell[^}]*transform:\s*scale/s);
});

test("decorative metrics are explicitly identified", () => {
  assert.match(html, /Illustrative UI data; not learner metrics/);
  assert.match(script, /Illustrative UI only/);
});
