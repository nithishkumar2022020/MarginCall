"""Level 6 Zero-Trust Cloud Run OIDC Perimeter & W3C Distributed Cloud Trace Suite."""

from __future__ import annotations

import asyncio
import importlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from types import ModuleType
from typing import Any
import uuid

import httpx
import pytest
from vericall_shared.otel import (
    build_cloud_trace_url,
    get_current_trace_id,
    get_tracer,
    setup_otel,
)

HARNESS_ROOT = Path(__file__).resolve().parents[2]
_TRUTHY = frozenset({"1", "true", "yes", "on"})
_TRACE_ID_32_RE = re.compile(r"^[0-9a-f]{32}$")
_TRACEPARENT_RE = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}$")


def _ensure_app_root_on_syspath() -> Path:
    explicit = os.getenv("VERICALL_APP_ROOT", "").strip()
    app_root = Path(explicit).expanduser().resolve() if explicit else HARNESS_ROOT
    for subdir in ("shared", "service_a_orchestrator", "service_b_verifier"):
        candidate = app_root / subdir
        if candidate.is_dir() and str(candidate) not in sys.path:
            sys.path.insert(0, str(candidate))
    return app_root


def _require_infra_root() -> Path:
    app_root = _ensure_app_root_on_syspath()
    for cand in (app_root, HARNESS_ROOT):
        if (cand / "infra" / "infra_manifest.json").is_file():
            return cand
    if os.getenv("STRICT_MONOREPO", "").strip().lower() in _TRUTHY:
        raise FileNotFoundError("infra/infra_manifest.json missing in STRICT_MONOREPO mode")
    pytest.fail("IDE Builder directory 'infra/' not yet committed to develop")
    raise AssertionError("unreachable")


def _load_auth_module() -> ModuleType:
    _ensure_app_root_on_syspath()
    try:
        return importlib.import_module("orchestrator.auth")
    except ImportError:
        if os.getenv("STRICT_MONOREPO", "").strip().lower() in _TRUTHY:
            raise
        pytest.fail("IDE Builder package 'orchestrator' not yet committed to develop")
        raise AssertionError("unreachable")


def _load_service_b_app() -> Any:
    _ensure_app_root_on_syspath()
    try:
        server_mod = importlib.import_module("math_verifier.server")
        return server_mod.app
    except ImportError:
        if os.getenv("STRICT_MONOREPO", "").strip().lower() in _TRUTHY:
            raise
        pytest.fail("IDE Builder package 'math_verifier' not yet committed to develop")
        raise AssertionError("unreachable")


