"""Local voice-first Gradio learner interface."""

from __future__ import annotations

import json
import os
from collections.abc import Sequence

from lingua.app import ApplicationController, BrowserState
from lingua.config import Settings
from lingua.models import LearningGoal
from lingua.observability import configure_logging
from lingua.voice import VoiceSessionManager
from lingua.voice_server import install_voice_routes

CSS = """
:root {--ink:#17324d;--blue:#316bff;--paper:#f5f8fc;}
.gradio-container {background:var(--paper)!important;color:var(--ink)}
.hero {padding:1.25rem 1.5rem;border-radius:20px;background:linear-gradient(135deg,#123653,#24577c);color:white}
.scenario-panel,.voice-stage {background:white;border:1px solid #dce6ef;border-radius:20px;padding:1.25rem;box-shadow:0 12px 32px #244a7010}
.voice-stage {text-align:center;min-height:470px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:1rem}
.voice-orb {width:150px;height:150px;border-radius:50%;background:radial-gradient(circle at 35% 30%,#8ce9dc,#316bff 65%,#173d7a);box-shadow:0 0 0 14px #316bff12;transition:.25s ease}
.voice-stage[data-state=listening] .voice-orb {animation:breathe 2.2s ease-in-out infinite}
.voice-stage[data-state=learner_speaking] .voice-orb {animation:pulse .65s ease-in-out infinite;background:radial-gradient(circle at 35% 30%,#b4f5d2,#22a978 65%,#0e694b)}
.voice-stage[data-state=processing] .voice-orb,.voice-stage[data-state=assessing] .voice-orb {animation:spin 1.7s linear infinite}
.voice-stage[data-state=tutor_speaking] .voice-orb {animation:pulse 1s ease-in-out infinite}
.voice-stage[data-muted=true] .voice-orb {filter:grayscale(1);opacity:.55;animation:none}
.voice-status {font-size:1.2rem;font-weight:700}.voice-caption {max-width:680px;font-size:1.05rem;min-height:3.4rem}
.voice-controls {display:flex;gap:.65rem;flex-wrap:wrap;justify-content:center}.voice-controls button {border:0;border-radius:999px;padding:.8rem 1.15rem;font-weight:700;cursor:pointer}
.primary-action {background:var(--blue);color:white}.secondary-action {background:#e9f0f7;color:var(--ink)}.danger-action {background:#ffe9e9;color:#a52f2f}
.voice-error {color:#a52f2f;min-height:1.4rem}.voice-transcript {width:min(720px,100%);text-align:left}.voice-transcript ol {max-height:230px;overflow:auto;padding-left:1.5rem}.voice-transcript li {margin:.55rem 0}.voice-transcript .tutor {color:#24577c}.voice-transcript .learner {color:#176b56}
.transcript-error {background:#ffe4e4;color:#7f1d1d;border-bottom:2px solid #b42318;border-radius:3px;padding:0 .1rem}.transcript-fix {background:#dcfce7;color:#14532d;border-bottom:2px solid #15803d;border-radius:3px;padding:0 .1rem}.assessment-feedback {margin:.4rem 0 .8rem;padding:.65rem .75rem;border-left:3px solid #8ca2b8;background:#f4f7fa;color:#263f57;border-radius:0 8px 8px 0}.assessment-feedback p {margin:.25rem 0}.assessment-feedback .feedback-label {font-weight:700}.assessment-feedback .mapping {font-size:.92rem}.assessment-note {font-size:.88rem;color:#52677c;margin:.25rem 0 .7rem}
.text-fallback {display:flex;width:min(680px,100%);gap:.5rem}.text-fallback input {flex:1;border:1px solid #c9d8e6;border-radius:12px;padding:.7rem}.text-fallback button {border:0;border-radius:12px;padding:.7rem 1rem;background:#e9f0f7;font-weight:700}.hidden-transport {display:none!important}
@keyframes breathe {50%{transform:scale(1.06);box-shadow:0 0 0 25px #316bff0c}}@keyframes pulse {50%{transform:scale(1.09)}}@keyframes spin {50%{transform:rotate(180deg) scale(.9)}100%{transform:rotate(360deg)}}
@media(max-width:700px){.voice-orb{width:120px;height:120px}.voice-stage{min-height:420px}.hero{border-radius:14px}}
"""

