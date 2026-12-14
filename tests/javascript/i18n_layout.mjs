import assert from "node:assert/strict";
import {spawn} from "node:child_process";
import {mkdtempSync, rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {join} from "node:path";

const temporaryDirectory = mkdtempSync(join(tmpdir(), "lingua-i18n-"));
const port = 8771;
const debuggingPort = 9227;
const server = spawn(".venv/bin/lingua-ui", [], {env: {...process.env, LINGUA_DATABASE_PATH: join(temporaryDirectory, "i18n.db"), LINGUA_UI_PORT: String(port)}, stdio: "ignore"});
const chrome = spawn("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", ["--headless=new", "--disable-gpu", "--no-first-run", `--remote-debugging-port=${debuggingPort}`, `--user-data-dir=${join(temporaryDirectory, "chrome")}`, `http://127.0.0.1:${port}/`], {stdio: "ignore"});

async function waitFor(url, attempts = 120) {
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    try { const response = await fetch(url); if (response.ok) return response; } catch {}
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
  const result = await command("Runtime.evaluate", {expression, awaitPromise: true, returnByValue: true});
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.text);
  return result.result.value;
}
async function waitUntil(expression, label) {
  for (let attempt = 0; attempt < 120; attempt += 1) {
    if (await evaluate(expression)) return;
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`Timed out waiting for ${label}`);
}

try {
  await waitFor(`http://127.0.0.1:${port}/`);
  const targets = await (await waitFor(`http://127.0.0.1:${debuggingPort}/json`)).json();
  socket = new WebSocket(targets.find((item) => item.type === "page").webSocketDebuggerUrl);
  await new Promise((resolve, reject) => { socket.addEventListener("open", resolve, {once: true}); socket.addEventListener("error", reject, {once: true}); });
  socket.addEventListener("message", (event) => {
    const message = JSON.parse(event.data);
    if (!message.id || !pending.has(message.id)) return;
    const handler = pending.get(message.id); pending.delete(message.id);
    if (message.error) handler.reject(new Error(message.error.message)); else handler.resolve(message.result);
  });
  await command("Runtime.enable");
  await waitUntil("Boolean(document.querySelector('#create-form input'))", "application initialization");
  await evaluate(`(async () => {
    const browserId = localStorage.getItem("lingua-browser-id");
    for (const profile of [{display_name:"Ana",primary_language:"Spanish"},{display_name:"Asha",primary_language:"Hindi"}]) {
      await fetch("/api/profiles", {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({...profile,browser_id:browserId,level:"A2",primary_goal:"travel",secondary_goals:[]})});
    }
    location.reload();
  })()`);
  await waitUntil('document.documentElement.lang === "hi" && document.querySelector("#sidebar-name")?.textContent === "Asha"', "Hindi profile locale");
  assert.equal(await evaluate('document.querySelector("[data-page=learn]").textContent.trim()'), "सीखें");
  assert.equal(await evaluate('document.querySelector("#text-input").placeholder'), "टाइप करें");
  assert.equal(await evaluate('document.querySelector("#end-button").textContent.trim()'), "बातचीत समाप्त करें");
  assert.equal(await evaluate('document.querySelector("#review-back").textContent.trim()'), "सीखने पर वापस जाएँ");
  assert.equal(await evaluate('document.querySelector("#conversation-factory").getAttribute("aria-label")'), "Conversation AI Factory");

  const profileIds = await evaluate(`(async () => (await (await fetch("/api/bootstrap?browser_id=" + localStorage.getItem("lingua-browser-id"))).json()).learners.map((item) => ({id:item.id,name:item.display_name})))()`);
  const spanish = profileIds.find((item) => item.name === "Ana");
  await evaluate(`(async () => { await fetch("/api/profiles/select", {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({browser_id:localStorage.getItem("lingua-browser-id"),learner_id:${JSON.stringify(spanish.id)}})}); location.reload(); })()`);
  await waitUntil('document.documentElement.lang === "es" && document.querySelector("#sidebar-name")?.textContent === "Ana"', "Spanish profile locale");
  assert.equal(await evaluate('document.querySelector("[data-page=learn]").textContent.trim()'), "Aprender");
  assert.equal(await evaluate('document.querySelector("#review-back").textContent.trim()'), "Volver al aprendizaje");

  await evaluate('localStorage.setItem("lingua-interface-language", "english"); location.reload()');
  await waitUntil('document.documentElement.lang === "en"', "English override");
  assert.equal(await evaluate('document.querySelector("[data-page=learn]").textContent.trim()'), "Learn");

  for (const [width, height] of [[1440, 900], [1280, 800], [1280, 720], [1280, 650]]) {
    await command("Emulation.setDeviceMetricsOverride", {width, height, deviceScaleFactor: 1, mobile: false});
    for (const page of ["learn", "speak", "practice", "progress"]) {
      const metrics = await evaluate(`(() => { document.querySelector('[data-page="${page}"]').click(); const app=document.querySelector("#app"); return {scrollWidth:document.documentElement.scrollWidth,width:innerWidth,appRight:app.getBoundingClientRect().right}; })()`);
      assert.ok(metrics.scrollWidth <= metrics.width + 1, `${page} horizontal overflow at ${width}x${height}`);
      assert.ok(metrics.appRight <= metrics.width + 1, `${page} shell overflow at ${width}x${height}`);
    }
    for (const factory of [false, true]) {
      const metrics = await evaluate(`(() => { const section=document.querySelector("#conversation"); document.querySelector("#app").hidden=true; section.hidden=false; section.classList.toggle("factory-enabled", ${factory}); const learner=section.querySelector(".learner-panel").getBoundingClientRect(); const footer=section.querySelector("footer").getBoundingClientRect(); const result={right:learner.right,width:innerWidth,footerBottom:footer.bottom,height:innerHeight}; section.hidden=true; document.querySelector("#app").hidden=false; return result; })()`);
      assert.ok(metrics.right <= metrics.width + 1, `conversation overflow at ${width}x${height}`);
      assert.ok(metrics.footerBottom <= metrics.height + 1, `conversation controls clipped at ${width}x${height}`);
    }
  }
  console.log("Spanish, Hindi, English override, and desktop layout tests passed");
} finally {
  socket?.close(); chrome.kill("SIGTERM"); server.kill("SIGTERM");
  const stopped = (process) => process.exitCode !== null ? Promise.resolve() : Promise.race([
    new Promise((resolve) => process.once("exit", resolve)),
    new Promise((resolve) => setTimeout(() => { process.kill("SIGKILL"); resolve(); }, 3000)),
  ]);
  await Promise.all([stopped(chrome), stopped(server)]);
  rmSync(temporaryDirectory, {recursive: true, force: true, maxRetries: 3, retryDelay: 100});
}
