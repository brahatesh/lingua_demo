"""Loopback HTTP transport for browser-managed automatic voice turns."""

from __future__ import annotations

import asyncio
import base64
import tempfile
from contextlib import suppress
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from lingua.app import ApplicationController
from lingua.events import SessionEventBroker, encode_sse, heartbeat_sse
from lingua.llm import InferenceError
from lingua.speech import SpeechError
from lingua.voice import VoiceSessionManager, VoiceState


def install_voice_routes(
    app,
    controller: ApplicationController,
    manager: VoiceSessionManager,
    events: SessionEventBroker | None = None,
) -> None:
    """Install local voice endpoints before mounting the Gradio application."""
    broker = events or SessionEventBroker()

    def failure(error: Exception) -> HTTPException:
        if isinstance(error, ValueError):
            status = 409
        elif isinstance(error, InferenceError):
            status = 503
        else:
            status = 422

        return HTTPException(
            status_code=status,
            detail=str(error),
        )

    @app.post("/api/voice/start")
    async def start_voice(request: Request):
        data = await request.json()
        browser_id = str(data.get("browser_id", ""))
        lifecycle = None
        try:
            state = controller.state_for(browser_id)
            lifecycle = manager.start(browser_id)
            stream = broker.create(browser_id, lifecycle.session_id)
            outcome = await run_in_threadpool(
                controller.start_conversation,
                state,
                str(data.get("scenario_id", "")),
            )
            if not outcome.audio_path:
                lifecycle.state = VoiceState.RECOVERABLE_ERROR
                return _payload(lifecycle, outcome.tutor_response, None, "Tutor audio failed.")
            lifecycle.state = VoiceState.TUTOR_SPEAKING
            stream.publish(
                "conversation_stage",
                {
                    "turn_event_id": "opening",
                    "stage": "synthesis",
                    "status": "completed",
                    "modality": "authored_opening",
                    "factory": outcome.factory,
                    "timings_ms": outcome.timings_ms,
                },
            )
            return _payload(
                lifecycle,
                outcome.tutor_response,
                outcome.audio_path,
                timings=outcome.timings_ms,
                factory=outcome.factory,
            )
        except (SpeechError, InferenceError, ValueError) as error:
            if lifecycle is not None:
                manager.remove(browser_id)
            raise failure(error) from error

    @app.post("/api/voice/turn")
    async def submit_voice_turn(request: Request):
        form = await request.form()
        browser_id = str(form.get("browser_id", ""))
        session_id = str(form.get("session_id", ""))
        event_id = str(form.get("event_id", ""))
        upload = form.get("audio")
        path: Path | None = None
        turn_reserved = False
        turn_number = 0
        try:
            turn_number = manager.accept_turn(browser_id, session_id, event_id)
            turn_reserved = True
            if upload is None or not hasattr(upload, "read"):
                raise SpeechError("No learner audio was received.")
            suffix = Path(getattr(upload, "filename", "voice.webm")).suffix or ".webm"
            with tempfile.NamedTemporaryFile(
                prefix="lingua-stream-", suffix=suffix, delete=False
            ) as file:
                path = Path(file.name)
                file.write(await upload.read())
            stream = broker.get(browser_id, session_id)
            audio_duration = float(form.get("audio_duration_seconds", 0) or 0)
            amplitude_samples = [
                max(0.0, min(1.0, float(value)))
                for value in str(form.get("amplitude_samples", "")).split(",")
                if value.strip()
            ][:240]
            stream.publish(
                "conversation_stage",
                {
                    "turn_event_id": event_id,
                    "turn_number": turn_number,
                    "stage": "capture",
                    "status": "completed",
                    "modality": "voice",
                    "audio_duration_seconds": audio_duration,
                    "amplitude_samples": amplitude_samples,
                },
            )
            emit = _conversation_emitter(stream, event_id, turn_number, "voice")
            state = controller.state_for(browser_id)
            outcome = await run_in_threadpool(
                controller.submit_voice,
                state,
                str(path),
                defer_finalization=True,
                emit=emit,
            )
            lifecycle = manager.get(browser_id, session_id)
            if lifecycle.state != VoiceState.PROCESSING:
                raise ValueError("Conversation ended while learner audio was processing.")
            lifecycle.awaiting_final_playback = outcome.conversation_completed
            if not outcome.audio_path:
                lifecycle.state = VoiceState.RECOVERABLE_ERROR
                return _payload(
                    lifecycle,
                    outcome.tutor_response,
                    None,
                    "Tutor text is ready, but speech synthesis failed. Retry playback.",
                    transcript=outcome.transcript,
                    learner_turn_id=outcome.learner_turn_id,
                )
            lifecycle.state = VoiceState.TUTOR_SPEAKING
            emit("playback_ready", {"available": True})
            return _payload(
                lifecycle,
                outcome.tutor_response,
                outcome.audio_path,
                transcript=outcome.transcript,
                learner_turn_id=outcome.learner_turn_id,
                timings=outcome.timings_ms,
                factory=outcome.factory,
            )
        except (
            SpeechError,
            InferenceError,
            ValueError,
        ) as error:
            if turn_reserved:
                with suppress(ValueError):
                    broker.get(browser_id, session_id).publish(
                        "conversation_stage",
                        {
                            "turn_event_id": event_id,
                            "turn_number": turn_number,
                            "modality": "voice",
                            "stage": "inference"
                            if isinstance(error, InferenceError)
                            else "transcription",
                            "status": "failed",
                            "message": str(error),
                        },
                    )
                with suppress(ValueError):
                    manager.fail_processing(
                        browser_id,
                        session_id,
                    )

            raise failure(error) from error
        finally:
            if path:
                path.unlink(missing_ok=True)

    @app.post("/api/voice/text")
    async def submit_text_turn(request: Request):
        data = await request.json()
        browser_id = str(data.get("browser_id", ""))
        session_id = str(data.get("session_id", ""))
        event_id = str(data.get("event_id", ""))
        turn_reserved = False
        turn_number = 0
        try:
            turn_number = manager.accept_turn(browser_id, session_id, event_id, is_audio=False)
            turn_reserved = True
            stream = broker.get(browser_id, session_id)
            emit = _conversation_emitter(stream, event_id, turn_number, "text")
            emit("input_ready", {"text": str(data.get("text", ""))})
            outcome = await run_in_threadpool(
                controller.submit_text,
                controller.state_for(browser_id),
                str(data.get("text", "")),
                defer_finalization=True,
                emit=emit,
            )
            lifecycle = manager.get(browser_id, session_id)
            if lifecycle.state != VoiceState.PROCESSING:
                raise ValueError("Conversation ended while learner text was processing.")
            lifecycle.awaiting_final_playback = outcome.conversation_completed
            if not outcome.audio_path:
                lifecycle.state = VoiceState.RECOVERABLE_ERROR
                return _payload(
                    lifecycle,
                    outcome.tutor_response,
                    None,
                    "Tutor text is ready, but speech synthesis failed. Retry playback.",
                    transcript=outcome.transcript,
                    learner_turn_id=outcome.learner_turn_id,
                )
            lifecycle.state = VoiceState.TUTOR_SPEAKING
            emit("playback_ready", {"available": True})
            return _payload(
                lifecycle,
                outcome.tutor_response,
                outcome.audio_path,
                transcript=outcome.transcript,
                learner_turn_id=outcome.learner_turn_id,
                timings=outcome.timings_ms,
                factory=outcome.factory,
            )
        except (
            SpeechError,
            InferenceError,
            ValueError,
        ) as error:
            if turn_reserved:
                with suppress(ValueError):
                    broker.get(browser_id, session_id).publish(
                        "conversation_stage",
                        {
                            "turn_event_id": event_id,
                            "turn_number": turn_number,
                            "modality": "text",
                            "stage": "inference",
                            "status": "failed",
                            "message": str(error),
                        },
                    )
                with suppress(ValueError):
                    manager.fail_processing(
                        browser_id,
                        session_id,
                    )

            raise failure(error) from error

    @app.post("/api/voice/playback-complete")
    async def playback_complete(request: Request):
        data = await request.json()
        browser_id = str(data.get("browser_id", ""))
        session_id = str(data.get("session_id", ""))
        try:
            lifecycle = manager.get(browser_id, session_id)
            if lifecycle.state == VoiceState.COMPLETED:
                return _completion_payload(lifecycle)
            if lifecycle.state != VoiceState.TUTOR_SPEAKING:
                raise ValueError("Playback completion is stale or duplicated.")
            broker.get(browser_id, session_id).publish(
                "conversation_stage",
                {
                    "turn_event_id": lifecycle.current_turn_event_id,
                    "turn_number": lifecycle.current_turn_number,
                    "stage": "playback",
                    "status": "completed",
                },
            )
            if lifecycle.awaiting_final_playback:
                lifecycle.state = VoiceState.ASSESSING
                stream = broker.create(browser_id, session_id)
                if manager.claim_finalization(browser_id, session_id):
                    stream.publish(
                        "review_started",
                        _review_started_payload(controller, controller.state_for(browser_id)),
                    )
                    asyncio.create_task(
                        _finalize_progressively(controller, manager, stream, browser_id, session_id)
                    )
                return {"session_id": session_id, "state": lifecycle.state.value}
            lifecycle.state = VoiceState.LISTENING
            return {"session_id": session_id, "state": lifecycle.state.value}
        except (SpeechError, ValueError) as error:
            raise failure(error) from error

    @app.post("/api/voice/mute")
    async def mute(request: Request):
        data = await request.json()
        try:
            lifecycle = manager.mute(
                str(data.get("browser_id", "")),
                str(data.get("session_id", "")),
                bool(data.get("muted")),
            )
            return {"state": lifecycle.state.value, "muted": lifecycle.muted}
        except ValueError as error:
            raise failure(error) from error

    @app.post("/api/voice/recover")
    async def recover(request: Request):
        data = await request.json()
        try:
            lifecycle = manager.transition(
                str(data.get("browser_id", "")),
                str(data.get("session_id", "")),
                {VoiceState.RECOVERABLE_ERROR},
                VoiceState.LISTENING,
            )
            return {"state": lifecycle.state.value}
        except ValueError as error:
            raise failure(error) from error

    @app.post("/api/voice/retry-audio")
    async def retry_audio(request: Request):
        data = await request.json()
        browser_id = str(data.get("browser_id", ""))
        session_id = str(data.get("session_id", ""))
        try:
            lifecycle = manager.get(browser_id, session_id)
            if lifecycle.state != VoiceState.RECOVERABLE_ERROR:
                raise ValueError("Audio retry is unavailable in the current voice state.")
            audio_path = await run_in_threadpool(
                controller.replay_audio,
                controller.state_for(browser_id),
            )
            lifecycle.state = VoiceState.TUTOR_SPEAKING
            broker.get(browser_id, session_id).publish(
                "conversation_stage",
                {
                    "turn_event_id": lifecycle.current_turn_event_id,
                    "turn_number": lifecycle.current_turn_number,
                    "stage": "synthesis",
                    "status": "completed",
                    "audio_retry": True,
                },
            )
            return _payload(lifecycle, "", audio_path)
        except (SpeechError, ValueError) as error:
            raise failure(error) from error

    @app.post("/api/voice/end")
    async def end_voice(request: Request):
        data = await request.json()
        browser_id = str(data.get("browser_id", ""))
        session_id = str(data.get("session_id", ""))
        try:
            lifecycle = manager.request_end(browser_id, session_id)
            if lifecycle.feedback is not None:
                return _completion_payload(lifecycle)
            state = controller.state_for(browser_id)
            await run_in_threadpool(_terminate_only, controller, state)
            stream = broker.create(browser_id, session_id)
            if manager.claim_finalization(browser_id, session_id):
                stream.publish("review_started", _review_started_payload(controller, state))
                asyncio.create_task(
                    _finalize_progressively(controller, manager, stream, browser_id, session_id)
                )
            return {"session_id": session_id, "state": VoiceState.ASSESSING.value}
        except (SpeechError, ValueError) as error:
            raise failure(error) from error

    @app.post("/api/voice/status")
    async def voice_status(request: Request):
        data = await request.json()
        try:
            lifecycle = manager.get(
                str(data.get("browser_id", "")), str(data.get("session_id", ""))
            )
            if lifecycle.state == VoiceState.COMPLETED:
                return _completion_payload(lifecycle)
            try:
                stream = broker.get(lifecycle.browser_id, lifecycle.session_id)
                event_status = {
                    "last_event_id": stream.last_event_id,
                    "attempt": stream.attempt,
                }
            except ValueError:
                event_status = {"last_event_id": 0, "attempt": 1}
            return {
                "session_id": lifecycle.session_id,
                "state": lifecycle.state.value,
                "events": event_status,
                "finalization_attempt": lifecycle.finalization_attempt,
            }
        except ValueError as error:
            raise failure(error) from error

    @app.get("/api/voice/events")
    async def voice_events(browser_id: str, session_id: str, request: Request) -> StreamingResponse:
        """Stream retained and live session events with replay after reconnect."""
        try:
            stream = broker.get(browser_id, session_id)
            manager.get(browser_id, session_id)
        except ValueError as error:
            raise failure(error) from error
        header = request.headers.get("last-event-id", "0")
        try:
            last_event_id = max(0, int(header))
        except ValueError:
            last_event_id = 0

        async def generate():
            current = last_event_id
            while not await request.is_disconnected():
                available = await run_in_threadpool(stream.wait, current, 10.0)
                if not available:
                    if stream.closed:
                        break
                    yield heartbeat_sse()
                    continue
                for event in available:
                    current = event["id"]
                    yield encode_sse(event)
                if stream.closed:
                    break

        return StreamingResponse(
            generate(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/voice/finalize-retry")
    async def finalize_retry(request: Request):
        """Retry failed finalization without repeating completed inference work."""
        data = await request.json()
        browser_id = str(data.get("browser_id", ""))
        session_id = str(data.get("session_id", ""))
        try:
            lifecycle = manager.get(browser_id, session_id)
            if lifecycle.state != VoiceState.RECOVERABLE_ERROR:
                raise ValueError("Finalization retry is unavailable in the current state.")
            stream = broker.get(browser_id, session_id)
            stream.reopen()
            if not manager.claim_finalization(browser_id, session_id, retry=True):
                raise ValueError("Finalization retry is already running.")
            stream.publish("retry_started", {"message": "Retrying finalization."})
            asyncio.create_task(
                _finalize_progressively(controller, manager, stream, browser_id, session_id)
            )
            return {"session_id": session_id, "state": lifecycle.state.value}
        except ValueError as error:
            raise failure(error) from error


def _payload(
    lifecycle,
    tutor_text: str,
    audio_path: str | None,
    message: str = "",
    *,
    transcript: str = "",
    learner_turn_id: int | None = None,
    timings: dict[str, float] | None = None,
    factory: dict[str, object] | None = None,
) -> dict[str, object]:
    audio = None
    if audio_path:
        path = Path(audio_path)
        audio = "data:audio/wav;base64," + base64.b64encode(path.read_bytes()).decode("ascii")
    return {
        "session_id": lifecycle.session_id,
        "state": lifecycle.state.value,
        "muted": lifecycle.muted,
        "transcript": transcript,
        "learner_turn_id": learner_turn_id,
        "tutor_text": tutor_text,
        "audio": audio,
        "message": message,
        "timings": timings or {},
        "factory": factory or {},
    }


def _feedback_payload(data: dict[str, object]) -> dict[str, object]:
    result = data["result"]
    return {
        "scenario": result.scenario_id,
        "turns": result.learner_turns,
        "corrections": result.representative_corrections,
        "transcript_feedback": [
            item.model_dump(mode="json") for item in result.transcript_feedback
        ],
        "assessed_turn_ids": result.assessed_turn_ids,
        "unassessed_turn_ids": result.unassessed_turn_ids,
        "assessment_complete": result.assessment_complete,
        "suggestions": result.naturalness_suggestions,
        "lessons": [item.lesson.title for item in data["recommendations"]],
    }


def _completion_payload(lifecycle) -> dict[str, object]:
    """Return cached completion feedback for duplicate completion requests."""
    return {
        "session_id": lifecycle.session_id,
        "state": lifecycle.state.value,
        "feedback": lifecycle.feedback,
    }


def _terminate_only(controller: ApplicationController, state) -> None:
    """Terminate manual session before asynchronous finalization."""
    controller.terminate_conversation(state)


def _review_started_payload(controller: ApplicationController, state) -> dict[str, object]:
    """Return original transcript before any assessment output exists."""
    session = state.session
    if session is None:
        return {"turns": [], "turn_count": 0}
    return {
        "turns": [
            {
                "turn_id": turn.turn_id,
                "tutor": turn.preceding_tutor_response,
                "learner": turn.learner_response,
                "modality": turn.input_modality.value,
            }
            for turn in session.state.learner_turns
        ],
        "turn_count": len(session.state.learner_turns),
        "architecture": session.architecture,
        "assessment_model": session.assessment_model,
        "assessment_provider": session.assessment_provider,
    }


def _conversation_emitter(stream, turn_event_id: str, turn_number: int, modality: str):
    """Map controller boundaries to stable conversation-stage events."""
    stage_by_event = {
        "input_ready": "capture",
        "transcription_complete": "transcription",
        "inference_complete": "inference",
        "synthesis_complete": "synthesis",
        "playback_ready": "playback",
    }

    def emit(event_type: str, data: dict[str, object]) -> None:
        status = "completed" if data.get("available", True) else "failed"
        if modality == "text" and event_type == "input_ready":
            status = "skipped"
        stream.publish(
            "conversation_stage",
            {
                "turn_event_id": turn_event_id,
                "turn_number": turn_number,
                "modality": modality,
                "stage": stage_by_event[event_type],
                "status": status,
                **data,
            },
        )

    return emit


async def _finalize_progressively(
    controller: ApplicationController,
    manager: VoiceSessionManager,
    stream,
    browser_id: str,
    session_id: str,
) -> None:
    """Run finalization once and publish complete boundary events."""
    try:
        state = controller.state_for(browser_id)
        feedback = await run_in_threadpool(
            controller.finalize_completed,
            state,
            stream.publish,
        )
        completed_feedback = _feedback_payload(feedback)
        manager.finish_finalization(browser_id, session_id, completed_feedback)
        stream.publish(
            "complete",
            {
                "feedback": completed_feedback,
                "total_post_session_ms": feedback["total_post_session_ms"],
            },
        )
    except Exception as error:  # Finalization errors must reach connected review clients.
        with suppress(ValueError):
            manager.fail_finalization(browser_id, session_id)
        stream.publish("failed", {"message": str(error), "retryable": True})
