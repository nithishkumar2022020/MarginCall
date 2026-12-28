"""Level 4 SSE Stage Telemetry (/stream) & RFC 9110 HTTP Byte-Range (/media/{kind}) Tests."""

from __future__ import annotations

import asyncio
from decimal import Decimal
import importlib
import io
import json
import os
from pathlib import Path
import re
import sys
from types import ModuleType
from typing import Any

import httpx
from pypdf import PdfWriter
import pytest
from vericall_shared.hashing import compute_proof_hash, deterministic_id, verify_proof_hash
from vericall_shared.schemas import (
    AudioClaim,
    AudioExtractionResult,
    AuditReport,
    CriticAuditVerdict,
    CriticCardCheck,
    DiscrepancyCard,
    FilingExtractionResult,
    FilingMetric,
    HistoricalDriftResult,
    PipelineStageEvent,
    VerifiedMath,
    VerifiedMathBatch,
)

CANONICAL_STAGE_ORDER: list[str] = [
    "SECURITY_SCREEN",
    "FANOUT_EXTRACTION",
    "EXTRACTION_BARRIER",
    "A2A_MATH_SANDBOX",
    "FORENSIC_SYNTHESIS",
    "CRITIC_AUDIT",
    "SEALED",
]

_TRACEPARENT_RE = re.compile(r"^00-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}$")
_TRUTHY = frozenset({"1", "true", "yes", "on"})


def _ensure_app_root_on_syspath() -> None:
    app_root = os.getenv("VERICALL_APP_ROOT", "").strip()
    if not app_root:
        return
    root = Path(app_root).expanduser().resolve()
    for subdir in ("shared", "service_a_orchestrator", "service_b_verifier"):
        candidate = root / subdir
        if candidate.is_dir() and str(candidate) not in sys.path:
            sys.path.insert(0, str(candidate))


def _load_streaming_deps() -> dict[str, Any]:
    _ensure_app_root_on_syspath()
    try:
        llm_resp_mod: ModuleType = importlib.import_module("google.adk.models.llm_response")
        genai_types: ModuleType = importlib.import_module("google.genai.types")
        auth_mod: ModuleType = importlib.import_module("orchestrator.auth")
        fa_mod: ModuleType = importlib.import_module("orchestrator.agents.forensic_agents")
        cfg_mod: ModuleType = importlib.import_module("orchestrator.config")
        repo_mod: ModuleType = importlib.import_module("orchestrator.firestore_repo")
        main_mod: ModuleType = importlib.import_module("orchestrator.main")
        sc_mod: ModuleType = importlib.import_module("orchestrator.storage_and_cache")
        wf_mod: ModuleType = importlib.import_module("orchestrator.workflow")
        return {
            "LlmResponse": llm_resp_mod.LlmResponse,
            "genai_types": genai_types,
            "auth_mod": auth_mod,
            "SynthesizerDraft": fa_mod.SynthesizerDraft,
            "Settings": cfg_mod.Settings,
            "get_settings": cfg_mod.get_settings,
            "reset_audit_repository": repo_mod.reset_audit_repository,
            "create_app": main_mod.create_app,
            "persist_and_upload_audit_media": sc_mod.persist_and_upload_audit_media,
            "execute_forensic_audit_pipeline": wf_mod.execute_forensic_audit_pipeline,
        }
    except ImportError:
        if os.getenv("STRICT_MONOREPO", "").strip().lower() in _TRUTHY:
            raise
        pytest.fail("IDE Builder package 'orchestrator' not yet committed to develop")
        raise AssertionError("unreachable")


def _sample_pdf_bytes(num_pages: int = 5) -> bytes:
    writer = PdfWriter()
    for _ in range(num_pages):
        writer.add_blank_page(width=612, height=792)
    buf = io.BytesIO()
    writer.write(buf)
    raw = buf.getvalue()
    assert len(raw) >= 256
    return raw


