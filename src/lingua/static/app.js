import {
  correctionCount,
  deduplicateTranscriptFeedback,
  profilePayload,
  requestIsCurrent,
} from "/static/frontend_core.js";

let storedSession = null;
try {
  storedSession = JSON.parse(sessionStorage.getItem("lingua-active-session") || "null");
} catch {
  sessionStorage.removeItem("lingua-active-session");
}
const state = {
  browserId: localStorage.getItem("lingua-browser-id") || crypto.randomUUID(),
  data: null,
  dashboard: null,
  page: "learn",
  scenario: storedSession?.scenario || null,
  sessionId: storedSession?.sessionId || null,
  voiceState: "idle",
  stream: null,
  context: null,
  analyser: null,
  recorder: null,
  animationFrame: null,
  speakingAt: 0,
  silenceAt: 0,
  onsetAt: 0,
  muted: false,
  submitRecording: false,
  generation: 0,
  lastAudio: null,
  messages: storedSession?.messages || [],
  completionStarted: false,
  captions: localStorage.getItem("lingua-captions") !== "false",
};
localStorage.setItem("lingua-browser-id", state.browserId);

const $ = (selector) => document.querySelector(selector);
const escapeHtml = (value = "") => String(value).replace(/[&<>'"]/g, (character) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;",
})[character]);
const title = (value) => String(value || "").replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
const json = (method, body) => ({
  method,
  headers: {"Content-Type": "application/json"},
  body: JSON.stringify(body),
});

async function api(path, options = {}) {
  const response = await fetch(path, options);
  let data = {};
  try { data = await response.json(); } catch {}
  if (!response.ok) throw new Error(data.detail || "Local request failed.");
  return data;
}

function notify(message) {
  const notice = $("#notice");
  notice.textContent = message;
  notice.hidden = false;
  setTimeout(() => { notice.hidden = true; }, 4200);
}

const activeLearner = () => state.dashboard?.learner || null;
const activeScenario = () => state.data.scenarios.find((item) => item.id === state.scenario);
const scenarioIndex = () => Math.max(0, state.data.scenarios.findIndex((item) => item.id === state.scenario));

function avatarSvg(index, compact = false) {
  const palettes = [
    ["#eadfff", "#5d4339", "#d58f68", "#6f8f46"],
    ["#ffe6ce", "#433631", "#c97956", "#e7e2dc"],
    ["#dceeff", "#282f3a", "#b66d4c", "#547a9e"],
    ["#e3f3d6", "#694536", "#d99a70", "#4b9b79"],
    ["#ffe2ea", "#44312c", "#b96d52", "#9a67df"],
  ];
  const [background, hair, skin, shirt] = palettes[index % palettes.length];
  const sizeClass = compact ? "compact-avatar" : "";
  return `<svg class="person-avatar ${sizeClass}" viewBox="0 0 64 64" aria-hidden="true">
    <rect width="64" height="64" rx="18" fill="${background}"/>
    <path d="M12 58c2-13 11-19 20-19s18 6 20 19" fill="${shirt}"/>
    <circle cx="32" cy="27" r="15" fill="${skin}"/>
    <path d="M17 27c0-14 7-20 17-20 9 0 16 7 15 18-5-7-17-9-28-4z" fill="${hair}"/>
    <circle cx="26" cy="28" r="1.8" fill="#25332a"/><circle cx="38" cy="28" r="1.8" fill="#25332a"/>
    <path d="M27 35c3 3 7 3 10 0" fill="none" stroke="#704536" stroke-width="2" stroke-linecap="round"/>
  </svg>`;
}

function recommendationCard(item) {
  const icons = {remediation: "clock", reinforcement: "chat", exploration: "compass"};
  return `<button class="card lesson-card" data-lesson="${escapeHtml(item.id)}">
    <span class="card-icon ${icons[item.category] || "compass"}" aria-hidden="true"></span>
    <span><h3>${escapeHtml(item.title)}</h3><p>${escapeHtml(item.description)}</p>
    <span class="tag ${item.category}">${title(item.category)}</span> · ${item.duration_minutes} min
    <p class="explanation">${escapeHtml(item.explanation)}</p></span><span class="chevron">›</span>
  </button>`;
}

function emptyState() {
  return `<p class="lead">Create or select a learner to see personalized data.</p>`;
}

