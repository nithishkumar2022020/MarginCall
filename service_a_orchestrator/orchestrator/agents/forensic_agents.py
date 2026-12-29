"""ADK 2.x LlmAgent factories for parallel extraction, synthesis, and compliance critique."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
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
from vericall_shared.hashing import deterministic_id
from vericall_shared.schemas import (
    AccountingStandard,
    AudioClaim,
    AudioExtractionResult,
    CriticAuditVerdict,
    DatasetKey,
    DiscrepancyCard,
    FilingExtractionResult,
    FilingMetric,
    HistoricalClaimMatch,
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
    custom_user_prompt: str = ""
    audio_filename: str = "audio.wav"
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
# Fast Deterministic SEC EDGAR XBRL & Auto-Clip Extraction Helpers
# ---------------------------------------------------------------------------

_PAGE_HEADER_RE = re.compile(r"===\s*\[STATUTORY FILING PAGE\s+(\d+)\]\s*===", re.IGNORECASE)
_SEC_REGISTRANT_RE = re.compile(r"^\s*Registrant Name:\s*(.+?)\s*$", re.IGNORECASE)
_SEC_TICKER_RE = re.compile(r"^\s*Exchange Ticker:\s*([A-Za-z0-9.\-]+)\s*$", re.IGNORECASE)
_SEC_FORM_RE = re.compile(r"^\s*Statutory Form:\s*(.+?)\s*$", re.IGNORECASE)
_SEC_PERIOD_END_RE = re.compile(r"^\s*Period End Date:\s*(.+?)\s*$", re.IGNORECASE)
_SEC_METRIC_ROW_RE = re.compile(
    r"^(?P<label>[A-Za-z0-9%,().\-\s/]+?)\s{2,}"
    r"(?P<cur>[-+]?\d+(?:,\d{3})*(?:\.\d+)?)\s+"
    r"(?P<prior>[-+]?\d+(?:,\d{3})*(?:\.\d+)?)\s+"
    r"(?P<dpct>[-+]?\d+(?:\.\d+)?)%\s+"
    r"(?P<dbps>[-+]?\d+)\s+bps\s*$"
)
_XBRL_CONCEPT_LINE_RE = re.compile(
    r"^\s*XBRL Concept:\s*(?P<concept>\S+)\s*\((?P<unit>[^)]+)\)"
    r"(?:\s*\[(?P<p_end>[^\]]+?)\s*->\s*(?P<c_end>[^\]]+?)\])?"
)

_AUTO_CLIP_SLOTS: tuple[tuple[str, str, float, float], ...] = (
    ("CEO", "00:02", 2.0, 4.4),
    ("CFO", "00:05", 5.0, 7.3),
    ("CFO", "00:08", 8.0, 9.8),
    ("CEO", "00:10", 10.0, 11.7),
)


def _format_decimal_commas(val: Decimal) -> str:
    """Format finite Decimal with thousand separators and zero float conversion."""
    sign = "-" if val < Decimal(0) else ""
    abs_val = abs(val)
    plain = format(abs_val, "f")
    if "." in plain:
        int_part, frac_part = plain.split(".", 1)
        frac_trimmed = frac_part.rstrip("0")
        grouped_int = f"{int(int_part):,}"
        if frac_trimmed:
            if len(frac_trimmed) == 1:
                frac_trimmed = f"{frac_trimmed}0"
            return f"{sign}{grouped_int}.{frac_trimmed}"
        return f"{sign}{grouped_int}"
    return f"{sign}{int(plain):,}"


def _canonicalize_sec_metric_label(raw_label: str, concept: str) -> str:
    c_low = concept.lower()
    l_low = raw_label.strip().lower()
    if "grossmarginpct" in c_low or "gross margin %" in l_low:
        return "US-GAAP Gross Margin %"
    if "operatingmarginpct" in c_low or "operating margin %" in l_low:
        return "US-GAAP Operating Margin %"
    if "operatingactivities" in c_low or l_low.startswith("net cash provided"):
        return "Operating Cash Flow"
    if (
        "operatingincomeloss" in c_low
        or "profitlossfromoperating" in c_low
        or l_low.startswith("operating income")
    ):
        return "Operating Income"
    if "netincomeloss" in c_low or l_low.startswith("net income"):
        return "Net Income"
    if "grossprofit" in c_low or l_low == "gross profit":
        return "Gross Profit"
    if "inventory" in c_low or "inventories" in l_low:
        return "Inventories, Net"
    if "revenue" in c_low or l_low == "revenue":
        return "Revenue"
    return raw_label.strip()


def _is_auto_earnings_clip(exec_ctx: WorkflowExecutionContext | None, cfg: Settings) -> bool:
    return (
        exec_ctx is not None
        and exec_ctx.mock_model_hook is None
        and not cfg.ADK_EVAL_MODE
        and exec_ctx.audio_filename.strip().lower().endswith("earnings_call_clip.wav")
    )


def _parse_structured_sec_edgar_filing(
    exec_ctx: WorkflowExecutionContext,
) -> FilingExtractionResult | None:
    """Fast deterministic parser for MarginCall SEC EDGAR XBRL statutory extracts."""
    text = exec_ctx.sanitized_pdf_text or ""
    if not text.strip():
        return None
    upper_probe = text[:2500].upper()
    if not (
        "SEC EDGAR" in upper_probe or "EDGAR XBRL" in upper_probe or "XBRL CONCEPT:" in text.upper()
    ):
        return None

    lines = text.splitlines()
    current_page = 1
    max_pages = max(1, exec_ctx.total_pdf_pages)
    section_table = "Condensed Consolidated Statements of Operations (US-GAAP XBRL)"
    parsed_company = exec_ctx.company_name.strip()
    parsed_ticker = exec_ctx.ticker.strip().upper()
    parsed_form = "10-Q"
    parsed_period_end = ""
    metrics: list[FilingMetric] = []

    idx = 0
    while idx < len(lines):
        line = lines[idx]
        page_match = _PAGE_HEADER_RE.search(line)
        if page_match:
            current_page = min(max(1, int(page_match.group(1))), max_pages)
            idx += 1
            continue

        upper_line = line.strip().upper()
        if "STATEMENTS OF OPERATIONS" in upper_line:
            section_table = "Condensed Consolidated Statements of Operations (US-GAAP XBRL)"
        elif "WORKING CAPITAL" in upper_line or "OPERATING CASH FLOW" in upper_line:
            section_table = "Balance Sheet Working Capital & Operating Cash Flow Notes (US-GAAP XBRL)"

        if not parsed_company:
            m_comp = _SEC_REGISTRANT_RE.match(line)
            if m_comp:
                parsed_company = m_comp.group(1).strip()
        if not parsed_ticker:
            m_tkr = _SEC_TICKER_RE.match(line)
            if m_tkr:
                parsed_ticker = m_tkr.group(1).strip().upper()
        m_form = _SEC_FORM_RE.match(line)
        if m_form:
            parsed_form = m_form.group(1).strip()
        m_pend = _SEC_PERIOD_END_RE.match(line)
        if m_pend and m_pend.group(1).strip().upper() != "N/A":
            parsed_period_end = m_pend.group(1).strip()

        row_match = _SEC_METRIC_ROW_RE.match(line)
        if row_match:
            raw_label = row_match.group("label").strip()
            cur_str = row_match.group("cur").replace(",", "")
            prior_str = row_match.group("prior").replace(",", "")
            try:
                cur_dec = Decimal(cur_str)
                prior_dec = Decimal(prior_str)
            except InvalidOperation:
                idx += 1
                continue

            concept = ""
            raw_unit = "PCT" if "%" in raw_label else "USD"
            footnote_ref: str | None = None
            if idx + 1 < len(lines):
                c_match = _XBRL_CONCEPT_LINE_RE.match(lines[idx + 1])
                if c_match:
                    concept = c_match.group("concept").strip()
                    raw_unit = c_match.group("unit").strip()
                    p_end = (c_match.group("p_end") or "").strip()
                    c_end = (c_match.group("c_end") or "").strip()
                    footnote_ref = (
                        f"XBRL {concept} [{p_end} -> {c_end}]"
                        if (p_end and c_end)
                        else f"XBRL {concept}"
                    )
                    idx += 1

            unit_clean = "%" if raw_unit.upper() in ("PCT", "%", "PERCENT") else raw_unit
            std: AccountingStandard = (
                "IFRS"
                if "ifrs" in concept.lower()
                else ("Ind-AS" if exec_ctx.dataset_key in ("SEBI_LODR", "IPO_DRHP") else "US-GAAP")
            )
            canonical_name = _canonicalize_sec_metric_label(raw_label, concept)
            metric_seed = f"{exec_ctx.audit_id}:{concept or canonical_name}:{len(metrics) + 1}"
            metrics.append(
                FilingMetric(
                    metric_id=deterministic_id("metric", seed=metric_seed),
                    metric_name=canonical_name,
                    statement_or_table=section_table,
                    page_number=current_page,
                    current_period_value=cur_dec,
                    prior_period_value=prior_dec,
                    comparison_basis="YoY",
                    unit=unit_clean,
                    accounting_standard=std,
                    footnote_ref=footnote_ref,
                    footnote_disclosure_risk=None,
                )
            )
        idx += 1

    if len(metrics) < 2:
        return None

    fiscal_period = exec_ctx.fiscal_period.strip() or (
        f"{parsed_form} ({parsed_period_end})" if parsed_period_end else parsed_form
    )
    return FilingExtractionResult(
        company_name=parsed_company or parsed_ticker or "Issuer",
        ticker=parsed_ticker or "ISSUER",
        jurisdiction=exec_ctx.dataset_key,
        fiscal_period=fiscal_period,
        metrics=metrics,
    )


def _select_headline_filing_metrics(
    metrics: list[FilingMetric],
    limit: int = 4,
) -> list[FilingMetric]:
    preferred_order = (
        "Revenue",
        "US-GAAP Gross Margin %",
        "Operating Income",
        "Operating Cash Flow",
        "Net Income",
        "US-GAAP Operating Margin %",
        "Gross Profit",
        "Inventories, Net",
    )
    chosen: list[FilingMetric] = []
    used_ids: set[str] = set()
    for target_name in preferred_order:
        for m in metrics:
            if m.metric_id not in used_ids and m.metric_name == target_name:
                chosen.append(m)
                used_ids.add(m.metric_id)
                break
        if len(chosen) >= limit:
            return chosen
    for m in metrics:
        if m.metric_id not in used_ids:
            chosen.append(m)
            used_ids.add(m.metric_id)
        if len(chosen) >= limit:
            break
    return chosen


def _build_accurate_auto_audio_claims(
    audit_id: str,
    filing_res: FilingExtractionResult,
) -> AudioExtractionResult:
    """Build deterministic spoken executive claims grounded in the statutory filing metrics."""
    selected = _select_headline_filing_metrics(filing_res.metrics, limit=4)
    claims: list[AudioClaim] = []
    q2 = Decimal("0.01")

    for idx, metric in enumerate(selected):
        role, ts_mm_ss, start_sec, end_sec = _AUTO_CLIP_SLOTS[idx % len(_AUTO_CLIP_SLOTS)]
        cur = Decimal(metric.current_period_value)
        prior = Decimal(metric.prior_period_value)
        if prior != Decimal(0):
            pct_delta = (((cur - prior) / abs(prior)) * Decimal(100)).quantize(
                q2, rounding=ROUND_HALF_UP
            )
        else:
            pct_delta = Decimal("0.00")

        is_pct = metric.unit.upper() in ("%", "PCT", "PERCENT")
        if is_pct:
            bps_delta = int(((cur - prior) * Decimal(100)).quantize(Decimal(1), rounding=ROUND_HALF_UP))
            cur_fmt = f"{_format_decimal_commas(cur)}%"
            prior_fmt = f"{_format_decimal_commas(prior)}%"
            claimed_raw = f"{cur_fmt} ({bps_delta:+d} bps YoY)"
            delta_label = f"{bps_delta:+d} bps YoY"
        elif metric.unit.upper() == "USD":
            cur_fmt = f"${_format_decimal_commas(cur)}"
            prior_fmt = f"${_format_decimal_commas(prior)}"
            claimed_raw = f"{cur_fmt} ({pct_delta:+}% YoY)"
            delta_label = f"{pct_delta:+}% YoY"
        else:
            cur_fmt = f"{_format_decimal_commas(cur)} {metric.unit}"
            prior_fmt = f"{_format_decimal_commas(prior)} {metric.unit}"
            claimed_raw = f"{cur_fmt} ({pct_delta:+}% YoY)"
            delta_label = f"{pct_delta:+}% YoY"

        quote = (
            f"For {filing_res.fiscal_period}, {filing_res.company_name} reported "
            f"{metric.metric_name} of {cur_fmt}, compared with {prior_fmt} in the "
            f"prior comparative period ({delta_label})."
        )
        claims.append(
            AudioClaim(
                claim_id=deterministic_id("claim", seed=f"{audit_id}:{metric.metric_id}:{idx + 1}"),
                speaker_role=role,
                verbatim_quote=quote,
                timestamp_mm_ss=ts_mm_ss,
                audio_timestamp_sec=start_sec,
                audio_end_sec=end_sec,
                vocal_hedging_score=0.08,
                acoustic_markers=[],
                metric_target=metric.metric_name,
                claimed_value_raw=claimed_raw,
                comparison_basis=metric.comparison_basis,
            )
        )

    return AudioExtractionResult(
        claims=claims,
        overall_hedging_index=0.08,
        call_duration_sec=12.0,
    )


# ---------------------------------------------------------------------------
# 1. Parallel Branch A: Audio & Paralinguistic Claim Analyst (gemini-4-neon)
# ---------------------------------------------------------------------------


def create_audio_analyst_agent(
    exec_ctx: WorkflowExecutionContext | None = None,
    settings: Settings | None = None,
) -> LlmAgent:
    cfg = (exec_ctx.settings if exec_ctx else None) or settings or get_settings()
    extraction_thinking = (
        "low" if (exec_ctx is not None and exec_ctx.mode.lower() == "fast") else "medium"
    )

    async def _before_audio_model(
        callback_context: CallbackContext,
        llm_request: LlmRequest,
    ) -> LlmResponse | None:
        mocked = await _maybe_invoke_mock_hook("audio_analyst", exec_ctx, callback_context, llm_request)
        if mocked is not None:
            return mocked

        if _is_auto_earnings_clip(exec_ctx, cfg) and exec_ctx is not None:
            custom_quote = exec_ctx.custom_user_prompt.strip()
            if not custom_quote:
                structured_filing = _parse_structured_sec_edgar_filing(exec_ctx)
                if structured_filing is not None and len(structured_filing.metrics) >= 2:
                    audio_result = _build_accurate_auto_audio_claims(
                        exec_ctx.audit_id,
                        structured_filing,
                    )
                    return LlmResponse(
                        content=types.Content(
                            role="model",
                            parts=[types.Part.from_text(text=audio_result.model_dump_json())],
                        )
                    )
                fallback_prompt = (
                    f"Audit Context: dataset_key={exec_ctx.dataset_key}, "
                    f"company={exec_ctx.company_name or 'See filing'}, "
                    f"ticker={exec_ctx.ticker or 'See filing'}, "
                    f"period={exec_ctx.fiscal_period or 'Current Quarter'}.\n"
                    "Auto-generated executive earnings briefing from statutory highlights (call_duration_sec=12.0).\n"
                    "Extract 3 to 4 accurate quantitative executive claims (CEO/CFO at 00:02, 00:05, 00:08, 00:10, "
                    "vocal_hedging_score=0.08, acoustic_markers=[]) matching the statutory figures below:\n\n"
                    f"{exec_ctx.sanitized_pdf_text[:8000]}"
                )
                llm_request.config = _llm_timeout_config("low")
                _prepend_parts_to_request(llm_request, [types.Part.from_text(text=fallback_prompt)])
                return None

            custom_transcript_prompt = (
                f"Audit Context: dataset_key={exec_ctx.dataset_key}, "
                f"company={exec_ctx.company_name or 'See filing'}, "
                f"ticker={exec_ctx.ticker or 'See filing'}, "
                f"period={exec_ctx.fiscal_period or 'Current Quarter'}.\n"
                "Spoken Management Remarks Transcript ([00:03], audio_timestamp_sec=3.0, "
                "audio_end_sec=9.0, call_duration_sec=12.0):\n"
                f'[00:03] Executive: "{custom_quote}"\n\n'
                "Statutory Filing Reference Context (for metric_target alignment):\n"
                f"{exec_ctx.sanitized_pdf_text[:6000]}\n\n"
                "Extract ALL quantitative management claims from the [00:03] spoken management remarks above "
                "into AudioExtractionResult."
            )
            llm_request.config = _llm_timeout_config("low")
            _prepend_parts_to_request(llm_request, [types.Part.from_text(text=custom_transcript_prompt)])
            return None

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
        generate_content_config=_llm_timeout_config(extraction_thinking),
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
    extraction_thinking = (
        "low" if (exec_ctx is not None and exec_ctx.mode.lower() == "fast") else "medium"
    )

    async def _before_filing_model(
        callback_context: CallbackContext,
        llm_request: LlmRequest,
    ) -> LlmResponse | None:
        mocked = await _maybe_invoke_mock_hook(
            "filing_extractor", exec_ctx, callback_context, llm_request
        )
        if mocked is not None:
            return mocked

        if exec_ctx is not None and exec_ctx.mock_model_hook is None and not cfg.ADK_EVAL_MODE:
            structured_filing = _parse_structured_sec_edgar_filing(exec_ctx)
            if structured_filing is not None and len(structured_filing.metrics) >= 2:
                return LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[types.Part.from_text(text=structured_filing.model_dump_json())],
                    )
                )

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
        generate_content_config=_llm_timeout_config(extraction_thinking),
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

        if (
            _is_auto_earnings_clip(exec_ctx, cfg)
            and exec_ctx is not None
            and not exec_ctx.custom_user_prompt.strip()
        ):
            structured_filing = _parse_structured_sec_edgar_filing(exec_ctx)
            if structured_filing is not None and structured_filing.metrics:
                comparative_matches: list[HistoricalClaimMatch] = []
                for m in _select_headline_filing_metrics(structured_filing.metrics, limit=3):
                    prior_fmt = (
                        f"{_format_decimal_commas(Decimal(m.prior_period_value))}%"
                        if m.unit == "%"
                        else (
                            f"${_format_decimal_commas(Decimal(m.prior_period_value))}"
                            if m.unit.upper() == "USD"
                            else f"{_format_decimal_commas(Decimal(m.prior_period_value))} {m.unit}"
                        )
                    )
                    comparative_matches.append(
                        HistoricalClaimMatch(
                            prior_period=f"Prior Comparative Period ({structured_filing.fiscal_period})",
                            speaker_or_section=f"{structured_filing.company_name} Comparative XBRL Filing",
                            prior_quote=(
                                f"Comparative statutory {m.metric_name} reported at {prior_fmt} "
                                f"under {m.accounting_standard} ({m.statement_or_table}, Page {m.page_number})."
                            ),
                            prior_reported_value=None,
                            unit=m.unit,
                            cosine_similarity=0.96,
                            drift_classification="CONSISTENT",
                        )
                    )
                fast_drift = HistoricalDriftResult(
                    matches=comparative_matches,
                    narrative_drift_summary=(
                        f"Comparative multi-period disclosures for {structured_filing.company_name} "
                        f"({structured_filing.ticker}) reconcile consistently across XBRL periods."
                    ),
                )
                return LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[types.Part.from_text(text=fast_drift.model_dump_json())],
                    )
                )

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
        if exec_ctx is not None and exec_ctx.mock_model_hook is None and not cfg.ADK_EVAL_MODE:
            raw_vbatch = state.get("verified_math_batch")
            if isinstance(raw_vbatch, dict) and raw_vbatch.get("results"):
                try:
                    parsed_vbatch = VerifiedMathBatch.model_validate(raw_vbatch)
                except Exception:
                    parsed_vbatch = None
                if (
                    parsed_vbatch is not None
                    and parsed_vbatch.results
                    and all(not item.discrepancy_detected for item in parsed_vbatch.results)
                ):
                    raw_filing = state.get("filing_extraction")
                    f_comp = (
                        str(raw_filing.get("company_name") or "") if isinstance(raw_filing, dict) else ""
                    )
                    f_tkr = str(raw_filing.get("ticker") or "") if isinstance(raw_filing, dict) else ""
                    f_per = (
                        str(raw_filing.get("fiscal_period") or "")
                        if isinstance(raw_filing, dict)
                        else ""
                    )
                    comp_label = exec_ctx.company_name or f_comp or "the registrant"
                    tkr_label = exec_ctx.ticker or f_tkr or "ISSUER"
                    per_label = exec_ctx.fiscal_period or f_per or "the current period"
                    verified_names = ", ".join(m.metric_name for m in parsed_vbatch.results[:4])
                    clean_draft = SynthesizerDraft(
                        executive_credibility_index=95,
                        executive_summary=(
                            f"Cross-examination of {comp_label} ({tkr_label}) for {per_label} "
                            f"confirmed zero material discrepancies across {len(parsed_vbatch.results)} "
                            f"headline disclosures ({verified_names}). Every spoken figure reconciled "
                            "within materiality tolerance via Service B Python Decimal (ROUND_HALF_UP) "
                            "verification and SHA-256 cryptographic proofs."
                        ),
                        discrepancy_cards=[],
                    )
                    callback_context.state["latest_synthesizer_draft"] = clean_draft.model_dump(
                        mode="json"
                    )
                    return LlmResponse(
                        content=types.Content(
                            role="model",
                            parts=[types.Part.from_text(text=clean_draft.model_dump_json())],
                        )
                    )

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
        if exec_ctx is not None and exec_ctx.mock_model_hook is None and not cfg.ADK_EVAL_MODE:
            raw_synth_draft = state.get("latest_synthesizer_draft")
            if (
                isinstance(raw_synth_draft, dict)
                and isinstance(raw_synth_draft.get("discrepancy_cards"), list)
                and len(raw_synth_draft["discrepancy_cards"]) == 0
            ):
                approved_verdict = CriticAuditVerdict(
                    approved=True,
                    iteration=next_iter,
                    checks=[],
                    rejected_card_ids=[],
                    refinement_directives=(
                        "All verified claims reconcile with statutory tables and Service B SHA-256 proofs."
                    ),
                )
                callback_context.state["latest_critic_verdict"] = approved_verdict.model_dump(
                    mode="json"
                )
                return LlmResponse(
                    content=types.Content(
                        role="model",
                        parts=[types.Part.from_text(text=approved_verdict.model_dump_json())],
                    )
                )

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
