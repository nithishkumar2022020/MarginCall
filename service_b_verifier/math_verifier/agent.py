"""VeriCall Service B ADK 2.x Workflow: Sandbox Decimal Coder -> Schema Sealer -> SHA-256 Sealer."""

from __future__ import annotations

from collections.abc import Generator
from datetime import timedelta
import json
import os
import re
import shutil
import subprocess
from typing import Any

import google.auth
from google.auth import _helpers as google_auth_helpers
from google.auth import credentials as google_auth_credentials
from google.auth.exceptions import DefaultCredentialsError
from google.adk.agents import LlmAgent
from google.adk.apps import App
from google.adk.code_executors import BuiltInCodeExecutor
from google.adk.events.event import Event
from google.adk.models import Gemini
from google.adk.runners import InMemoryRunner
from google.adk.workflow import START, Workflow
from google.adk.agents.context import Context
from google.genai import types

from vericall_shared.hashing import compute_proof_hash
from vericall_shared.otel import get_tracer
from vericall_shared.schemas import MathVerificationBatchInput, VerifiedMathBatch

from .prompts import (
    MATH_SANDBOX_STATIC_INSTRUCTION,
    MATH_SCHEMA_SEALER_STATIC_INSTRUCTION,
)


def configure_verifier_genai_env() -> bool:
    """Configure GenAI environment for Enterprise Vertex AI (default) or BYOK API key mode."""
    raw_ent = os.environ.get("GOOGLE_GENAI_USE_ENTERPRISE", "").strip().lower()
    has_api_key = bool(
        os.environ.get("GEMINI_API_KEY", "").strip() or os.environ.get("GOOGLE_API_KEY", "").strip()
    )
    if raw_ent in ("false", "0", "no") or (not raw_ent and has_api_key):
        os.environ["GOOGLE_GENAI_USE_ENTERPRISE"] = "false"
        os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = "false"
        return False

    os.environ.setdefault("GOOGLE_GENAI_USE_ENTERPRISE", "true")
    os.environ.setdefault(
        "GOOGLE_CLOUD_PROJECT",
        os.environ.get("GCP_PROJECT_ID", "gemini-sprints26hyd-1328"),
    )
    os.environ.setdefault(
        "GOOGLE_CLOUD_LOCATION",
        os.environ.get("GEMINI_LOCATION", "global"),
    )
    return True


configure_verifier_genai_env()

_CODE_BLOCK_RE = re.compile(
    r"===EXECUTED_PYTHON_START===\s*(.*?)\s*===EXECUTED_PYTHON_END===",
    re.DOTALL,
)
_STDOUT_BLOCK_RE = re.compile(
    r"===SANDBOX_STDOUT_START===\s*(.*?)\s*===SANDBOX_STDOUT_END===",
    re.DOTALL,
)


class _GcloudCliCredentials(google_auth_credentials.Credentials):
    """Local developer fallback obtaining short-lived OAuth tokens via `gcloud` CLI
    exclusively when Application Default Credentials (ADC) are not present.
    """

    def __init__(self) -> None:
        super().__init__()
        self._quota_project_id = os.environ.get("GOOGLE_CLOUD_PROJECT")

    def refresh(self, request: Any) -> None:  # noqa: ARG002
        proc = subprocess.run(
            ["gcloud", "auth", "print-access-token", "--quiet"],
            check=True,
            capture_output=True,
            text=True,
            timeout=15,
        )
        token = proc.stdout.strip()
        if not token:
            raise DefaultCredentialsError("gcloud auth print-access-token returned empty token")
        self.token = token
        self.expiry = google_auth_helpers.utcnow() + timedelta(minutes=45)


def _resolve_gemini_client_kwargs() -> dict[str, Any]:
    """Use native ADC (Cloud Run metadata / GOOGLE_APPLICATION_CREDENTIALS) when available,
    falling back to active `gcloud` CLI user credentials during local verification.
    """
    raw_ent = os.environ.get("GOOGLE_GENAI_USE_ENTERPRISE", "").strip().lower()
    if (
        os.environ.get("GEMINI_API_KEY", "").strip()
        or os.environ.get("GOOGLE_API_KEY", "").strip()
        or raw_ent in ("false", "0", "no")
    ):
        return {}
    try:
        google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        return {}
    except DefaultCredentialsError:
        if shutil.which("gcloud"):
            return {"credentials": _GcloudCliCredentials()}
        return {}