def _sample_wav_bytes(num_samples: int = 2048, sample_rate: int = 16000) -> bytes:
    pcm = bytearray(num_samples * 2)
    for idx in range(num_samples):
        sample_int = ((idx * 97) % 16000) - 8000
        pcm[idx * 2 : idx * 2 + 2] = int(sample_int).to_bytes(2, "little", signed=True)
    data_len = len(pcm)
    return (
        b"RIFF"
        + (36 + data_len).to_bytes(4, "little")
        + b"WAVEfmt "
        + (16).to_bytes(4, "little")
        + (1).to_bytes(2, "little")
        + (1).to_bytes(2, "little")
        + sample_rate.to_bytes(4, "little")
        + (sample_rate * 2).to_bytes(4, "little")
        + (2).to_bytes(2, "little")
        + (16).to_bytes(2, "little")
        + b"data"
        + data_len.to_bytes(4, "little")
        + bytes(pcm)
    )


def _parse_sse_payload(raw_sse: str) -> list[tuple[str, dict[str, Any]]]:
    """Parse text/event-stream blocks into (event_name, parsed_json_data) tuples."""
    frames: list[tuple[str, dict[str, Any]]] = []
    for block in raw_sse.split("\n\n"):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines or all(ln.startswith(":") for ln in lines):
            continue
        evt_name = "message"
        data_chunks: list[str] = []
        for ln in lines:
            if ln.startswith("event:"):
                evt_name = ln.split(":", 1)[1].strip()
            elif ln.startswith("data:"):
                data_chunks.append(ln.split(":", 1)[1].strip())
        if data_chunks:
            frames.append((evt_name, json.loads("\n".join(data_chunks))))
    return frames


def _build_seeded_report(
    audit_id: str,
    *,
    owner_uid: str,
    is_showcase: bool,
) -> AuditReport:
    code = "from decimal import Decimal\nprint(Decimal('57.35') - Decimal('58.20'))"
    stdout = "-0.85"
    pair_id = "pair_l4_gm"
    digest = compute_proof_hash(pair_id, code, stdout)
    claim = AudioClaim(
        claim_id="clm_l4_1",
        speaker_role="CFO",
        verbatim_quote="Gross margin expanded 120 bps YoY.",
        timestamp_mm_ss="00:18",
        audio_timestamp_sec=18.0,
        audio_end_sec=29.0,
        vocal_hedging_score=0.81,
        acoustic_markers=["qualifier_stacking"],
        metric_target="Gross Margin",
        claimed_value_raw="+120 bps",
        comparison_basis="YoY",
    )
    metric = FilingMetric(
        metric_id="met_l4_1",
        metric_name="US-GAAP Gross Margin %",
        statement_or_table="Condensed Consolidated Statements of Operations",
        page_number=4,
        current_period_value=Decimal("57.35"),
        prior_period_value=Decimal("58.20"),
        comparison_basis="YoY",
        unit="%",
        accounting_standard="US-GAAP",
    )
    vm = VerifiedMath(
        pair_id=pair_id,
        claim_id=claim.claim_id,
        metric_id=metric.metric_id,
        metric_name=metric.metric_name,
        computed_pct_delta=Decimal("-1.46"),
        computed_bps_delta=-85,
        forensic_ratios={"bps_delta": "-85 bps"},
        discrepancy_detected=True,
        materiality_summary="-85 bps GAAP contraction vs +120 bps claim.",
        python_code_executed=code,
        sandbox_stdout=stdout,
        sha256_proof_hash=digest,
    )
    card = DiscrepancyCard(
        card_id="card_l4_gm_01",
        severity="CRITICAL",
        category="MARGIN_BRIDGE_SPIN",
        headline="Gross Margin Spin",
        metric_name=metric.metric_name,
        audio_claim=claim,
        filing_reality=metric,
        verified_math=vm,
        forensic_analysis=vm.materiality_summary,
    )
    return AuditReport(
        audit_id=audit_id,
        owner_uid=owner_uid,
        is_showcase=is_showcase,
        dataset_key="US_10Q",
        company_name="Apex Cloud Semiconductor Corp.",
        ticker="APXC",
        fiscal_period="Q3 FY2026",
        executive_credibility_index=54,
        executive_summary="Detected 1 material discrepancy.",
        audio_url=f"/api/audits/{audit_id}/media/audio",
        pdf_url=f"/api/audits/{audit_id}/media/pdf",
        discrepancy_cards=[card],
        all_audio_claims=[claim],
        pipeline_events=[
            PipelineStageEvent(
                stage=st,  # type: ignore[arg-type]
                status="COMPLETED",
                detail=f"{st} complete",
                timestamp_iso="2026-12-28T09:00:00Z",
                critic_pass=(1 if st in ("FORENSIC_SYNTHESIS", "CRITIC_AUDIT", "SEALED") else 0),
            )
            for st in CANONICAL_STAGE_ORDER
        ],
        critic_passes_completed=1,
        model_armor_status="CLEAN",
        cloud_trace_id="4bf92f3577b34da6a3ce929d0e0e4736",
        cloud_trace_url=(
            "https://console.cloud.google.com/traces/list?project=gemini-sprints26hyd-1328"
        ),
        created_at_iso="2026-12-28T09:00:00Z",
    )