function renderShell() {
  const learner = activeLearner();
  $("#sidebar-name").textContent = learner?.display_name || "Learner";
  $("#sidebar-level").textContent = learner ? `${learner.level} English` : "Choose profile";
  $("#top-level").textContent = learner?.level || "A1";
  $(".profile-trigger .avatar").textContent = learner?.display_name?.[0]?.toUpperCase() || "L";
  document.querySelectorAll("nav a").forEach((link) => link.classList.toggle("active", link.dataset.page === state.page));
  document.querySelectorAll(".page").forEach((page) => { page.hidden = page.id !== state.page; });
  renderLearn();
  renderSpeak();
  renderPractice();
  renderProgress();
  renderProfiles();
  renderForms();
  voice.caption.hidden = !state.captions;
}

function renderLearn() {
  const recommendations = state.dashboard?.recommendations || [];
  const conversations = state.dashboard?.summary.completed_conversations || 0;
  $("#learn").innerHTML = `<p class="eyebrow">Your learning path</p>
    <h1>Ready to practice, ${escapeHtml(activeLearner()?.display_name || "there")}?</h1>
    <p class="lead">A little progress every day goes a long way.</p>
    <article class="hero"><div><strong>DAILY CONVERSATION</strong><h2>Let's talk!</h2>
    <p>Build confidence by speaking English in real-world situations.</p>
    <button class="primary" data-go="speak">Start speaking</button></div><div class="hero-art" aria-hidden="true">Hello!</div></article>
    <div class="section-heading"><div><h2>Made for you</h2><p class="lead">Actual next steps based on your conversations.</p></div>
    <button class="secondary" data-go="practice">View all</button></div>
    <div class="cards">${recommendations.slice(0, 3).map(recommendationCard).join("") || emptyState()}</div>
    <h2>Your progress</h2><div class="stats"><div class="stat"><span>Conversations</span><strong>${conversations}</strong><small>Actual completed sessions</small></div>
    <div class="stat"><span>Skills with evidence</span><strong>${state.dashboard?.summary.skills_with_sufficient_evidence || 0}</strong><small>Actual mastery evidence</small></div>
    <div class="stat"><span>Weekly goal</span><strong>3 / 5</strong><small class="illustrative">Illustrative UI only</small><div class="bar"><span style="width:60%"></span></div></div></div>`;
}

function renderSpeak() {
  $("#speak").innerHTML = `<p class="eyebrow">Conversation practice</p><h1>Speak with confidence.</h1>
    <p class="lead">Choose a situation and have a natural conversation. Corrections come afterward.</p>
    <aside class="privacy"><strong>${escapeHtml(title(state.data.provider))} · ${escapeHtml(state.data.model)}</strong><span>${escapeHtml(state.data.privacy)}</span></aside>
    <div class="section-heading"><h2>Choose a conversation</h2><span class="level-pill">${activeLearner()?.level || "A1"} English</span></div>
    <div class="cards">${state.data.scenarios.map((item, index) => `<button class="card scenario-card" data-scenario="${item.id}">
    ${avatarSvg(index, true)}<span><h3>${escapeHtml(item.title)}</h3><p>${escapeHtml(item.description)}</p>
    <strong>Talk with ${escapeHtml(item.character)}</strong></span><span class="chevron">›</span></button>`).join("")}</div>`;
}

function renderPractice() {
  const groups = [["remediation", "Recommended first"], ["reinforcement", "Keep it fresh"], ["exploration", "Discover something new"]];
  const recommendations = state.dashboard?.recommendations || [];
  $("#practice").innerHTML = `<p class="eyebrow">Personalized practice</p><h1>Strengthen your skills.</h1>
    <p class="lead">Actual recommendations from learner evidence. Lesson execution is not implemented.</p>
    ${groups.map(([key, heading]) => {
      const items = recommendations.filter((item) => item.category === key);
      return `<h2>${heading}</h2><div class="cards">${items.map(recommendationCard).join("") || `<p class="lead">No ${key} recommendation available yet.</p>`}</div>`;
    }).join("")}`;
}