def _discover_cloud_run_url(service_name: str, project_id: str, region: str) -> str:
    """Resolve live Cloud Run URL via gcloud CLI when RUN_LIVE_GCP_TESTS=1."""
    if not shutil.which("gcloud"):
        return ""
    try:
        proc = subprocess.run(
            [
                "gcloud",
                "run",
                "services",
                "describe",
                service_name,
                f"--region={region}",
                f"--project={project_id}",
                "--format=value(status.url)",
                "--quiet",
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=20,
        )
        return proc.stdout.strip().rstrip("/")
    except Exception:
        return ""


def _resolve_gcp_access_token() -> str:
    """Obtain Google Cloud OAuth2 access token for Cloud Trace v1 REST queries."""
    try:
        google_auth = importlib.import_module("google.auth")
        req_mod = importlib.import_module("google.auth.transport.requests")
        creds, _ = google_auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        if not creds.valid:
            creds.refresh(req_mod.Request())
        if creds.token:
            return str(creds.token)
    except Exception:
        pass

    if shutil.which("gcloud"):
        proc = subprocess.run(
            ["gcloud", "auth", "print-access-token", "--quiet"],
            check=True,
            capture_output=True,
            text=True,
            timeout=15,
        )
        return proc.stdout.strip()
    return ""


def test_infra_manifest_and_bootstrap_zero_trust_invariants() -> None:
    """Verify infra/infra_manifest.json & bootstrap_gcp.sh enforce Zero-Trust SA & Model Armor."""
    app_root = _require_infra_root()
    manifest_path = app_root / "infra" / "infra_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    assert manifest["projectId"] == "gemini-sprints26hyd-1328"
    assert manifest["region"] == "us-central1"
    assert manifest["cloudRun"]["region"] == "us-central1"
    assert manifest["cloudRun"]["orchestratorService"] == "vericall-orchestrator"
    assert manifest["cloudRun"]["verifierService"] == "vericall-math-verifier"

    sas = manifest["serviceAccounts"]
    orch_sa = sas["orchestrator"]
    verif_sa = sas["verifier"]
    assert orch_sa == "vericall-orchestrator-sa@gemini-sprints26hyd-1328.iam.gserviceaccount.com"
    assert verif_sa == "vericall-verifier-sa@gemini-sprints26hyd-1328.iam.gserviceaccount.com"
    assert orch_sa != verif_sa

    expected_ma = "projects/gemini-sprints26hyd-1328/locations/us-central1/templates/vericall-shield"
    assert manifest["model_armor_template"] == expected_ma
    ma_block = manifest["modelArmor"]
    assert ma_block["templateId"] == "vericall-shield"
    assert ma_block["location"] == "us-central1"
    assert "ENABLED" in ma_block["filters"]["piAndJailbreak"]
    assert "ENABLED" in ma_block["filters"]["sensitiveDataProtectionBasic"]
    assert "ENABLED" in ma_block["filters"]["maliciousUri"]

    bootstrap_sh = app_root / "infra" / "bootstrap_gcp.sh"
    if bootstrap_sh.is_file():
        script_text = bootstrap_sh.read_text(encoding="utf-8")
        verifier_match = re.search(r"VERIFIER_ROLES=\((.*?)\)", script_text, re.DOTALL)
        assert verifier_match is not None
        verifier_roles_body = verifier_match.group(1)
        for forbidden_role in ("datastore", "firestore", "storage", "bigquery", "cloudtasks"):
            assert forbidden_role not in verifier_roles_body.lower()


def test_google_id_token_auth_mints_oidc_for_https_and_injects_traceparent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify GoogleIdTokenAuth mints audience-scoped OIDC JWTs on HTTPS and injects traceparent."""
    auth_mod = _load_auth_module()
    setup_otel("vericall-l6-unit", project_id="gemini-sprints26hyd-1328")
    minted_audiences: list[str] = []

    def _fake_fetch_id_token(request: Any, audience: str) -> str:
        minted_audiences.append(audience)
        return f"oidc-jwt-for-{audience}"

    monkeypatch.setattr(auth_mod.google_id_token, "fetch_id_token", _fake_fetch_id_token)

    https_target = "https://vericall-math-verifier-970686464344.us-central1.run.app"
    https_auth = auth_mod.GoogleIdTokenAuth(f"{https_target}/a2a/math_verifier")
    assert https_auth.audience == https_target

    tracer = get_tracer("vericall.l6")
    with tracer.start_as_current_span("l6.service_a_outbound"):
        expected_tid = get_current_trace_id()
        assert _TRACE_ID_32_RE.match(expected_tid)

        req_https = httpx.Request("POST", f"{https_target}/a2a/math_verifier")
        flow = https_auth.auth_flow(req_https)
        dispatched_https = next(flow)

        assert minted_audiences == [https_target]
        assert dispatched_https.headers["Authorization"] == f"Bearer oidc-jwt-for-{https_target}"
        tp_match = _TRACEPARENT_RE.match(dispatched_https.headers["traceparent"])
        assert tp_match is not None
        assert tp_match.group(1) == expected_tid

        minted_audiences.clear()
        http_auth = auth_mod.GoogleIdTokenAuth("http://localhost:8081")
        req_http = httpx.Request("POST", "http://localhost:8081/a2a/math_verifier")
        dispatched_http = next(http_auth.auth_flow(req_http))
        assert minted_audiences == []
        assert "Authorization" not in dispatched_http.headers
        http_tp = _TRACEPARENT_RE.match(dispatched_http.headers["traceparent"])
        assert http_tp is not None
        assert http_tp.group(1) == expected_tid


@pytest.mark.asyncio
async def test_w3c_traceparent_propagation_between_service_a_and_service_b() -> None:
    """Verify end-to-end W3C traceparent continuity from Service A span into Service B server."""
    auth_mod = _load_auth_module()
    service_b_app = _load_service_b_app()
    setup_otel("vericall-orchestrator", project_id="gemini-sprints26hyd-1328")
    tracer = get_tracer("vericall.orchestrator")

    auth = auth_mod.GoogleIdTokenAuth("http://vericall-math-verifier.internal:8081")
    transport = httpx.ASGITransport(app=service_b_app)

    with tracer.start_as_current_span("vericall.forensic_audit_pipeline"):
        parent_trace_id = get_current_trace_id()
        assert _TRACE_ID_32_RE.match(parent_trace_id)

        async with httpx.AsyncClient(
            auth=auth,
            transport=transport,
            base_url="http://vericall-math-verifier.internal:8081",
        ) as client:
            health_resp = await client.get("/healthz")
            assert health_resp.status_code == 200
            health_body = health_resp.json()

            assert health_body["service"] == "vericall-math-verifier"
            assert health_body["trace_id"] == parent_trace_id
            assert health_resp.headers["x-cloud-trace-id"] == parent_trace_id
            assert health_resp.headers["x-cloud-trace-url"] == build_cloud_trace_url(
                "gemini-sprints26hyd-1328",
                parent_trace_id,
            )
            echo_tp = _TRACEPARENT_RE.match(health_resp.headers["traceparent"])
            assert echo_tp is not None
            assert echo_tp.group(1) == parent_trace_id

            card_resp = await client.get(
                "/a2a/math_verifier/.well-known/agent-card.json",
                headers={
                    "X-Forwarded-Proto": "https",
                    "X-Forwarded-Host": "vericall-math-verifier-uc.a.run.app",
                },
            )
            assert card_resp.status_code == 200
            card_json = card_resp.json()
            assert card_json["url"] == "https://vericall-math-verifier-uc.a.run.app/a2a/math_verifier"
            assert card_resp.headers["x-cloud-trace-id"] == parent_trace_id


@pytest.mark.live_gcp
@pytest.mark.asyncio
async def test_live_service_b_zero_trust_unauthenticated_and_unauthorized_probes() -> None:
    """Probe deployed private Cloud Run Service B: unauthenticated & non-invoker -> 401/403."""
    project_id = os.getenv("GCP_PROJECT_ID", "gemini-sprints26hyd-1328")
    region = os.getenv("GCP_REGION", "us-central1")
    service_b_url = os.getenv("SERVICE_B_URL", "").strip().rstrip("/")

    if not service_b_url.startswith("https://") and os.getenv("RUN_LIVE_GCP_TESTS") == "1":
        service_b_url = _discover_cloud_run_url("vericall-math-verifier", project_id, region)

    if not service_b_url.startswith("https://"):
        pytest.skip("Set SERVICE_B_URL=https://... or RUN_LIVE_GCP_TESTS=1 to run live probes.")

    rpc_payload = {
        "jsonrpc": "2.0",
        "id": uuid.uuid4().hex,
        "method": "message/send",
        "params": {
            "message": {
                "messageId": uuid.uuid4().hex,
                "role": "user",
                "parts": [{"kind": "text", "text": '{"audit_id":"probe","pairs":[]}'}],
            }
        },
    }

    async with httpx.AsyncClient(timeout=20.0, follow_redirects=False) as client:
        unauth_health = await client.get(f"{service_b_url}/healthz")
        assert unauth_health.status_code in (401, 403), (
            f"Zero-Trust breach: unauthenticated GET /healthz returned {unauth_health.status_code}"
        )

        unauth_a2a = await client.post(
            f"{service_b_url}/a2a/math_verifier",
            json=rpc_payload,
        )
        assert unauth_a2a.status_code in (401, 403), (
            f"Zero-Trust breach: unauthenticated POST returned {unauth_a2a.status_code}"
        )

        forged_resp = await client.post(
            f"{service_b_url}/a2a/math_verifier",
            headers={"Authorization": "Bearer eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9.forged.sig"},
            json=rpc_payload,
        )
        assert forged_resp.status_code in (401, 403)

        unauthorized_oidc = os.getenv("UNAUTHORIZED_OIDC_ID_TOKEN", "").strip()
        if unauthorized_oidc:
            non_invoker_resp = await client.post(
                f"{service_b_url}/a2a/math_verifier",
                headers={"Authorization": f"Bearer {unauthorized_oidc}"},
                json=rpc_payload,
            )
            assert non_invoker_resp.status_code == 403, (
                f"Expected 403 Forbidden for unauthorized OIDC, got {non_invoker_resp.status_code}"
            )


@pytest.mark.live_gcp
@pytest.mark.asyncio
async def test_live_end_to_end_audit_resolves_cloud_trace_spans() -> None:
    """Verify live Service A audit emits a 32-hex cloud_trace_id resolvable in Cloud Trace API."""
    project_id = os.getenv("GCP_PROJECT_ID", "gemini-sprints26hyd-1328")
    region = os.getenv("GCP_REGION", "us-central1")
    service_a_url = os.getenv("SERVICE_A_URL", "").strip().rstrip("/")

    if not service_a_url.startswith("https://") and os.getenv("RUN_LIVE_GCP_TESTS") == "1":
        service_a_url = _discover_cloud_run_url("vericall-orchestrator", project_id, region)

    if not service_a_url.startswith("https://"):
        pytest.skip("Set SERVICE_A_URL=https://... or RUN_LIVE_GCP_TESTS=1 to verify Trace.")

    access_token = _resolve_gcp_access_token()
    if not access_token:
        pytest.skip("GCP access token required to query Cloud Trace API.")

    async with httpx.AsyncClient(timeout=240.0) as client:
        firebase_jwt = os.getenv("VERICALL_TEST_FIREBASE_JWT", "").strip()
        trace_id = ""

        if firebase_jwt:
            run_resp = await client.post(
                f"{service_a_url}/api/audits/run",
                headers={"Authorization": f"Bearer {firebase_jwt}"},
                json={"dataset_key": "US_10Q", "mode": "fast"},
            )
            assert run_resp.status_code == 200
            trace_id = str(run_resp.json().get("cloud_trace_id") or "")
        else:
            list_resp = await client.get(f"{service_a_url}/api/audits")
            assert list_resp.status_code == 200
            audits = list_resp.json().get("audits", [])
            for item in audits:
                cand = str(item.get("cloud_trace_id") or "")
                if _TRACE_ID_32_RE.match(cand):
                    trace_id = cand
                    break

        assert _TRACE_ID_32_RE.match(trace_id), (
            f"Expected 32-hex cloud_trace_id from Service A, got {trace_id!r}"
        )

        trace_api_url = f"https://cloudtrace.googleapis.com/v1/projects/{project_id}/traces/{trace_id}"
        spans: list[dict[str, Any]] = []
        for _ in range(8):
            tr_resp = await client.get(
                trace_api_url,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "X-Goog-User-Project": project_id,
                },
            )
            if tr_resp.status_code == 200:
                spans = tr_resp.json().get("spans", [])
                if len(spans) >= 2:
                    break
            await asyncio.sleep(3.0)

        assert len(spans) >= 2, (
            f"Trace {trace_id} in {project_id} did not resolve multi-service spans: {spans}"
        )
        serialized_spans = json.dumps(spans).lower()
        assert "vericall" in serialized_spans or "audit" in serialized_spans
        assert "math_verifier" in serialized_spans or "verify" in serialized_spans
