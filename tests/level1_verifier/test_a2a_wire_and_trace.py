"""Level 1 Gatekeeper raw HTTP wire assertions for A2A AgentCard, HTTPS proxy headers, and Cloud Trace."""

from __future__ import annotations

import importlib
import json
import os
import re
import sys
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest
from vericall_shared.hashing import compute_proof_hash, verify_proof_hash
from vericall_shared.schemas import (
    MathVerificationBatchInput,
    MathVerificationPairInput,
    VerifiedMathBatch,
)

_TRUTHY = frozenset({"1", "true", "yes", "on"})


def _ensure_app_root_on_syspath() -> None:
    app_root = os.getenv("VERICALL_APP_ROOT", "").strip()
    if not app_root:
        return
    root = Path(app_root).resolve()
    for subdir in ("shared", "service_b_verifier", "service_a_orchestrator"):
        candidate = root / subdir
        if candidate.is_dir() and str(candidate) not in sys.path:
            sys.path.insert(0, str(candidate))


def _load_server_module() -> ModuleType:
    _ensure_app_root_on_syspath()
    try:
        return importlib.import_module("math_verifier.server")
    except ImportError:
        if os.getenv("STRICT_MONOREPO", "").strip().lower() in _TRUTHY:
            raise
        pytest.fail("IDE Builder package 'math_verifier' not yet committed to develop")
        raise AssertionError("unreachable")