function renderProgress() {
  const dashboard = state.dashboard;
  if (!dashboard) { $("#progress").innerHTML = emptyState(); return; }
  $("#progress").innerHTML = `<p class="eyebrow">Learning evidence</p><h1>Your progress.</h1>
    <p class="lead">Actual stored statistics and provisional mastery estimates.</p>
    <div class="stats"><div class="stat"><span>Conversations</span><strong>${dashboard.summary.completed_conversations}</strong></div>
    <div class="stat"><span>Mastery events</span><strong>${dashboard.summary.independent_mastery_events}</strong></div>
    <div class="stat"><span>Practice priorities</span><strong>${dashboard.summary.skills_needing_improvement}</strong></div></div>
    <h2>Skill mastery</h2><div class="progress-list">${dashboard.skills.map((skill) => {
      const insufficient = skill.mastery === null;
      const value = insufficient ? 0 : Math.round(skill.mastery * 100);
      return `<article class="skill-row"><div class="skill-head"><span><strong>${escapeHtml(skill.name)}</strong><br><small>${escapeHtml(skill.description)}</small></span>
      <strong>${insufficient ? "Insufficient evidence" : `${value}% · ${title(skill.classification)}`}</strong></div>
      <div class="bar ${insufficient ? "insufficient" : ""}"><span style="width:${insufficient ? 8 : value}%"></span></div>
      <small>${skill.eligible_events} eligible observation${skill.eligible_events === 1 ? "" : "s"}</small></article>`;
    }).join("")}</div>`;
}

function renderProfiles() {
  $("#profile-list").innerHTML = state.data.learners.map((learner) => `<button data-profile="${learner.id}">
    ${learner.id === activeLearner()?.id ? "✓ " : ""}${escapeHtml(learner.display_name)} · ${learner.level} English</button>`).join("") || emptyState();
}

function profileFields(learner = {}) {
  const primaryOptions = `<option value="">No primary goal</option>${state.data.goals.map((goal) => `<option value="${goal.value}" ${learner.primary_goal === goal.value ? "selected" : ""}>${goal.label}</option>`).join("")}`;
  const secondary = state.data.goals.map((goal) => `<label class="check"><input type="checkbox" name="secondary_goals" value="${goal.value}" ${(learner.secondary_goals || []).includes(goal.value) ? "checked" : ""}>${goal.label}</label>`).join("");
  return `<label>Name<input name="display_name" required value="${escapeHtml(learner.display_name || "")}"></label>
    <label>Primary language<input name="primary_language" required value="${escapeHtml(learner.primary_language || "")}"></label>
    <label>English level<select name="level">${["A1", "A2", "B1"].map((level) => `<option ${learner.level === level ? "selected" : ""}>${level}</option>`).join("")}</select></label>
    <label>Primary goal<select name="primary_goal">${primaryOptions}</select></label>
    <fieldset><legend>Secondary goals</legend><div class="goal-grid">${secondary}</div></fieldset><button class="primary" type="submit">Save</button>`;
}

function renderForms() {
  $("#profile-form").innerHTML = profileFields(activeLearner() || {});
  $("#create-form").innerHTML = profileFields({level: "A1"}).replace("Save", "Create");
  $("#settings-form").innerHTML = `<label>English level<select name="level">${["A1", "A2", "B1"].map((level) => `<option ${activeLearner()?.level === level ? "selected" : ""}>${level}</option>`).join("")}</select></label>
    <label>Conversation provider<input disabled value="${escapeHtml(title(state.data.provider))} · ${escapeHtml(state.data.model)}"></label>
    <p>${escapeHtml(state.data.privacy)}</p><label class="check">Show captions <input name="captions" type="checkbox" ${state.captions ? "checked" : ""}></label>
    <button class="primary" type="submit">Done</button>`;
}

async function refreshDashboard() {
  if (!activeLearner()) return;
  state.dashboard = await api(`/api/dashboard?browser_id=${encodeURIComponent(state.browserId)}`);
  const index = state.data.learners.findIndex((learner) => learner.id === state.dashboard.learner.id);
  if (index >= 0) state.data.learners[index] = state.dashboard.learner;
  renderShell();
}

function formObject(form) {
  const formData = new FormData(form);
  const values = Object.fromEntries(formData);
  values.secondary_goals = formData.getAll("secondary_goals");
  return values;
}

