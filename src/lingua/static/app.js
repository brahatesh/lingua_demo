import {
  assessmentCoverage,
  correctionCount,
  deduplicateTranscriptFeedback,
  profilePayload,
  requestIsCurrent,
  sessionEventIsCurrent,
  sessionIsCurrent,
} from "/static/frontend_core.js";
import {
  formatNumber,
  getLocale,
  localeFromPrimaryLanguage,
  loadInterfaceMode,
  saveInterfaceMode,
  setLocale,
  t,
  translatedContent,
} from "/static/i18n.js";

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
  interfaceMode: loadInterfaceMode(localStorage),
  factoryEnabled: localStorage.getItem("lingua-factory-mode") === "true",
  factoryTurns: [],
  factoryRecords: new Map(),
  reviewEvents: [],
  reviewSource: null,
  seenEventIds: new Set(),
  reviewAttempt: 1,
  reconnectTimer: null,
  recoveryAttempts: 0,
  waveform: [],
  recordingStartedAt: 0,
  recordingDuration: 0,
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
  if (!response.ok) throw new Error(localizeServerMessage(data.detail) || t("error.local"));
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

function localizeServerMessage(message) {
  const messages = {
    "Select or create a learner first.": "notice.select",
    "Local request failed.": "error.local",
  };
  return message ? t(messages[message] || message) : "";
}

function syncLocale() {
  const locale = state.interfaceMode === "english" ? "en" : localeFromPrimaryLanguage(activeLearner()?.primary_language);
  setLocale(locale);
  document.body.dataset.locale = locale;
}

function categoryLabel(value) { return t(`category.${value}`); }
function classificationLabel(value) { return t(`classification.${value}`); }
function goalLabel(value) { return t(`goal.${value}`); }
function scenarioText(item, field) { return translatedContent("scenario", item, field); }
function skillText(item, field) { return translatedContent("skill", item, field); }
function lessonText(item, field) { return translatedContent("lesson", item, field); }
function recommendationExplanation(item) {
  if (getLocale() === "en") return item.explanation;
  const skillIds = item.target_skill_ids || item.target_skills || [];
  const skills = skillIds.map((id, index) => translatedContent("skill", {id, name: item.target_skill_ids ? item.target_skills?.[index] || id : id}, "name")).join(", ");
  return t("recommendation.explanation", {skills});
}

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
    <span><h3>${escapeHtml(lessonText(item, "title"))}</h3><p>${escapeHtml(lessonText(item, "description"))}</p>
    <span class="tag ${item.category}">${escapeHtml(categoryLabel(item.category))}</span> · ${t("duration.minutes", {count: formatNumber(item.duration_minutes)})}
    <p class="explanation">${escapeHtml(recommendationExplanation(item))}</p></span><span class="chevron">›</span>
  </button>`;
}

function emptyState() {
  return `<p class="lead">${t("empty.profile")}</p>`;
}

function renderShell() {
  const learner = activeLearner();
  syncLocale();
  $("#sidebar-name").textContent = learner?.display_name || t("profile.learner");
  $("#sidebar-level").textContent = learner ? t("level.english", {level: learner.level}) : t("profile.choose");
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
  renderStaticChrome();
  voice.caption.hidden = !state.captions;
  applyFactoryMode();
}

function renderStaticChrome() {
  const text = (selector, key) => { const element = $(selector); if (element) element.textContent = t(key); };
  document.querySelectorAll("nav a").forEach((link) => {
    const key = `nav.${link.dataset.page}`;
    const label = link.lastChild;
    if (label?.nodeType === Node.TEXT_NODE) label.textContent = t(key);
  });
  text(".prototype-note", "app.prototype"); text(".topbar > strong", "app.english");
  $("nav").setAttribute("aria-label", t("app.primaryNav"));
  $(".gamification").setAttribute("title", t("app.illustrativeTitle"));
  text('[data-dialog="profile-dialog"]', "profile.profile"); text('[data-dialog="settings-dialog"]', "profile.settings");
  text('[data-dialog="switch-dialog"]', "profile.switch"); text('[data-dialog="create-dialog"]', "profile.create");
  text("#profile-menu small", "profile.local"); text("#conversation .level-pill", "voice.live");
  text("#replay-button", "voice.replay"); text("#recover-button", "voice.continue"); text("#transcript summary", "voice.transcript");
  voice.input.placeholder = t("voice.type"); voice.form.querySelector("button").textContent = t("voice.send");
  text("#conversation footer span", "voice.feedback"); text("#end-button", "voice.end");
  text("#review-back", "review.back"); text("#review-retry", "review.retry");
  const dialogs = [["settings-dialog","settings.title","settings.help"],["profile-dialog","profile.edit"],["create-dialog","profile.createLearner"],["switch-dialog","profile.switchLearner","profile.chooseLocal"],["availability-dialog","dialog.soon","dialog.unavailable"]];
  dialogs.forEach(([id, heading, paragraph]) => { text(`#${id} h2`, heading); if (paragraph) text(`#${id} > p`, paragraph); });
  document.querySelectorAll(".dialog-close").forEach((button) => button.setAttribute("aria-label", t("dialog.close")));
  $("#conversation-close").setAttribute("aria-label", t("voice.end"));
  voice.mute.setAttribute("aria-label", t("voice.mic")); voice.replay.setAttribute("aria-label", t("voice.replay"));
  $("#text-form label").textContent = t("voice.typeLabel");
  const game = $(".gamification"); game.children[0].textContent = t("app.streak", {count: formatNumber(3)}); game.children[1].textContent = t("app.xp", {count: formatNumber(120)});
}

function applyFactoryMode() {
  [$("#conversation"), $("#review")].forEach((element) => element.classList.toggle("factory-enabled", state.factoryEnabled));
}