class TestA2AWireDiscoveryAndTracePropagation:
    """Validate raw HTTP JSON wire responses on A2A 1.x protobuf-backed AgentCard endpoints."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "discovery_path",
        [
            "/a2a/math_verifier/.well-known/agent-card.json",
            "/.well-known/agent-card.json",
            "/.well-known/agent.json",
        ],
    )
    async def test_raw_wire_agent_card_json_and_https_forwarded_rewrite(
        self,
        discovery_path: str,
    ) -> None:
        server_mod = _load_server_module()
        fastapi_app = server_mod.app

        async with fastapi_app.router.lifespan_context(fastapi_app):
            transport = httpx.ASGITransport(app=fastapi_app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://localhost:8081",
            ) as client:
                # 1. Inspect raw wire bytes directly (never .model_dump() on protobuf AgentCard)
                local_resp = await client.get(discovery_path)
                assert local_resp.status_code == 200
                assert local_resp.headers.get("content-type", "").startswith("application/json")

                local_wire: dict[str, Any] = json.loads(local_resp.content.decode("utf-8"))
                assert local_wire["name"] == "math_verifier"
                assert isinstance(local_wire.get("description"), str)
                assert local_wire["description"].strip() != ""
                assert local_wire.get("url") == "http://localhost:8081/a2a/math_verifier"

                # 2. Verify Cloud Run reverse-proxy HTTPS + multi-hop X-Forwarded-* rewriting
                cloud_resp = await client.get(
                    discovery_path,
                    headers={
                        "X-Forwarded-Proto": "https, http",
                        "X-Forwarded-Host": "vericall-math-verifier-970686464344.us-central1.run.app, proxy.internal",
                    },
                )
                assert cloud_resp.status_code == 200
                cloud_wire: dict[str, Any] = json.loads(cloud_resp.content.decode("utf-8"))

                expected_https_rpc = (
                    "https://vericall-math-verifier-970686464344.us-central1.run.app/a2a/math_verifier"
                )
                assert cloud_wire.get("url") == expected_https_rpc

                interfaces = cloud_wire.get("supportedInterfaces")
                assert isinstance(interfaces, list) and len(interfaces) >= 1
                assert interfaces[0]["url"] == expected_https_rpc
                assert interfaces[0]["protocolBinding"] == "JSONRPC"

                # Protobuf MessageToDict omits false scalar booleans or sets them False explicitly
                capabilities = cloud_wire.get("capabilities")
                assert isinstance(capabilities, dict)
                assert bool(capabilities.get("streaming", False)) is False
                push_flag = capabilities.get(
                    "pushNotifications",
                    capabilities.get("push_notifications", False),
                )
                assert bool(push_flag) is False

    @pytest.mark.asyncio
    async def test_w3c_traceparent_and_cloud_trace_id_echo_across_wire(self) -> None:
        server_mod = _load_server_module()
        fastapi_app = server_mod.app

        incoming_trace_id = "4bf92f3577b34da6a3ce929d0e0e4736"
        caller_span_id = "00f067aa0ba902b7"
        incoming_traceparent = f"00-{incoming_trace_id}-{caller_span_id}-01"

        async with fastapi_app.router.lifespan_context(fastapi_app):
            transport = httpx.ASGITransport(app=fastapi_app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://localhost:8081",
            ) as client:
                # 1. Propagated traceparent on /healthz and discovery card
                for path in ("/healthz", "/a2a/math_verifier/.well-known/agent-card.json"):
                    resp = await client.get(
                        path,
                        headers={"Traceparent": incoming_traceparent},
                    )
                    assert resp.status_code == 200
                    assert resp.headers.get("x-cloud-trace-id") == incoming_trace_id
                    trace_url = resp.headers.get("x-cloud-trace-url", "")
                    assert f"tid={incoming_trace_id}" in trace_url
                    assert "project=gemini-sprints26hyd-1328" in trace_url

                    echoed_tp = resp.headers.get("traceparent", "")
                    match = re.fullmatch(
                        rf"00-{incoming_trace_id}-([0-9a-f]{{16}})-01",
                        echoed_tp,
                    )
                    assert match is not None, f"Unexpected echoed traceparent: {echoed_tp}"
                    assert match.group(1) != caller_span_id

                # 2. Request without incoming traceparent still receives a fresh server span traceparent
                fresh_resp = await client.get("/healthz")
                assert fresh_resp.status_code == 200
                fresh_body: dict[str, Any] = json.loads(fresh_resp.content.decode("utf-8"))
                fresh_tid = fresh_body["trace_id"]
                assert re.fullmatch(r"[0-9a-f]{32}", fresh_tid)
                assert fresh_resp.headers.get("x-cloud-trace-id") == fresh_tid
                assert fresh_resp.headers.get("traceparent", "").startswith(f"00-{fresh_tid}-")


@pytest.mark.live_gcp
@pytest.mark.asyncio
async def test_live_remote_a2a_agent_builtin_code_executor_roundtrip() -> None:
    """Execute live RemoteA2aAgent -> math_verifier BuiltInCodeExecutor on gemini-sprints26hyd-1328."""
    if os.getenv("RUN_LIVE_GCP_TESTS", "").strip() != "1":
        pytest.skip("Set RUN_LIVE_GCP_TESTS=1 to run live Gemini BuiltInCodeExecutor A2A verification.")

    os.environ.setdefault("GOOGLE_GENAI_USE_ENTERPRISE", "true")
    os.environ.setdefault("GOOGLE_CLOUD_PROJECT", "gemini-sprints26hyd-1328")
    os.environ.setdefault("GOOGLE_CLOUD_LOCATION", "global")

    server_mod = _load_server_module()
    fastapi_app = server_mod.app

    from google.adk.agents.remote_a2a_agent import RemoteA2aAgent
    from google.adk.runners import InMemoryRunner
    from google.genai import types

    batch_input = MathVerificationBatchInput(
        audit_id="audit_live_l1_gatekeeper",
        pairs=[
            MathVerificationPairInput(
                pair_id="pair_live_trap1",
                claim_id="claim_live_01",
                metric_id="metric_live_op_margin",
                metric_name="Operating Margin",
                executive_claim_text=(
                    "Adjusted operating margin expanded 40 bps QoQ to 22.40% on disciplined opex."
                ),
                claimed_numeric=Decimal("22.40"),
                current_period_value=Decimal("17.40"),
                prior_period_value=Decimal("19.25"),
                unit="PERCENT",
                accounting_standard="US-GAAP",
                ancillary_inputs={
                    "non_gaap_margin": Decimal("22.40"),
                    "gaap_margin": Decimal("17.40"),
                    "inventory": Decimal("416.02"),
                    "cogs": Decimal("520.03"),
                    "days_in_period": Decimal("91.25"),
                },
            )
        ],
    )

    trace_id = "88a12f3577b34da6a3ce929d0e0e1122"
    traceparent = f"00-{trace_id}-33f067aa0ba902b7-01"

    async with fastapi_app.router.lifespan_context(fastapi_app):
        transport = httpx.ASGITransport(app=fastapi_app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://localhost:8081",
            headers={"traceparent": traceparent},
            timeout=240.0,
        ) as client:
            remote_verifier = RemoteA2aAgent(
                name="gatekeeper_remote_math_verifier",
                description="Gatekeeper live A2A probe against Service B",
                agent_card="http://localhost:8081/a2a/math_verifier/.well-known/agent-card.json",
                httpx_client=client,
            )
            runner = InMemoryRunner(
                agent=remote_verifier,
                app_name="gatekeeper_a2a_probe",
            )
            session = await runner.session_service.create_session(
                app_name="gatekeeper_a2a_probe",
                user_id="gatekeeper",
            )

            texts: list[str] = []
            async for ev in runner.run_async(
                user_id="gatekeeper",
                session_id=session.id,
                new_message=types.Content(
                    role="user",
                    parts=[types.Part.from_text(text=batch_input.model_dump_json())],
                ),
            ):
                if ev.content and ev.content.parts:
                    chunk = "".join(
                        p.text for p in ev.content.parts if p.text and not getattr(p, "thought", False)
                    )
                    if chunk.strip():
                        texts.append(chunk.strip())

            assert texts, "Expected non-empty A2A response from live Service B workflow"
            sealed = VerifiedMathBatch.model_validate_json(texts[-1])
            assert sealed.verifier_service_identity == "vericall-math-verifier"
            assert len(sealed.results) == 1

            item = sealed.results[0]
            assert item.pair_id == "pair_live_trap1"
            assert item.computed_bps_delta == -185
            assert item.computed_pct_delta == Decimal("-9.61")
            assert item.discrepancy_detected is True
            assert "Decimal" in item.python_code_executed
            assert item.sandbox_stdout.strip() != ""
            assert item.sha256_proof_hash == compute_proof_hash(
                item.pair_id,
                item.python_code_executed,
                item.sandbox_stdout,
            )
            assert verify_proof_hash(
                item.pair_id,
                item.python_code_executed,
                item.sandbox_stdout,
                item.sha256_proof_hash,
            )