async function saveProfile(form, method, path, currentLearner = null) {
  const values = profilePayload(formObject(form), currentLearner);
  const result = await api(path, json(method, {...values, browser_id: state.browserId}));
  state.dashboard = result.dashboard;
  const index = state.data.learners.findIndex((item) => item.id === result.learner.id);
  if (index >= 0) state.data.learners[index] = result.learner;
  else state.data.learners.push(result.learner);
  renderShell();
  form.closest("dialog").close();
  notify("Profile saved.");
}

function navigate(page) {
  state.page = page;
  location.hash = page;
  renderShell();
  window.scrollTo(0, 0);
}

document.addEventListener("click", async (event) => {
  const target = event.target.closest("button,a");
  if (!target) return;
  if (target.dataset.page || target.dataset.go) {
    event.preventDefault();
    navigate(target.dataset.page || target.dataset.go);
  }
  if (target.dataset.dialog) {
    $("#profile-menu").hidden = true;
    $("#profile-trigger").setAttribute("aria-expanded", "false");
    $(`#${target.dataset.dialog}`).showModal();
  }
  if (target.classList.contains("dialog-close")) target.closest("dialog").close();
  if (target.dataset.lesson) $("#availability-dialog").showModal();
  if (target.dataset.scenario) startConversation(target.dataset.scenario);
  if (target.dataset.profile) {
    try {
      const result = await api("/api/profiles/select", json("POST", {browser_id: state.browserId, learner_id: target.dataset.profile}));
      state.dashboard = result.dashboard;
      $("#switch-dialog").close();
      renderShell();
      notify(`Switched to ${result.learner.display_name}.`);
    } catch (error) { notify(error.message); }
  }
});

$("#profile-trigger").addEventListener("click", () => {
  const menu = $("#profile-menu");
  menu.hidden = !menu.hidden;
  $("#profile-trigger").setAttribute("aria-expanded", String(!menu.hidden));
  if (!menu.hidden) menu.querySelector("button")?.focus();
});
$("#profile-form").addEventListener("submit", (event) => {
  event.preventDefault();
  saveProfile(event.target, "PUT", "/api/profiles/current", activeLearner()).catch((error) => notify(error.message));
});
$("#create-form").addEventListener("submit", (event) => {
  event.preventDefault();
  saveProfile(event.target, "POST", "/api/profiles").catch((error) => notify(error.message));
});
$("#settings-form").addEventListener("submit", (event) => {
  event.preventDefault();
  if (!activeLearner()) return;
  const values = new FormData(event.target);
  state.captions = values.has("captions");
  localStorage.setItem("lingua-captions", String(state.captions));
  const body = {...activeLearner(), level: values.get("level"), browser_id: state.browserId};
  api("/api/profiles/current", json("PUT", body)).then((result) => {
    state.dashboard = result.dashboard;
    const index = state.data.learners.findIndex((item) => item.id === result.learner.id);
    if (index >= 0) state.data.learners[index] = result.learner;
    event.target.closest("dialog").close();
    renderShell();
    notify("Settings saved.");
  }).catch((error) => notify(error.message));
});

const voice = {
  orb: $("#voice-orb"), status: $("#voice-status"), caption: $("#voice-caption"), error: $("#voice-error"),
  messages: $("#voice-messages"), transcript: $("#transcript"), player: $("#voice-player"), mute: $("#mute-button"),
  replay: $("#replay-button"), recover: $("#recover-button"), end: $("#end-button"), input: $("#text-input"), form: $("#text-form"),
};
const labels = {
  idle: "Ready to listen", connecting: "Connecting microphone…", tutor_speaking: "Tutor speaking",
  listening: "Ready to listen", learner_speaking: "Listening…", processing: "Preparing response…",
  assessing: "Preparing feedback…", completed: "Conversation complete", recoverable_error: "Needs attention",
};

function setVoiceState(next, error = "") {
  state.voiceState = next;
  voice.orb.dataset.state = next;
  voice.status.textContent = labels[next] || next;
  voice.error.textContent = error;
  const accepts = ["listening", "learner_speaking"].includes(next);
  voice.input.disabled = !accepts;
  voice.form.querySelector("button").disabled = !accepts;
  voice.mute.disabled = !state.sessionId || next === "completed";
  voice.end.disabled = !state.sessionId || ["assessing", "completed"].includes(next);
  voice.recover.hidden = next !== "recoverable_error" || !voice.replay.hidden;
  if (accepts && !state.muted) startRecorder();
  else stopRecorder(false);
}

