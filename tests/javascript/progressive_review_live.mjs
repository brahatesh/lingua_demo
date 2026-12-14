import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {mkdtempSync, rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";

const temporaryDirectory = mkdtempSync(join(tmpdir(), "lingua-live-review-"));
const port = 8767;
const debuggingPort = 9224;
const externalServer = process.env.LINGUA_LIVE_SERVER_EXTERNAL === "true";
const server = externalServer ? null : spawn(".venv/bin/lingua-ui", [], {
  env: {
    ...process.env,
    LINGUA_DATABASE_PATH: join(temporaryDirectory, "live-review.db"),
    LINGUA_UI_PORT: String(port),
  },
  stdio: "inherit",
});
const chrome = spawn(
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  [
    "--headless=new",
    "--disable-gpu",
    "--no-first-run",
    "--use-fake-device-for-media-stream",
    "--use-fake-ui-for-media-stream",
    "--autoplay-policy=no-user-gesture-required",
    `--remote-debugging-port=${debuggingPort}`,
    "--user-data-dir=" + join(temporaryDirectory, "chrome"),
    `http://127.0.0.1:${port}/`,
  ],
  {stdio: "ignore"},
);

async function waitFor(url, attempts = 120) {
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    try {
      const response = await fetch(url);
      if (response.ok) return response;
    } catch {}
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`Timed out waiting for ${url}`);
}

let sequence = 0;
const pending = new Map();
let socket;

function command(method, params = {}) {
  sequence += 1;
  socket.send(JSON.stringify({id: sequence, method, params}));
  return new Promise((resolve, reject) => pending.set(sequence, {resolve, reject}));
}

async function evaluate(expression) {
  const result = await command("Runtime.evaluate", {
    expression,
    awaitPromise: true,
    returnByValue: true,
  });
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.text);
  return result.result.value;
}

async function waitUntil(expression, label, attempts = 240) {
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    if (await evaluate(expression)) return;
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  throw new Error(`Timed out waiting for ${label}`);
}