VOICE_HTML = """
<section id="voice-stage" class="voice-stage" data-state="idle" data-muted="false">
  <div class="voice-orb" aria-hidden="true"></div>
  <div id="voice-status" class="voice-status" aria-live="polite">Ready to begin</div>
  <div id="voice-caption" class="voice-caption">Choose a scenario, then start once.</div>
  <div id="voice-error" class="voice-error" role="alert"></div>
  <div class="voice-controls">
    <button id="voice-start" class="primary-action">Start Conversation</button>
    <button id="voice-mute" class="secondary-action" disabled>Mute</button>
    <button id="voice-replay" class="secondary-action" hidden>Play Tutor Audio</button>
    <button id="voice-recover" class="secondary-action" hidden>Continue Listening</button>
    <button id="voice-end" class="danger-action" disabled>End Conversation</button>
  </div>
  <details class="voice-transcript"><summary>Transcript and captions</summary><ol id="voice-messages"></ol></details>
  <div class="text-fallback"><input id="voice-text" placeholder="Text fallback" disabled><button id="voice-send" disabled>Send</button></div>
  <audio id="voice-player" preload="auto"></audio>
</section>
"""

VOICE_JS = r"""
() => {
    const q = (s) => document.querySelector(s);
    const wait = setInterval(() => {
        if (!q('#voice-start') || q('#voice-start').dataset.bound) return;
        clearInterval(wait);
        const stage = q('#voice-stage'),
            status = q('#voice-status'),
            caption = q('#voice-caption'),
            error = q('#voice-error');
        const start = q('#voice-start'),
            mute = q('#voice-mute'),
            replay = q('#voice-replay'),
            recover = q('#voice-recover'),
            end = q('#voice-end');
        const player = q('#voice-player'),
            messages = q('#voice-messages'),
            transcriptDetails = q('.voice-transcript'),
            text = q('#voice-text'),
            send = q('#voice-send');
        start.dataset.bound = '1';
        let stream = null,
            context = null,
            analyser = null,
            recorder = null,
            raf = null,
            sessionId = null;
        let interaction = 'idle',
            speaking = false,
            speechAt = 0,
            silenceAt = 0,
            onsetAt = 0,
            chunks = [],
            pre = [],
            firstChunk = null,
            lastAudio = null,
            muted = false;
        let sessionGeneration = 0;
        const labels = {
            idle: 'Ready to begin',
            connecting: 'Connecting microphone…',
            tutor_speaking: 'Tutor speaking',
            listening: 'Listening',
            learner_speaking: 'You are speaking',
            processing: 'Preparing tutor response…',
            assessing: 'Preparing feedback…',
            completed: 'Conversation complete',
            recoverable_error: 'Needs attention'
        };
        const value = (id) => {
            const root = q(id);
            const input = root && root.querySelector('input,textarea');
            return input ? input.value: ''
        };
        const setState = (next, msg = '') => {
            start.disabled = !['idle', 'completed'].includes(next);
            interaction = next;
            stage.dataset.state = next;
            status.textContent = labels[next] || next;
            error.textContent = msg;
            text.disabled =
                !sessionId ||
                !['listening', 'learner_speaking'].includes(next);

            send.disabled = text.disabled;
            mute.disabled = !sessionId || next === 'completed';
            end.disabled =
                !sessionId ||
                ['assessing', 'completed'].includes(next);
            recover.hidden = next !== 'recoverable_error' || replay.hidden === false;
            if (['listening', 'learner_speaking'].includes(next) && !muted) startRecorder();
            else stopRecorder(false)
        };
        const add = (role, content, turnId = null) => {
            if (!content) return;
            const li = document.createElement('li');
            li.className = role;
            if (role === 'learner' && turnId !== null) {
                li.dataset.turnId = String(turnId);
                li.dataset.originalText = content;
            }
            li.textContent = (role === 'tutor' ? 'Tutor: ': 'You: ') + content;
            messages.appendChild(li);
            li.scrollIntoView({
                block: 'nearest'
            });
            if (role === 'tutor') caption.textContent = content
        };
        const api = async (path, options = {}) => {
            const response = await fetch(path, options);
            let data = {};
            try {
                data = await response.json()
            } catch {}
            if (!response.ok) throw new Error(data.detail || 'Local voice request failed.');
            return data
        };
        const json = (body) => ({
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify(body)
        });
        const browser = () => value('#voice-browser-id'),
            scenario = () => value('#voice-scenario-id'),
            level = () => value('#voice-level') || 'A1';
        const config = () => JSON.parse(value('#voice-config') || '{}');
        const silenceLimit = () => ({
            A1: config().a1,
            A2: config().a2,
            B1: config().b1
        }[level()] || 1400);
        const appendMarkedText = (parent, textValue, spans, startKey, endKey, className) => {
            const characters = Array.from(textValue);
            let cursor = 0;
            for (const span of spans) {
                const begin = span[startKey], finish = span[endKey];
                if (!Number.isInteger(begin) || !Number.isInteger(finish) || begin < cursor || finish > characters.length || begin >= finish) {
                    throw new Error('Invalid transcript correction span.');
                }
                parent.appendChild(document.createTextNode(characters.slice(cursor, begin).join('')));
                const mark = document.createElement('mark');
                mark.className = className;
                mark.textContent = characters.slice(begin, finish).join('');
                parent.appendChild(mark);
                cursor = finish;
            }
            parent.appendChild(document.createTextNode(characters.slice(cursor).join('')));
        };
        const annotateTranscript = (feedback) => {
            messages.querySelectorAll('.assessment-feedback,.assessment-note').forEach(node => node.remove());
            const correctionsByTurn = new Map((feedback.transcript_feedback || []).map(item => [String(item.turn_id), item]));
            const assessed = new Set((feedback.assessed_turn_ids || []).map(String));
            const unassessed = new Set((feedback.unassessed_turn_ids || []).map(String));
            for (const entry of messages.querySelectorAll('li.learner[data-turn-id]')) {
                const turnId = entry.dataset.turnId;
                const original = entry.dataset.originalText || '';
                const item = correctionsByTurn.get(turnId);
                entry.replaceChildren(document.createTextNode('You: '));
                if (item) {
                    const valid = item.corrections.every(correction => Array.from(original).slice(correction.start, correction.end).join('') === correction.evidence);
                    if (!valid || item.original_response !== original) throw new Error('Transcript evidence no longer matches learner response.');
                    appendMarkedText(entry, original, item.corrections, 'start', 'end', 'transcript-error');
                    const box = document.createElement('div');
                    box.className = 'assessment-feedback';
                    if (item.suggested_response) {
                        const label = document.createElement('p');
                        label.className = 'feedback-label';
                        label.textContent = 'Suggested correction:';
                        const corrected = document.createElement('p');
                        appendMarkedText(corrected, item.suggested_response, item.corrections, 'replacement_start', 'replacement_end', 'transcript-fix');
                        box.append(label, corrected);
                    } else {
                        const note = document.createElement('p');
                        note.textContent = 'Corrections overlap. Review each suggestion separately.';
                        box.appendChild(note);
                    }
                    for (const correction of item.corrections) {
                        const mapping = document.createElement('p');
                        mapping.className = 'mapping';
                        mapping.textContent = `${correction.skill_name}: ${correction.evidence} → ${correction.correction}`;
                        box.appendChild(mapping);
                    }
                    if (item.input_modality === 'voice') {
                        const voiceNote = document.createElement('p');
                        voiceNote.className = 'assessment-note';
                        voiceNote.textContent = 'Corrections apply to recognized transcript, not pronunciation.';
                        box.appendChild(voiceNote);
                    }
                    entry.insertAdjacentElement('afterend', box);
                } else {
                    entry.appendChild(document.createTextNode(original));
                    const note = document.createElement('div');
                    note.className = 'assessment-note';
                    if (unassessed.has(turnId)) note.textContent = 'Not assessed because this assessment batch did not complete.';
                    else if (assessed.has(turnId)) note.textContent = 'No errors identified in this assessment.';
                    if (note.textContent) entry.insertAdjacentElement('afterend', note);
                }
            }
            transcriptDetails.open = true;
        };
        const showFeedback = (f) => {
            if (!f) return;
            const correctionCount = (f.transcript_feedback || []).reduce((total, item) => total + item.corrections.length, 0);
            const coverage = f.assessment_complete ? '' : ` Assessment incomplete: ${f.unassessed_turn_ids.length} turn(s) not assessed.`;
            caption.textContent = `${f.turns} turns complete. ${correctionCount} confirmed correction(s).${coverage} Next: ${f.lessons.join(', ')||'continue practice'}.`;
            try {
                annotateTranscript(f);
            } catch {
                error.textContent = 'Conversation completed, but transcript annotations could not be displayed.';
                transcriptDetails.open = true;
            }
        };
        const play = async (data) => {
            sessionId = data.session_id || sessionId;
            if (data.transcript) add('learner', data.transcript, data.learner_turn_id);
            if (data.tutor_text) add('tutor', data.tutor_text);
            lastAudio = data.audio || null;
            if (!data.audio) {
                replay.hidden = false;
                setState('recoverable_error', data.message || 'Tutor audio unavailable.');
                return
            }
            lastAudio = data.audio;
            replay.hidden = true;
            player.src = data.audio;
            setState('tutor_speaking');
            try {
                await player.play()
            } catch {
                replay.hidden = false;
                setState('recoverable_error', 'Playback was blocked. Press Play Tutor Audio.')
            }
        };
        player.onended = async () => {
            if (!sessionId || interaction !== 'tutor_speaking') {
                return;
            }

            const currentGeneration = sessionGeneration;
            const currentSession = sessionId;

            setState('processing');

            try {
                const data = await api(
                    '/api/voice/playback-complete',
                    json({
                        browser_id: browser(),
                        session_id: currentSession
                    })
                );

                // Ignore responses from an invalidated conversation.
                if (
                    currentGeneration !== sessionGeneration ||
                    currentSession !== sessionId
                ) {
                    return;
                }

                if (data.state === 'completed') {
                    await releaseMicrophone();

                    setState('completed');
                    showFeedback(data.feedback);
                } else {
                    setState('listening');
                }
            } catch (e) {
                if (
                    currentGeneration !== sessionGeneration ||
                    currentSession !== sessionId
                ) {
                    return;
                }
                setState('recoverable_error', e.message);
            }
        };
        const setupAudio = async () => {
            stream = await navigator.mediaDevices.getUserMedia({
                audio: {
                    echoCancellation: true,
                    noiseSuppression: true,
                    autoGainControl: true
                },
                video: false
            });
            context = new AudioContext();
            const source = context.createMediaStreamSource(stream);
            analyser = context.createAnalyser();
            analyser.fftSize = 1024;
            source.connect(analyser);
            listenLevels()
        };
        let shouldSubmitRecording = false;
        const startRecorder = () => {
            if (!stream || muted || (recorder && recorder.state !== 'inactive')) {
                return;
            }
            chunks = [];
            speaking = false;
            shouldSubmitRecording = false;
            speechAt = 0;
            silenceAt = 0;
            onsetAt = 0;
            const preferredTypes = ['audio/webm;codecs=opus', 'audio/mp4', 'audio/webm'];
            const supportedType = preferredTypes.find(type => MediaRecorder.isTypeSupported(type));
            recorder = supportedType ? new MediaRecorder(stream, {
                mimeType: supportedType
            }): new MediaRecorder(stream);
            ;
            const currentRecorder = recorder;
            const recordingChunks = [];
            currentRecorder.ondataavailable = (event) => {
                if (event.data.size > 0) {
                    recordingChunks.push(event.data);
                }
            };
            currentRecorder.onstop = () => {
                const submit = shouldSubmitRecording;
                shouldSubmitRecording = false;
                speaking = false;
                if (!submit || recordingChunks.length === 0) {
                    return;
                }
                const blob = new Blob(recordingChunks, {
                    type: currentRecorder.mimeType
                });
                submitAudio(blob);
            };
            currentRecorder.start(100);
        };
        const stopRecorder = (submit = false) => {
            if (!recorder || recorder.state === 'inactive') {
                return;
            }
            shouldSubmitRecording = submit;
            if (!submit) {
                speaking = false;
            }
            recorder.stop();
        };
        const releaseMicrophone = async () => {
            stopRecorder(false);
            if (raf !== null) {
                cancelAnimationFrame(raf);
                raf = null;
            }
            if (stream) {
                stream.getTracks().forEach(track => track.stop());
                stream = null;
            }
            if (context) {
                await context.close();
                context = null;
            }
            analyser = null;
            recorder = null;
            speaking = false;
            speechAt = 0;
            silenceAt = 0;
            onsetAt = 0;
            chunks = [];
            pre = [];
            firstChunk = null;
        };
        const listenLevels = () => {
            const samples = new Uint8Array(analyser.fftSize);
            const tick = () => {
                raf = requestAnimationFrame(tick);
                if (!['listening', 'learner_speaking'].includes(interaction) || muted) return;
                analyser.getByteTimeDomainData(samples);
                let sum = 0;
                for (const x of samples) {
                    const n = (x - 128) / 128;
                    sum += n * n
                }
                const rms = Math.sqrt(sum / samples.length),
                    now = performance.now();
                if (!speaking) {
                    if (rms > .025) {
                        if (!onsetAt) onsetAt = now;
                        if (now - onsetAt > 120) {
                            speaking = true;
                            speechAt = now;
                            silenceAt = 0;
                            chunks = [];
                            setState('learner_speaking')
                        }
                    } else onsetAt = 0
                } else {
                    if (rms > .018) silenceAt = 0;
                    else if (!silenceAt) silenceAt = now;
                    const speechMs = now - speechAt;
                    if (speechMs >= config().maximum || (silenceAt && now - silenceAt >= silenceLimit())) {
                        if (speechMs < config().minimum) {
                            speaking = false;
                            setState('listening')
                        } else {
                            stopRecorder(true);
                            setState('processing')
                        }
                    }
                }
            };
            tick()
        };
        const submitAudio = async (blob) => {
            const currentGeneration = sessionGeneration;
            const currentSession = sessionId;
            const form = new FormData();
            form.append('browser_id', browser());
            form.append('session_id', sessionId);
            form.append('event_id', crypto.randomUUID());
            const mimeType = blob.type || '';
            const extension = mimeType.includes('mp4') ? 'mp4': mimeType.includes('ogg') ? 'ogg': mimeType.includes('wav') ? 'wav': 'webm';
            form.append('audio', blob, `learner.${extension}`);
            try {
                const data = await api('/api/voice/turn', {
                    method: 'POST',
                    body: form
                });
                if (currentGeneration !== sessionGeneration || currentSession !== sessionId || interaction === 'assessing' || interaction === 'completed') {
                    return;
                }
                await play(data);
            } catch (e) {
                if (currentGeneration !== sessionGeneration || currentSession !== sessionId) {
                    return;
                }
                setState('recoverable_error', e.message)
            }
        };
        start.onclick = async () => {
            if (!browser()) {
                setState('idle', 'Select or create a learner first.');
                return;
            }
            sessionGeneration += 1;
            // Reset state inherited from the previous conversation.
            sessionId = null;
            lastAudio = null;
            muted = false;

            speaking = false;
            speechAt = 0;
            silenceAt = 0;
            onsetAt = 0;

            chunks = [];
            pre = [];
            firstChunk = null;

            stage.dataset.muted = 'false';
            mute.textContent = 'Mute';

            replay.hidden = true;
            recover.hidden = true;

            player.pause();
            player.removeAttribute('src');
            player.load();

            start.disabled = true;
            messages.replaceChildren();
            transcriptDetails.open = false;
            caption.textContent = 'Requesting microphone access…';
            setState('connecting');
            try {
                if (!stream) await setupAudio();
                await play(await api('/api/voice/start', json({
                    browser_id: browser(),
                    scenario_id: scenario()
                })));
                mute.disabled = false;
                end.disabled = false
            } catch (e) {
                await releaseMicrophone();
                setState('idle', e.message);
            }
        };
        replay.onclick = async () => {
            try {
                if (lastAudio) {
                    player.src = lastAudio;
                    replay.hidden = true;
                    setState('tutor_speaking');
                    await player.play()
                } else await play(await api('/api/voice/retry-audio', json({
                    browser_id: browser(),
                    session_id: sessionId
                })))
            } catch (e) {
                setState('recoverable_error', e.message)
            }
        };
        mute.onclick = async () => {
            muted = !muted;
            if (stream) {
                stream.getAudioTracks().forEach(track => {
                    track.enabled = !muted;
                });
            }
            stage.dataset.muted = String(muted);
            mute.textContent = muted ? 'Unmute': 'Mute';
            if (muted) {
                stopRecorder(false);
                speaking = false;
                speechAt = 0;
                silenceAt = 0;
                onsetAt = 0;
                chunks = [];
                pre = [];
                firstChunk = null;
            }
            try {
                await api('/api/voice/mute', json({
                    browser_id: browser(),
                    session_id: sessionId,
                    muted
                }));
                if (!muted && ['listening', 'learner_speaking'].includes(interaction)) {
                    setState('listening');
                }
            } catch (e) {
                error.textContent = e.message;
            }
        };
        const sendText = async () => {
            const content = text.value.trim();
            if (
                !content ||
                !sessionId ||
                !['listening', 'learner_speaking'].includes(interaction)
            ) {
                return;
            }
            const currentGeneration = sessionGeneration;
            const currentSession = sessionId;
            setState('processing');
            text.value = '';
            try {
                const data = await api('/api/voice/text', json({
                    browser_id: browser(),
                    session_id: currentSession,
                    event_id: crypto.randomUUID(),
                    text: content
                }));
                if (currentGeneration !== sessionGeneration || currentSession !== sessionId || interaction === 'assessing' || interaction === 'completed') {
                    return;
                }
                await play(data);
            } catch (e) {
                if (currentGeneration !== sessionGeneration || currentSession !== sessionId) {
                    return;
                }
                setState('recoverable_error', e.message)
            }
        };
        send.onclick = sendText;
        text.onkeydown = (e) => {
            if (e.key === 'Enter') sendText()
        };
        recover.onclick = async () => {
            try {
                await api('/api/voice/recover', json({
                    browser_id: browser(),
                    session_id: sessionId
                }));
                recover.hidden = true;
                setState('listening')
            } catch (e) {
                setState('recoverable_error', e.message)
            }
        };
        end.onclick = async () => {
            if (
                !sessionId ||
                interaction === 'completed' ||
                interaction === 'assessing'
            ) {
                return;
            }

            const currentSession = sessionId;

            // Invalidate pending conversation responses.
            sessionGeneration += 1;

            const currentGeneration = sessionGeneration;

            player.pause();
            setState('assessing');

            try {
                await releaseMicrophone();

                const data = await api(
                    '/api/voice/end',
                    json({
                        browser_id: browser(),
                        session_id: currentSession
                    })
                );

                if (
                    currentGeneration !== sessionGeneration ||
                    currentSession !== sessionId
                ) {
                    return;
                }

                setState('completed');
                showFeedback(data.feedback);

            } catch (e) {
                if (currentGeneration !== sessionGeneration) {
                    return;
                }

                setState('recoverable_error', e.message);
            }
        };
        window.addEventListener('beforeunload', () => {
            if (stream) stream.getTracks().forEach(t => t.stop());
            if (context) context.close();
            cancelAnimationFrame(raf)
        });
    }, 100)
}
"""