function renderLearn() {
  const recommendations = state.dashboard?.recommendations || [];
  const conversations = state.dashboard?.summary.completed_conversations || 0;
  $("#learn").innerHTML = `<p class="eyebrow">${t("learn.path")}</p>
    <h1>${t("learn.ready", {name: escapeHtml(activeLearner()?.display_name || "")})}</h1>
    <p class="lead">${t("learn.encouragement")}</p>
    <article class="hero"><div><strong>${t("learn.daily")}</strong><h2>${t("learn.talk")}</h2>
    <p>${t("learn.confidence")}</p>
    <button class="primary" data-go="speak">${t("learn.start")}</button></div><div class="hero-art" aria-hidden="true">Hello!</div></article>
    <div class="section-heading"><div><h2>${t("learn.made")}</h2><p class="lead">${t("learn.steps")}</p></div>
    <button class="secondary" data-go="practice">${t("learn.view")}</button></div>
    <div class="cards">${recommendations.slice(0, 3).map(recommendationCard).join("") || emptyState()}</div>
    <h2>${t("learn.progress")}</h2><div class="stats"><div class="stat"><span>${t("learn.conversations")}</span><strong>${formatNumber(conversations)}</strong><small>${t("learn.sessions")}</small></div>
    <div class="stat"><span>${t("learn.skills")}</span><strong>${formatNumber(state.dashboard?.summary.skills_with_sufficient_evidence || 0)}</strong><small>${t("learn.evidence")}</small></div>
    <div class="stat"><span>${t("learn.weekly")}</span><strong>${formatNumber(3)} / ${formatNumber(5)}</strong><small class="illustrative">${t("learn.illustrative")}</small><div class="bar"><span style="width:60%"></span></div></div></div>`;
}

function renderSpeak() {
  $("#speak").innerHTML = `<p class="eyebrow">${t("speak.practice")}</p><h1>${t("speak.title")}</h1>
    <p class="lead">${t("speak.help")}</p>
    <aside class="privacy"><strong>${escapeHtml(title(state.data.provider))} · ${escapeHtml(state.data.model)}</strong><span>${escapeHtml(privacyText())}</span></aside>
    <div class="section-heading"><h2>${t("speak.choose")}</h2><span class="level-pill">${t("level.english", {level: activeLearner()?.level || "A1"})}</span></div>
    <div class="cards">${state.data.scenarios.map((item, index) => `<button class="card scenario-card" data-scenario="${item.id}">
    ${avatarSvg(index, true)}<span><h3>${escapeHtml(scenarioText(item, "title"))}</h3><p>${escapeHtml(scenarioText(item, "description"))}</p>
    <strong>${t("speak.talkWith", {name: escapeHtml(item.character)})}</strong></span><span class="chevron">›</span></button>`).join("")}</div>`;
}

function privacyText() {
  if (state.data.architecture === "fully_local") return t("privacy.local");
  if (state.data.architecture === "cloud") return t("privacy.cloud");
  return t("privacy.hybrid");
}

function renderPractice() {
  const groups = [["remediation", t("practice.remediation")], ["reinforcement", t("practice.reinforcement")], ["exploration", t("practice.exploration")]];
  const recommendations = state.dashboard?.recommendations || [];
  $("#practice").innerHTML = `<p class="eyebrow">${t("practice.personalized")}</p><h1>${t("practice.title")}</h1>
    <p class="lead">${t("practice.help")}</p>
    ${groups.map(([key, heading]) => {
      const items = recommendations.filter((item) => item.category === key);
      return `<h2>${heading}</h2><div class="cards">${items.map(recommendationCard).join("") || `<p class="lead">${t("practice.none", {category: categoryLabel(key)})}</p>`}</div>`;
    }).join("")}`;
}

function renderProgress() {
  const dashboard = state.dashboard;
  if (!dashboard) { $("#progress").innerHTML = emptyState(); return; }
  $("#progress").innerHTML = `<p class="eyebrow">${t("progress.evidence")}</p><h1>${t("progress.title")}</h1>
    <p class="lead">${t("progress.help")}</p>
    <div class="stats"><div class="stat"><span>${t("learn.conversations")}</span><strong>${formatNumber(dashboard.summary.completed_conversations)}</strong></div>
    <div class="stat"><span>${t("progress.masteryEvents")}</span><strong>${formatNumber(dashboard.summary.independent_mastery_events)}</strong></div>
    <div class="stat"><span>${t("progress.priorities")}</span><strong>${formatNumber(dashboard.summary.skills_needing_improvement)}</strong></div></div>
    <h2>${t("progress.mastery")}</h2><div class="progress-list">${dashboard.skills.map((skill) => {
      const insufficient = skill.mastery === null;
      const value = insufficient ? 0 : Math.round(skill.mastery * 100);
      return `<article class="skill-row"><div class="skill-head"><span><strong>${escapeHtml(skillText(skill, "name"))}</strong><br><small>${escapeHtml(skillText(skill, "description"))}</small></span>
      <strong>${insufficient ? t("progress.insufficient") : `${formatNumber(value)}% · ${classificationLabel(skill.classification)}`}</strong></div>
      <div class="bar ${insufficient ? "insufficient" : ""}"><span style="width:${insufficient ? 8 : value}%"></span></div>
      <small>${t(skill.eligible_events === 1 ? "progress.observations" : "progress.observationsPlural", {count: formatNumber(skill.eligible_events)})}</small></article>`;
    }).join("")}</div>`;
}

function renderProfiles() {
  $("#profile-list").innerHTML = state.data.learners.map((learner) => `<button data-profile="${learner.id}">
    ${learner.id === activeLearner()?.id ? "✓ " : ""}${escapeHtml(learner.display_name)} · ${t("level.english", {level: learner.level})}</button>`).join("") || emptyState();
}