try {
  await waitFor(`http://127.0.0.1:${port}/`);
  const targets = await (await waitFor(`http://127.0.0.1:${debuggingPort}/json`)).json();
  const target = targets.find((item) => item.type === "page");
  socket = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    socket.addEventListener("open", resolve, {once: true});
    socket.addEventListener("error", reject, {once: true});
  });
  socket.addEventListener("message", (event) => {
    const message = JSON.parse(event.data);
    if (!message.id || !pending.has(message.id)) return;
    const handler = pending.get(message.id);
    pending.delete(message.id);
    if (message.error) handler.reject(new Error(message.error.message));
    else handler.resolve(message.result);
  });
  await command("Runtime.enable");
  await waitUntil("Boolean(document.querySelector('#create-form'))", "application initialization");
  await evaluate(`(async () => {
    localStorage.setItem("lingua-factory-mode", "true");
    localStorage.setItem("lingua-interface-language", "english");
    const browserId = localStorage.getItem("lingua-browser-id");
    await fetch("/api/profiles", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({
        browser_id: browserId,
        display_name: "Live Review",
        primary_language: "Spanish",
        level: "A2",
        primary_goal: "travel",
        secondary_goals: [],
      }),
    });
    location.reload();
  })()`);
  await waitUntil(
    'document.querySelector("#sidebar-name")?.textContent === "Live Review" && document.querySelectorAll("[data-scenario]").length > 0',
    "learner profile reload",
  );
  await evaluate(`(() => {
    window.__reviewSnapshots = [];
    new MutationObserver(() => {
      const review = document.querySelector("#review");
      if (!review.hidden) window.__reviewSnapshots.push({
        subtitle: document.querySelector("#review-subtitle").textContent,
        learner: document.querySelector("#review-content").innerText,
        factory: document.querySelector("#review-factory").innerText,
        backDisabled: document.querySelector("#review-back").disabled,
      });
    }).observe(document.body, {subtree: true, childList: true, characterData: true, attributes: true});
    document.querySelector("[data-scenario]").click();
  })()`);
  await waitUntil(
    '["listening", "learner_speaking"].includes(document.querySelector("#voice-orb").dataset.state)',
    "opening playback",
  );
  const learnerTurns = [
    "Yesterday I go to the park.",
    "We was there for two hours.",
    "My friend bring sandwiches.",
    "Then we plays football.",
    "I did not went home early.",
    "The weather were very sunny.",
    "Afterwards we eat dinner downtown.",
  ];
  for (const turn of learnerTurns) {
    let completed = false;
    for (let attempt = 0; attempt < 3 && !completed; attempt += 1) {
      await evaluate(`(() => {
        const input = document.querySelector("#text-input");
        input.value = ${JSON.stringify(turn)};
        document.querySelector("#text-form").requestSubmit();
      })()`);
      await waitUntil(
        '["listening", "learner_speaking", "recoverable_error"].includes(document.querySelector("#voice-orb").dataset.state)',
        `completion of learner turn ${learnerTurns.indexOf(turn) + 1}`,
      );
      completed = await evaluate(
        '["listening", "learner_speaking"].includes(document.querySelector("#voice-orb").dataset.state)',
      );
      if (!completed) {
        console.log("Conversation retry:", await evaluate('document.querySelector("#voice-error").textContent'));
        await new Promise((resolve) => setTimeout(resolve, 2000));
        await evaluate('document.querySelector("#recover-button").click()');
        await waitUntil(
          '["listening", "learner_speaking"].includes(document.querySelector("#voice-orb").dataset.state)',
          "conversation recovery",
        );
      }
    }
    assert.equal(completed, true, `Learner turn ${learnerTurns.indexOf(turn) + 1} failed`);
  }
  await waitUntil(
    '!document.querySelector("#end-button").disabled',
    "manual termination control",
  );
  await evaluate('document.querySelector("#end-button").click()');
  await waitUntil(
    '!document.querySelector("#review").hidden && !document.querySelector("#review-back").disabled',
    "progressive review completion",
    600,
  );
  const result = await evaluate(`(() => ({
    snapshots: window.__reviewSnapshots,
    learner: document.querySelector("#review-content").innerText,
    factory: document.querySelector("#review-factory").innerText,
    subtitle: document.querySelector("#review-subtitle").textContent,
    backDisabled: document.querySelector("#review-back").disabled,
  }))()`);
  console.log(JSON.stringify({
    snapshotCount: result.snapshots.length,
    snapshotSubtitles: [...new Set(result.snapshots.map((item) => item.subtitle))],
    finalSubtitle: result.subtitle,
    finalFactory: result.factory.slice(0, 300),
  }, null, 2));
  assert.ok(result.snapshots.some((item) => item.backDisabled));
  assert.ok(result.snapshots.some((item) => item.factory.includes("Linguistic assessment")));
  assert.ok(result.learner.includes("Validated corrections") || result.learner.includes("Unique corrections"));
  assert.ok(result.factory.includes("Recommendation ranking"));
  assert.match(result.subtitle, /Assessment complete|Partial assessment retained/);
  assert.equal(result.backDisabled, false);
  console.log("Live seven-turn progressive review completed with multiple assessment batches.");
} finally {
  socket?.close();
  chrome.kill("SIGTERM");
  server?.kill("SIGTERM");
  const stopped = (process) => process.exitCode !== null
    ? Promise.resolve()
    : Promise.race([
      new Promise((resolve) => process.once("exit", resolve)),
      new Promise((resolve) => setTimeout(() => {
        process.kill("SIGKILL");
        resolve();
      }, 3000)),
    ]);
  await Promise.all([stopped(chrome), ...(server ? [stopped(server)] : [])]);
  rmSync(temporaryDirectory, {recursive: true, force: true, maxRetries: 3, retryDelay: 100});
}
