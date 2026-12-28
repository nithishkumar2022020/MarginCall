"""Integration & A2A conformance tests for VeriCall Service B (`vericall-math-verifier`)."""

from __future__ import annotations

from decimal import Decimal
import os
import re

# Ensure Gemini Enterprise configuration for live ADK + BuiltInCodeExecutor tests
os.environ["GOOGLE_GENAI_USE_ENTERPRISE"] = "true"
os.environ["GOOGLE_CLOUD_PROJECT"] = "gemini-sprints26hyd-1328"
os.environ["GOOGLE_CLOUD_LOCATION"] = "global"

from google.adk.agents.remote_a2a_agent import RemoteA2aAgent
from google.adk.runners import InMemoryRunner
from google.genai import types
import httpx
import pytest

from math_verifier.agent import root_agent, seal_cryptographic_hashes
from math_verifier.server import app
from vericall_shared.hashing import compute_proof_hash
from vericall_shared.schemas import (
    MathVerificationBatchInput,
    MathVerificationPairInput,
    VerifiedMath,
    VerifiedMathBatch,
)


@pytest.mark.asyncio
async def test_healthz_and_all_agent_card_discovery_endpoints() -> None:
    """Verify `/healthz` and all three A2A discovery card paths serialize protobuf AgentCard cleanly."""
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://localhost:8081",
        ) as client:
            health_resp = await client.get("/healthz")
            assert health_resp.status_code == 200
            health_data = health_resp.json()
            assert health_data["status"] == "ok"
            assert health_data["service"] == "vericall-math-verifier"
            assert health_data["a2a_rpc_path"] == "/a2a/math_verifier"

            discovery_paths = [
                "/a2a/math_verifier/.well-known/agent-card.json",
                "/.well-known/agent-card.json",
                "/.well-known/agent.json",
            ]
            for path in discovery_paths:
                resp = await client.get(
                    path,
                    headers={
                        "X-Forwarded-Proto": "https",
                        "X-Forwarded-Host": "vericall-math-verifier.a.run.app",
                    },
                )
                assert resp.status_code == 200, f"Failed GET {path}: {resp.text}"
                card = resp.json()
                assert card["name"] == "math_verifier"
                assert "supportedInterfaces" in card
                assert (
                    card["supportedInterfaces"][0]["url"]
                    == "https://vericall-math-verifier.a.run.app/a2a/math_verifier"
                )
                assert card["supportedInterfaces"][0]["protocolBinding"] == "JSONRPC"


@pytest.mark.asyncio
async def test_w3c_traceparent_propagation_header_handling() -> None:
    """Verify incoming W3C `traceparent` trace ID is extracted, bound to OTel span, and echoed back."""
    expected_trace_id = "4bf92f3577b34da6a3ce929d0e0e4736"
    incoming_traceparent = f"00-{expected_trace_id}-00f067aa0ba902b7-01"

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://localhost:8081",
        ) as client:
            resp = await client.get(
                "/healthz",
                headers={"traceparent": incoming_traceparent},
            )
            assert resp.status_code == 200
            assert resp.json()["trace_id"] == expected_trace_id
            assert resp.headers.get("x-cloud-trace-id") == expected_trace_id
            returned_traceparent = resp.headers.get("traceparent", "")
            assert re.match(
                rf"^00-{expected_trace_id}-[0-9a-f]{{16}}-01$",
                returned_traceparent,
            )


def test_deterministic_sha256_hash_sealer_overwrites_forged_hash() -> None:
    """Verify Stage 3 `seal_cryptographic_hashes` overwrites any LLM placeholder hash deterministically."""

    class _StubContext:
        state: dict[str, str] = {}

    unsealed = VerifiedMathBatch(
        results=[
            VerifiedMath(
                pair_id="pair_001",
                claim_id="claim_001",
                metric_id="metric_001",
                metric_name="Operating Margin",
                computed_pct_delta=Decimal("-9.89"),
                computed_bps_delta=-180,
                forensic_ratios={"gaap_to_nongaap_bridge_bps": "810"},
                discrepancy_detected=True,
                materiality_summary="GAAP margin contracted 180 bps YoY despite claimed +250 bps Non-GAAP expansion.",
                python_code_executed="from decimal import Decimal\nprint(Decimal('16.40') - Decimal('18.20'))",
                sandbox_stdout="-1.80",
                sha256_proof_hash="0" * 64,
            )
        ]
    )

    events = list(seal_cryptographic_hashes(_StubContext(), unsealed))  # type: ignore[arg-type]
    assert len(events) == 2

    msg_event, out_event = events
    assert msg_event.content is not None
    assert len(msg_event.content.parts) == 1
    parsed_from_msg = VerifiedMathBatch.model_validate_json(msg_event.content.parts[0].text)

    expected_hash = compute_proof_hash(
        "pair_001",
        "from decimal import Decimal\nprint(Decimal('16.40') - Decimal('18.20'))",
        "-1.80",
    )
    assert parsed_from_msg.results[0].sha256_proof_hash == expected_hash
    assert isinstance(out_event.output, VerifiedMathBatch)
    assert out_event.output.results[0].sha256_proof_hash == expected_hash