_GEMINI_CLIENT_KWARGS = _resolve_gemini_client_kwargs()


def prepare_sandbox_handoff(
    ctx: Context,
    node_input: Any,
) -> Event:
    """Extract BuiltInCodeExecutor code + stdout from `math_sandbox_coder` and pass clean text to Stage 2."""
    invocation_id = ctx.invocation_id
    original_user_chunks: list[str] = []
    executed_code_chunks: list[str] = []
    sandbox_stdout_chunks: list[str] = []
    analyst_text_chunks: list[str] = []

    for ev in ctx.session.events:
        if invocation_id and ev.invocation_id and ev.invocation_id != invocation_id:
            continue
        if not ev.content or not ev.content.parts:
            continue

        if ev.author == "user":
            for part in ev.content.parts:
                if part.text and not getattr(part, "thought", False):
                    original_user_chunks.append(part.text)
            continue

        if ev.author == "math_sandbox_coder":
            for part in ev.content.parts:
                exec_code = getattr(part, "executable_code", None)
                if exec_code is not None and getattr(exec_code, "code", None):
                    executed_code_chunks.append(exec_code.code)

                exec_res = getattr(part, "code_execution_result", None)
                if exec_res is not None and getattr(exec_res, "output", None) is not None:
                    sandbox_stdout_chunks.append(exec_res.output)

                if part.text and not getattr(part, "thought", False):
                    analyst_text_chunks.append(part.text)

    if isinstance(node_input, types.Content) and node_input.parts and not executed_code_chunks:
        for part in node_input.parts:
            exec_code = getattr(part, "executable_code", None)
            if exec_code is not None and getattr(exec_code, "code", None):
                executed_code_chunks.append(exec_code.code)
            exec_res = getattr(part, "code_execution_result", None)
            if exec_res is not None and getattr(exec_res, "output", None) is not None:
                sandbox_stdout_chunks.append(exec_res.output)
            if part.text and not getattr(part, "thought", False) and not analyst_text_chunks:
                analyst_text_chunks.append(part.text)

    combined_analyst_text = "\n".join(analyst_text_chunks).strip()

    if not executed_code_chunks and combined_analyst_text:
        m_code = _CODE_BLOCK_RE.search(combined_analyst_text)
        if m_code:
            executed_code_chunks.append(m_code.group(1))
    if not sandbox_stdout_chunks and combined_analyst_text:
        m_out = _STDOUT_BLOCK_RE.search(combined_analyst_text)
        if m_out:
            sandbox_stdout_chunks.append(m_out.group(1))

    exact_python_code = "\n\n".join(c.strip() for c in executed_code_chunks if c.strip())
    exact_sandbox_stdout = "\n".join(o.strip() for o in sandbox_stdout_chunks if o.strip())
    original_input_text = "\n".join(u.strip() for u in original_user_chunks if u.strip())

    handoff_sections = [
        "ORIGINAL_VERIFICATION_INPUT:",
        original_input_text,
        "",
        "===EXECUTED_PYTHON_START===",
        exact_python_code,
        "===EXECUTED_PYTHON_END===",
        "",
        "===SANDBOX_STDOUT_START===",
        exact_sandbox_stdout,
        "===SANDBOX_STDOUT_END===",
        "",
        "SANDBOX_ANALYST_SUMMARY:",
        combined_analyst_text,
    ]
    return Event(
        output="\n".join(handoff_sections),
        state={
            "sandbox_python_code": exact_python_code,
            "sandbox_stdout": exact_sandbox_stdout,
        },
    )


