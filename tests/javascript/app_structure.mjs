import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import test from "node:test";

const html = readFileSync("src/lingua/static/index.html", "utf8");
const script = readFileSync("src/lingua/static/app.js", "utf8");

test("frontend exposes required learner views", () => {
  for (const page of ["learn", "speak", "practice", "progress"]) {
    assert.match(html, new RegExp(`id="${page}"`));
  }
  assert.match(html, /id="conversation"/);
  assert.match(html, /id="switch-dialog"/);
});

test("frontend uses existing voice lifecycle and safe transcript rendering", () => {
  for (const route of ["voice/start", "voice/turn", "voice/text", "voice/playback-complete", "voice/end"]) {
    assert.match(script, new RegExp(route.replace("/", "\\/")));
  }
  assert.match(script, /createTranscriptRenderer/);
  assert.doesNotMatch(script, /messages\.innerHTML/);
});

test("decorative metrics are explicitly identified", () => {
  assert.match(html, /Illustrative UI data; not learner metrics/);
  assert.match(script, /Illustrative UI only/);
});