def test_verified_pairs_and_multipair_forensic_ratios_extraction() -> None:
    """Verify `_extract_forensic_ratios_from_stdout` and `seal_cryptographic_hashes` extract
    `forensic_ratios` across `verified_pairs` / custom wrapper keys and multi-pair batches.
    """
    ground_code = "from decimal import Decimal\n# batch decimal script"
    ground_stdout = """{
      "audit_id": "audit_multi",
      "verified_pairs": [
        {
          "pair_id": "pair_alpha",
          "forensic_ratios": {
            "period_bps_delta": "-180 bps",
            "DIO_days": "20.63"
          }
        },
        {
          "pair_id": "pair_beta",
          "forensic_ratios": {
            "DSO_days": "64.20",
            "FCF_conversion_pct": "71.50%"
          }
        }
      ]
    }"""

    class _MultiStubContext:
        state: dict[str, str] = {
            "sandbox_python_code": ground_code,
            "sandbox_stdout": ground_stdout,
        }

    unsealed_multi = VerifiedMathBatch(
        results=[
            VerifiedMath(
                pair_id="pair_alpha",
                claim_id="c_alpha",
                metric_id="m_alpha",
                metric_name="Operating Margin",
                computed_pct_delta=Decimal("-9.89"),
                computed_bps_delta=-180,
                forensic_ratios={},
                discrepancy_detected=True,
                materiality_summary="Margin contracted 180 bps.",
                python_code_executed="",
                sandbox_stdout="",
                sha256_proof_hash="0" * 64,
            ),
            VerifiedMath(
                pair_id="pair_beta",
                claim_id="c_beta",
                metric_id="m_beta",
                metric_name="Trade Receivables",
                computed_pct_delta=Decimal("18.40"),
                computed_bps_delta=1840,
                forensic_ratios={},
                discrepancy_detected=True,
                materiality_summary="DSO stretched to 64.20 days.",
                python_code_executed="",
                sandbox_stdout="",
                sha256_proof_hash="0" * 64,
            ),
        ]
    )

    events = list(seal_cryptographic_hashes(_MultiStubContext(), unsealed_multi))  # type: ignore[arg-type]
    sealed_batch = events[-1].output
    assert isinstance(sealed_batch, VerifiedMathBatch)
    assert len(sealed_batch.results) == 2

    r_alpha, r_beta = sealed_batch.results
    assert r_alpha.forensic_ratios["DIO_days"] == "20.63"
    assert r_alpha.forensic_ratios["period_bps_delta"] == "-180 bps"
    assert r_beta.forensic_ratios["DSO_days"] == "64.20"
    assert r_beta.forensic_ratios["FCF_conversion_pct"] == "71.50%"

    for item in (r_alpha, r_beta):
        assert item.python_code_executed == ground_code
        assert item.sandbox_stdout == ground_stdout.strip()
        assert item.sha256_proof_hash == compute_proof_hash(
            item.pair_id,
            ground_code,
            ground_stdout,
        )