def build_app(controller: ApplicationController | None = None):
    """Build learner interface without launching public server."""
    try:
        import gradio as gr
    except ImportError as error:
        raise RuntimeError("Gradio is not installed. Install Phase 3 voice extras.") from error
    app_controller = controller or ApplicationController()
    scenarios = list(_scenario_catalog(app_controller).values())
    scenario_choices = [(item.title, item.scenario_id) for item in scenarios]
    goal_choices = [goal.value for goal in LearningGoal]
    initial_profiles = app_controller.list_learners()
    initial_choices = [
        (
            f"{item.display_name} ({item.level.value})",
            item.learner_id,
        )
        for item in initial_profiles
    ]
    if app_controller.settings.conversation_provider == "groq":
        privacy_notice = (
            "**Privacy:** Conversation text, proficiency guidance, and compact skill priorities "
            "are sent to Groq. Microphone audio, assessment, speech synthesis, and learner "
            "records stay local. Raw recordings are not retained."
        )
    else:
        privacy_notice = (
            "Microphone audio, conversation inference, assessment, speech synthesis, and learner "
            "records stay local. Raw recordings are not retained."
        )
    with gr.Blocks(title="Lingua", analytics_enabled=False, delete_cache=(3600, 3600)) as demo:
        browser_state = gr.State(
            value=lambda: BrowserState(), delete_callback=app_controller.close_state
        )
        browser_id = gr.Textbox(elem_id="voice-browser-id", elem_classes="hidden-transport")
        scenario_id = gr.Textbox(
            value=scenario_choices[0][1],
            elem_id="voice-scenario-id",
            elem_classes="hidden-transport",
        )
        level_transport = gr.Textbox(
            value="A1", elem_id="voice-level", elem_classes="hidden-transport"
        )
        gr.Textbox(
            value=json.dumps(
                {
                    "a1": app_controller.settings.voice_a1_end_silence_seconds * 1000,
                    "a2": app_controller.settings.voice_a2_end_silence_seconds * 1000,
                    "b1": app_controller.settings.voice_b1_end_silence_seconds * 1000,
                    "preroll": app_controller.settings.voice_preroll_seconds * 1000,
                    "minimum": app_controller.settings.audio_minimum_seconds * 1000,
                    "maximum": app_controller.settings.audio_maximum_seconds * 1000,
                }
            ),
            elem_id="voice-config",
            elem_classes="hidden-transport",
        )
        gr.Markdown("# Lingua\nNatural adaptive English conversation.", elem_classes="hero")
        active_learner = gr.Markdown("**Active learner:** Select or create a profile.")
        with gr.Tabs():
            with gr.Tab("Learn"):
                with gr.Row():
                    with gr.Column(scale=1, elem_classes="scenario-panel"):
                        gr.Markdown("## Choose a conversation")
                        scenario = gr.Radio(
                            scenario_choices, value=scenario_choices[0][1], label="Scenario"
                        )
                        scenario_details = gr.Markdown(_scenario_text(scenarios[0]))
                        gr.Markdown(
                            "Microphone activates only after **Start Conversation**.\n\n"
                            + privacy_notice
                        )
                    with gr.Column(scale=2):
                        gr.HTML(VOICE_HTML)
            with gr.Tab("Progress") as progress_tab:
                progress_summary = gr.Markdown("Select a learner to view progress.")
                skill_table = gr.Dataframe(
                    headers=[
                        "Skill",
                        "Learning signal",
                        "Mastery",
                        "Correct",
                        "Incorrect",
                        "Assisted",
                        "Practice need",
                        "Last practice",
                    ],
                    interactive=False,
                    label="Skill profile",
                )
                history_table = gr.Dataframe(
                    headers=["Date", "Scenario", "Level", "Turns", "Assessed", "Termination"],
                    interactive=False,
                    label="Recent conversations",
                )
            with gr.Tab("Recommended Lessons") as lessons_tab:
                lesson_cards = gr.Markdown("Select a learner to view recommendations.")
                gr.Markdown(
                    "_Recommendations contain lesson metadata only; lesson execution remains outside scope._"
                )
            with gr.Tab("Profile"):
                refresh_profiles = gr.Button("Refresh learner list")
                learner_select = gr.Dropdown(
                    label="Existing learners",
                    choices=initial_choices,
                    value=initial_choices[0][1] if initial_choices else None,
                    type="value",
                    interactive=True,
                    allow_custom_value=False,
                )
                select_button = gr.Button("Select learner", variant="primary")
                with gr.Row():
                    display_name = gr.Textbox(label="Display name")
                    language = gr.Textbox(label="Primary language")
                    level = gr.Dropdown(["A1", "A2", "B1"], value="A1", label="Instructional level")
                with gr.Row():
                    primary_goal = gr.Dropdown(goal_choices, label="Primary learning goal")
                    secondary_goals = gr.Dropdown(
                        goal_choices, multiselect=True, label="Optional secondary goals"
                    )
                with gr.Row():
                    create = gr.Button("Create new learner", variant="primary")
                    save = gr.Button("Save selected profile")
                profile_status = gr.Markdown(
                    "Profiles stay on this device. Levels guide instruction; they are not certified CEFR results."
                )

        def refresh_profile_choices():
            profiles = app_controller.list_learners()
            choices = [
                (f"{item.display_name} ({item.level.value})", item.learner_id) for item in profiles
            ]
            return gr.update(choices=choices, value=choices[0][1] if choices else None)

        def choose_learner(
            state: BrowserState,
            learner_id: str | None,
        ):
            if not learner_id:
                raise gr.Error("Please select an existing learner or create a new profile.")

            try:
                learner = app_controller.select_learner(
                    state,
                    learner_id,
                )
            except KeyError as error:
                raise gr.Error(
                    "This learner is no longer available. Refresh the learner list and try again."
                ) from error
            except ValueError as error:
                raise gr.Error(str(error)) from error
            return (
                state,
                _active_text(learner),
                learner.display_name,
                learner.primary_language,
                learner.level.value,
                learner.primary_goal.value if learner.primary_goal else None,
                [goal.value for goal in learner.secondary_goals],
                f"Selected **{learner.display_name}**.",
                state.browser_id,
                learner.level.value,
            )

        def create_profile(
            state: BrowserState,
            name: str,
            language_name: str,
            learner_level: str,
            goal: str | None,
            other_goals: list[str],
        ):
            learner = app_controller.create_learner(
                state, name, language_name, learner_level, goal, other_goals
            )
            return (
                state,
                _active_text(learner),
                f"Created **{learner.display_name}**.",
                refresh_profile_choices(),
                state.browser_id,
                learner.level.value,
            )

        def save_profile(
            state: BrowserState,
            name: str,
            language_name: str,
            learner_level: str,
            goal: str | None,
            other_goals: list[str],
        ):
            learner = app_controller.update_learner(
                state, name, language_name, learner_level, goal, other_goals
            )
            return (
                state,
                _active_text(learner),
                f"Saved **{learner.display_name}**.",
                learner.level.value,
            )

        def dashboard(state: BrowserState):
            try:
                data = app_controller.dashboard(state)
            except ValueError:
                return "Select a learner to view progress.", [], []
            return _progress_text(data), _skill_rows(data), _history_rows(data)

        def recommendations(state: BrowserState):
            try:
                return _recommendation_text(app_controller.dashboard(state)["recommendations"])
            except ValueError:
                return "Select a learner to view recommendations."

        demo.load(refresh_profile_choices, outputs=learner_select)
        refresh_profiles.click(refresh_profile_choices, outputs=learner_select)
        scenario.change(
            lambda selected: (
                selected,
                _scenario_text(next(item for item in scenarios if item.scenario_id == selected)),
            ),
            scenario,
            [scenario_id, scenario_details],
        )
        select_button.click(
            choose_learner,
            [browser_state, learner_select],
            [
                browser_state,
                active_learner,
                display_name,
                language,
                level,
                primary_goal,
                secondary_goals,
                profile_status,
                browser_id,
                level_transport,
            ],
        )
        create.click(
            create_profile,
            [browser_state, display_name, language, level, primary_goal, secondary_goals],
            [
                browser_state,
                active_learner,
                profile_status,
                learner_select,
                browser_id,
                level_transport,
            ],
        )
        save.click(
            save_profile,
            [browser_state, display_name, language, level, primary_goal, secondary_goals],
            [browser_state, active_learner, profile_status, level_transport],
        )
        progress_tab.select(
            dashboard, browser_state, [progress_summary, skill_table, history_table]
        )
        lessons_tab.select(recommendations, browser_state, lesson_cards)
    return demo


