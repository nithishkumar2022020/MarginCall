"""Unit & integration tests for ADK 2.x Graph Workflow, bounded critic loop, SSE, Range media, and Live WS."""

from __future__ import annotations

import base64
import io
import json
from decimal import Decimal
from pathlib import Path
from typing import Any, AsyncGenerator

import httpx
import pytest
from fastapi.testclient import TestClient
from google.adk.agents.callback_context import CallbackContext
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types
from pypdf import PdfWriter

from orchestrator.agents.forensic_agents import SynthesizerDraft
from orchestrator.config import Settings, get_settings
from orchestrator.firestore_repo import reset_audit_repository
from orchestrator.main import create_app
from orchestrator.workflow import execute_forensic_audit_pipeline
from vericall_shared.hashing import compute_proof_hash
from vericall_shared.schemas import (
    AudioClaim,
    AudioExtractionResult,
    CriticAuditVerdict,
    CriticCardCheck,
    DiscrepancyCard,
    FilingExtractionResult,
    FilingMetric,
    HistoricalClaimMatch,
    HistoricalDriftResult,
    MathVerificationBatchInput,
    VerifiedMath,
    VerifiedMathBatch,
)


def _create_sample_pdf(num_pages: int = 6) -> bytes:
    writer = PdfWriter()
    for _ in range(num_pages):
        writer.add_blank_page(width=612, height=792)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _create_sample_wav() -> bytes:
    # Minimal valid RIFF/WAVE PCM16 16kHz header + 320 bytes of audio samples
    pcm_data = b"\x00\x01" * 160
    data_size = len(pcm_data)
    riff_size = 36 + data_size
    header = (
        b"RIFF"
        + riff_size.to_bytes(4, "little")
        + b"WAVEfmt "
        + (16).to_bytes(4, "little")
        + (1).to_bytes(2, "little")
        + (1).to_bytes(2, "little")
        + (16000).to_bytes(4, "little")
        + (32000).to_bytes(4, "little")
        + (2).to_bytes(2, "little")
        + (16).to_bytes(2, "little")
        + b"data"
        + data_size.to_bytes(4, "little")
    )
    return header + pcm_data


def _llm_json_response(model_obj: Any) -> LlmResponse:
    text_json = (
        model_obj.model_dump_json() if hasattr(model_obj, "model_dump_json") else json.dumps(model_obj)
    )
    return LlmResponse(
        content=types.Content(
            role="model",
            parts=[types.Part.from_text(text=text_json)],
        )
    )