function persistSession() {
  if (!state.sessionId) { sessionStorage.removeItem("lingua-active-session"); return; }
  sessionStorage.setItem("lingua-active-session", JSON.stringify({
    sessionId: state.sessionId,
    scenario: state.scenario,
    messages: state.messages,
  }));
}

function addMessage(role, content, turnId = null) {
  if (!content) return;
  const message = {role, content, turnId};
  state.messages.push(message);
  renderMessage(voice.messages, message);
  if (role === "tutor" && state.captions) {
    voice.caption.textContent = content;
    voice.caption.scrollTop = 0;
  }
  persistSession();
}

function renderMessage(container, message, index = scenarioIndex()) {
  const item = document.createElement("li");
  item.className = message.role;
  if (message.role === "learner" && message.turnId !== null) {
    item.dataset.turnId = String(message.turnId);
    item.dataset.originalText = message.content;
  }
  const avatar = document.createElement("span");
  avatar.className = "message-avatar";
  avatar.innerHTML = message.role === "tutor" ? avatarSvg(index, true) : `<span>${escapeHtml(activeLearner()?.display_name?.[0] || "Y")}</span>`;
  const bubble = document.createElement("div");
  bubble.className = "message-bubble";
  bubble.textContent = message.content;
  item.append(avatar, bubble);
  container.append(item);
  if (container === voice.messages && voice.transcript.open) {
    requestAnimationFrame(() => item.scrollIntoView({block: "nearest"}));
  }
}

function resetConversationUi() {
  state.sessionId = null;
  state.lastAudio = null;
  state.muted = false;
  state.completionStarted = false;
  state.messages = [];
  state.speakingAt = 0;
  state.silenceAt = 0;
  state.onsetAt = 0;
  voice.messages.replaceChildren();
  voice.messages.scrollTop = 0;
  voice.caption.scrollTop = 0;
  voice.transcript.open = false;
  $("#review-content").scrollTop = 0;
  voice.replay.hidden = true;
  voice.recover.hidden = true;
  voice.player.pause();
  voice.player.removeAttribute("src");
  voice.player.load();
  voice.mute.textContent = "Mic";
  sessionStorage.removeItem("lingua-active-session");
}

async function setupAudio() {
  state.stream = await navigator.mediaDevices.getUserMedia({
    audio: {echoCancellation: true, noiseSuppression: true, autoGainControl: true}, video: false,
  });
  state.context = new AudioContext();
  const source = state.context.createMediaStreamSource(state.stream);
  state.analyser = state.context.createAnalyser();
  state.analyser.fftSize = 1024;
  source.connect(state.analyser);
  listenLevels();
}

function startRecorder() {
  if (!state.stream || state.muted || (state.recorder && state.recorder.state !== "inactive")) return;
  state.speakingAt = 0;
  state.silenceAt = 0;
  state.onsetAt = 0;
  const mimeType = ["audio/webm;codecs=opus", "audio/mp4", "audio/webm"].find((type) => MediaRecorder.isTypeSupported(type));
  state.recorder = mimeType ? new MediaRecorder(state.stream, {mimeType}) : new MediaRecorder(state.stream);
  const recorder = state.recorder;
  const chunks = [];
  state.submitRecording = false;
  recorder.ondataavailable = (event) => { if (event.data.size) chunks.push(event.data); };
  recorder.onstop = () => {
    const submit = state.submitRecording;
    state.submitRecording = false;
    if (submit && chunks.length) submitAudio(new Blob(chunks, {type: recorder.mimeType}));
  };
  recorder.start(100);
}

function stopRecorder(submit) {
  if (!state.recorder || state.recorder.state === "inactive") return;
  state.submitRecording = submit;
  state.recorder.stop();
}