def _install_mock_firebase_tokens(monkeypatch: pytest.MonkeyPatch, auth_mod: Any) -> None:
    monkeypatch.setattr(auth_mod, "ensure_firebase_initialized", lambda settings=None: None)

    def _fake_verify_id_token(token: str, check_revoked: bool = False) -> dict[str, Any]:
        mapping: dict[str, dict[str, Any]] = {
            "owner-valid-jwt": {
                "uid": "analyst_owner_01",
                "email": "owner@vericall.io",
                "firebase": {"sign_in_provider": "google.com"},
            },
            "intruder-valid-jwt": {
                "uid": "intruder_other_99",
                "email": "intruder@example.com",
                "firebase": {"sign_in_provider": "anonymous"},
            },
        }
        if token not in mapping:
            raise ValueError("Invalid token")
        return mapping[token]

    monkeypatch.setattr(auth_mod.firebase_auth, "verify_id_token", _fake_verify_id_token)


@pytest.mark.asyncio
async def test_sse_stream_rejects_unauthenticated_and_non_owner_private_audits(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Verify /api/audits/{id}/stream returns 401 for unauthenticated private & 403 for intruder."""
    deps = _load_streaming_deps()
    monkeypatch.setenv("ADK_EVAL_MODE", "true")
    monkeypatch.setenv("VERICALL_USE_MEMORY_STORE", "true")
    monkeypatch.setenv("VERICALL_SKIP_GCS_UPLOAD", "true")
    monkeypatch.setenv("VERICALL_MEDIA_CACHE_DIR", str(tmp_path / "sse_auth_media"))
    deps["get_settings"].cache_clear()
    _install_mock_firebase_tokens(monkeypatch, deps["auth_mod"])

    settings = deps["get_settings"]()
    repo = deps["reset_audit_repository"](settings)
    private_report = _build_seeded_report(
        "private_audit_l4",
        owner_uid="analyst_owner_01",
        is_showcase=False,
    )
    await repo.save_audit_report(private_report)

    asgi_app = deps["create_app"]()
    transport = httpx.ASGITransport(app=asgi_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        unauth_private = await client.get("/api/audits/private_audit_l4/stream")
        assert unauth_private.status_code == 401

        unauth_inflight = await client.get("/api/audits/inflight_unknown_99/stream")
        assert unauth_inflight.status_code == 401

        intruder_resp = await client.get(
            "/api/audits/private_audit_l4/stream",
            headers={"Authorization": "Bearer intruder-valid-jwt"},
        )
        assert intruder_resp.status_code == 403


@pytest.mark.asyncio
async def test_sse_stream_headers_monotonic_stages_and_complete_event(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Verify SSE headers, strictly monotonic 7-stage progression, and terminal complete report."""
    deps = _load_streaming_deps()
    monkeypatch.setenv("ADK_EVAL_MODE", "true")
    monkeypatch.setenv("VERICALL_USE_MEMORY_STORE", "true")
    monkeypatch.setenv("VERICALL_SKIP_GCS_UPLOAD", "true")
    monkeypatch.setenv("VERICALL_MEDIA_CACHE_DIR", str(tmp_path / "sse_live_media"))
    deps["get_settings"].cache_clear()
    _install_mock_firebase_tokens(monkeypatch, deps["auth_mod"])

    settings = deps["get_settings"]()
    repo = deps["reset_audit_repository"](settings)
    synth_draft_cls = deps["SynthesizerDraft"]

    claim = AudioClaim(
        claim_id="clm_sse_1",
        speaker_role="CFO",
        verbatim_quote="Operating margin expanded 80 bps YoY.",
        timestamp_mm_ss="00:22",
        audio_timestamp_sec=22.0,
        audio_end_sec=32.0,
        vocal_hedging_score=0.83,
        acoustic_markers=["hesitation_cluster"],
        metric_target="Operating Margin",
        claimed_value_raw="+80 bps",
        comparison_basis="YoY",
    )
    metric = FilingMetric(
        metric_id="met_sse_1",
        metric_name="Operating Margin %",
        statement_or_table="Statements of Operations",
        page_number=3,
        current_period_value=Decimal("19.10"),
        prior_period_value=Decimal("20.50"),
        comparison_basis="YoY",
        unit="%",
        accounting_standard="US-GAAP",
    )

    def _resp(obj: Any) -> Any:
        txt = obj.model_dump_json() if hasattr(obj, "model_dump_json") else json.dumps(obj)
        gt = deps["genai_types"]
        return deps["LlmResponse"](content=gt.Content(role="model", parts=[gt.Part.from_text(text=txt)]))

    async def _sse_hook(
        agent_name: str,
        callback_context: Any,
        llm_request: Any,
    ) -> Any:
        if agent_name == "audio_analyst":
            return _resp(
                AudioExtractionResult(
                    claims=[claim],
                    overall_hedging_index=0.6,
                    call_duration_sec=120.0,
                )
            )
        if agent_name == "filing_extractor":
            return _resp(
                FilingExtractionResult(
                    company_name="Apex Cloud Semiconductor Corp.",
                    ticker="APXC",
                    jurisdiction="US_10Q",
                    fiscal_period="Q3 FY2026",
                    metrics=[metric],
                )
            )
        if agent_name == "historical_drift":
            return _resp(HistoricalDriftResult(matches=[], narrative_drift_summary="Clean."))
        if agent_name == "synthesizer":
            vb = VerifiedMathBatch.model_validate(callback_context.state["verified_math_batch"])
            vm = vb.results[0]
            return _resp(
                synth_draft_cls(
                    executive_credibility_index=57,
                    executive_summary="Detected -140 bps contraction.",
                    discrepancy_cards=[
                        DiscrepancyCard(
                            card_id=deterministic_id("card", vm.pair_id),
                            severity="CRITICAL",
                            category="MARGIN_BRIDGE_SPIN",
                            headline="Operating Margin Spin",
                            metric_name=vm.metric_name,
                            audio_claim=claim,
                            filing_reality=metric,
                            verified_math=vm,
                            forensic_analysis=vm.materiality_summary,
                        )
                    ],
                )
            )
        if agent_name == "critic":
            draft = synth_draft_cls.model_validate(callback_context.state["latest_synthesizer_draft"])
            return _resp(
                CriticAuditVerdict(
                    approved=True,
                    iteration=1,
                    checks=[
                        CriticCardCheck(
                            card_id=draft.discrepancy_cards[0].card_id,
                            quote_verified=True,
                            page_verified=True,
                            unit_parity_verified=True,
                            math_hash_verified=True,
                            materiality_threshold_met=True,
                        )
                    ],
                )
            )
        raise AssertionError(agent_name)

    await deps["execute_forensic_audit_pipeline"](
        dataset_key="US_10Q",
        pdf_bytes=_sample_pdf_bytes(5),
        audio_bytes=_sample_wav_bytes(),
        audit_id="audit_sse_monotonic_01",
        owner_uid="analyst_owner_01",
        is_showcase=False,
        company_name="Apex Cloud Semiconductor Corp.",
        ticker="APXC",
        fiscal_period="Q3 FY2026",
        repository=repo,
        settings=settings,
        allow_local_math_fallback=True,
        mock_model_hook=_sse_hook,
    )

    asgi_app = deps["create_app"]()
    transport = httpx.ASGITransport(app=asgi_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get(
            "/api/audits/audit_sse_monotonic_01/stream",
            headers={"Authorization": "Bearer owner-valid-jwt"},
        )
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        assert resp.headers["cache-control"] == "no-cache"
        assert resp.headers["x-accel-buffering"] == "no"
        assert _TRACEPARENT_RE.match(resp.headers.get("traceparent", ""))

        frames = _parse_sse_payload(resp.text)
        assert len(frames) >= 8

        stage_frames = [payload for evt, payload in frames if evt == "stage"]
        observed_stages = [item["stage"] for item in stage_frames]
        stage_indices = [CANONICAL_STAGE_ORDER.index(st) for st in observed_stages]
        assert stage_indices == sorted(stage_indices)

        deduped_stages = [
            st for idx, st in enumerate(observed_stages) if idx == 0 or st != observed_stages[idx - 1]
        ]
        assert deduped_stages == CANONICAL_STAGE_ORDER

        final_evt, final_payload = frames[-1]
        assert final_evt == "complete"
        completed_report = AuditReport.model_validate(final_payload)
        assert completed_report.audit_id == "audit_sse_monotonic_01"
        assert len(completed_report.discrepancy_cards) == 1
        card_vm = completed_report.discrepancy_cards[0].verified_math
        assert verify_proof_hash(
            card_vm.pair_id,
            card_vm.python_code_executed,
            card_vm.sandbox_stdout,
            card_vm.sha256_proof_hash,
        )

        inflight_id = "audit_sse_inflight_pubsub"

        async def _producer() -> None:
            await asyncio.sleep(0.05)
            for st in CANONICAL_STAGE_ORDER:
                await repo.record_stage_event(
                    inflight_id,
                    PipelineStageEvent(
                        stage=st,  # type: ignore[arg-type]
                        status="COMPLETED",
                        detail=f"Live {st}",
                        timestamp_iso="2026-12-28T09:05:00Z",
                    ),
                )
            await repo.save_audit_report(
                _build_seeded_report(
                    inflight_id,
                    owner_uid="analyst_owner_01",
                    is_showcase=False,
                )
            )

        prod_task = asyncio.create_task(_producer())
        live_resp = await client.get(f"/api/audits/{inflight_id}/stream?token=owner-valid-jwt")
        await prod_task
        assert live_resp.status_code == 200
        live_frames = _parse_sse_payload(live_resp.text)
        assert live_frames[-1][0] == "complete"
        live_stages = [p["stage"] for e, p in live_frames if e == "stage"]
        assert live_stages == CANONICAL_STAGE_ORDER


@pytest.mark.asyncio
async def test_http_range_audio_and_pdf_rfc9110_conformance(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Verify RFC 9110 Range: bytes=0-127, suffix bytes=-64, HEAD, 416 out-of-bounds, and auth."""
    deps = _load_streaming_deps()
    monkeypatch.setenv("ADK_EVAL_MODE", "true")
    monkeypatch.setenv("VERICALL_USE_MEMORY_STORE", "true")
    monkeypatch.setenv("VERICALL_SKIP_GCS_UPLOAD", "true")
    monkeypatch.setenv("VERICALL_MEDIA_CACHE_DIR", str(tmp_path / "range_media"))
    deps["get_settings"].cache_clear()
    _install_mock_firebase_tokens(monkeypatch, deps["auth_mod"])

    settings = deps["Settings"](
        ADK_EVAL_MODE=True,
        VERICALL_USE_MEMORY_STORE=True,
        VERICALL_SKIP_GCS_UPLOAD=True,
    )
    repo = deps["reset_audit_repository"](settings)

    audit_id = "audit_rfc9110_media"
    pdf_raw = _sample_pdf_bytes(6)
    audio_raw = _sample_wav_bytes(num_samples=2048)

    deps["persist_and_upload_audit_media"](
        audit_id,
        pdf_bytes=pdf_raw,
        audio_bytes=audio_raw,
        audio_mime_type="audio/wav",
        settings=settings,
    )
    await repo.save_audit_report(
        _build_seeded_report(
            audit_id,
            owner_uid="analyst_owner_01",
            is_showcase=False,
        )
    )

    asgi_app = deps["create_app"]()
    transport = httpx.ASGITransport(app=asgi_app)
    auth_hdr = {"Authorization": "Bearer owner-valid-jwt"}

    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        assert (await client.get(f"/api/audits/{audit_id}/media/audio")).status_code == 401
        assert (
            await client.get(
                f"/api/audits/{audit_id}/media/pdf",
                headers={"Authorization": "Bearer intruder-valid-jwt"},
            )
        ).status_code == 403

        for kind, expected_bytes, expected_mime in (
            ("audio", audio_raw, "audio/wav"),
            ("pdf", pdf_raw, "application/pdf"),
        ):
            url = f"/api/audits/{audit_id}/media/{kind}"
            total = len(expected_bytes)

            head_full = await client.head(url, headers=auth_hdr)
            assert head_full.status_code == 200
            assert head_full.headers["accept-ranges"] == "bytes"
            assert int(head_full.headers["content-length"]) == total
            assert head_full.content == b""

            prefix_resp = await client.get(
                url,
                headers={**auth_hdr, "Range": "bytes=0-127"},
            )
            assert prefix_resp.status_code == 206
            assert prefix_resp.headers["accept-ranges"] == "bytes"
            assert prefix_resp.headers["content-range"] == f"bytes 0-127/{total}"
            assert int(prefix_resp.headers["content-length"]) == 128
            assert prefix_resp.headers["content-type"].startswith(expected_mime)
            assert prefix_resp.content == expected_bytes[:128]

            head_range = await client.head(
                url,
                headers={**auth_hdr, "Range": "bytes=0-127"},
            )
            assert head_range.status_code == 206
            assert head_range.headers["content-range"] == f"bytes 0-127/{total}"
            assert int(head_range.headers["content-length"]) == 128
            assert head_range.content == b""

            suffix_resp = await client.get(
                url,
                headers={**auth_hdr, "Range": "bytes=-64"},
            )
            assert suffix_resp.status_code == 206
            assert suffix_resp.headers["content-range"] == f"bytes {total - 64}-{total - 1}/{total}"
            assert int(suffix_resp.headers["content-length"]) == 64
            assert suffix_resp.content == expected_bytes[-64:]

            oob_resp = await client.get(
                url,
                headers={**auth_hdr, "Range": f"bytes={total + 500}-{total + 900}"},
            )
            assert oob_resp.status_code == 416
            assert oob_resp.headers["content-range"] == f"bytes */{total}"

            reversed_resp = await client.get(
                url,
                headers={**auth_hdr, "Range": "bytes=200-100"},
            )
            assert reversed_resp.status_code == 416

            invalid_unit_resp = await client.get(
                url,
                headers={**auth_hdr, "Range": "items=0-31"},
            )
            assert invalid_unit_resp.status_code == 416