def main() -> None:
    """Launch local Gradio UI with loopback voice transport routes."""
    os.environ.setdefault("GRADIO_ANALYTICS_ENABLED", "False")
    try:
        import gradio as gr
        import uvicorn
        from fastapi import FastAPI
    except ImportError as error:
        raise RuntimeError("Install Phase 3 voice extras before launching Lingua.") from error
    settings = Settings()
    configure_logging(settings.log_level)
    controller = ApplicationController(settings)
    app = FastAPI()
    install_voice_routes(app, controller, VoiceSessionManager())
    app = gr.mount_gradio_app(app, build_app(controller), path="/", css=CSS, js=VOICE_JS)
    uvicorn.run(app, host=settings.ui_host, port=settings.ui_port)


def _scenario_catalog(controller: ApplicationController):
    with controller._service() as service:
        return service.curriculum


def _scenario_text(scenario) -> str:
    skills = ", ".join(item.replace("_", " ") for item in scenario.target_skills)
    return f"### {scenario.title}\n{scenario.description}\n\n**Practice focus:** {skills}"


def _active_text(learner) -> str:
    return f"**Active learner:** {learner.display_name} · {learner.level.value} · {learner.primary_language}"


def _progress_text(data: dict[str, object]) -> str:
    summary = data["summary"]
    return f"### Your progress\n**{summary['completed_conversations']}** conversations · **{summary['skills_with_sufficient_evidence']}** skills with enough evidence · **{summary['skills_needing_improvement']}** current practice priorities\n\nSignals are provisional learning guidance, not certified proficiency."