def _sample_extractions() -> tuple[AudioExtractionResult, FilingExtractionResult, HistoricalDriftResult]:
    audio = AudioExtractionResult(
        claims=[
            AudioClaim(
                claim_id="clm_gm_1",
                speaker_role="CFO",
                verbatim_quote="Uh, well, on an adjusted run-rate basis our gross margin expanded 120 bps year over year.",
                timestamp_mm_ss="02:14",
                audio_timestamp_sec=134.0,
                audio_end_sec=146.5,
                vocal_hedging_score=0.82,
                acoustic_markers=["hesitation_cluster", "qualifier_stacking"],
                metric_target="Gross Margin",
                claimed_value_raw="+120 bps",
                comparison_basis="YoY",
            ),
            AudioClaim(
                claim_id="clm_rev_ctrl",
                speaker_role="CEO",
                verbatim_quote="Total quarterly revenue grew 12.0% year over year to $560.0 million.",
                timestamp_mm_ss="00:48",
                audio_timestamp_sec=48.0,
                audio_end_sec=56.0,
                vocal_hedging_score=0.08,
                acoustic_markers=[],
                metric_target="Total Revenue",
                claimed_value_raw="12.0%",
                comparison_basis="YoY",
            ),
        ],
        overall_hedging_index=0.45,
        call_duration_sec=180.0,
    )

    filing = FilingExtractionResult(
        company_name="Apex Semiconductor Corp.",
        ticker="APEX",
        jurisdiction="US_10Q",
        fiscal_period="Q3 FY26",
        metrics=[
            FilingMetric(
                metric_id="met_gm_gaap",
                metric_name="GAAP Gross Margin",
                statement_or_table="Condensed Consolidated Statements of Operations",
                page_number=4,
                current_period_value=Decimal("57.15"),
                prior_period_value=Decimal("58.00"),
                comparison_basis="YoY",
                unit="PCT",
                accounting_standard="US-GAAP",
                footnote_ref="Note 7",
                footnote_disclosure_risk="Excludes $42M inventory write-down shifted to Non-GAAP bridge.",
            ),
            FilingMetric(
                metric_id="met_rev_gaap",
                metric_name="Total Revenue",
                statement_or_table="Condensed Consolidated Statements of Operations",
                page_number=3,
                current_period_value=Decimal("560.00"),
                prior_period_value=Decimal("500.00"),
                comparison_basis="YoY",
                unit="USD_MILLIONS",
                accounting_standard="US-GAAP",
            ),
        ],
    )

    drift = HistoricalDriftResult(
        matches=[
            HistoricalClaimMatch(
                prior_period="Q2 FY26",
                speaker_or_section="CFO",
                prior_quote="Gross margin headwinds are strictly a one-time Q2 logistics blip.",
                prior_reported_value=57.8,
                unit="PCT",
                cosine_similarity=0.89,
                drift_classification="REPEATED_ONE_OFF",
            )
        ],
        narrative_drift_summary="Repeated temporary margin headwind narrative across Q2 and Q3.",
    )
    return audio, filing, drift


