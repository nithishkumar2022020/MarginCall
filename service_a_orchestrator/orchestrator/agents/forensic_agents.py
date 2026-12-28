"""ADK 2.x LlmAgent factories for parallel extraction, synthesis, and compliance critique."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

import httpx
from google.adk.agents import LlmAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.models import Gemini
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types
from pydantic import BaseModel, Field

from orchestrator.agents.prompts import (
    AUDIO_ANALYST_STATIC_INSTRUCTION,
    CRITIC_STATIC_INSTRUCTION,
    FILING_EXTRACTOR_STATIC_INSTRUCTION,
    HISTORICAL_DRIFT_STATIC_INSTRUCTION,
    SYNTHESIZER_STATIC_INSTRUCTION,
)
from orchestrator.bigquery_drift import query_historical_drift
from orchestrator.config import Settings, get_settings
from vericall_shared.schemas import (
    AudioExtractionResult,
    CriticAuditVerdict,
    DatasetKey,
    DiscrepancyCard,
    FilingExtractionResult,
    HistoricalDriftResult,
    VerifiedMathBatch,
)

logger = logging.getLogger(__name__)


class SynthesizerDraft(BaseModel):
    """Structured output of the forensic ``synthesizer`` agent prior to ``critic`` verification."""

    executive_credibility_index: int = Field(ge=0, le=100)
    executive_summary: str
    discrepancy_cards: list[DiscrepancyCard] = Field(default_factory=list)


MockModelHook = Callable[
    [str, CallbackContext, LlmRequest], Awaitable[LlmResponse | None] | LlmResponse | None
]
MathVerifierOverride = Callable[[Any], Awaitable[VerifiedMathBatch]]


@dataclass
class WorkflowExecutionContext:
    """Per-audit multimodal & runtime context bound to a single ADK Workflow execution."""

    audit_id: str
    dataset_key: DatasetKey
    company_name: str = ""
    ticker: str = ""
    fiscal_period: str = ""
    mode: str = "thorough"
    max_critic_iterations: int = 3
    total_pdf_pages: int = 1
    sanitized_pdf_text: str = ""
    audio_part: types.Part | None = None
    pdf_part: types.Part | None = None
    settings: Settings = field(default_factory=get_settings)
    service_b_http_client: httpx.AsyncClient | None = None
    allow_local_math_fallback: bool = False
    mock_model_hook: MockModelHook | None = None
    math_verifier_override: MathVerifierOverride | None = None


def _llm_timeout_config(thinking_level: str | None = None) -> types.GenerateContentConfig:
    kwargs: dict[str, Any] = {
        "http_options": types.HttpOptions(timeout=240_000),
        "temperature": 0.1,
    }
    if thinking_level:
        kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=thinking_level)  # type: ignore[arg-type]
    return types.GenerateContentConfig(**kwargs)


def _gemini_model(model_id: str) -> Gemini:
    return Gemini(
        model=model_id,
        retry_options=types.HttpRetryOptions(attempts=2),
    )


async def _maybe_invoke_mock_hook(
    agent_name: str,
    exec_ctx: WorkflowExecutionContext | None,
    callback_context: CallbackContext,
    llm_request: LlmRequest,
) -> LlmResponse | None:
    if exec_ctx is None or exec_ctx.mock_model_hook is None:
        return None
    res = exec_ctx.mock_model_hook(agent_name, callback_context, llm_request)
    if hasattr(res, "__await__"):
        return await res  # type: ignore[misc]
    return res  # type: ignore[return-value]


def _prepend_parts_to_request(llm_request: LlmRequest, extra_parts: list[types.Part]) -> None:
    if not extra_parts:
        return
    if llm_request.contents:
        first_content = llm_request.contents[0]
        existing_parts = list(first_content.parts or [])
        first_content.parts = [*extra_parts, *existing_parts]
    else:
        llm_request.contents = [types.Content(role="user", parts=extra_parts)]


def _compact_verified_math_dict(vm_obj: Any) -> Any:
    """Replace bulky Python code/stdout with `<sealed_by_service_b>` for fast LLM synthesis/critique."""
    if not isinstance(vm_obj, dict):
        return vm_obj
    compacted = dict(vm_obj)
    compacted["python_code_executed"] = "<sealed_by_service_b>"
    compacted["sandbox_stdout"] = "<sealed_by_service_b>"
    return compacted


def _compact_verified_math_batch(raw_batch: Any) -> Any:
    if not isinstance(raw_batch, dict):
        return raw_batch
    out = dict(raw_batch)
    if isinstance(out.get("results"), list):
        out["results"] = [_compact_verified_math_dict(item) for item in out["results"]]
    return out


def _compact_synthesizer_draft(raw_draft: Any) -> Any:
    if not isinstance(raw_draft, dict):
        return raw_draft
    out = dict(raw_draft)
    if isinstance(out.get("discrepancy_cards"), list):
        cards = []
        for card in out["discrepancy_cards"]:
            if isinstance(card, dict) and isinstance(card.get("verified_math"), dict):
                c_copy = dict(card)
                c_copy["verified_math"] = _compact_verified_math_dict(c_copy["verified_math"])
                cards.append(c_copy)
            else:
                cards.append(card)
        out["discrepancy_cards"] = cards
    return out


# ---------------------------------------------------------------------------
# 1. Parallel Branch A: Audio & Paralinguistic Claim Analyst (gemini-4-neon)
# ---------------------------------------------------------------------------


def create_audio_analyst_agent(
    exec_ctx: WorkflowExecutionContext | None = None,
    settings: Settings | None = None,
) -> LlmAgent:
    cfg = (exec_ctx.settings if exec_ctx else None) or settings or get_settings()

    async def _before_audio_model(
        callback_context: CallbackContext,
        llm_request: LlmRequest,
    ) -> LlmResponse | None:
        mocked = await _maybe_invoke_mock_hook("audio_analyst", exec_ctx, callback_context, llm_request)
        if mocked is not None:
            return mocked

        parts_to_inject: list[types.Part] = []
        if exec_ctx and exec_ctx.audio_part is not None:
            # Place deterministic audio Part first for Gemini 4 implicit prefix caching
            parts_to_inject.append(exec_ctx.audio_part)
        if exec_ctx:
            meta_prompt = (
                f"Audit Context: dataset_key={exec_ctx.dataset_key}, "
                f"company={exec_ctx.company_name or 'See filing'}, "
                f"ticker={exec_ctx.ticker or 'See filing'}, "
                f"period={exec_ctx.fiscal_period or 'Current Quarter'}.\n"
                "Extract ALL quantitative management claims (both suspect spin claims and accurate "
                "control claims) with verbatim quotes, timestamps, vocal_hedging_score, and acoustic_markers."
            )
            parts_to_inject.append(types.Part.from_text(text=meta_prompt))
        _prepend_parts_to_request(llm_request, parts_to_inject)
        return None

    return LlmAgent(
        name="audio_analyst",
        description="Extracts verbatim executive claims, timestamps, and acoustic hedging markers from earnings audio.",
        model=_gemini_model(cfg.EXTRACTION_MODEL),
        static_instruction=AUDIO_ANALYST_STATIC_INSTRUCTION,
        instruction="Analyze the attached earnings/roadshow audio recording and output AudioExtractionResult.",
        output_schema=AudioExtractionResult,
        generate_content_config=_llm_timeout_config("medium"),
        before_model_callback=_before_audio_model,
    )


# ---------------------------------------------------------------------------
# 2. Parallel Branch B: Statutory Filing & Footnote Extractor (gemini-4-neon)
# ---------------------------------------------------------------------------


def create_filing_extractor_agent(
    exec_ctx: WorkflowExecutionContext | None = None,
    settings: Settings | None = None,
) -> LlmAgent:
    cfg = (exec_ctx.settings if exec_ctx else None) or settings or get_settings()

    async def _before_filing_model(
        callback_context: CallbackContext,
        llm_request: LlmRequest,
    ) -> LlmResponse | None:
        mocked = await _maybe_invoke_mock_hook(
            "filing_extractor", exec_ctx, callback_context, llm_request
        )
        if mocked is not None:
            return mocked

        parts_to_inject: list[types.Part] = []
        if exec_ctx and exec_ctx.pdf_part is not None:
            parts_to_inject.append(exec_ctx.pdf_part)
        if exec_ctx and exec_ctx.sanitized_pdf_text:
            parts_to_inject.append(
                types.Part.from_text(
                    text=(
                        f"Sanitized 1-Indexed Paginated Statutory Filing Text "
                        f"(Total Pages = {exec_ctx.total_pdf_pages}, Regime = {exec_ctx.dataset_key}):\n\n"
                        f"{exec_ctx.sanitized_pdf_text}"
                    )
                )
            )
        _prepend_parts_to_request(llm_request, parts_to_inject)
        return None

    return LlmAgent(
        name="filing_extractor",
        description="Extracts exact 1-indexed statutory financial statement rows and footnote risks from PDF filings.",
        model=_gemini_model(cfg.EXTRACTION_MODEL),
        static_instruction=FILING_EXTRACTOR_STATIC_INSTRUCTION,
        instruction=(
            "Extract all material statutory metrics, working-capital rows, GAAP/Ind-AS reconciliations, "
            "and footnote risks from the filing with exact 1-indexed page numbers into FilingExtractionResult."
        ),
        output_schema=FilingExtractionResult,
        generate_content_config=_llm_timeout_config("medium"),
        before_model_callback=_before_filing_model,
    )


# ---------------------------------------------------------------------------
# 3. Parallel Branch C: BigQuery Multi-Quarter Narrative Drift (gemini-4-neon)
# ---------------------------------------------------------------------------


def create_historical_drift_agent(
    exec_ctx: WorkflowExecutionContext | None = None,
    settings: Settings | None = None,
) -> LlmAgent:
    cfg = (exec_ctx.settings if exec_ctx else None) or settings or get_settings()

    async def _before_drift_model(
        callback_context: CallbackContext,
        llm_request: LlmRequest,
    ) -> LlmResponse | None:
        mocked = await _maybe_invoke_mock_hook(
            "historical_drift", exec_ctx, callback_context, llm_request
        )
        if mocked is not None:
            return mocked

        if exec_ctx is not None:
            probe_snippet = exec_ctx.sanitized_pdf_text[:3000] if exec_ctx.sanitized_pdf_text else ""
            bq_drift = query_historical_drift(
                ticker=exec_ctx.ticker,
                jurisdiction=exec_ctx.dataset_key,
                claim_queries=[
                    f"{exec_ctx.company_name} {exec_ctx.ticker} margin bridge one-off logistics working capital guidance",
                    probe_snippet[:800],
                ],
                top_k=6,
                settings=cfg,
            )
            drift_context_text = (
                f"Issuer Context: company={exec_ctx.company_name}, ticker={exec_ctx.ticker}, "
                f"jurisdiction={exec_ctx.dataset_key}, current_period={exec_ctx.fiscal_period}.\n"
                f"BigQuery quarterly_corpus Vector Search Matches (768-dim gemini-embedding-2):\n"
                f"{bq_drift.model_dump_json(indent=2)}\n\n"
                f"Current Filing Excerpt:\n{probe_snippet[:2000]}"
            )
            _prepend_parts_to_request(
                llm_request,
                [types.Part.from_text(text=drift_context_text)],
            )
        return None

    return LlmAgent(
        name="historical_drift",
        description="Detects multi-quarter guidance walkbacks, repeated one-off charges, and KPI definition shifts.",
        model=_gemini_model(cfg.EXTRACTION_MODEL),
        static_instruction=HISTORICAL_DRIFT_STATIC_INSTRUCTION,
        instruction=(
            "Analyze the retrieved BigQuery prior-quarter management statements against the current "
            "period filing context and output HistoricalDriftResult."
        ),
        output_schema=HistoricalDriftResult,
        generate_content_config=_llm_timeout_config("low"),
        before_model_callback=_before_drift_model,
    )


# ---------------------------------------------------------------------------
# 4. Bounded Loop Stage 1: Forensic Synthesizer (gemini-4-carbon)
# ---------------------------------------------------------------------------


def create_synthesizer_agent(
    exec_ctx: WorkflowExecutionContext | None = None,
    settings: Settings | None = None,
) -> LlmAgent:
    cfg = (exec_ctx.settings if exec_ctx else None) or settings or get_settings()

    async def _before_synthesizer_model(
        callback_context: CallbackContext,
        llm_request: LlmRequest,
    ) -> LlmResponse | None:
        mocked = await _maybe_invoke_mock_hook("synthesizer", exec_ctx, callback_context, llm_request)
        if mocked is not None:
            return mocked

        state = callback_context.state
        evidence_bundle = {
            "audit_id": exec_ctx.audit_id if exec_ctx else state.get("audit_id", ""),
            "dataset_key": exec_ctx.dataset_key if exec_ctx else state.get("dataset_key", "US_10Q"),
            "total_pdf_pages": exec_ctx.total_pdf_pages
            if exec_ctx
            else state.get("total_pdf_pages", 15),
            "critic_iteration": state.get("critic_iteration", 0),
            "prior_critic_verdict": state.get("latest_critic_verdict"),
            "prior_draft": _compact_synthesizer_draft(state.get("latest_synthesizer_draft")),
            "audio_extraction": state.get("audio_extraction"),
            "filing_extraction": state.get("filing_extraction"),
            "historical_drift": state.get("historical_drift"),
            "verified_math_batch": _compact_verified_math_batch(state.get("verified_math_batch")),
        }
        _prepend_parts_to_request(
            llm_request,
            [
                types.Part.from_text(
                    text=(
                        "FORENSIC EVIDENCE BUNDLE & SERVICE B CRYPTOGRAPHIC PROOFS:\n"
                        f"{json.dumps(evidence_bundle, default=str)}"
                    )
                )
            ],
        )
        return None

    return LlmAgent(
        name="synthesizer",
        description="Synthesizes ranked DiscrepancyCards and executive_credibility_index from verified evidence.",
        model=_gemini_model(cfg.REASONING_MODEL),
        static_instruction=SYNTHESIZER_STATIC_INSTRUCTION,
        instruction=(
            "Synthesize the forensic DiscrepancyCard ledger and executive_credibility_index from the "
            "evidence bundle. Exclude accurate control claims; set python_code_executed and sandbox_stdout "
            "to '<sealed_by_service_b>' and preserve exact pair_id and sha256_proof_hash."
        ),
        output_schema=SynthesizerDraft,
        output_key="latest_synthesizer_draft",
        generate_content_config=_llm_timeout_config("low"),
        before_model_callback=_before_synthesizer_model,
    )


# ---------------------------------------------------------------------------
# 5. Bounded Loop Stage 2: Institutional Compliance Critic (gemini-4-carbon)
# ---------------------------------------------------------------------------


def create_critic_agent(
    exec_ctx: WorkflowExecutionContext | None = None,
    settings: Settings | None = None,
) -> LlmAgent:
    cfg = (exec_ctx.settings if exec_ctx else None) or settings or get_settings()

    async def _before_critic_model(
        callback_context: CallbackContext,
        llm_request: LlmRequest,
    ) -> LlmResponse | None:
        mocked = await _maybe_invoke_mock_hook("critic", exec_ctx, callback_context, llm_request)
        if mocked is not None:
            return mocked

        state = callback_context.state
        next_iter = int(state.get("critic_iteration", 0)) + 1
        audit_packet = {
            "iteration": next_iter,
            "total_pdf_pages": exec_ctx.total_pdf_pages
            if exec_ctx
            else state.get("total_pdf_pages", 15),
            "synthesizer_draft": _compact_synthesizer_draft(state.get("latest_synthesizer_draft")),
            "source_audio_extraction": state.get("audio_extraction"),
            "source_filing_extraction": state.get("filing_extraction"),
            "service_b_verified_math": _compact_verified_math_batch(state.get("verified_math_batch")),
        }
        _prepend_parts_to_request(
            llm_request,
            [
                types.Part.from_text(
                    text=(f"COMPLIANCE CRITIC AUDIT PACKET:\n{json.dumps(audit_packet, default=str)}")
                )
            ],
        )
        return None

    return LlmAgent(
        name="critic",
        description="Audits every DiscrepancyCard for verbatim quote accuracy, page bounds, unit parity, and SHA-256 math proof.",
        model=_gemini_model(cfg.REASONING_MODEL),
        static_instruction=CRITIC_STATIC_INSTRUCTION,
        instruction="Audit every DiscrepancyCard in synthesizer_draft and return CriticAuditVerdict.",
        output_schema=CriticAuditVerdict,
        output_key="latest_critic_verdict",
        generate_content_config=_llm_timeout_config("low"),
        before_model_callback=_before_critic_model,
    )