function profileFields(learner = {}) {
  const primaryOptions = `<option value="">${t("form.noGoal")}</option>${state.data.goals.map((goal) => `<option value="${goal.value}" ${learner.primary_goal === goal.value ? "selected" : ""}>${goalLabel(goal.value)}</option>`).join("")}`;
  const secondary = state.data.goals.map((goal) => `<label class="check"><input type="checkbox" name="secondary_goals" value="${goal.value}" ${(learner.secondary_goals || []).includes(goal.value) ? "checked" : ""}>${goalLabel(goal.value)}</label>`).join("");
  const supported = ["Spanish", "Hindi"];
  const legacy = learner.primary_language && !supported.includes(learner.primary_language) ? `<option value="${escapeHtml(learner.primary_language)}" selected>${t("language.legacy", {language: escapeHtml(learner.primary_language)})}</option>` : "";
  const languages = `${legacy}${supported.map((language) => `<option value="${language}" ${learner.primary_language === language ? "selected" : ""}>${t(`language.${language.toLowerCase()}`)}</option>`).join("")}`;
  return `<label>${t("form.name")}<input name="display_name" required value="${escapeHtml(learner.display_name || "")}"></label>
    <label>${t("form.primaryLanguage")}<select name="primary_language" required>${languages}</select></label>
    <label>${t("form.level")}<select name="level">${["A1", "A2", "B1"].map((level) => `<option ${learner.level === level ? "selected" : ""}>${level}</option>`).join("")}</select></label>
    <label>${t("form.primaryGoal")}<select name="primary_goal">${primaryOptions}</select></label>
    <fieldset><legend>${t("form.secondaryGoals")}</legend><div class="goal-grid">${secondary}</div></fieldset><button class="primary" type="submit">${t("form.save")}</button>`;
}

function renderForms() {
  $("#profile-form").innerHTML = profileFields(activeLearner() || {});
  $("#create-form").innerHTML = profileFields({level: "A1", primary_language: "Spanish"}).replace(`>${t("form.save")}<`, `>${t("form.create")}<`);
  $("#settings-form").innerHTML = `<label>${t("form.level")}<select name="level">${["A1", "A2", "B1"].map((level) => `<option ${activeLearner()?.level === level ? "selected" : ""}>${level}</option>`).join("")}</select></label>
    <label>${t("settings.interface")}<select name="interface_language"><option value="follow" ${state.interfaceMode === "follow" ? "selected" : ""}>${t("settings.follow")}</option><option value="english" ${state.interfaceMode === "english" ? "selected" : ""}>${t("settings.english")}</option></select></label>
    <label>${t("settings.architecture")}<select name="architecture">${state.data.architectures.map((item) => `<option value="${item.id}" ${item.id === state.data.architecture ? "selected" : ""}>${t(`architecture.${item.id}.label`)}</option>`).join("")}</select><small>${t(`architecture.${state.data.architecture}.description`)}</small></label>
    <label>${t("settings.conversation")}<input disabled value="${escapeHtml(title(state.data.provider))} · ${escapeHtml(state.data.model)}"></label>
    <label>${t("settings.assessment")}<input disabled value="${escapeHtml(title(state.data.assessment_provider))} · ${escapeHtml(state.data.assessment_model)}"></label>
    <p>${escapeHtml(privacyText())}</p><label class="check">${t("settings.captions")} <input name="captions" type="checkbox" ${state.captions ? "checked" : ""}></label>
    <label class="check">${t("settings.factory")} <input name="factory" type="checkbox" ${state.factoryEnabled ? "checked" : ""}></label>
    <small>${t("settings.factoryHelp")}</small>
    <button class="primary" type="submit">${t("settings.done")}</button>`;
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
  notify(t("notice.saved"));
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
      notify(t("notice.switched", {name: result.learner.display_name}));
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
  state.factoryEnabled = values.has("factory");
  state.interfaceMode = values.get("interface_language") || "follow";
  localStorage.setItem("lingua-captions", String(state.captions));
  localStorage.setItem("lingua-factory-mode", String(state.factoryEnabled));
  saveInterfaceMode(localStorage, state.interfaceMode);
  const body = {...activeLearner(), level: values.get("level"), browser_id: state.browserId};
  Promise.all([
    api("/api/profiles/current", json("PUT", body)),
    api("/api/settings/architecture", json("PUT", {architecture: values.get("architecture")})),
  ]).then(([result, architecture]) => {
    Object.assign(state.data, architecture);
    state.dashboard = result.dashboard;
    const index = state.data.learners.findIndex((item) => item.id === result.learner.id);
    if (index >= 0) state.data.learners[index] = result.learner;
    event.target.closest("dialog").close();
    renderShell();
    notify(t("notice.settings"));
  }).catch((error) => notify(error.message));
});

$("#settings-form").addEventListener("change", (event) => {
  if (event.target.name !== "interface_language") return;
  state.interfaceMode = event.target.value;
  saveInterfaceMode(localStorage, state.interfaceMode);
  renderShell();
});

const voice = {
  orb: $("#voice-orb"), status: $("#voice-status"), caption: $("#voice-caption"), error: $("#voice-error"),
  messages: $("#voice-messages"), transcript: $("#transcript"), player: $("#voice-player"), mute: $("#mute-button"),
  replay: $("#replay-button"), recover: $("#recover-button"), end: $("#end-button"), input: $("#text-input"), form: $("#text-form"),
};
const voiceLabel = (stateName) => ({
  idle: t("voice.ready"), connecting: t("voice.connecting"), tutor_speaking: t("voice.tutor"),
  listening: t("voice.ready"), learner_speaking: t("voice.listening"), processing: t("voice.processing"),
  assessing: t("voice.assessing"), completed: t("voice.complete"), recoverable_error: t("voice.attention"),
})[stateName] || stateName;
const factoryVoiceLabel = (stateName) => ({
  idle: "Ready to listen", connecting: "Connecting microphone…", tutor_speaking: "Tutor speaking",
  listening: "Ready to listen", learner_speaking: "Listening…", processing: "Preparing response…",
  assessing: "Preparing feedback…", completed: "Conversation complete", recoverable_error: "Needs attention",
})[stateName] || stateName;