# Stage 1: Deterministic Python Decimal + Forensic Ratio Sandbox Coder
math_sandbox_coder = LlmAgent(
    name="math_sandbox_coder",
    description=(
        "Executes deterministic Python decimal.Decimal (ROUND_HALF_UP) calculations "
        "in BuiltInCodeExecutor for bps spreads, percentage deltas, and forensic ratios."
    ),
    model=Gemini(
        model="gemini-4-carbon",
        retry_options=types.HttpRetryOptions(attempts=2),
        client_kwargs=_GEMINI_CLIENT_KWARGS,
    ),
    code_executor=BuiltInCodeExecutor(),
    tools=[],
    static_instruction=MATH_SANDBOX_STATIC_INSTRUCTION,
    generate_content_config=types.GenerateContentConfig(
        temperature=0.0,
        thinking_config=types.ThinkingConfig(thinking_level="low"),
        http_options=types.HttpOptions(timeout=180_000),
    ),
)

# Stage 2: Typed Schema Sealer (VerifiedMathBatch)
math_schema_sealer = LlmAgent(
    name="math_schema_sealer",
    description="Packages Stage 1 Python sandbox verification outputs into VerifiedMathBatch.",
    model=Gemini(
        model="gemini-4-neon",
        retry_options=types.HttpRetryOptions(attempts=2),
        client_kwargs=_GEMINI_CLIENT_KWARGS,
    ),
    output_schema=VerifiedMathBatch,
    tools=[],
    static_instruction=MATH_SCHEMA_SEALER_STATIC_INSTRUCTION,
    generate_content_config=types.GenerateContentConfig(
        temperature=0.0,
        thinking_config=types.ThinkingConfig(thinking_level="low"),
        http_options=types.HttpOptions(timeout=180_000),
    ),
)


_RESERVED_PAIR_KEYS = frozenset(
    {
        "pair_id",
        "claim_id",
        "metric_id",
        "metric_name",
        "discrepancy_detected",
        "materiality_summary",
        "python_code_executed",
        "sandbox_stdout",
        "sha256_proof_hash",
    }
)


def _try_parse_json_object(raw: str) -> Any:
    text = raw.strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except Exception:
        pass
    for open_ch, close_ch in (("{", "}"), ("[", "]")):
        start = text.find(open_ch)
        end = text.rfind(close_ch)
        if start != -1 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except Exception:
                continue
    return None


def _collect_candidate_dicts(node: Any, out: list[dict[str, Any]]) -> None:
    if isinstance(node, dict):
        out.append(node)
        for val in node.values():
            if isinstance(val, (dict, list)):
                _collect_candidate_dicts(val, out)
    elif isinstance(node, list):
        for elem in node:
            if isinstance(elem, (dict, list)):
                _collect_candidate_dicts(elem, out)


def _ratios_from_entry(entry: dict[str, Any]) -> dict[str, str]:
    nested = entry.get("forensic_ratios")
    if isinstance(nested, dict) and nested:
        return {str(k): str(v) for k, v in nested.items() if v is not None}
    fallback: dict[str, str] = {}
    for k, v in entry.items():
        if k in _RESERVED_PAIR_KEYS or isinstance(v, (dict, list)) or v is None:
            continue
        fallback[str(k)] = str(v)
    return fallback


def _extract_forensic_ratios_from_stdout(
    sandbox_stdout: str,
    pair_id: str,
) -> dict[str, str]:
    """Deterministically recover `forensic_ratios` printed by the Python sandbox
    regardless of top-level wrapper key (`results`, `pairs`, `verified_pairs`, `items`, etc.).
    """
    parsed = _try_parse_json_object(sandbox_stdout)
    if parsed is None:
        return {}

    if isinstance(parsed, dict) and isinstance(parsed.get(pair_id), dict):
        direct = _ratios_from_entry(parsed[pair_id])
        if direct:
            return direct

    all_dicts: list[dict[str, Any]] = []
    _collect_candidate_dicts(parsed, all_dicts)

    for entry in all_dicts:
        if entry.get("pair_id") == pair_id:
            matched = _ratios_from_entry(entry)
            if matched:
                return matched

    pair_like = [d for d in all_dicts if "forensic_ratios" in d or "pair_id" in d]
    if len(pair_like) == 1:
        single = _ratios_from_entry(pair_like[0])
        if single:
            return single

    if isinstance(parsed, dict):
        return _ratios_from_entry(parsed)
    return {}


