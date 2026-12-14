import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {mkdtempSync, rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";

const temporaryDirectory = mkdtempSync(join(tmpdir(), "lingua-layout-"));
const server = spawn(".venv/bin/lingua-ui", [], {
  env: {
    ...process.env,
    LINGUA_DATABASE_PATH: join(temporaryDirectory, "layout.db"),
    LINGUA_UI_PORT: "8766",
  },
  stdio: "ignore",
});
const chrome = spawn(
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  [
    "--headless=new",
    "--disable-gpu",
    "--no-first-run",
    "--remote-debugging-port=9223",
    "--user-data-dir=" + join(temporaryDirectory, "chrome"),
    "http://127.0.0.1:8766/",
  ],
  {stdio: "ignore"},
);

async function waitFor(url) {
  for (let attempt = 0; attempt < 80; attempt += 1) {
    try {
      const response = await fetch(url);
      if (response.ok) return response;
    } catch {}
    await new Promise((resolve) => setTimeout(resolve, 100));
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

try {
  await waitFor("http://127.0.0.1:8766/");
  const targets = await (await waitFor("http://127.0.0.1:9223/json")).json();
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
  await command("Page.enable");
  await command("Page.navigate", {url: "http://127.0.0.1:8766/"});
  for (let attempt = 0; attempt < 40; attempt += 1) {
    const ready = await command("Runtime.evaluate", {
      returnByValue: true,
      expression: `(() => {
        const conversation = document.querySelector('#conversation');
        if (!conversation) return false;
        conversation.classList.remove('factory-enabled');
        return getComputedStyle(conversation.querySelector('.factory-panel')).display === 'none';
      })()`,
    });
    if (ready.result.value) break;
    await new Promise((resolve) => setTimeout(resolve, 100));
  }

  for (const [width, height] of [[1440, 900], [1280, 800], [1280, 720], [1280, 650]]) {
    await command("Emulation.setDeviceMetricsOverride", {
      width,
      height,
      deviceScaleFactor: 1,
      mobile: false,
    });
    const result = await command("Runtime.evaluate", {
      returnByValue: true,
      expression: `(() => {
        const conversation = document.querySelector("#conversation");
        conversation.hidden = false;
        conversation.classList.remove("factory-enabled");
        const learner = conversation.querySelector(".learner-panel");
        const factory = conversation.querySelector(".factory-panel");
        const disabled = {
          learnerWidth: learner.getBoundingClientRect().width,
          factoryDisplay: getComputedStyle(factory).display,
        };
        conversation.classList.add("factory-enabled");
        factory.innerHTML = '<div class="factory-header">Header</div><div class="factory-body"><div style="height:1400px">Body</div></div>';
        const header = learner.querySelector("header").getBoundingClientRect();
        const content = learner.querySelector(".conversation-stage").getBoundingClientRect();
        const footer = learner.querySelector("footer").getBoundingClientRect();
        const factoryBody = factory.querySelector(".factory-body");
        return {
          disabled,
          learnerWidth: learner.getBoundingClientRect().width,
          factoryWidth: factory.getBoundingClientRect().width,
          totalWidth: conversation.getBoundingClientRect().width,
          learnerHeight: learner.getBoundingClientRect().height,
          headerBottom: header.bottom,
          contentTop: content.top,
          contentBottom: content.bottom,
          footerTop: footer.top,
          footerBottom: footer.bottom,
          factoryScrollable: factoryBody.scrollHeight > factoryBody.clientHeight,
          viewportHeight: innerHeight,
        };
      })()`,
    });
    const metrics = result.result.value;
    assert.equal(metrics.disabled.factoryDisplay, "none");
    assert.ok(Math.abs(metrics.disabled.learnerWidth - width) < 2);
    assert.ok(metrics.learnerWidth / metrics.totalWidth > 0.43);
    assert.ok(metrics.learnerWidth / metrics.totalWidth < 0.47);
    assert.ok(metrics.factoryWidth > metrics.learnerWidth);
    assert.equal(metrics.learnerHeight, height);
    assert.ok(metrics.headerBottom <= metrics.contentTop + 1);
    assert.ok(metrics.contentBottom <= metrics.footerTop + 1);
    assert.ok(metrics.footerBottom <= metrics.viewportHeight + 1);
    assert.equal(metrics.factoryScrollable, true);
  }
  console.log("Factory layout browser checks passed at 1440x900, 1280x800, 1280x720, 1280x650.");
} finally {
  socket?.close();
  chrome.kill("SIGTERM");
  server.kill("SIGTERM");
  const stopped = (process) => process.exitCode !== null
    ? Promise.resolve()
    : Promise.race([
      new Promise((resolve) => process.once("exit", resolve)),
      new Promise((resolve) => setTimeout(() => {
        process.kill("SIGKILL");
        resolve();
      }, 3000)),
    ]);
  await Promise.all([
    stopped(chrome),
    stopped(server),
  ]);
  rmSync(temporaryDirectory, {recursive: true, force: true, maxRetries: 3, retryDelay: 100});
}