function factoryStepper(labelsList, states) {
  return `<div class="factory-stepper">${labelsList.map((label, index) => `<div class="factory-step ${states[index] || "pending"}"><i>${states[index] === "done" ? "✓" : index + 1}</i><span>${label}</span></div>`).join("")}</div>`;
}

function waveformHtml(samples) {
  const values = samples.slice(-48);
  if (!values.length) return `<p>No captured waveform available.</p>`;
  return `<div class="waveform" aria-label="Captured audio amplitude">${values.map((value) => `<i style="height:${Math.max(8, Math.round(value * 100))}%"></i>`).join("")}</div>`;
}

function renderConversationFactory(data = null) {
  if (!state.factoryEnabled) return;
  const body = $("#conversation-factory .factory-body");
  const scrollTop = body?.scrollTop || 0;
  const expanded = new Set([...document.querySelectorAll("#conversation-factory details[open]")].map((item) => item.dataset.key));
  const records = [...state.factoryRecords.values()];
  const previous = records.at(-1) || state.factoryTurns.at(-1);
  const factory = data?.factory || previous?.factory || {};
  const timings = data?.timings || previous?.timings || {};
  const textInput = factory.input_modality === "text";
  const authoredOpening = factory.input_modality === "authored_opening";
  const hasTurn = Boolean(factory.generated_output);
  const turn = previous || {factory, timings, waveform: [], duration: 0};
  const stageStatus = turn?.stages || {};
  const states = Object.keys(stageStatus).length
    ? [stageStatus.capture || (textInput || authoredOpening ? "skipped" : "pending"), stageStatus.transcription || (textInput || authoredOpening ? "skipped" : "pending"), stageStatus.inference || (authoredOpening ? "skipped" : "pending"), stageStatus.synthesis || "pending", stageStatus.playback || (state.voiceState === "tutor_speaking" ? "active" : "pending")]
    : hasTurn
    ? [textInput || authoredOpening ? "skipped" : "done", textInput || authoredOpening ? "skipped" : "done", authoredOpening ? "skipped" : "done", data?.audio || state.lastAudio ? "done" : "failed", state.voiceState === "tutor_speaking" ? "active" : "done"]
    : ["pending", "pending", "pending", "done", state.voiceState === "tutor_speaking" ? "active" : "done"];
  const input = turn?.factory || {};
  const metric = turn?.timings || {};
  $("#conversation-factory").innerHTML = `<div class="factory-header"><div class="factory-heading"><h2>AI Factory</h2><span>Live pipeline</span></div>
    ${factoryStepper(["Capture", "Transcribe", "Generate", "Synthesize", "Listen"], states)}
    <div class="factory-status"><span>${escapeHtml(factoryVoiceLabel(state.voiceState))}</span><span>Turn ${input.turn_count || state.factoryTurns.length || 0}</span></div></div>
    <div class="factory-body">
      <article class="factory-card"><h3>Backend processing</h3><div class="factory-metric"><span>Total measured latency</span><strong>${metric.total_backend ? `${metric.total_backend.toFixed(0)} ms` : "Pending"}</strong></div></article>
      <article class="factory-card"><h3>Audio ingestion</h3><p>Input source: ${input.input_modality ? title(input.input_modality) : "Waiting"}</p>${input.input_modality === "voice" ? waveformHtml(turn.waveform) : `<p>${input.input_modality === "text" ? "Skipped for text input." : input.input_modality === "authored_opening" ? "Skipped for authored opening." : "No captured audio yet."}</p>`}<p>Duration: ${input.input_modality === "voice" ? `${turn.duration.toFixed(1)} s` : "Not applicable"}</p></article>
      <article class="factory-card"><h3>Speech recognition</h3><p>${input.input_modality === "text" ? "Skipped for text input." : input.input_modality === "authored_opening" ? "Skipped for authored opening." : `${escapeHtml(state.data.speech_recognition_model)} · Local MLX · ${metric.speech_recognition ? `${metric.speech_recognition.toFixed(0)} ms` : "Pending"}`}</p>${turn?.transcript ? `<pre>${escapeHtml(turn.transcript)}</pre>` : ""}</article>
      <article class="factory-card"><h3>Conversation inference</h3><p>${escapeHtml(title(input.provider || state.data.provider))} · ${escapeHtml(input.model || state.data.model)}</p><div class="factory-metric"><span>Inference and application</span><strong>${metric.conversation_inference_and_application ? `${metric.conversation_inference_and_application.toFixed(0)} ms` : "Pending"}</strong></div>${input.generated_output ? `<pre>${escapeHtml(input.generated_output)}</pre><details data-key="model-input"><summary>View actual model messages</summary><pre>${escapeHtml(JSON.stringify(input.model_input, null, 2))}</pre></details>` : ""}</article>
      <article class="factory-card"><h3>Speech synthesis</h3><p>${escapeHtml(state.data.speech_synthesis_model)} · Local</p><div class="factory-metric"><span>Synthesis latency</span><strong>${metric.speech_synthesis ? `${metric.speech_synthesis.toFixed(0)} ms` : "Pending"}</strong></div><p>Playback: ${state.voiceState === "tutor_speaking" ? "Playing" : state.lastAudio ? "Completed" : "Waiting"}</p></article>
      <article class="factory-card"><h3>Session controller</h3><p>State: ${escapeHtml(state.voiceState)}</p><p>Turn count: ${input.turn_count || 0}</p><p>Skill priorities: ${escapeHtml((input.skill_priorities || []).join(", ") || "None")}</p><p>Termination: ${escapeHtml(input.termination || "Continue")}</p></article>
    </div>`;
  expanded.forEach((key) => $("#conversation-factory").querySelector(`details[data-key="${key}"]`)?.setAttribute("open", ""));
  $("#conversation-factory .factory-body").scrollTop = scrollTop;
}