function listenLevels() {
  const samples = new Uint8Array(state.analyser.fftSize);
  const tick = () => {
    state.animationFrame = requestAnimationFrame(tick);
    if (!["listening", "learner_speaking"].includes(state.voiceState) || state.muted) return;
    state.analyser.getByteTimeDomainData(samples);
    let sum = 0;
    for (const value of samples) { const normalized = (value - 128) / 128; sum += normalized * normalized; }
    const rms = Math.sqrt(sum / samples.length);
    const now = performance.now();
    if (!state.speakingAt) {
      if (rms > 0.025) {
        state.onsetAt ||= now;
        if (now - state.onsetAt > 120) { state.speakingAt = now; state.silenceAt = 0; setVoiceState("learner_speaking"); }
      } else state.onsetAt = 0;
    } else {
      if (rms > 0.018) state.silenceAt = 0;
      else state.silenceAt ||= now;
      const duration = now - state.speakingAt;
      const silence = state.data.voice[activeLearner()?.level.toLowerCase()] || 1400;
      if (duration >= state.data.voice.maximum || (state.silenceAt && now - state.silenceAt >= silence)) {
        state.speakingAt = 0; state.silenceAt = 0; state.onsetAt = 0;
        if (duration < state.data.voice.minimum) setVoiceState("listening");
        else { stopRecorder(true); setVoiceState("processing"); }
      }
    }
  };
  tick();
}

async function play(data) {
  state.sessionId = data.session_id || state.sessionId;
  if (data.transcript) addMessage("learner", data.transcript, data.learner_turn_id);
  if (data.tutor_text) addMessage("tutor", data.tutor_text);
  state.lastAudio = data.audio || null;
  persistSession();
  if (!data.audio) {
    voice.replay.hidden = false;
    setVoiceState("recoverable_error", data.message || "Tutor audio unavailable.");
    return;
  }
  voice.player.src = data.audio;
  voice.replay.hidden = true;
  setVoiceState("tutor_speaking");
  try { await voice.player.play(); }
  catch { voice.replay.hidden = false; setVoiceState("recoverable_error", "Playback blocked. Press replay."); }
}

async function submitAudio(blob) {
  const generation = state.generation;
  const sessionId = state.sessionId;
  const form = new FormData();
  form.append("browser_id", state.browserId);
  form.append("session_id", sessionId);
  form.append("event_id", crypto.randomUUID());
  form.append("audio", blob, blob.type.includes("mp4") ? "learner.mp4" : "learner.webm");
  try {
    const data = await api("/api/voice/turn", {method: "POST", body: form});
    if (requestIsCurrent(generation, sessionId, state)) await play(data);
  } catch (error) {
    if (generation === state.generation && sessionId === state.sessionId) setVoiceState("recoverable_error", error.message);
  }
}

async function releaseAudio() {
  stopRecorder(false);
  if (state.animationFrame !== null) cancelAnimationFrame(state.animationFrame);
  state.animationFrame = null;
  state.stream?.getTracks().forEach((track) => track.stop());
  if (state.context && state.context.state !== "closed") await state.context.close();
  state.stream = null;
  state.context = null;
  state.analyser = null;
  state.recorder = null;
  state.speakingAt = 0;
  state.silenceAt = 0;
  state.onsetAt = 0;
}

async function startConversation(scenarioId) {
  if (!activeLearner()) { notify("Create or select a learner first."); return; }
  state.generation += 1;
  await releaseAudio();
  resetConversationUi();
  state.scenario = scenarioId;
  const scenario = activeScenario();
  $("#conversation-title").textContent = scenario.title;
  $("#conversation-subtitle").textContent = `${activeLearner().level} · ${title(state.data.provider)} · ${state.data.privacy}`;
  $("#character-name").textContent = scenario.character;
  $("#character-avatar").innerHTML = avatarSvg(scenarioIndex());
  $("#conversation").hidden = false;
  setVoiceState("connecting");
  try {
    await setupAudio();
    const generation = state.generation;
    const data = await api("/api/voice/start", json("POST", {browser_id: state.browserId, scenario_id: scenarioId}));
    if (generation !== state.generation) return;
    await play(data);
  } catch (error) {
    await releaseAudio();
    setVoiceState("idle", error.name === "NotAllowedError" ? "Microphone permission denied. Allow access, then choose scenario again." : error.message);
  }
}

voice.player.addEventListener("ended", async () => {
  if (!state.sessionId || state.voiceState !== "tutor_speaking") return;
  const generation = state.generation;
  const sessionId = state.sessionId;
  setVoiceState("processing");
  try {
    const data = await api("/api/voice/playback-complete", json("POST", {browser_id: state.browserId, session_id: sessionId}));
    if (generation !== state.generation || sessionId !== state.sessionId) return;
    if (data.state === "completed") {
      setVoiceState("assessing");
      await releaseAudio();
      await completeConversation(data.feedback);
    } else setVoiceState("listening");
  } catch (error) {
    if (generation === state.generation && sessionId === state.sessionId) setVoiceState("recoverable_error", error.message);
  }
});