@pytest.mark.asyncio
async def test_adk_workflow_fanout_joinnode_a2a_and_bounded_critic_refinement(tmp_path: Path) -> None:
    """Verify 3-branch ADK Workflow fan-out, JoinNode barrier, A2A JSON-RPC call, and 2-pass critic refinement."""
    settings = Settings(
        VERICALL_USE_MEMORY_STORE=True,
        VERICALL_SKIP_GCS_UPLOAD=True,
        SERVICE_B_URL="http://service-b.internal:8081",
        THOROUGH_MAX_CRITIC_ITERATIONS=3,
    )
    repo = reset_audit_repository(settings)
    audio_res, filing_res, drift_res = _sample_extractions()

    # Mock Service B A2A JSON-RPC server verifying W3C traceparent header & returning SHA-256 sealed math
    a2a_requests: list[httpx.Request] = []

    def _service_b_transport(request: httpx.Request) -> httpx.Response:
        a2a_requests.append(request)
        assert request.headers.get("traceparent", "").startswith("00-")

        if request.url.path.endswith("/agent-card.json"):
            # Return non-200 so client exercises direct A2A JSON-RPC `/a2a/math_verifier` path cleanly
            return httpx.Response(404)

        if request.url.path == "/a2a/math_verifier":
            rpc_body = json.loads(request.content.decode("utf-8"))
            batch_json = rpc_body["params"]["message"]["parts"][0]["text"]
            batch_in = MathVerificationBatchInput.model_validate_json(batch_json)

            out_items: list[VerifiedMath] = []
            for p in batch_in.pairs:
                is_gm = "margin" in p.metric_name.lower()
                code = (
                    "from decimal import Decimal\nprint({'bps': -85})"
                    if is_gm
                    else "print({'pct': '12.00'})"
                )
                stdout = "{'bps': -85}" if is_gm else "{'pct': '12.00'}"
                out_items.append(
                    VerifiedMath(
                        pair_id=p.pair_id,
                        claim_id=p.claim_id,
                        metric_id=p.metric_id,
                        metric_name=p.metric_name,
                        computed_pct_delta=Decimal("-1.47") if is_gm else Decimal("12.00"),
                        computed_bps_delta=-85 if is_gm else 1200,
                        forensic_ratios={"bridge_spread_bps": "205"} if is_gm else {},
                        discrepancy_detected=is_gm,
                        materiality_summary="GAAP GM compressed -85 bps vs claimed +120 bps"
                        if is_gm
                        else "Exact match",
                        python_code_executed=code,
                        sandbox_stdout=stdout,
                        sha256_proof_hash=compute_proof_hash(p.pair_id, code, stdout),
                    )
                )
            verified_batch = VerifiedMathBatch(results=out_items)
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": rpc_body["id"],
                    "result": {
                        "kind": "message",
                        "role": "agent",
                        "parts": [{"kind": "text", "text": verified_batch.model_dump_json()}],
                    },
                },
            )
        return httpx.Response(404)

    service_b_client = httpx.AsyncClient(
        auth=None,
        transport=httpx.MockTransport(_service_b_transport),
    )
    # Wrap with GoogleIdTokenAuth to verify header injection
    from orchestrator.auth import GoogleIdTokenAuth

    service_b_client._auth = GoogleIdTokenAuth(settings.SERVICE_B_URL)

    invocation_counts = {
        "audio_analyst": 0,
        "filing_extractor": 0,
        "historical_drift": 0,
        "synthesizer": 0,
        "critic": 0,
    }

    async def _mock_hook(
        agent_name: str,
        callback_context: CallbackContext,
        llm_request: LlmRequest,
    ) -> LlmResponse:
        invocation_counts[agent_name] += 1
        if agent_name == "audio_analyst":
            return _llm_json_response(audio_res)
        if agent_name == "filing_extractor":
            return _llm_json_response(filing_res)
        if agent_name == "historical_drift":
            return _llm_json_response(drift_res)
        if agent_name == "synthesizer":
            verified_batch = VerifiedMathBatch.model_validate(
                callback_context.state["verified_math_batch"]
            )
            gm_math = verified_batch.results[0]
            rev_math = verified_batch.results[1]

            good_card = DiscrepancyCard(
                card_id="card_gm_spin",
                severity="CRITICAL",
                category="MARGIN_BRIDGE_SPIN",
                headline="CFO Claimed +120 bps Gross Margin Expansion While GAAP Compressed -85 bps",
                metric_name="GAAP Gross Margin",
                audio_claim=audio_res.claims[0],
                filing_reality=filing_res.metrics[0],
                verified_math=gm_math.model_copy(
                    update={
                        "python_code_executed": "<sealed_by_service_b>",
                        "sandbox_stdout": "<sealed_by_service_b>",
                    }
                ),
                historical_drift=drift_res.matches,
                forensic_analysis="205 bps spread between Non-GAAP spin and Condensed Consolidated GAAP statement.",
            )
            if invocation_counts["synthesizer"] == 1:
                # Pass 1 intentionally includes a false-positive control card to trigger critic "refine" loop!
                bad_control_card = DiscrepancyCard(
                    card_id="card_false_positive_rev",
                    severity="MEDIUM",
                    category="GUIDANCE_WALKBACK",
                    headline="False Positive Revenue Card",
                    metric_name="Total Revenue",
                    audio_claim=audio_res.claims[1],
                    filing_reality=filing_res.metrics[1],
                    verified_math=rev_math,
                    historical_drift=[],
                    forensic_analysis="Should be rejected by compliance critic.",
                )
                return _llm_json_response(
                    SynthesizerDraft(
                        executive_credibility_index=62,
                        executive_summary="Pass 1 draft with unverified control card.",
                        discrepancy_cards=[good_card, bad_control_card],
                    )
                )

            # Pass 2 removes the rejected false-positive control card!
            return _llm_json_response(
                SynthesizerDraft(
                    executive_credibility_index=68,
                    executive_summary="Pass 2 refined forensic ledger with verified GAAP margin spin.",
                    discrepancy_cards=[good_card],
                )
            )

        if agent_name == "critic":
            if invocation_counts["critic"] == 1:
                return _llm_json_response(
                    CriticAuditVerdict(
                        approved=False,
                        iteration=1,
                        checks=[
                            CriticCardCheck(
                                card_id="card_gm_spin",
                                quote_verified=True,
                                page_verified=True,
                                unit_parity_verified=True,
                                math_hash_verified=True,
                                materiality_threshold_met=True,
                            ),
                            CriticCardCheck(
                                card_id="card_false_positive_rev",
                                quote_verified=True,
                                page_verified=True,
                                unit_parity_verified=True,
                                math_hash_verified=True,
                                materiality_threshold_met=False,
                                rejection_reason="Control revenue claim matches GAAP 12.0% exactly.",
                            ),
                        ],
                        rejected_card_ids=["card_false_positive_rev"],
                        refinement_directives="Drop card_false_positive_rev; keep card_gm_spin.",
                    )
                )
            return _llm_json_response(
                CriticAuditVerdict(
                    approved=True,
                    iteration=2,
                    checks=[
                        CriticCardCheck(
                            card_id="card_gm_spin",
                            quote_verified=True,
                            page_verified=True,
                            unit_parity_verified=True,
                            math_hash_verified=True,
                            materiality_threshold_met=True,
                        )
                    ],
                    rejected_card_ids=[],
                    refinement_directives="",
                )
            )
        raise AssertionError(f"Unexpected agent: {agent_name}")

    try:
        report = await execute_forensic_audit_pipeline(
            dataset_key="US_10Q",
            pdf_bytes=_create_sample_pdf(6),
            audio_bytes=_create_sample_wav(),
            audit_id="audit_unit_loop_test",
            owner_uid="analyst_uid_1",
            is_showcase=False,
            mode="thorough",
            repository=repo,
            settings=settings,
            service_b_http_client=service_b_client,
            mock_model_hook=_mock_hook,
        )
    finally:
        await service_b_client.aclose()

    # Parallel fan-out ran once each; bounded critique loop ran 2 passes!
    assert invocation_counts == {
        "audio_analyst": 1,
        "filing_extractor": 1,
        "historical_drift": 1,
        "synthesizer": 2,
        "critic": 2,
    }
    assert any(r.url.path == "/a2a/math_verifier" for r in a2a_requests)
    assert report.critic_passes_completed == 2
    assert len(report.discrepancy_cards) == 1
    assert report.discrepancy_cards[0].card_id == "card_gm_spin"
    assert report.discrepancy_cards[0].verified_math.computed_bps_delta == -85
    assert (
        report.discrepancy_cards[0].verified_math.python_code_executed
        == "from decimal import Decimal\nprint({'bps': -85})"
    )
    assert report.discrepancy_cards[0].verified_math.sandbox_stdout == "{'bps': -85}"

    stages_seen = [e.stage for e in report.pipeline_events]
    for required_stage in (
        "SECURITY_SCREEN",
        "FANOUT_EXTRACTION",
        "EXTRACTION_BARRIER",
        "A2A_MATH_SANDBOX",
        "FORENSIC_SYNTHESIS",
        "CRITIC_AUDIT",
        "SEALED",
    ):
        assert required_stage in stages_seen


