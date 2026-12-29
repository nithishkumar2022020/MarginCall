"""ASGI server exposing Service B over A2A JSON-RPC (`/a2a/math_verifier` + `/`) and `/verify-batch`."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import os
from typing import Any

# Ensure Gemini Enterprise environment defaults are configured before ADK imports
os.environ.setdefault("GOOGLE_GENAI_USE_ENTERPRISE", "true")
os.environ.setdefault("GOOGLE_CLOUD_PROJECT", "gemini-sprints26hyd-1328")
os.environ.setdefault("GOOGLE_CLOUD_LOCATION", "global")
os.environ.setdefault("OTEL_INSTRUMENTATION_A2A_SDK_ENABLED", "false")

from a2a.server.request_handlers.response_helpers import agent_card_to_dict
from a2a.types import AgentCapabilities, AgentCard
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from google.adk.a2a.utils.agent_card_builder import AgentCardBuilder
from google.adk.a2a.utils.agent_to_a2a import to_a2a
from google.protobuf.json_format import MessageToDict
from opentelemetry import context as otel_context
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from vericall_shared.otel import (
    build_cloud_trace_url,
    extract_trace_context,
    flush_otel,
    get_current_trace_id,
    get_tracer,
    inject_trace_headers,
    setup_otel,
)
from vericall_shared.schemas import MathVerificationBatchInput, VerifiedMathBatch

from .agent import app as adk_app
from .agent import root_agent, run_math_verification_workflow

SERVICE_NAME = "vericall-math-verifier"
A2A_RPC_PATH = "/a2a/math_verifier"
DEFAULT_HOST = os.getenv("HOST", "localhost")
DEFAULT_PORT = int(os.getenv("PORT", "8081"))
DEFAULT_PROTOCOL = os.getenv("PUBLIC_PROTOCOL", "http")

setup_otel(
    service_name=SERVICE_NAME,
    project_id=os.environ["GOOGLE_CLOUD_PROJECT"],
)

# Primary A2A Starlette application built via ADK 2.x `to_a2a`
_a2a_starlette_app = to_a2a(
    root_agent,
    host=DEFAULT_HOST,
    port=DEFAULT_PORT,
    protocol=DEFAULT_PROTOCOL,
    rpc_path=A2A_RPC_PATH.lstrip("/"),
)


class _A2AJsonRpcProxy:
    """Forwards A2A JSON-RPC POST requests (at `/a2a/math_verifier`, `/a2a/math_verifier/`, or `/`)
    directly to the `to_a2a` Starlette application without buffering SSE or JSON streams.
    """

    def __init__(self, target_app: ASGIApp, canonical_path: str = A2A_RPC_PATH) -> None:
        self._target_app = target_app
        self._canonical_path = canonical_path
        self._canonical_raw_path = canonical_path.encode("utf-8")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        rewritten_scope = dict(scope)
        rewritten_scope["path"] = self._canonical_path
        rewritten_scope["raw_path"] = self._canonical_raw_path
        await self._target_app(rewritten_scope, receive, send)


def _resolve_public_origin(request: Request) -> str:
    """Resolve externally reachable `<scheme>://<host>` for Cloud Run & local callers."""
    forwarded_proto = request.headers.get("x-forwarded-proto", "")
    scheme = (
        forwarded_proto.split(",")[0].strip()
        if forwarded_proto
        else request.url.scheme or DEFAULT_PROTOCOL
    )
    forwarded_host = request.headers.get("x-forwarded-host", "")
    host = (
        forwarded_host.split(",")[0].strip()
        if forwarded_host
        else request.headers.get("host") or request.url.netloc or f"{DEFAULT_HOST}:{DEFAULT_PORT}"
    )
    return f"{scheme}://{host}"


def serialize_agent_card(base_card: AgentCard, request: Request) -> dict[str, Any]:
    """Serialize `AgentCard` (protobuf in `a2a-sdk` 1.x) to JSON dict with dynamic RPC URL."""
    origin = _resolve_public_origin(request)
    dynamic_rpc_url = f"{origin}{A2A_RPC_PATH}"

    if hasattr(base_card, "DESCRIPTOR"):
        card_copy = AgentCard()
        card_copy.CopyFrom(base_card)
        card_copy.capabilities.streaming = False
        card_copy.capabilities.push_notifications = False
        for iface in card_copy.supported_interfaces:
            iface.url = dynamic_rpc_url
        proto_dict: dict[str, Any] = MessageToDict(card_copy)
        try:
            compat_merged = agent_card_to_dict(card_copy)
            for k, v in compat_merged.items():
                proto_dict.setdefault(k, v)
        except Exception:
            pass
        proto_dict.setdefault("url", dynamic_rpc_url)
        return proto_dict

    if hasattr(base_card, "model_dump"):
        dumped: dict[str, Any] = base_card.model_dump(exclude_none=True, by_alias=True)
        dumped["url"] = dynamic_rpc_url
        return dumped

    return {
        "name": root_agent.name,
        "description": root_agent.description,
        "url": dynamic_rpc_url,
    }


@asynccontextmanager
async def _lifespan(fastapi_app: FastAPI) -> AsyncIterator[None]:
    card_builder = AgentCardBuilder(
        agent=root_agent,
        rpc_url=f"{DEFAULT_PROTOCOL}://{DEFAULT_HOST}:{DEFAULT_PORT}{A2A_RPC_PATH}",
        capabilities=AgentCapabilities(streaming=False, push_notifications=False),
        agent_version="0.1.0",
    )
    fastapi_app.state.base_agent_card = await card_builder.build()
    async with _a2a_starlette_app.router.lifespan_context(_a2a_starlette_app):
        yield


app = FastAPI(
    title="VeriCall Service B — Zero-Trust Math Verifier",
    version="0.1.0",
    description=(
        "Zero-Trust Risk & Compliance Math Microservice powered by ADK 2.x Workflow, "
        "Gemini BuiltInCodeExecutor (Python decimal.Decimal), and A2A JSON-RPC."
    ),
    lifespan=_lifespan,
)


@app.middleware("http")
async def w3c_traceparent_middleware(request: Request, call_next: Any) -> Any:
    """Extract incoming W3C `traceparent`, bind OTel server span, and echo trace headers."""
    parent_ctx = extract_trace_context(request.headers)
    token = otel_context.attach(parent_ctx)
    tracer = get_tracer(SERVICE_NAME)
    try:
        with tracer.start_as_current_span(
            f"math_verifier.{request.method} {request.url.path}",
            context=parent_ctx,
        ) as span:
            span.set_attribute("service.name", SERVICE_NAME)
            response = await call_next(request)
            trace_id = get_current_trace_id()
            propagated = inject_trace_headers()
            for hdr_name, hdr_val in propagated.items():
                response.headers[hdr_name] = hdr_val
            if trace_id:
                response.headers["x-cloud-trace-id"] = trace_id
                response.headers["x-cloud-trace-url"] = build_cloud_trace_url(
                    os.environ["GOOGLE_CLOUD_PROJECT"],
                    trace_id,
                )
            return response
    finally:
        flush_otel(timeout_millis=2500)
        otel_context.detach(token)


async def _ensure_base_card(request: Request) -> AgentCard:
    base_card = getattr(request.app.state, "base_agent_card", None)
    if base_card is None:
        builder = AgentCardBuilder(
            agent=root_agent,
            rpc_url=f"{_resolve_public_origin(request)}{A2A_RPC_PATH}",
            capabilities=AgentCapabilities(streaming=False, push_notifications=False),
            agent_version="0.1.0",
        )
        base_card = await builder.build()
        request.app.state.base_agent_card = base_card
    return base_card


@app.get("/api/healthz")
@app.get("/healthz")
async def healthz() -> dict[str, str]:
    """Container & Zero-Trust readiness probe."""
    return {
        "status": "ok",
        "service": SERVICE_NAME,
        "adk_app": adk_app.name,
        "a2a_rpc_path": A2A_RPC_PATH,
        "trace_id": get_current_trace_id(),
    }


@app.get("/a2a/math_verifier/.well-known/agent-card.json")
@app.get("/.well-known/agent-card.json")
@app.get("/.well-known/agent.json")
async def get_agent_discovery_card(request: Request) -> JSONResponse:
    """Serve A2A AgentCard JSON cleanly across canonical and legacy discovery paths."""
    base_card = await _ensure_base_card(request)
    card_payload = serialize_agent_card(base_card, request)
    return JSONResponse(content=card_payload)


@app.post("/verify-batch", response_model=VerifiedMathBatch)
async def verify_batch_endpoint(
    batch_input: MathVerificationBatchInput,
) -> VerifiedMathBatch:
    """Typed internal fast-path/fallback endpoint running the exact ADK 2.x Workflow."""
    return await run_math_verification_workflow(batch_input)


# Mount A2A JSON-RPC handlers at `/a2a/math_verifier`, `/a2a/math_verifier/`, and `/`
_rpc_proxy = _A2AJsonRpcProxy(_a2a_starlette_app, canonical_path=A2A_RPC_PATH)
app.router.routes.extend(
    [
        Route(A2A_RPC_PATH, endpoint=_rpc_proxy, methods=["POST"]),
        Route(f"{A2A_RPC_PATH}/", endpoint=_rpc_proxy, methods=["POST"]),
        Route("/", endpoint=_rpc_proxy, methods=["POST"]),
    ]
)
