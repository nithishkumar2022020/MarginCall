"""Live Bidirectional Voice & Text Forensic Copilot powered by ADK Runner.run_live()."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from typing import Any, AsyncGenerator, Callable

from fastapi import HTTPException, WebSocket, WebSocketDisconnect, status
from google.adk.agents import Agent
from google.adk.agents.live_request_queue import LiveRequestQueue
from google.adk.agents.run_config import RunConfig
from google.adk.apps import App
from google.adk.models import Gemini
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from orchestrator.agents.prompts import LIVE_INTERROGATOR_STATIC_INSTRUCTION
from orchestrator.auth import verify_websocket_user
from orchestrator.config import Settings, configure_genai_environment
from orchestrator.firestore_repo import AuditRepository
from orchestrator.security import detect_and_sanitize_injections
from vericall_shared.schemas import AuditReport

logger = logging.getLogger(__name__)


def build_grounded_live_static_instruction(report: AuditReport) -> str:
    """Build static system instruction grounding the Live Copilot in the sealed AuditReport.

    Placed in ``static_instruction`` (never ``instruction``) so ADK's ``{key}`` session-state
    template engine never treats Python dict literals inside ``python_code_executed`` as missing
    session variables, while enabling prefix caching across turns.
    """
    cards_digest: list[dict[str, Any]] = []
    for card in report.discrepancy_cards:
        cards_digest.append(
            {
                "card_id": card.card_id,
                "severity": card.severity,
                "category": card.category,
                "headline": card.headline,
                "metric_name": card.metric_name,
                "speaker": card.audio_claim.speaker_role,
                "timestamp_mm_ss": card.audio_claim.timestamp_mm_ss,
                "audio_timestamp_sec": card.audio_claim.audio_timestamp_sec,
                "verbatim_quote": card.audio_claim.verbatim_quote,
                "vocal_hedging_score": card.audio_claim.vocal_hedging_score,
                "acoustic_markers": card.audio_claim.acoustic_markers,
                "filing_statement": card.filing_reality.statement_or_table,
                "filing_page_number": card.filing_reality.page_number,
                "current_period_value": str(card.filing_reality.current_period_value),
                "prior_period_value": str(card.filing_reality.prior_period_value),
                "unit": card.filing_reality.unit,
                "accounting_standard": card.filing_reality.accounting_standard,
                "footnote_ref": card.filing_reality.footnote_ref,
                "footnote_disclosure_risk": card.filing_reality.footnote_disclosure_risk,
                "computed_pct_delta": str(card.verified_math.computed_pct_delta),
                "computed_bps_delta": card.verified_math.computed_bps_delta,
                "materiality_summary": card.verified_math.materiality_summary,
                "python_code_executed": card.verified_math.python_code_executed,
                "sandbox_stdout": card.verified_math.sandbox_stdout,
                "sha256_proof_hash": card.verified_math.sha256_proof_hash,
                "historical_drift": [m.model_dump(mode="json") for m in card.historical_drift],
                "forensic_analysis": card.forensic_analysis,
            }
        )

    ledger_summary = {
        "audit_id": report.audit_id,
        "company_name": report.company_name,
        "ticker": report.ticker,
        "dataset_key": report.dataset_key,
        "fiscal_period": report.fiscal_period,
        "executive_credibility_index": report.executive_credibility_index,
        "executive_summary": report.executive_summary,
        "discrepancy_cards": cards_digest,
        "all_audio_claims": [c.model_dump(mode="json") for c in report.all_audio_claims],
    }

    return (
        f"{LIVE_INTERROGATOR_STATIC_INSTRUCTION}\n\n"
        "=== SEALED VERICALL FORENSIC AUDIT LEDGER ===\n"
        f"{json.dumps(ledger_summary, indent=2)}"
    )


def create_live_interrogator_agent(
    report: AuditReport,
    settings: Settings | None = None,
) -> Agent:
    """Instantiate ADK Live Agent pinned to ``gemini-3.8-live`` in ``us-central1``."""
    cfg = configure_genai_environment(settings)
    live_location = cfg.LIVE_LOCATION.strip() if cfg.GOOGLE_GENAI_USE_ENTERPRISE else ""

    model = Gemini(
        model=cfg.LIVE_MODEL,
        client_kwargs={"location": live_location} if live_location else None,
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Aoede")
            ),
            language_code="en-US",
        ),
    )

    return Agent(
        name="vericall_live_copilot",
        model=model,
        static_instruction=build_grounded_live_static_instruction(report),
        instruction="Answer the analyst's spoken or typed cross-examination questions concisely with exact citations.",
    )


def build_live_run_config() -> RunConfig:
    """Build ADK RunConfig with AUDIO output modality and explicit client-bracketed VAD."""
    return RunConfig(
        response_modalities=["AUDIO"],
        realtime_input_config=types.RealtimeInputConfig(
            automatic_activity_detection=types.AutomaticActivityDetection(disabled=True)
        ),
        session_resumption=types.SessionResumptionConfig(),
    )


LiveStreamOverride = Callable[[AuditReport, LiveRequestQueue, RunConfig], AsyncGenerator[Any, None]]


async def handle_live_copilot_websocket(
    websocket: WebSocket,
    *,
    audit_id: str,
    repository: AuditRepository,
    settings: Settings | None = None,
    live_stream_override: LiveStreamOverride | None = None,
) -> None:
    """Serve ``WS /api/audits/{audit_id}/live`` over ADK ``Runner.run_live()`` + ``LiveRequestQueue``."""
    cfg = configure_genai_environment(settings)

    # 1. Authenticate Firebase user (?token= or Authorization: Bearer) before accepting session traffic
    try:
        user = await verify_websocket_user(websocket, settings=cfg)
    except HTTPException as exc:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason=exc.detail)
        return

    report = await repository.get_audit_report(audit_id)
    if report is None:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Audit report not found.")
        return

    if not report.is_showcase and report.owner_uid != user.uid:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION, reason="Forbidden audit access.")
        return

    await websocket.accept()

    live_queue = LiveRequestQueue()
    run_config = build_live_run_config()

    session_service = InMemorySessionService()
    live_agent = create_live_interrogator_agent(report, settings=cfg)
    live_app = App(name="vericall_live", root_agent=live_agent)
    runner = Runner(
        app=live_app,
        session_service=session_service,
    )
    session = await session_service.create_session(
        app_name="vericall_live",
        user_id=user.uid,
    )

    await websocket.send_json(
        {
            "type": "ready",
            "audit_id": audit_id,
            "model": cfg.LIVE_MODEL,
        }
    )

    async def _upstream_client_to_queue() -> None:
        try:
            while True:
                raw_msg = await websocket.receive_text()
                try:
                    frame = json.loads(raw_msg)
                except json.JSONDecodeError:
                    continue
                if not isinstance(frame, dict):
                    continue

                frame_type = str(frame.get("type") or "")
                if frame_type == "activity_start":
                    live_queue.send_activity_start()

                elif frame_type == "audio_pcm16_16k":
                    b64_audio = frame.get("data")
                    if isinstance(b64_audio, str) and b64_audio:
                        try:
                            pcm_bytes = base64.b64decode(b64_audio)
                            if pcm_bytes:
                                live_queue.send_realtime(
                                    types.Blob(
                                        mime_type="audio/pcm;rate=16000",
                                        data=pcm_bytes,
                                    )
                                )
                        except Exception:
                            continue

                elif frame_type == "activity_end":
                    live_queue.send_activity_end()

                elif frame_type == "text":
                    user_text = str(frame.get("text") or "").strip()
                    if not user_text:
                        continue
                    screen = detect_and_sanitize_injections(
                        user_text,
                        strict_block_on_override=True,
                    )
                    if screen.status == "BLOCKED":
                        await websocket.send_json(
                            {
                                "type": "error",
                                "message": "Prompt blocked by VeriCall Model Armor security policy.",
                            }
                        )
                        continue
                    live_queue.send_content(
                        types.Content(
                            role="user",
                            parts=[types.Part.from_text(text=screen.sanitized_text)],
                        )
                    )

                elif frame_type == "close":
                    break
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            logger.debug("Live WS upstream reader closed: %s", exc)
        finally:
            live_queue.close()

    async def _downstream_runner_to_client() -> None:
        try:
            event_stream = (
                live_stream_override(report, live_queue, run_config)
                if live_stream_override is not None
                else runner.run_live(
                    user_id=user.uid,
                    session_id=session.id,
                    live_request_queue=live_queue,
                    run_config=run_config,
                )
            )
            async for event in event_stream:
                # 1. Stream 24kHz PCM16 audio frames
                content = getattr(event, "content", None)
                if content and getattr(content, "parts", None):
                    for part in content.parts:
                        inline = getattr(part, "inline_data", None)
                        if inline and getattr(inline, "data", None):
                            raw_audio: bytes = inline.data
                            mime = str(getattr(inline, "mime_type", "") or "").lower()
                            if "audio" in mime or not mime:
                                b64_out = base64.b64encode(raw_audio).decode("ascii")
                                await websocket.send_json(
                                    {
                                        "type": "audio_pcm16_24k",
                                        "data": b64_out,
                                    }
                                )

                # 2. Input speech transcription
                in_tr = getattr(event, "input_transcription", None)
                if in_tr and getattr(in_tr, "text", None):
                    await websocket.send_json(
                        {
                            "type": "input_transcript",
                            "text": str(in_tr.text),
                            "finished": bool(getattr(in_tr, "finished", False)),
                        }
                    )

                # 3. Output speech transcription
                out_tr = getattr(event, "output_transcription", None)
                if out_tr and getattr(out_tr, "text", None):
                    await websocket.send_json(
                        {
                            "type": "output_transcript",
                            "text": str(out_tr.text),
                            "finished": bool(getattr(out_tr, "finished", False)),
                        }
                    )

                # 4. Barge-in interruption signal
                if getattr(event, "interrupted", False):
                    await websocket.send_json({"type": "interrupted"})

                # 5. Turn completion boundary
                if getattr(event, "turn_complete", False):
                    await websocket.send_json({"type": "turn_complete"})

        except WebSocketDisconnect:
            pass
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Live Copilot runner error for audit %s: %s", audit_id, exc)
            try:
                await websocket.send_json(
                    {
                        "type": "error",
                        "message": f"Live Copilot stream closed: {type(exc).__name__}",
                    }
                )
            except Exception:
                pass
        finally:
            live_queue.close()

    upstream_task = asyncio.create_task(_upstream_client_to_queue())
    downstream_task = asyncio.create_task(_downstream_runner_to_client())

    try:
        done, pending = await asyncio.wait(
            {upstream_task, downstream_task},
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
    finally:
        live_queue.close()
        try:
            await websocket.close()
        except Exception:
            pass
