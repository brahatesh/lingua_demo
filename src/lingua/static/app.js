const state = {
  browserId: localStorage.getItem("lingua-browser-id") || crypto.randomUUID(),
  data: null, dashboard: null, page: "learn", scenario: null, sessionId: null,
  voiceState: "idle", stream: null, context: null, analyser: null, recorder: null,
  animationFrame: null, speakingAt: 0, silenceAt: 0, onsetAt: 0, muted: false,
  submitRecording: false, generation: 0, lastAudio: null,
};
localStorage.setItem("lingua-browser-id", state.browserId);

const $ = (selector) => document.querySelector(selector);
const api = async (path, options = {}) => {
  const response = await fetch(path, options);
  let data = {};
  try { data = await response.json(); } catch {}
  if (!response.ok) throw new Error(data.detail || "Local request failed.");
  return data;
};
const json = (method, body) => ({method, headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
const escapeHtml = (value = "") => String(value).replace(/[&<>'"]/g, (character) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;"})[character]);
const title = (value) => String(value || "").replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
const notify = (message) => { const notice = $("#notice"); notice.textContent = message; notice.hidden = false; setTimeout(() => notice.hidden = true, 4200); };

const activeLearner = () => state.dashboard?.learner || null;
const activeScenario = () => state.data.scenarios.find((item) => item.id === state.scenario);
const recommendationCard = (item) => `<button class="card lesson-card" data-lesson="${escapeHtml(item.id)}"><span class="card-icon">${item.category === "remediation" ? "⏱" : item.category === "reinforcement" ? "💬" : "🧭"}</span><span><h3>${escapeHtml(item.title)}</h3><p>${escapeHtml(item.description)}</p><span class="tag ${item.category}">${title(item.category)}</span> · ${item.duration_minutes} min<p class="explanation">${escapeHtml(item.explanation)}</p></span><span class="chevron">›</span></button>`;

function renderShell() {
  const learner = activeLearner();
  $("#sidebar-name").textContent = learner?.display_name || "Learner";
  $("#sidebar-level").textContent = learner ? `${learner.level} English` : "Choose profile";
  $("#top-level").textContent = learner?.level || "A1";
  document.querySelectorAll("nav a").forEach((link) => link.classList.toggle("active", link.dataset.page === state.page));
  document.querySelectorAll(".page").forEach((page) => page.hidden = page.id !== state.page);
  renderLearn(); renderSpeak(); renderPractice(); renderProgress(); renderProfiles(); renderForms();
}

function renderLearn() {
  const learner = activeLearner();
  const name = learner?.display_name || "there";
  const recommendations = state.dashboard?.recommendations || [];
  const conversations = state.dashboard?.summary.completed_conversations || 0;
  $("#learn").innerHTML = `<p class="eyebrow">Your learning path</p><h1>Ready to practice, ${escapeHtml(name)}?</h1><p class="lead">A little progress every day goes a long way.</p>
    <article class="hero"><div><strong>DAILY CONVERSATION</strong><h2>Let's talk!</h2><p>Build confidence by speaking English in real-world situations.</p><button class="primary" data-go="speak">Start speaking</button></div><div class="hero-art">💬</div></article>
    <div class="section-heading"><div><h2>Made for you</h2><p class="lead">Actual next steps based on your conversations.</p></div><button class="secondary" data-go="practice">View all</button></div>
    <div class="cards">${recommendations.slice(0, 3).map(recommendationCard).join("") || emptyState()}</div>
    <h2>Your progress</h2><div class="stats"><div class="stat"><span>Conversations</span><strong>${conversations}</strong><small>Actual completed sessions</small></div><div class="stat"><span>Skills with evidence</span><strong>${state.dashboard?.summary.skills_with_sufficient_evidence || 0}</strong><small>Actual mastery evidence</small></div><div class="stat"><span>Weekly goal</span><strong>3 / 5</strong><small class="illustrative">Illustrative UI only</small><div class="bar"><span style="width:60%"></span></div></div></div>`;
}

function renderSpeak() {
  $("#speak").innerHTML = `<p class="eyebrow">Conversation practice</p><h1>Speak with confidence.</h1><p class="lead">Choose a situation and have a natural conversation. Corrections come afterward.</p><div class="section-heading"><h2>Choose a conversation</h2><span class="level-pill">${activeLearner()?.level || "A1"} English</span></div><div class="cards">${state.data.scenarios.map((item, index) => `<button class="card scenario-card" data-scenario="${item.id}"><span class="card-icon">${["🎨","🍽️","☕","🚲","🛍️"][index]}</span><span><h3>${escapeHtml(item.title)}</h3><p>${escapeHtml(item.description)}</p><strong>Talk with ${escapeHtml(item.character)}</strong></span><span class="chevron">›</span></button>`).join("")}</div>`;
}

function renderPractice() {
  const groups = [["remediation", "Recommended first"], ["reinforcement", "Keep it fresh"], ["exploration", "Discover something new"]];
  const recommendations = state.dashboard?.recommendations || [];
  $("#practice").innerHTML = `<p class="eyebrow">Personalized practice</p><h1>Strengthen your skills.</h1><p class="lead">Actual recommendations from your learner evidence. Lesson execution is not implemented.</p>${groups.map(([key, heading]) => { const items = recommendations.filter((item) => item.category === key); return `<h2>${heading}</h2><div class="cards">${items.map(recommendationCard).join("") || `<p class="lead">No ${key} recommendation available yet.</p>`}</div>`; }).join("")}`;
}

function renderProgress() {
  const dashboard = state.dashboard;
  if (!dashboard) { $("#progress").innerHTML = emptyState(); return; }
  $("#progress").innerHTML = `<p class="eyebrow">Learning evidence</p><h1>Your progress.</h1><p class="lead">Actual stored conversation statistics and provisional mastery estimates.</p><div class="stats"><div class="stat"><span>Conversations</span><strong>${dashboard.summary.completed_conversations}</strong></div><div class="stat"><span>Mastery events</span><strong>${dashboard.summary.independent_mastery_events}</strong></div><div class="stat"><span>Practice priorities</span><strong>${dashboard.summary.skills_needing_improvement}</strong></div></div><h2>Skill mastery</h2><div class="progress-list">${dashboard.skills.map((skill) => { const insufficient = skill.mastery === null; const value = insufficient ? 0 : Math.round(skill.mastery * 100); return `<article class="skill-row"><div class="skill-head"><span><strong>${escapeHtml(skill.name)}</strong><br><small>${escapeHtml(skill.description)}</small></span><strong>${insufficient ? "Insufficient evidence" : `${value}% · ${title(skill.classification)}`}</strong></div><div class="bar ${insufficient ? "insufficient" : ""}"><span style="width:${insufficient ? 8 : value}%"></span></div><small>${skill.eligible_events} eligible observation${skill.eligible_events === 1 ? "" : "s"}</small></article>`; }).join("")}</div>`;
}

function emptyState() { return `<p class="lead">Create or select a learner to see personalized data.</p>`; }

function renderProfiles() {
  $("#profile-list").innerHTML = state.data.learners.map((learner) => `<button data-profile="${learner.id}">${learner.id === activeLearner()?.id ? "✓ " : ""}${escapeHtml(learner.display_name)} · ${learner.level} English</button>`).join("") || emptyState();
}

function profileFields(learner = {}) {
  const goalOptions = `<option value="">No primary goal</option>${state.data.goals.map((goal) => `<option value="${goal.value}" ${learner.primary_goal === goal.value ? "selected" : ""}>${goal.label}</option>`).join("")}`;
  return `<label>Name<input name="display_name" required value="${escapeHtml(learner.display_name || "")}"></label><label>Primary language<input name="primary_language" required value="${escapeHtml(learner.primary_language || "")}"></label><label>English level<select name="level">${["A1","A2","B1"].map((level) => `<option ${learner.level === level ? "selected" : ""}>${level}</option>`).join("")}</select></label><label>Primary goal<select name="primary_goal">${goalOptions}</select></label><button class="primary" type="submit">Save</button>`;
}

function renderForms() {
  $("#profile-form").innerHTML = profileFields(activeLearner() || {});
  $("#create-form").innerHTML = profileFields({level: "A1"}).replace("Save", "Create");
  $("#settings-form").innerHTML = `<label>English level<select name="level">${["A1","A2","B1"].map((level) => `<option ${activeLearner()?.level === level ? "selected" : ""}>${level}</option>`).join("")}</select></label><label>Conversation provider<input disabled value="${escapeHtml(title(state.data.provider))} · ${escapeHtml(state.data.model)}"></label><p>${escapeHtml(state.data.privacy)}</p><label>Show captions <input name="captions" type="checkbox" checked></label><button class="primary" type="submit">Done</button>`;
}

async function refreshDashboard() {
  if (!activeLearner()) return;
  state.dashboard = await api(`/api/dashboard?browser_id=${encodeURIComponent(state.browserId)}`);
  renderShell();
}

async function saveProfile(form, method, path) {
  const values = Object.fromEntries(new FormData(form));
  const result = await api(path, json(method, {...values, browser_id: state.browserId, secondary_goals: []}));
  state.dashboard = result.dashboard;
  const existing = state.data.learners.findIndex((item) => item.id === result.learner.id);
  if (existing >= 0) state.data.learners[existing] = result.learner; else state.data.learners.push(result.learner);
  renderShell(); form.closest("dialog").close(); notify("Profile saved.");
}

function navigate(page) { state.page = page; location.hash = page; renderShell(); window.scrollTo(0, 0); }

document.addEventListener("click", async (event) => {
  const target = event.target.closest("button,a"); if (!target) return;
  if (target.dataset.page || target.dataset.go) { event.preventDefault(); navigate(target.dataset.page || target.dataset.go); }
  if (target.dataset.dialog) { $("#profile-menu").hidden = true; $("#" + target.dataset.dialog).showModal(); }
  if (target.classList.contains("dialog-close")) target.closest("dialog").close();
  if (target.dataset.lesson) $("#availability-dialog").showModal();
  if (target.dataset.scenario) startConversation(target.dataset.scenario);
  if (target.dataset.profile) {
    try { const result = await api("/api/profiles/select", json("POST", {browser_id: state.browserId, learner_id: target.dataset.profile})); state.dashboard = result.dashboard; $("#switch-dialog").close(); renderShell(); notify(`Switched to ${result.learner.display_name}.`); } catch (error) { notify(error.message); }
  }
});
$("#profile-trigger").addEventListener("click", () => { const menu = $("#profile-menu"); menu.hidden = !menu.hidden; });
$("#profile-form").addEventListener("submit", (event) => { event.preventDefault(); saveProfile(event.target, "PUT", "/api/profiles/current").catch((error) => notify(error.message)); });
$("#create-form").addEventListener("submit", (event) => { event.preventDefault(); saveProfile(event.target, "POST", "/api/profiles").catch((error) => notify(error.message)); });
$("#settings-form").addEventListener("submit", (event) => { event.preventDefault(); if (!activeLearner()) return; const learner = activeLearner(); const level = new FormData(event.target).get("level"); const body = {...learner, level, browser_id: state.browserId}; api("/api/profiles/current", json("PUT", body)).then((result) => { state.dashboard = result.dashboard; event.target.closest("dialog").close(); renderShell(); notify("Settings saved."); }).catch((error) => notify(error.message)); });

const voiceElements = {orb: $("#voice-orb"), status: $("#voice-status"), caption: $("#voice-caption"), error: $("#voice-error"), messages: $("#voice-messages"), transcript: $("#transcript"), player: $("#voice-player"), mute: $("#mute-button"), replay: $("#replay-button"), end: $("#end-button"), input: $("#text-input"), form: $("#text-form")};
const transcriptRenderer = createTranscriptRenderer({document, messages: voiceElements.messages, transcriptDetails: voiceElements.transcript, logger: console});
const labels = {idle: "Ready to listen", connecting: "Connecting microphone…", tutor_speaking: "Tutor speaking", listening: "Ready to listen", learner_speaking: "Listening…", processing: "Preparing response…", assessing: "Preparing feedback…", completed: "Conversation complete", recoverable_error: "Needs attention"};
function setVoiceState(next, error = "") { state.voiceState = next; voiceElements.orb.dataset.state = next; voiceElements.status.textContent = labels[next] || next; voiceElements.error.textContent = error; const accepts = ["listening","learner_speaking"].includes(next); voiceElements.input.disabled = !accepts; voiceElements.form.querySelector("button").disabled = !accepts; voiceElements.mute.disabled = !state.sessionId || next === "completed"; voiceElements.end.disabled = !state.sessionId || ["assessing","completed"].includes(next); if (accepts && !state.muted) startRecorder(); else stopRecorder(false); }
function addMessage(role, content, turnId = null) { if (!content) return; const item = document.createElement("li"); item.className = role; if (role === "learner" && turnId !== null) { item.dataset.turnId = String(turnId); item.dataset.originalText = content; } item.textContent = `${role === "tutor" ? "Tutor" : "You"}: ${content}`; voiceElements.messages.append(item); if (role === "tutor") voiceElements.caption.textContent = content; }
async function setupAudio() { state.stream = await navigator.mediaDevices.getUserMedia({audio: {echoCancellation: true, noiseSuppression: true, autoGainControl: true}, video: false}); state.context = new AudioContext(); const source = state.context.createMediaStreamSource(state.stream); state.analyser = state.context.createAnalyser(); state.analyser.fftSize = 1024; source.connect(state.analyser); listenLevels(); }
function startRecorder() { if (!state.stream || state.muted || (state.recorder && state.recorder.state !== "inactive")) return; const types = ["audio/webm;codecs=opus","audio/mp4","audio/webm"]; const mimeType = types.find((type) => MediaRecorder.isTypeSupported(type)); state.recorder = mimeType ? new MediaRecorder(state.stream, {mimeType}) : new MediaRecorder(state.stream); const chunks = []; const recorder = state.recorder; state.submitRecording = false; recorder.ondataavailable = (event) => { if (event.data.size) chunks.push(event.data); }; recorder.onstop = () => { const submit = state.submitRecording; state.submitRecording = false; if (submit && chunks.length) submitAudio(new Blob(chunks, {type: recorder.mimeType})); }; recorder.start(100); }
function stopRecorder(submit) { if (!state.recorder || state.recorder.state === "inactive") return; state.submitRecording = submit; state.recorder.stop(); }
function listenLevels() { const samples = new Uint8Array(state.analyser.fftSize); const tick = () => { state.animationFrame = requestAnimationFrame(tick); if (!["listening","learner_speaking"].includes(state.voiceState) || state.muted) return; state.analyser.getByteTimeDomainData(samples); let sum = 0; for (const value of samples) { const normalized = (value - 128) / 128; sum += normalized * normalized; } const rms = Math.sqrt(sum / samples.length); const now = performance.now(); if (!state.speakingAt) { if (rms > .025) { state.onsetAt ||= now; if (now - state.onsetAt > 120) { state.speakingAt = now; state.silenceAt = 0; setVoiceState("learner_speaking"); } } else state.onsetAt = 0; } else { if (rms > .018) state.silenceAt = 0; else state.silenceAt ||= now; const duration = now - state.speakingAt; const silence = state.data.voice[activeLearner()?.level.toLowerCase()] || 1400; if (duration >= state.data.voice.maximum || (state.silenceAt && now - state.silenceAt >= silence)) { state.speakingAt = 0; state.silenceAt = 0; state.onsetAt = 0; if (duration < state.data.voice.minimum) setVoiceState("listening"); else { stopRecorder(true); setVoiceState("processing"); } } } }; tick(); }
async function play(data) { state.sessionId = data.session_id || state.sessionId; addMessage("learner", data.transcript, data.learner_turn_id); addMessage("tutor", data.tutor_text); state.lastAudio = data.audio; if (!data.audio) { voiceElements.replay.hidden = false; setVoiceState("recoverable_error", data.message || "Tutor audio unavailable."); return; } voiceElements.player.src = data.audio; voiceElements.replay.hidden = true; setVoiceState("tutor_speaking"); try { await voiceElements.player.play(); } catch { voiceElements.replay.hidden = false; setVoiceState("recoverable_error", "Playback blocked. Press replay."); } }
async function submitAudio(blob) { const generation = state.generation; const sessionId = state.sessionId; const form = new FormData(); form.append("browser_id", state.browserId); form.append("session_id", sessionId); form.append("event_id", crypto.randomUUID()); form.append("audio", blob, blob.type.includes("mp4") ? "learner.mp4" : "learner.webm"); try { const data = await api("/api/voice/turn", {method: "POST", body: form}); if (generation === state.generation && sessionId === state.sessionId) await play(data); } catch (error) { if (generation === state.generation) setVoiceState("recoverable_error", error.message); } }
async function releaseAudio() { stopRecorder(false); if (state.animationFrame) cancelAnimationFrame(state.animationFrame); state.stream?.getTracks().forEach((track) => track.stop()); if (state.context) await state.context.close(); state.stream = null; state.context = null; state.analyser = null; state.recorder = null; state.speakingAt = 0; }
async function startConversation(scenarioId) { if (!activeLearner()) { notify("Create or select a learner first."); return; } state.scenario = scenarioId; state.generation += 1; state.sessionId = null; state.muted = false; voiceElements.messages.replaceChildren(); const scenario = activeScenario(); $("#conversation-title").textContent = scenario.title; $("#conversation-subtitle").textContent = `${activeLearner().level} · Conversation practice`; $("#character-name").textContent = scenario.character; $("#conversation").hidden = false; setVoiceState("connecting"); try { await setupAudio(); await play(await api("/api/voice/start", json("POST", {browser_id: state.browserId, scenario_id: scenarioId}))); } catch (error) { await releaseAudio(); setVoiceState("idle", error.message); } }
voiceElements.player.addEventListener("ended", async () => { if (state.voiceState !== "tutor_speaking") return; setVoiceState("processing"); try { const data = await api("/api/voice/playback-complete", json("POST", {browser_id: state.browserId, session_id: state.sessionId})); if (data.state === "completed") { await releaseAudio(); completeConversation(data.feedback); } else setVoiceState("listening"); } catch (error) { setVoiceState("recoverable_error", error.message); } });
voiceElements.form.addEventListener("submit", async (event) => { event.preventDefault(); const text = voiceElements.input.value.trim(); if (!text) return; voiceElements.input.value = ""; setVoiceState("processing"); try { await play(await api("/api/voice/text", json("POST", {browser_id: state.browserId, session_id: state.sessionId, event_id: crypto.randomUUID(), text}))); } catch (error) { setVoiceState("recoverable_error", error.message); } });
voiceElements.mute.addEventListener("click", async () => { state.muted = !state.muted; state.stream?.getAudioTracks().forEach((track) => track.enabled = !state.muted); voiceElements.mute.textContent = state.muted ? "🔇" : "🎙"; await api("/api/voice/mute", json("POST", {browser_id: state.browserId, session_id: state.sessionId, muted: state.muted})).catch((error) => notify(error.message)); if (!state.muted && state.voiceState === "listening") startRecorder(); });
voiceElements.replay.addEventListener("click", () => { if (state.lastAudio) { voiceElements.player.src = state.lastAudio; setVoiceState("tutor_speaking"); voiceElements.player.play(); } });
async function endConversation() { if (!state.sessionId) { $("#conversation").hidden = true; return; } setVoiceState("assessing"); try { const data = await api("/api/voice/end", json("POST", {browser_id: state.browserId, session_id: state.sessionId})); await releaseAudio(); completeConversation(data.feedback); } catch (error) { setVoiceState("recoverable_error", error.message); } }
voiceElements.end.addEventListener("click", endConversation); $("#conversation-close").addEventListener("click", endConversation);
async function completeConversation(feedback) { setVoiceState("completed"); transcriptRenderer.annotateTranscript(feedback); const corrections = (feedback.transcript_feedback || []).flatMap((item) => item.corrections); $("#review-content").innerHTML = `<p class="eyebrow">Conversation review</p><h1>Great conversation!</h1><p class="lead">${feedback.turns} learner turns · ${feedback.assessment_complete ? "Assessment complete" : "Partial assessment"}</p><h2>What you can improve</h2>${corrections.map((item) => `<article class="correction"><strong>You said</strong><p>${escapeHtml(item.evidence)}</p><strong>Suggested correction</strong><p>${escapeHtml(item.correction)}</p><small>${escapeHtml(item.skill_name)}</small></article>`).join("") || `<p>No confirmed corrections from assessed turns.</p>`}<h2>Practice this next</h2><p>${feedback.lessons.map(escapeHtml).join(", ") || "Continue conversation practice."}</p>`; $("#conversation").hidden = true; $("#review-dialog").showModal(); await refreshDashboard(); }

async function initialize() { try { state.data = await api(`/api/bootstrap?browser_id=${encodeURIComponent(state.browserId)}`); state.dashboard = state.data.dashboard || null; state.page = ["learn","speak","practice","progress"].includes(location.hash.slice(1)) ? location.hash.slice(1) : "learn"; state.scenario = state.data.scenarios[0]?.id; renderShell(); } catch (error) { notify(error.message); } }
initialize();