# Stage 3: Deterministic Cryptographic SHA-256 Proof Sealer
def seal_cryptographic_hashes(
    ctx: Context,
    node_input: VerifiedMathBatch,
) -> Generator[Event, None, None]:
    """Deterministically compute and seal canonical SHA-256 proof hashes on every item."""
    batch = (
        node_input.model_copy(deep=True)
        if isinstance(node_input, VerifiedMathBatch)
        else VerifiedMathBatch.model_validate(node_input)
    )

    ground_truth_code = str(ctx.state.get("sandbox_python_code") or "").strip()
    ground_truth_stdout = str(ctx.state.get("sandbox_stdout") or "").strip()

    for item in batch.results:
        if ground_truth_code:
            item.python_code_executed = ground_truth_code
        if ground_truth_stdout:
            item.sandbox_stdout = ground_truth_stdout

        extracted_ratios = _extract_forensic_ratios_from_stdout(
            item.sandbox_stdout,
            item.pair_id,
        )
        if not extracted_ratios and ground_truth_stdout and ground_truth_stdout != item.sandbox_stdout:
            extracted_ratios = _extract_forensic_ratios_from_stdout(
                ground_truth_stdout,
                item.pair_id,
            )
        if extracted_ratios:
            merged_ratios = dict(extracted_ratios)
            merged_ratios.update(item.forensic_ratios)
            item.forensic_ratios = merged_ratios

        if not item.forensic_ratios:
            item.forensic_ratios = {
                "period_pct_delta": f"{item.computed_pct_delta}%",
                "period_bps_delta": f"{item.computed_bps_delta} bps",
            }

        item.sha256_proof_hash = compute_proof_hash(
            item.pair_id,
            item.python_code_executed,
            item.sandbox_stdout,
        )

    batch.verifier_service_identity = "vericall-math-verifier"

    serialized_json = batch.model_dump_json()
    yield Event(message=serialized_json)
    yield Event(output=batch)


root_agent = Workflow(
    name="math_verifier",
    description=(
        "VeriCall Zero-Trust Risk & Compliance Math Microservice (ADK 2.x Workflow: "
        "BuiltInCodeExecutor Decimal sandbox -> schema sealer -> SHA-256 proof sealer)."
    ),
    edges=[
        (START, math_sandbox_coder),
        (math_sandbox_coder, prepare_sandbox_handoff),
        (prepare_sandbox_handoff, math_schema_sealer),
        (math_schema_sealer, seal_cryptographic_hashes),
    ],
)

app = App(name="math_verifier", root_agent=root_agent)


async def run_math_verification_workflow(
    payload: MathVerificationBatchInput | dict[str, Any] | str,
    *,
    user_id: str = "service-a-orchestrator",
) -> VerifiedMathBatch:
    """Execute `root_agent` via `InMemoryRunner` and return the sealed `VerifiedMathBatch`."""
    if isinstance(payload, MathVerificationBatchInput):
        prompt_text = payload.model_dump_json(indent=2)
    elif isinstance(payload, str):
        prompt_text = payload
    else:
        validated = MathVerificationBatchInput.model_validate(payload)
        prompt_text = validated.model_dump_json(indent=2)

    tracer = get_tracer("vericall-math-verifier")
    with tracer.start_as_current_span("math_verifier.verify_batch") as span:
        span.set_attribute("service.name", "vericall-math-verifier")
        runner = InMemoryRunner(app=app)
        session = await runner.session_service.create_session(
            app_name=app.name,
            user_id=user_id,
        )

        final_output: Any = None
        last_text: str = ""

        async for event in runner.run_async(
            user_id=user_id,
            session_id=session.id,
            new_message=types.Content(
                role="user",
                parts=[types.Part.from_text(text=prompt_text)],
            ),
        ):
            if event.output is not None:
                final_output = event.output
            if event.content and event.content.parts:
                text_chunk = "".join(
                    p.text for p in event.content.parts if p.text and not getattr(p, "thought", False)
                )
                if text_chunk.strip():
                    last_text = text_chunk.strip()

        if isinstance(final_output, VerifiedMathBatch):
            return final_output
        if isinstance(final_output, dict):
            return VerifiedMathBatch.model_validate(final_output)
        if last_text:
            return VerifiedMathBatch.model_validate_json(last_text)
        raise RuntimeError("Math verification workflow completed without producing VerifiedMathBatch")