voice.form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const content = voice.input.value.trim();
  if (!content || !state.sessionId || !["listening", "learner_speaking"].includes(state.voiceState)) return;
  const generation = state.generation;
  const sessionId = state.sessionId;
  voice.input.value = "";
  setVoiceState("processing");
  try {
    const data = await api("/api/voice/text", json("POST", {browser_id: state.browserId, session_id: sessionId, event_id: crypto.randomUUID(), text: content}));
    if (requestIsCurrent(generation, sessionId, state)) await play(data);
  } catch (error) {
    if (generation === state.generation && sessionId === state.sessionId) setVoiceState("recoverable_error", error.message);
  }
});

voice.mute.addEventListener("click", async () => {
  state.muted = !state.muted;
  state.stream?.getAudioTracks().forEach((track) => { track.enabled = !state.muted; });
  voice.mute.textContent = state.muted ? "Unmute" : "Mic";
  if (state.muted) { stopRecorder(false); state.speakingAt = 0; state.silenceAt = 0; state.onsetAt = 0; }
  try {
    await api("/api/voice/mute", json("POST", {browser_id: state.browserId, session_id: state.sessionId, muted: state.muted}));
    if (!state.muted && ["listening", "learner_speaking"].includes(state.voiceState)) setVoiceState("listening");
  } catch (error) { voice.error.textContent = error.message; }
});

voice.replay.addEventListener("click", async () => {
  try {
    if (state.lastAudio) {
      voice.player.src = state.lastAudio;
      voice.replay.hidden = true;
      setVoiceState("tutor_speaking");
      await voice.player.play();
    } else {
      await play(await api("/api/voice/retry-audio", json("POST", {browser_id: state.browserId, session_id: state.sessionId})));
    }
  } catch (error) { setVoiceState("recoverable_error", error.message); }
});

voice.recover.addEventListener("click", async () => {
  try {
    await api("/api/voice/recover", json("POST", {browser_id: state.browserId, session_id: state.sessionId}));
    setVoiceState("listening");
  } catch (error) { setVoiceState("recoverable_error", error.message); }
});

async function endConversation() {
  if (!state.sessionId) {
    state.generation += 1;
    await releaseAudio();
    resetConversationUi();
    $("#conversation").hidden = true;
    return;
  }
  if (state.completionStarted || ["assessing", "completed"].includes(state.voiceState)) return;
  state.completionStarted = true;
  const sessionId = state.sessionId;
  state.generation += 1;
  const generation = state.generation;
  voice.player.pause();
  setVoiceState("assessing");
  await releaseAudio();
  try {
    const data = await api("/api/voice/end", json("POST", {browser_id: state.browserId, session_id: sessionId}));
    if (generation !== state.generation || sessionId !== state.sessionId) return;
    await completeConversation(data.feedback);
  } catch (error) {
    state.completionStarted = false;
    if (generation === state.generation) setVoiceState("recoverable_error", error.message);
  }
}
voice.end.addEventListener("click", endConversation);
$("#conversation-close").addEventListener("click", endConversation);
voice.transcript.addEventListener("toggle", () => {
  if (voice.transcript.open) {
    requestAnimationFrame(() => {
      voice.messages.scrollTop = voice.messages.scrollHeight;
    });
  }
});

function reviewTranscript(feedback) {
  const list = document.createElement("ol");
  list.className = "review-transcript";
  state.messages.forEach((message) => renderMessage(list, message));
  const details = document.createElement("details");
  const renderer = createTranscriptRenderer({document, messages: list, transcriptDetails: details, logger: console});
  renderer.annotateTranscript({...feedback, transcript_feedback: deduplicateTranscriptFeedback(feedback.transcript_feedback)});
  list.querySelectorAll("li.learner").forEach((item) => {
    const bubble = document.createElement("div");
    bubble.className = "message-bubble";
    while (item.firstChild) bubble.append(item.firstChild);
    const avatar = document.createElement("span");
    avatar.className = "message-avatar";
    avatar.innerHTML = `<span>${escapeHtml(activeLearner()?.display_name?.[0] || "Y")}</span>`;
    item.append(avatar, bubble);
  });
  return list;
}