@pytest.mark.asyncio
async def test_verify_batch_fastpath_endpoint_and_trace_headers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify `POST /verify-batch` validates `MathVerificationBatchInput`, propagates W3C traceparent,
    and returns a sealed `VerifiedMathBatch`.
    """
    code_str = "from decimal import Decimal\nprint(Decimal('16.40') - Decimal('18.20'))"
    stdout_str = "-1.80"
    expected_hash = compute_proof_hash("pair_fb_01", code_str, stdout_str)

    async def _fake_runner(batch_in: MathVerificationBatchInput) -> VerifiedMathBatch:
        assert batch_in.audit_id == "audit_fb_01"
        return VerifiedMathBatch(
            results=[
                VerifiedMath(
                    pair_id="pair_fb_01",
                    claim_id="claim_fb_01",
                    metric_id="metric_fb_01",
                    metric_name="Operating Margin",
                    computed_pct_delta=Decimal("-9.89"),
                    computed_bps_delta=-180,
                    forensic_ratios={"gaap_to_nongaap_bridge_bps": "810 bps"},
                    discrepancy_detected=True,
                    materiality_summary="GAAP operating margin contracted 180 bps YoY.",
                    python_code_executed=code_str,
                    sandbox_stdout=stdout_str,
                    sha256_proof_hash=expected_hash,
                )
            ]
        )

    monkeypatch.setattr("math_verifier.server.run_math_verification_workflow", _fake_runner)

    trace_id = "7cd12f3577b34da6a3ce929d0e0e4455"
    traceparent = f"00-{trace_id}-22f067aa0ba902b7-01"
    batch_payload = MathVerificationBatchInput(
        audit_id="audit_fb_01",
        pairs=[
            MathVerificationPairInput(
                pair_id="pair_fb_01",
                claim_id="claim_fb_01",
                metric_id="metric_fb_01",
                metric_name="Operating Margin",
                executive_claim_text="Adjusted margin expanded 250 bps YoY to 24.5%",
                claimed_numeric=Decimal("24.50"),
                current_period_value=Decimal("16.40"),
                prior_period_value=Decimal("18.20"),
                unit="PERCENT",
            )
        ],
    )

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://localhost:8081",
        ) as client:
            resp = await client.post(
                "/verify-batch",
                headers={"traceparent": traceparent},
                json=batch_payload.model_dump(mode="json"),
            )
            assert resp.status_code == 200, resp.text
            assert resp.headers.get("x-cloud-trace-id") == trace_id
            parsed = VerifiedMathBatch.model_validate(resp.json())
            assert parsed.results[0].sha256_proof_hash == expected_hash


@pytest.mark.live_gcp
@pytest.mark.skipif(
    os.getenv("RUN_LIVE_GCP_TESTS") != "1",
    reason="Requires RUN_LIVE_GCP_TESTS=1",
)
@pytest.mark.asyncio
async def test_live_end_to_end_a2a_jsonrpc_against_gemini() -> None:
    """Run a REAL end-to-end ADK 2.x Workflow + A2A JSON-RPC call against Gemini Enterprise
    verifying a GAAP vs Non-GAAP operating margin bps discrepancy + DIO working-capital ratio,
    and assert `compute_proof_hash` matches `sha256_proof_hash`.
    """
    assert root_agent.name == "math_verifier"

    batch_input = MathVerificationBatchInput(
        audit_id="audit_e2e_a2a_001",
        pairs=[
            MathVerificationPairInput(
                pair_id="pair_margin_bridge_01",
                claim_id="claim_cfo_01",
                metric_id="metric_10q_op_margin",
                metric_name="Operating Margin",
                executive_claim_text=(
                    "Our adjusted Non-GAAP operating margin expanded 250 basis points "
                    "year-over-year to a record 24.5%, demonstrating structural operating leverage."
                ),
                claimed_numeric=Decimal("24.50"),
                current_period_value=Decimal("16.40"),
                prior_period_value=Decimal("18.20"),
                unit="PERCENT",
                accounting_standard="US-GAAP",
                ancillary_inputs={
                    "non_gaap_margin": Decimal("24.50"),
                    "gaap_margin": Decimal("16.40"),
                    "inventory": Decimal("412.50"),
                    "cogs": Decimal("1825.00"),
                    "days_in_period": Decimal("91.25"),
                },
            )
        ],
    )

    trace_id = "9ab12f3577b34da6a3ce929d0e0e8899"
    traceparent = f"00-{trace_id}-11f067aa0ba902b7-01"

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://localhost:8081",
            headers={"traceparent": traceparent},
            timeout=180.0,
        ) as client:
            remote_verifier = RemoteA2aAgent(
                name="remote_math_verifier",
                description="Remote Zero-Trust A2A Math Verifier",
                agent_card="http://localhost:8081/a2a/math_verifier/.well-known/agent-card.json",
                httpx_client=client,
            )
            caller_runner = InMemoryRunner(
                agent=remote_verifier,
                app_name="service_a_test_caller",
            )
            caller_session = await caller_runner.session_service.create_session(
                app_name="service_a_test_caller",
                user_id="orchestrator_test",
            )

            a2a_text_responses: list[str] = []
            async for ev in caller_runner.run_async(
                user_id="orchestrator_test",
                session_id=caller_session.id,
                new_message=types.Content(
                    role="user",
                    parts=[types.Part.from_text(text=batch_input.model_dump_json())],
                ),
            ):
                if ev.content and ev.content.parts:
                    txt = "".join(
                        p.text for p in ev.content.parts if p.text and not getattr(p, "thought", False)
                    )
                    if txt.strip():
                        a2a_text_responses.append(txt.strip())

            assert a2a_text_responses, "Expected non-empty A2A response from Service B"
            verified_batch = VerifiedMathBatch.model_validate_json(a2a_text_responses[-1])

            assert verified_batch.verifier_service_identity == "vericall-math-verifier"
            assert len(verified_batch.results) == 1
            res = verified_batch.results[0]

            assert res.pair_id == "pair_margin_bridge_01"
            assert res.claim_id == "claim_cfo_01"
            assert res.metric_id == "metric_10q_op_margin"
            assert res.discrepancy_detected is True
            # 16.40% vs 18.20% YoY -> -180 bps (-9.89% relative change)
            assert res.computed_bps_delta == -180
            assert res.computed_pct_delta == Decimal("-9.89")
            assert len(res.forensic_ratios) > 0
            assert "Decimal" in res.python_code_executed
            assert res.sandbox_stdout.strip() != ""

            # Cryptographic non-repudiation check
            recomputed_hash = compute_proof_hash(
                res.pair_id,
                res.python_code_executed,
                res.sandbox_stdout,
            )
            assert res.sha256_proof_hash == recomputed_hash
            assert len(res.sha256_proof_hash) == 64