function setVoiceState(next, error = "") {
  state.voiceState = next;
  voice.orb.dataset.state = next;
  voice.status.textContent = voiceLabel(next);
  voice.error.textContent = error;
  const accepts = ["listening", "learner_speaking"].includes(next);
  voice.input.disabled = !accepts;
  voice.form.querySelector("button").disabled = !accepts;
  voice.mute.disabled = !state.sessionId || next === "completed";
  voice.end.disabled = !state.sessionId || ["assessing", "completed"].includes(next);
  voice.recover.hidden = next !== "recoverable_error" || !voice.replay.hidden;
  if (accepts && !state.muted) startRecorder();
  else stopRecorder(false);
  if (state.factoryEnabled && state.sessionId) renderConversationFactory();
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
  state.factoryTurns = [];
  state.factoryRecords.clear();
  state.reviewEvents = [];
  state.reviewAttempt = 1;
  state.recoveryAttempts = 0;
  state.reviewSource?.close();
  state.reviewSource = null;
  state.waveform = [];
  state.recordingDuration = 0;
  state.seenEventIds.clear();
  clearTimeout(state.reconnectTimer);
  state.recordingStartedAt = 0;
  state.speakingAt = 0;
  state.silenceAt = 0;
  state.onsetAt = 0;
  voice.messages.replaceChildren();
  voice.messages.scrollTop = 0;
  voice.caption.scrollTop = 0;
  voice.transcript.open = false;
  $("#review-content").scrollTop = 0;
  $("#review-factory").replaceChildren();
  voice.replay.hidden = true;
  voice.recover.hidden = true;
  voice.player.pause();
  voice.player.removeAttribute("src");
  voice.player.load();
  voice.mute.textContent = t("voice.mic");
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
  state.waveform = [];
  state.recordingStartedAt = performance.now();
  const mimeType = ["audio/webm;codecs=opus", "audio/mp4", "audio/webm"].find((type) => MediaRecorder.isTypeSupported(type));
  state.recorder = mimeType ? new MediaRecorder(state.stream, {mimeType}) : new MediaRecorder(state.stream);
  const recorder = state.recorder;
  const chunks = [];
  state.submitRecording = false;
  recorder.ondataavailable = (event) => { if (event.data.size) chunks.push(event.data); };
  recorder.onstop = () => {
    const submit = state.submitRecording;
    state.submitRecording = false;
    state.recordingDuration = Math.max(0, (performance.now() - state.recordingStartedAt) / 1000);
    if (submit && chunks.length) submitAudio(new Blob(chunks, {type: recorder.mimeType}), {
      duration: state.recordingDuration,
      waveform: [...state.waveform],
    });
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
    if (state.speakingAt && state.waveform.length < 240) state.waveform.push(Math.min(1, rms * 12));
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
  renderConversationFactory(data);
  persistSession();
  if (!data.audio) {
    voice.replay.hidden = false;
    setVoiceState("recoverable_error", localizeServerMessage(data.message) || t("error.audioUnavailable"));
    return;
  }
  voice.player.src = data.audio;
  voice.replay.hidden = true;
  setVoiceState("tutor_speaking");
  try { await voice.player.play(); }
  catch { voice.replay.hidden = false; setVoiceState("recoverable_error", t("error.playbackBlocked")); }
}

async function submitAudio(blob, capture) {
  const generation = state.generation;
  const sessionId = state.sessionId;
  const form = new FormData();
  form.append("browser_id", state.browserId);
  form.append("session_id", sessionId);
  form.append("event_id", crypto.randomUUID());
  form.append("audio_duration_seconds", capture.duration.toFixed(3));
  form.append("amplitude_samples", capture.waveform.join(","));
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
  if (!activeLearner()) { notify(t("notice.select")); return; }
  state.generation += 1;
  await releaseAudio();
  resetConversationUi();
  state.scenario = scenarioId;
  const scenario = activeScenario();
  $("#conversation-title").textContent = scenarioText(scenario, "title");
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
    state.sessionId = data.session_id;
    connectSessionEvents();
    await play(data);
  } catch (error) {
    await releaseAudio();
    setVoiceState("idle", error.name === "NotAllowedError" ? t("error.microphoneDenied") : error.message);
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
    if (data.state === "assessing") {
      setVoiceState("assessing");
      await releaseAudio();
      beginProgressiveReview();
    } else if (data.state === "completed") await completeConversation(data.feedback);
    else setVoiceState("listening");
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
  voice.mute.textContent = state.muted ? t("voice.unmute") : t("voice.mic");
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
    if (data.state === "assessing") beginProgressiveReview();
    else await completeConversation(data.feedback);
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

function renderPendingReview(feedback = {transcript_feedback: []}, assessedTurnIds = [], failedTurnIds = []) {
  const content = $("#review-content");
  const scrollTop = content.scrollTop;
  content.replaceChildren();
  const summary = document.createElement("section");
  summary.className = "review-summary";
  summary.innerHTML = `<p class="eyebrow">${t("review.reviewing")}</p><h1>${t("review.reviewing")}</h1><p>${t("review.progressive")}</p><div class="review-stats"><div><strong>${formatNumber(state.messages.filter((item) => item.role === "learner").length)}</strong><span>${t("review.learnerTurns")}</span></div><div><strong>${formatNumber(correctionCount(feedback.transcript_feedback || []))}</strong><span>${t("review.corrections")}</span></div><div><strong>${formatNumber(assessedTurnIds.length)}</strong><span>${t("review.assessed")}</span></div></div><h2>${t("review.transcript")}</h2>`;
  content.append(summary, reviewTranscript(feedback));
  const assessed = new Set(assessedTurnIds);
  const failed = new Set(failedTurnIds);
  content.querySelectorAll("li.learner[data-turn-id]").forEach((item) => {
    const turnId = Number(item.dataset.turnId);
    if (!assessed.has(turnId)) {
      const pending = document.createElement("small");
      pending.className = "assessment-pending";
      pending.textContent = failed.has(turnId) ? t("review.failedFeedback") : t("review.pending");
      item.querySelector(".message-bubble")?.append(pending);
    }
  });
  const recommendations = document.createElement("section");
  recommendations.className = "review-practice";
  const recommendationEvent = state.reviewEvents.filter((item) => item.type === "recommendations_complete" && item.data.attempt === state.reviewAttempt).at(-1)?.data;
  const failedEvent = state.reviewEvents.filter((item) => item.type === "failed" && item.data.attempt === state.reviewAttempt).at(-1)?.data;
  const recommendationPlaceholder = failedEvent
    ? `<article class="factory-card"><p>${t("review.recommendationsFailed")}</p></article>`
    : `<article class="factory-card"><p>${t("review.recommendationsPending")}</p><div class="pending-line"></div><div class="pending-line"></div></article>`;
  recommendations.innerHTML = `<h2>${t("review.practice")}</h2><div class="cards">${recommendationEvent ? recommendationEvent.recommendations.slice(0, 3).map((item) => `<article class="card"><span class="card-icon compass" aria-hidden="true"></span><span><h3>${escapeHtml(lessonText(item, "title"))}</h3><p>${escapeHtml(recommendationExplanation(item))}</p><span class="tag ${item.category}">${categoryLabel(item.category)}</span></span></article>`).join("") : recommendationPlaceholder}</div>`;
  content.append(recommendations);
  $("#review-title").textContent = t("review.title");
  $("#review-subtitle").textContent = t("review.inProgress");
  $("#review-back").disabled = true;
  $("#review-retry").hidden = true;
  $("#conversation").hidden = true;
  $("#review").hidden = false;
  applyFactoryMode();
  content.scrollTop = scrollTop;
}

function beginProgressiveReview() {
  state.recoveryAttempts = 0;
  $("#review-factory").replaceChildren();
  renderPendingReview();
  renderReviewFactory();
  connectSessionEvents();
}

function rememberEvent(event, eventType, data) {
  const eventId = Number(event.lastEventId || 0);
  if (eventId && state.seenEventIds.has(eventId)) return false;
  if (eventId) state.seenEventIds.add(eventId);
  if (data.attempt && data.attempt > state.reviewAttempt) {
    state.reviewAttempt = data.attempt;
  }
  if (data.attempt && data.attempt < state.reviewAttempt) return false;
  state.reviewEvents.push({id: eventId, type: eventType, data});
  return true;
}

function applyConversationStage(data) {
  const key = data.turn_event_id;
  if (!key) return;
  const record = state.factoryRecords.get(key) || {
    id: key,
    turnNumber: data.turn_number || 0,
    modality: data.modality,
    stages: {},
    waveform: [],
    duration: 0,
    factory: {},
    timings: {},
  };
  record.stages[data.stage] = data.status;
  record.modality = data.modality || record.modality;
  record.waveform = data.amplitude_samples || record.waveform;
  record.duration = data.audio_duration_seconds ?? record.duration;
  record.transcript = data.transcript || record.transcript;
  record.factory = data.factory || record.factory;
  record.timings = {...record.timings, ...(data.timings_ms || {})};
  state.factoryRecords.set(key, record);
  renderConversationFactory();
}

function connectSessionEvents() {
  if (!state.sessionId) return;
  state.reviewSource?.close();
  const generation = state.generation;
  const sessionId = state.sessionId;
  const url = `/api/voice/events?browser_id=${encodeURIComponent(state.browserId)}&session_id=${encodeURIComponent(state.sessionId)}`;
  const source = new EventSource(url);
  state.reviewSource = source;
  source.addEventListener("conversation_stage", (event) => {
    if (!sessionEventIsCurrent("conversation_stage", generation, sessionId, state)) return;
    const data = JSON.parse(event.data);
    if (rememberEvent(event, "conversation_stage", data)) applyConversationStage(data);
  });
  const eventTypes = ["review_started", "assessment_batch", "validation_complete", "evidence_complete", "persistence_complete", "profile_complete", "recommendations_complete", "retry_started"];
  eventTypes.forEach((eventType) => source.addEventListener(eventType, (event) => {
    if (!sessionEventIsCurrent(eventType, generation, sessionId, state)) return;
    const data = JSON.parse(event.data);
    if (!rememberEvent(event, eventType, data)) return;
    state.recoveryAttempts = 0;
    if (eventType === "assessment_batch") {
      const coverage = assessmentCoverage(state.reviewEvents, state.reviewAttempt);
      renderPendingReview(
        {transcript_feedback: coverage.transcriptFeedback},
        coverage.assessedTurnIds,
        coverage.failedTurnIds,
      );
    } else if (eventType === "recommendations_complete") {
      const coverage = assessmentCoverage(state.reviewEvents, state.reviewAttempt);
      renderPendingReview(
        {transcript_feedback: coverage.transcriptFeedback},
        coverage.assessedTurnIds,
        coverage.failedTurnIds,
      );
    } else if (eventType === "retry_started") {
      const coverage = assessmentCoverage(state.reviewEvents, state.reviewAttempt);
      renderPendingReview(
        {transcript_feedback: coverage.transcriptFeedback},
        coverage.assessedTurnIds,
        coverage.failedTurnIds,
      );
    }
    renderReviewFactory();
  }));
  source.addEventListener("complete", async (event) => {
    if (!sessionEventIsCurrent("complete", generation, sessionId, state)) return;
    const data = JSON.parse(event.data);
    if (!rememberEvent(event, "complete", data)) return;
    source.close();
    await completeConversation(data.feedback);
    renderReviewFactory();
  });
  source.addEventListener("failed", (event) => {
    if (!sessionEventIsCurrent("failed", generation, sessionId, state)) return;
    const data = JSON.parse(event.data);
    if (!rememberEvent(event, "failed", data)) return;
    source.close();
    const coverage = assessmentCoverage(state.reviewEvents, state.reviewAttempt);
    const assessed = new Set(coverage.assessedTurnIds);
    const terminalFailed = state.messages
      .filter((item) => item.role === "learner" && item.turnId !== null)
      .map((item) => Number(item.turnId))
      .filter((turnId) => !assessed.has(turnId));
    renderPendingReview(
      {transcript_feedback: coverage.transcriptFeedback},
      coverage.assessedTurnIds,
      terminalFailed,
    );
    $("#review-subtitle").textContent = t("review.failed", {message: data.message});
    $("#review-retry").hidden = !data.retryable;
    $("#review-back").disabled = false;
    renderReviewFactory();
  });
  source.onerror = () => {
    if (!sessionIsCurrent(generation, sessionId, state)) return;
    $("#review-subtitle").textContent = t("review.interrupted");
    clearTimeout(state.reconnectTimer);
    state.reconnectTimer = setTimeout(() => recoverSessionStatus(generation, sessionId), 1200);
  };
}

async function recoverSessionStatus(generation, sessionId) {
  if (!sessionIsCurrent(generation, sessionId, state)) return;
  state.recoveryAttempts += 1;
  try {
    const data = await api("/api/voice/status", json("POST", {browser_id: state.browserId, session_id: sessionId}));
    if (!sessionIsCurrent(generation, sessionId, state)) return;
    if (data.state === "completed") await completeConversation(data.feedback);
    else if (data.state === "recoverable_error") {
      $("#review-subtitle").textContent = t("review.paused");
      $("#review-retry").hidden = false;
    } else if (state.recoveryAttempts < 5) connectSessionEvents();
    else {
      state.reviewSource?.close();
      $("#review-subtitle").textContent = t("review.unrecoverable");
      $("#review-retry").hidden = data.finalization_attempt === 0;
      $("#review-back").disabled = false;
    }
  } catch (error) {
    $("#review-subtitle").textContent = t("review.recoveryUnavailable");
    $("#review-back").disabled = false;
    notify(error.message);
  }
}

function renderReviewFactory() {
  if (!state.factoryEnabled) return;
  const body = $("#review-factory .factory-body");
  const scrollTop = body?.scrollTop || 0;
  const expanded = new Set([...document.querySelectorAll("#review-factory details[open]")].map((item) => item.querySelector("summary")?.textContent));
  const currentEvents = state.reviewEvents.filter((item) => !item.data.attempt || item.data.attempt === state.reviewAttempt);
  const types = new Set(currentEvents.map((item) => item.type));
  if (types.has("retry_started")) types.add("review_started");
  const failed = types.has("failed");
  const states = [types.has("review_started") ? "done" : "active", types.has("validation_complete") ? "done" : types.has("assessment_batch") ? "active" : "pending", types.has("validation_complete") ? "done" : "pending", types.has("profile_complete") ? "done" : "pending", types.has("recommendations_complete") ? "done" : "pending"];
  if (failed) states[states.findIndex((item) => item === "active") >= 0 ? states.findIndex((item) => item === "active") : 0] = "failed";
  const latest = (type) => currentEvents.filter((item) => item.type === type).at(-1)?.data;
  const batches = state.reviewEvents.filter(
    (item) => item.type === "assessment_batch" && (item.data.attempt || 1) <= state.reviewAttempt,
  );
  const assessment = batches.length ? `<article class="factory-card"><h3>Linguistic assessment</h3>${batches.map((item) => `<p><strong>${escapeHtml(title(item.data.architecture))}</strong> · ${escapeHtml(title(item.data.provider))} · ${escapeHtml(item.data.model)}</p><p>Turns ${item.data.turn_ids.join(", ")}: ${item.data.failed ? "Failed" : `${item.data.observations.length} validated observations, ${item.data.rejected.length} rejected`} · ${item.data.duration_ms.toFixed(0)} ms · ${item.data.prompt_tokens || 0} input / ${item.data.generated_tokens || 0} output tokens</p>`).join("")}<details><summary>Model inputs, outputs, and exclusions</summary><pre>${escapeHtml(JSON.stringify(batches.map((item) => ({provider: item.data.provider, model: item.data.model, attempts: item.data.attempts, model_input: item.data.model_input, structured_output: item.data.structured_output, rejected: item.data.rejected})), null, 2))}</pre></details></article>` : "";
  const evidence = latest("evidence_complete");
  const validation = evidence ? `<article class="factory-card"><h3>Evidence validation</h3><p>${evidence.mastery_events.length} independent mastery events from ${evidence.decisions.length} evidence decisions.</p><details><summary>Evidence decisions</summary><pre>${escapeHtml(JSON.stringify(evidence, null, 2))}</pre></details></article>` : "";
  const profile = latest("profile_complete");
  const profileCard = profile ? `<article class="factory-card"><h3>Learner profile update</h3>${profile.skills.map((skill) => `<p><strong>${escapeHtml(skill.name)}</strong>: ${skill.previous_mastery === null ? "insufficient" : `${Math.round(skill.previous_mastery * 100)}%`} to ${skill.updated_mastery === null ? "insufficient" : `${Math.round(skill.updated_mastery * 100)}%`} · evidence ${skill.previous_evidence} to ${skill.updated_evidence}</p><div class="bar"><span style="width:${skill.updated_mastery === null ? 8 : Math.round(skill.updated_mastery * 100)}%"></span></div>`).join("") || "<p>No mastery estimate changed.</p>"}<details><summary>Scoring calculations</summary><pre>${escapeHtml(JSON.stringify(profile, null, 2))}</pre></details></article>` : "";
  const recommendations = latest("recommendations_complete");
  const recommendationCard = recommendations ? `<article class="factory-card"><h3>Recommendation ranking</h3>${recommendations.recommendations.map((item, index) => `<p><strong>${index + 1}. ${escapeHtml(item.title)}</strong> · score ${item.score.toFixed(3)}<br>${escapeHtml(item.explanation)}</p>`).join("")}<details><summary>Ranking factors</summary><pre>${escapeHtml(JSON.stringify(recommendations, null, 2))}</pre></details></article>` : "";
  const persistence = latest("persistence_complete");
  const persistenceCard = persistence ? `<article class="factory-card"><h3>Persistence</h3><p>${persistence.inserted ? "Session and evidence committed." : "Existing session retained without duplicate writes."}</p><details><summary>Persistence timings</summary><pre>${escapeHtml(JSON.stringify(persistence, null, 2))}</pre></details></article>` : "";
  const cards = assessment + validation + profileCard + recommendationCard + persistenceCard;
  $("#review-factory").innerHTML = `<div class="factory-header"><div class="factory-heading"><h2>AI Factory</h2><span>Assessment pipeline</span></div>${factoryStepper(["Transcript", "Assess", "Validate", "Profile", "Recommend"], states)}<div class="factory-status"><span>${failed ? "Finalization failed" : types.has("complete") ? "Complete" : "Processing"}</span><span>${currentEvents.length} events</span></div></div><div class="factory-body">${cards || `<article class="factory-card"><h3>Session transcript</h3><p>Collecting transcript.</p><div class="pending-line"></div></article>`}</div>`;
  $("#review-factory").querySelectorAll("details").forEach((item) => {
    if (expanded.has(item.querySelector("summary")?.textContent)) item.open = true;
  });
  $("#review-factory .factory-body").scrollTop = scrollTop;
}

async function completeConversation(feedback) {
  if (!feedback || state.voiceState === "completed") return;
  state.completionStarted = true;
  setVoiceState("completed");
  await releaseAudio();
  try { await refreshDashboard(); }
  catch (error) { notify(`Review complete. Dashboard refresh failed: ${error.message}`); }
  const uniqueCorrections = correctionCount(feedback.transcript_feedback);
  const assessed = feedback.assessed_turn_ids?.length || 0;
  const coverage = feedback.turns ? Math.round((assessed / feedback.turns) * 100) : 0;
  const content = $("#review-content");
  content.replaceChildren();
  const summary = document.createElement("section");
  summary.className = "review-summary";
  summary.innerHTML = `<p class="eyebrow">${t("review.complete")}</p><h1>${t("review.nice")}</h1><div class="review-stats">
    <div><strong>${formatNumber(feedback.turns)}</strong><span>${t("review.learnerTurns")}</span></div><div><strong>${formatNumber(uniqueCorrections)}</strong><span>${t("review.unique")}</span></div>
    <div><strong>${formatNumber(coverage)}%</strong><span>${t("review.coverage")}</span></div></div><h2>${t("review.transcript")}</h2>`;
  content.append(summary, reviewTranscript(feedback));
  const practice = document.createElement("section");
  practice.className = "review-practice";
  practice.innerHTML = `<h2>${t("review.practice")}</h2><div class="cards">${(state.dashboard?.recommendations || []).slice(0, 3).map(recommendationCard).join("") || emptyState()}</div>`;
  content.append(practice);
  $("#review-subtitle").textContent = feedback.assessment_complete ? t("review.assessmentComplete") : t("review.partial");
  $("#review-title").textContent = t("review.complete");
  $("#review-back").disabled = false;
  $("#review-retry").hidden = true;
  $("#conversation").hidden = true;
  $("#review").hidden = false;
  content.scrollTop = 0;
  state.sessionId = null;
  persistSession();
}

$("#review-retry").addEventListener("click", async () => {
  try {
    await api("/api/voice/finalize-retry", json("POST", {browser_id: state.browserId, session_id: state.sessionId}));
    $("#review-retry").hidden = true;
    $("#review-back").disabled = true;
    $("#review-subtitle").textContent = t("review.retrying");
    connectSessionEvents();
  } catch (error) { notify(error.message); }
});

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
  $("#conversation-title").textContent = scenarioText(scenario, "title");
  $("#conversation-subtitle").textContent = `${activeLearner().level} · ${t("voice.restored")}`;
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
    else if (data.state === "assessing") {
      await releaseAudio();
      beginProgressiveReview();
    }
    else {
      await setupAudio();
      if (data.state === "recoverable_error" && data.finalization_attempt > 0) {
        await releaseAudio();
        renderPendingReview();
        $("#review-subtitle").textContent = t("review.paused");
        $("#review-retry").hidden = false;
        connectSessionEvents();
      }
      else if (data.state === "recoverable_error") setVoiceState("recoverable_error", t("voice.restoreError"));
      else if (data.state === "tutor_speaking") setVoiceState("recoverable_error", t("error.restoredPlayback"));
      else if (data.state === "processing") setVoiceState("recoverable_error", t("error.stillFinishing"));
      else setVoiceState("listening");
    }
  } catch {
    await releaseAudio();
    resetConversationUi();
    $("#conversation").hidden = true;
    notify(t("notice.expired"));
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