def _skill_rows(data: dict[str, object]) -> list[list[object]]:
    return [
        [
            item.name,
            item.classification.value.replace("_", " ").title(),
            f"{item.mastery:.0%}" if item.mastery is not None else "Not enough evidence yet",
            item.correct_events,
            item.incorrect_events,
            item.assisted_observations,
            f"{item.practice_need:.0%}",
            item.last_meaningful_practice_at.isoformat()
            if item.last_meaningful_practice_at
            else "Not practiced yet",
        ]
        for item in data["skills"]
    ]


def _history_rows(data: dict[str, object]) -> list[list[object]]:
    return [
        [
            item["ended_at"],
            item["scenario_id"],
            item["level"],
            item["total_turns"],
            f"{item['assessed_turns']}/{item['total_turns']}",
            item["termination_reason"],
        ]
        for item in data["history"]
    ]


def _recommendation_text(recommendations: Sequence) -> str:
    if not recommendations:
        return "No eligible lesson recommendations are available."
    cards = []
    for item in recommendations:
        lesson = item.lesson
        activities = ", ".join(
            activity.value.replace("_", " ") for activity in lesson.activity_types
        )
        cards.append(
            f"### {lesson.title}\n**{item.recommendation_class.value.title()}** · {lesson.duration_minutes} min\n\n{lesson.description}\n\n**Practice:** {', '.join(skill.replace('_', ' ') for skill in item.target_skills)}  \n**Activities:** {activities}  \n{item.explanation}"
        )
    return "\n\n---\n\n".join(cards)


if __name__ == "__main__":
    main()