def test_fastapi_routes_auth_boundaries_sse_range_media_feedback_and_live_ws(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Verify REST endpoints, showcase vs private auth, HTTP 206 Range media, SSE stream, feedback, and Live WS."""
    monkeypatch.setenv("VERICALL_USE_MEMORY_STORE", "true")
    monkeypatch.setenv("VERICALL_SKIP_GCS_UPLOAD", "true")
    monkeypatch.setenv("VERICALL_MEDIA_CACHE_DIR", str(tmp_path / "media_cache"))
    get_settings.cache_clear()
    settings = get_settings()
    reset_audit_repository(settings)

    # Mock Firebase verify_id_token
    def _mock_verify_token(token: str, check_revoked: bool = False) -> dict[str, Any]:
        if token == "valid-analyst-token":
            return {"uid": "analyst_007", "firebase": {"sign_in_provider": "anonymous"}}
        if token == "other-user-token":
            return {"uid": "intruder_999", "firebase": {"sign_in_provider": "google.com"}}
        raise ValueError("Invalid token")

    monkeypatch.setattr("orchestrator.auth.ensure_firebase_initialized", lambda *a, **kw: None)
    monkeypatch.setattr("orchestrator.auth.firebase_auth.verify_id_token", _mock_verify_token)

    audio_res, filing_res, drift_res = _sample_extractions()

    async def _fast_mock_hook(
        agent_name: str,
        callback_context: CallbackContext,
        llm_request: LlmRequest,
    ) -> LlmResponse:
        if agent_name == "audio_analyst":
            return _llm_json_response(audio_res)
        if agent_name == "filing_extractor":
            return _llm_json_response(filing_res)
        if agent_name == "historical_drift":
            return _llm_json_response(drift_res)
        if agent_name == "synthesizer":
            vb = VerifiedMathBatch.model_validate(callback_context.state["verified_math_batch"])
            card = DiscrepancyCard(
                card_id="card_1",
                severity="CRITICAL",
                category="MARGIN_BRIDGE_SPIN",
                headline="GAAP Gross Margin Contraction Masked by Non-GAAP Spin",
                metric_name="GAAP Gross Margin",
                audio_claim=audio_res.claims[0],
                filing_reality=filing_res.metrics[0],
                verified_math=vb.results[0],
                historical_drift=drift_res.matches,
                forensic_analysis="Verified -85 bps GAAP compression.",
            )
            return _llm_json_response(
                SynthesizerDraft(
                    executive_credibility_index=64,
                    executive_summary="Institutional audit summary.",
                    discrepancy_cards=[card],
                )
            )
        return _llm_json_response(
            CriticAuditVerdict(
                approved=True,
                iteration=1,
                checks=[
                    CriticCardCheck(
                        card_id="card_1",
                        quote_verified=True,
                        page_verified=True,
                        unit_parity_verified=True,
                        math_hash_verified=True,
                        materiality_threshold_met=True,
                    )
                ],
            )
        )

    async def _fake_live_stream(
        report: Any,
        live_queue: Any,
        run_config: Any,
    ) -> AsyncGenerator[Any, None]:
        # Wait for one upstream message on LiveRequestQueue, then emit audio + transcripts + turn_complete
        req = await live_queue.get()
        assert req is not None

        class _Tr:
            def __init__(self, text: str, finished: bool) -> None:
                self.text = text
                self.finished = finished

        class _Evt:
            def __init__(self, **kw: Any) -> None:
                for k, v in kw.items():
                    setattr(self, k, v)

        pcm_24k = b"\x10\x00" * 120
        yield _Evt(
            input_transcription=_Tr("What happened to gross margin?", True),
            content=types.Content(
                role="model",
                parts=[
                    types.Part(
                        inline_data=types.Blob(
                            mime_type="audio/pcm;rate=24000",
                            data=pcm_24k,
                        )
                    )
                ],
            ),
            output_transcription=_Tr(
                "On page 4, GAAP gross margin compressed 85 bps versus the CFO's +120 bps Non-GAAP claim at 02:14.",
                True,
            ),
            interrupted=False,
            turn_complete=True,
        )

    fastapi_app = create_app()
    fastapi_app.state.workflow_overrides = {
        "allow_local_math_fallback": True,
        "mock_model_hook": _fast_mock_hook,
    }
    fastapi_app.state.live_stream_override = _fake_live_stream

    pdf_bytes = _create_sample_pdf(5)
    wav_bytes = _create_sample_wav()

    with TestClient(fastapi_app) as client:
        # 1. Healthz
        hz = client.get("/api/healthz")
        assert hz.status_code == 200
        assert hz.json()["service"] == "vericall-orchestrator"
        assert "traceparent" in hz.headers

        # 2. Unauthenticated POST /api/audits/run -> 401
        unauth_run = client.post("/api/audits/run", json={"dataset_key": "US_10Q", "mode": "fast"})
        assert unauth_run.status_code == 401

        # 3. Authenticated multipart POST /api/audits/run -> 200 AuditReport
        auth_headers = {"Authorization": "Bearer valid-analyst-token"}
        run_resp = client.post(
            "/api/audits/run",
            headers=auth_headers,
            data={"dataset_key": "US_10Q", "mode": "fast", "ticker": "APEX"},
            files={
                "pdf_file": ("filing.pdf", pdf_bytes, "application/pdf"),
                "audio_file": ("audio.wav", wav_bytes, "audio/wav"),
            },
        )
        assert run_resp.status_code == 200, run_resp.text
        created_report = run_resp.json()
        private_audit_id = created_report["audit_id"]
        assert created_report["owner_uid"] == "analyst_007"
        assert created_report["is_showcase"] is False

        # 4. Private audit enforces auth & owner_uid
        assert client.get(f"/api/audits/{private_audit_id}").status_code == 401
        assert (
            client.get(
                f"/api/audits/{private_audit_id}",
                headers={"Authorization": "Bearer other-user-token"},
            ).status_code
            == 403
        )
        assert client.get(f"/api/audits/{private_audit_id}", headers=auth_headers).status_code == 200

        # 5. HTTP 206 Range media streaming for PDF & audio
        range_resp = client.get(
            f"/api/audits/{private_audit_id}/media/pdf",
            headers={**auth_headers, "Range": "bytes=0-31"},
        )
        assert range_resp.status_code == 206
        assert range_resp.headers["Accept-Ranges"] == "bytes"
        assert range_resp.headers["Content-Range"] == f"bytes 0-31/{len(pdf_bytes)}"
        assert len(range_resp.content) == 32

        # 6. SSE /stream replays recorded stage + complete events
        sse_resp = client.get(
            f"/api/audits/{private_audit_id}/stream",
            headers=auth_headers,
        )
        assert sse_resp.status_code == 200
        assert "event: stage" in sse_resp.text
        assert "event: complete" in sse_resp.text

        # 7. Seeded Reviewer Feedback Tags
        fb_resp = client.post(
            f"/api/audits/{private_audit_id}/feedback",
            headers=auth_headers,
            json={"tag": "Better Math Proof", "card_id": "card_1"},
        )
        assert fb_resp.status_code == 200
        assert fb_resp.json()["feedback_counts"]["Better Math Proof"] == 1

        # 8. Showcase audit allows unauthenticated GET + Range media, while Live WS still requires token
        repo = reset_audit_repository(settings)
        from vericall_shared.schemas import AuditReport

        showcase_doc = AuditReport.model_validate(
            {
                **created_report,
                "audit_id": "showcase_us_10q",
                "is_showcase": True,
                "owner_uid": "PUBLIC_SHOWCASE",
            }
        )
        import asyncio

        asyncio.run(repo.save_audit_report(showcase_doc))
        # Copy media for showcase_us_10q
        sc_dir = Path(settings.local_media_cache_dir) / "showcase_us_10q"
        sc_dir.mkdir(parents=True, exist_ok=True)
        (sc_dir / "filing.pdf").write_bytes(pdf_bytes)
        (sc_dir / "audio.wav").write_bytes(wav_bytes)

        public_get = client.get("/api/audits/showcase_us_10q")
        assert public_get.status_code == 200
        public_audio_range = client.get(
            "/api/audits/showcase_us_10q/media/audio",
            headers={"Range": "bytes=0-63"},
        )
        assert public_audio_range.status_code == 206
        assert len(public_audio_range.content) == 64

        # 9. Live Copilot WebSocket (/api/audits/showcase_us_10q/live?token=...)
        with client.websocket_connect(
            "/api/audits/showcase_us_10q/live?token=valid-analyst-token"
        ) as ws:
            ready_frame = ws.receive_json()
            assert ready_frame["type"] == "ready"
            assert ready_frame["model"] == "gemini-3.8-live"

            ws.send_json({"type": "activity_start"})
            ws.send_json(
                {
                    "type": "audio_pcm16_16k",
                    "data": base64.b64encode(b"\x01\x00" * 80).decode("ascii"),
                }
            )
            ws.send_json({"type": "activity_end"})

            received_types: list[str] = []
            while True:
                msg = ws.receive_json()
                received_types.append(msg["type"])
                if msg["type"] == "output_transcript":
                    assert "85 bps" in msg["text"]
                if msg["type"] == "turn_complete":
                    break

            assert "audio_pcm16_24k" in received_types
            assert "input_transcript" in received_types
            assert "output_transcript" in received_types
            assert "turn_complete" in received_types
            ws.send_json({"type": "close"})


@pytest.mark.asyncio
async def test_bigquery_drift_embedding_seeding_and_vector_search(tmp_path: Path) -> None:
    """Verify gemini-embedding-2 (768-dim) seeding and BigQuery VECTOR_SEARCH query execution."""
    from orchestrator.bigquery_drift import (
        query_historical_drift,
        seed_quarterly_corpus_to_bigquery,
    )

    sample_dir = tmp_path / "us_10q_sample"
    sample_dir.mkdir(parents=True)
    (sample_dir / "history_q1_q2.jsonl").write_text(
        json.dumps(
            {
                "doc_id": "HPQ-Q1-1",
                "ticker": "HPQ",
                "jurisdiction": "US_10Q",
                "fiscal_period": "Q1 FY26",
                "metric_category": "Inventory",
                "speaker_or_section": "CEO",
                "narrative_text": "Ending inventory rose solely due to a temporary one-off logistics headwind.",
                "reported_value": 8737.0,
                "unit": "USD_MILLIONS",
                "source_page": 4,
            }
        )
        + "\n",
        encoding="utf-8",
    )

    embed_calls: list[dict[str, Any]] = []

    class _FakeEmb:
        def __init__(self) -> None:
            self.values = [0.05] * 768

    class _FakeEmbResp:
        def __init__(self, count: int) -> None:
            self.embeddings = [_FakeEmb() for _ in range(count)]

    class _FakeModels:
        def embed_content(self, *, model: str, contents: list[str], config: Any) -> _FakeEmbResp:
            embed_calls.append({"model": model, "count": len(contents), "config": config})
            return _FakeEmbResp(len(contents))

    class _FakeGenAiClient:
        def __init__(self) -> None:
            self.models = _FakeModels()

    loaded_batches: list[list[dict[str, Any]]] = []
    executed_queries: list[str] = []

    class _FakeJob:
        def __init__(self, rows: list[dict[str, Any]] | None = None) -> None:
            self._rows = rows or []

        def result(self) -> list[dict[str, Any]]:
            return self._rows

    class _FakeBqClient:
        def query(self, sql: str, job_config: Any = None) -> _FakeJob:
            executed_queries.append(sql)
            if "VECTOR_SEARCH" in sql:
                return _FakeJob(
                    [
                        {
                            "fiscal_period": "Q1 FY26",
                            "speaker_or_section": "CEO",
                            "narrative_text": "Strictly a temporary one-off logistics headwind.",
                            "reported_value": 8737.0,
                            "unit": "USD_MILLIONS",
                            "metric_category": "Inventory",
                            "cosine_similarity": 0.934,
                        }
                    ]
                )
            return _FakeJob([])

        def load_table_from_json(
            self, rows: list[dict[str, Any]], table_fqn: str, job_config: Any = None
        ) -> _FakeJob:
            loaded_batches.append(rows)
            return _FakeJob()

    fake_genai = _FakeGenAiClient()
    fake_bq = _FakeBqClient()
    cfg = Settings(VERICALL_USE_MEMORY_STORE=False)

    seeded_count = seed_quarterly_corpus_to_bigquery(
        tmp_path,
        settings=cfg,
        bq_client=fake_bq,
        genai_client=fake_genai,
    )
    assert seeded_count == 1
    assert embed_calls[0]["model"] == "gemini-embedding-2"
    assert len(loaded_batches[0][0]["embedding"]) == 768

    drift_res = query_historical_drift(
        ticker="HPQ",
        jurisdiction="US_10Q",
        claim_queries=["temporary one-off memory safety-stock headwind"],
        settings=cfg,
        bq_client=fake_bq,
        genai_client=fake_genai,
    )
    assert any("VECTOR_SEARCH" in sql for sql in executed_queries)
    assert len(drift_res.matches) == 1
    assert drift_res.matches[0].drift_classification == "REPEATED_ONE_OFF"
    assert drift_res.matches[0].cosine_similarity == pytest.approx(0.934)


@pytest.mark.asyncio
async def test_a2a_math_verifier_shards_large_batches_concurrently_in_order() -> None:
    """Verify >2-pair MathVerificationBatchInput is sharded into <=2-pair chunks with max concurrency 3."""
    import asyncio
    from orchestrator.agents.a2a_math_client import invoke_service_b_math_verifier
    from vericall_shared.schemas import MathVerificationPairInput

    pairs = [
        MathVerificationPairInput(
            pair_id=f"pair_{idx}",
            claim_id=f"clm_{idx}",
            metric_id=f"met_{idx}",
            metric_name=f"Metric {idx}",
            executive_claim_text=f"Claim {idx}",
            claimed_numeric=Decimal("10.0"),
            current_period_value=Decimal("10.0"),
            prior_period_value=Decimal("9.0"),
            unit="PCT",
        )
        for idx in range(7)
    ]
    batch_in = MathVerificationBatchInput(audit_id="audit_shard_test", pairs=pairs)

    in_flight = 0
    max_observed_in_flight = 0
    observed_shard_sizes: list[int] = []
    observed_a2a_versions: list[str] = []

    async def _async_handler(request: httpx.Request) -> httpx.Response:
        nonlocal in_flight, max_observed_in_flight
        if request.url.path.endswith("/agent-card.json"):
            return httpx.Response(404)

        in_flight += 1
        max_observed_in_flight = max(max_observed_in_flight, in_flight)
        try:
            await asyncio.sleep(0.02)
            observed_a2a_versions.append(request.headers.get("A2A-Version", ""))
            rpc_body = json.loads(request.content.decode("utf-8"))
            msg_text = rpc_body["params"]["message"]["parts"][0]["text"]
            shard_req = MathVerificationBatchInput.model_validate_json(msg_text)
            observed_shard_sizes.append(len(shard_req.pairs))

            out_items = [
                VerifiedMath(
                    pair_id=p.pair_id,
                    claim_id=p.claim_id,
                    metric_id=p.metric_id,
                    metric_name=p.metric_name,
                    computed_pct_delta=Decimal("11.11"),
                    computed_bps_delta=100,
                    forensic_ratios={"bps": "100"},
                    discrepancy_detected=False,
                    materiality_summary="Consistent",
                    python_code_executed="print(100)",
                    sandbox_stdout="100",
                    sha256_proof_hash=compute_proof_hash(p.pair_id, "print(100)", "100"),
                )
                for p in shard_req.pairs
            ]
            vb = VerifiedMathBatch(results=out_items)
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": rpc_body["id"],
                    "result": {
                        "message": {
                            "role": "ROLE_AGENT",
                            "parts": [{"text": vb.model_dump_json()}],
                        }
                    },
                },
            )
        finally:
            in_flight -= 1

    cfg = Settings(SERVICE_B_URL="http://service-b.internal:8081", VERICALL_USE_MEMORY_STORE=True)
    async with httpx.AsyncClient(transport=httpx.MockTransport(_async_handler)) as mock_client:
        merged = await invoke_service_b_math_verifier(batch_in, settings=cfg, http_client=mock_client)

    # 7 pairs -> 4 shards of sizes [2, 2, 2, 1], max concurrency <= 3, merged in exact 0..6 order!
    assert sorted(observed_shard_sizes) == [1, 2, 2, 2]
    assert max(observed_shard_sizes) <= 2
    assert 2 <= max_observed_in_flight <= 3
    assert all(v == "1.0" for v in observed_a2a_versions)
    assert [r.pair_id for r in merged.results] == [f"pair_{i}" for i in range(7)]