async function completeConversation(feedback) {
  if (!feedback || state.voiceState === "completed") return;
  state.completionStarted = true;
  setVoiceState("completed");
  await releaseAudio();
  await refreshDashboard();
  const uniqueCorrections = correctionCount(feedback.transcript_feedback);
  const assessed = feedback.assessed_turn_ids?.length || 0;
  const coverage = feedback.turns ? Math.round((assessed / feedback.turns) * 100) : 0;
  const content = $("#review-content");
  content.replaceChildren();
  const summary = document.createElement("section");
  summary.className = "review-summary";
  summary.innerHTML = `<p class="eyebrow">Conversation complete</p><h1>Nice work!</h1><div class="review-stats">
    <div><strong>${feedback.turns}</strong><span>Learner turns</span></div><div><strong>${uniqueCorrections}</strong><span>Unique corrections</span></div>
    <div><strong>${coverage}%</strong><span>Assessment coverage</span></div></div><h2>Conversation transcript</h2>`;
  content.append(summary, reviewTranscript(feedback));
  const practice = document.createElement("section");
  practice.className = "review-practice";
  practice.innerHTML = `<h2>Practice this next</h2><div class="cards">${(state.dashboard?.recommendations || []).slice(0, 3).map(recommendationCard).join("") || emptyState()}</div>`;
  content.append(practice);
  $("#review-subtitle").textContent = feedback.assessment_complete ? "Assessment complete" : "Partial assessment retained";
  $("#conversation").hidden = true;
  $("#review").hidden = false;
  content.scrollTop = 0;
  state.sessionId = null;
  persistSession();
}

$("#review-back").addEventListener("click", () => {
  $("#review").hidden = true;
  resetConversationUi();
  navigate("learn");
});

async function restoreSession() {
  if (!state.sessionId || !state.scenario) return;
  state.generation += 1;
  const scenario = activeScenario();
  if (!scenario) { resetConversationUi(); return; }
  $("#conversation-title").textContent = scenario.title;
  $("#conversation-subtitle").textContent = `${activeLearner().level} · Restored session`;
  $("#character-name").textContent = scenario.character;
  $("#character-avatar").innerHTML = avatarSvg(scenarioIndex());
  voice.messages.replaceChildren();
  state.messages.forEach((message) => renderMessage(voice.messages, message));
  $("#conversation").hidden = false;
  try {
    let data = await api("/api/voice/status", json("POST", {browser_id: state.browserId, session_id: state.sessionId}));
    for (let attempt = 0; data.state === "processing" && attempt < 20; attempt += 1) {
      setVoiceState("processing");
      await new Promise((resolve) => setTimeout(resolve, 500));
      data = await api("/api/voice/status", json("POST", {browser_id: state.browserId, session_id: state.sessionId}));
    }
    if (data.state === "completed") await completeConversation(data.feedback);
    else {
      await setupAudio();
      if (data.state === "recoverable_error") setVoiceState("recoverable_error", "Session restored. Choose Continue or Replay.");
      else if (data.state === "tutor_speaking") setVoiceState("recoverable_error", "Session restored during playback. Replay tutor audio.");
      else if (data.state === "processing" || data.state === "assessing") setVoiceState("recoverable_error", "Session is still finishing. Refresh status or end conversation.");
      else setVoiceState("listening");
    }
  } catch {
    await releaseAudio();
    resetConversationUi();
    $("#conversation").hidden = true;
    notify("Previous conversation expired. Start a new one.");
  }
}

window.addEventListener("beforeunload", () => {
  stopRecorder(false);
  state.stream?.getTracks().forEach((track) => track.stop());
  if (state.context?.state !== "closed") state.context?.close();
  if (state.animationFrame !== null) cancelAnimationFrame(state.animationFrame);
});

async function initialize() {
  try {
    state.data = await api(`/api/bootstrap?browser_id=${encodeURIComponent(state.browserId)}`);
    state.dashboard = state.data.dashboard || null;
    state.page = ["learn", "speak", "practice", "progress"].includes(location.hash.slice(1)) ? location.hash.slice(1) : "learn";
    state.scenario ||= state.data.scenarios[0]?.id;
    renderShell();
    await restoreSession();
  } catch (error) { notify(error.message); }
}

initialize();
