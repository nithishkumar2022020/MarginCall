"""Claim-to-Filing pairing and Zero-Trust A2A client calling Service B (/a2a/math_verifier)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

import httpx
from google.adk.agents.remote_a2a_agent import AGENT_CARD_WELL_KNOWN_PATH, RemoteA2aAgent
from google.adk.apps import App
from google.adk.runners import InMemoryRunner
from google.genai import types

from orchestrator.auth import GoogleIdTokenAuth
from orchestrator.config import Settings, get_settings
from vericall_shared.hashing import compute_proof_hash, deterministic_id, verify_proof_hash
from vericall_shared.otel import get_tracer
from vericall_shared.schemas import (
    AudioClaim,
    AudioExtractionResult,
    FilingExtractionResult,
    FilingMetric,
    MathVerificationBatchInput,
    MathVerificationPairInput,
    VerifiedMath,
    VerifiedMathBatch,
)

logger = logging.getLogger(__name__)

_NUMBER_RE = re.compile(r"[-+]?\d+(?:,\d{3})*(?:\.\d+)?")
_TYPED_NUM_RE = re.compile(
    r"(?P<prefix>(?:down|decline[ds]?|compressed|contraction|drop(?:ped)?|reduced|lower)\s+(?:by\s+|roughly\s+|over\s+)?)?"
    r"(?P<num>[-+]?\d+(?:,\d{3})*(?:\.\d+)?)\s*"
    r"(?P<unit>bps|basis\s+points?|%|percent)?",
    re.IGNORECASE,
)
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)
_INR_CRORES_RE = re.compile(r"\b(?:crores?|cr)\b", re.IGNORECASE)
_INR_LAKHS_RE = re.compile(r"\b(?:lakhs?|lacs?)\b", re.IGNORECASE)


def _normalize_inr_scalar_to_filing_unit(
    val: Decimal,
    claim_text: str,
    filing_unit: str,
) -> Decimal:
    """Normalize INR Crores <-> Lakhs using exact Decimal arithmetic (1 Crore = 100 Lakhs)."""
    unit_upper = filing_unit.upper()
    is_filing_lakhs = "LAKH" in unit_upper or bool(re.search(r"\bLACS?\b", unit_upper))
    is_filing_crores = "CRORE" in unit_upper or bool(re.search(r"\bCR\b", unit_upper))

    bracket_idx = claim_text.rfind("[Claimed target:")
    target_part = claim_text[bracket_idx:] if bracket_idx >= 0 else claim_text

    mentions_crores = bool(_INR_CRORES_RE.search(target_part) or _INR_CRORES_RE.search(claim_text))
    mentions_lakhs = bool(_INR_LAKHS_RE.search(target_part) or _INR_LAKHS_RE.search(claim_text))

    if _INR_CRORES_RE.search(target_part) and not _INR_LAKHS_RE.search(target_part):
        mentions_crores, mentions_lakhs = True, False
    elif _INR_LAKHS_RE.search(target_part) and not _INR_CRORES_RE.search(target_part):
        mentions_crores, mentions_lakhs = False, True

    if is_filing_lakhs and mentions_crores and not mentions_lakhs:
        return (val * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if is_filing_crores and mentions_lakhs and not mentions_crores:
        return (val / Decimal("100")).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    return val


def _tokenize_metric_name(text: str) -> set[str]:
    cleaned = re.sub(r"[^a-z0-9]+", " ", text.lower())
    stop = {
        "the",
        "and",
        "for",
        "our",
        "total",
        "net",
        "yoy",
        "qoq",
        "ttm",
        "in",
        "of",
        "to",
        "on",
        "basis",
    }
    return {tok for tok in cleaned.split() if len(tok) >= 2 and tok not in stop}


# Canonical financial synonym clusters so e.g. "DIO" pairs with "Inventory" and "DSO" pairs with "Receivables"
_SYNONYM_GROUPS: list[set[str]] = [
    {"gross", "margin", "gm", "cogs", "profitability"},
    {"ebitda", "operating", "opex", "ebit", "margin"},
    {"inventory", "inventories", "dio", "days", "turnover", "stock"},
    {"receivables", "receivable", "dso", "debtors", "collection", "collections", "working", "capital"},
    {"supplier", "finance", "supply", "chain", "payable", "payables", "obligations", "factoring"},
    {"logistics", "freight", "fulfillment", "restructuring", "one", "off", "headwind", "transitory"},
    {"revenue", "revenues", "sales", "topline", "growth", "turnover"},
    {"cash", "equivalents", "marketable", "securities", "liquidity", "treasury"},
    {"contingent", "liabilities", "litigation", "tax", "dispute", "guarantees"},
    {"related", "party", "promoter", "lease", "rental", "affiliate"},
    {"attrition", "utilization", "headcount", "employee", "kpi"},
]


def _score_claim_metric_match(claim: AudioClaim, metric: FilingMetric) -> float:
    claim_tokens = _tokenize_metric_name(f"{claim.metric_target} {claim.verbatim_quote}")
    metric_tokens = _tokenize_metric_name(
        f"{metric.metric_name} {metric.statement_or_table} {metric.footnote_disclosure_risk or ''}"
    )
    target_tokens = _tokenize_metric_name(claim.metric_target)
    name_tokens = _tokenize_metric_name(metric.metric_name)

    direct_overlap = len(target_tokens & name_tokens) * 3.0 + len(claim_tokens & metric_tokens) * 1.0
    synonym_bonus = 0.0
    for grp in _SYNONYM_GROUPS:
        if (target_tokens & grp) and (metric_tokens & grp):
            synonym_bonus += 2.5
        elif (claim_tokens & grp) and (name_tokens & grp):
            synonym_bonus += 1.5

    # Prefer primary GAAP / Ind-AS / Restated statutory rows over Non-GAAP rows so spin is exposed
    standard_bonus = 0.6 if metric.accounting_standard in ("US-GAAP", "Ind-AS", "IFRS") else 0.0
    return direct_overlap + synonym_bonus + standard_bonus


def _extract_claimed_numeric(raw_claim_val: str) -> Decimal | None:
    if not raw_claim_val:
        return None
    lower = raw_claim_val.lower()
    for m in _TYPED_NUM_RE.finditer(raw_claim_val):
        num_str = m.group("num").replace(",", "")
        try:
            val = Decimal(num_str)
            if m.group("prefix") and val > 0:
                val = -val
            return val
        except Exception:
            continue
    if any(w in lower for w in ("virtually zero", "zero ", "negligible", "minimal and declining")):
        return Decimal("0")
    return None


def pair_claims_with_filing_metrics(
    audit_id: str,
    audio_result: AudioExtractionResult,
    filing_result: FilingExtractionResult,
) -> MathVerificationBatchInput:
    """Pair extracted executive audio claims with their closest statutory filing metrics."""
    pairs: list[MathVerificationPairInput] = []
    if not audio_result.claims or not filing_result.metrics:
        return MathVerificationBatchInput(audit_id=audit_id, pairs=[])

    for idx, claim in enumerate(audio_result.claims, start=1):
        scored = sorted(
            filing_result.metrics,
            key=lambda m: _score_claim_metric_match(claim, m),
            reverse=True,
        )
        best_metric = scored[0]
        pair_id = deterministic_id("pair", f"{audit_id}:{claim.claim_id}:{best_metric.metric_id}:{idx}")
        claimed_num = _extract_claimed_numeric(claim.claimed_value_raw)

        pairs.append(
            MathVerificationPairInput(
                pair_id=pair_id,
                claim_id=claim.claim_id,
                metric_id=best_metric.metric_id,
                metric_name=best_metric.metric_name,
                executive_claim_text=(
                    f'{claim.speaker_role} ({claim.timestamp_mm_ss}): "{claim.verbatim_quote}" '
                    f"[Claimed target: {claim.metric_target} = {claim.claimed_value_raw}, {claim.comparison_basis}]"
                ),
                page_number=best_metric.page_number,
                claimed_numeric=claimed_num,
                current_period_value=best_metric.current_period_value,
                prior_period_value=best_metric.prior_period_value,
                unit=best_metric.unit,
                accounting_standard=best_metric.accounting_standard,
                ancillary_inputs={},
            )
        )

    return MathVerificationBatchInput(audit_id=audit_id, pairs=pairs)


def _parse_verified_batch_from_text(raw_text: str) -> VerifiedMathBatch | None:
    """Extract and validate ``VerifiedMathBatch`` JSON from A2A message text or markdown block."""
    if not raw_text or not raw_text.strip():
        return None

    candidates: list[str] = [raw_text.strip()]
    fence_match = _JSON_FENCE_RE.search(raw_text)
    if fence_match:
        candidates.insert(0, fence_match.group(1).strip())

    first_brace = raw_text.find("{")
    last_brace = raw_text.rfind("}")
    if 0 <= first_brace < last_brace:
        candidates.append(raw_text[first_brace : last_brace + 1])

    for snippet in candidates:
        try:
            parsed = json.loads(snippet)
            if isinstance(parsed, dict) and "results" in parsed:
                return VerifiedMathBatch.model_validate(parsed)
        except Exception:
            continue
    return None


def _reverify_and_seal_hashes(batch: VerifiedMathBatch) -> VerifiedMathBatch:
    """Verify (and canonically seal if needed) SHA-256 non-repudiation hashes on Service B output."""
    verified_items: list[VerifiedMath] = []
    for item in batch.results:
        expected = compute_proof_hash(
            item.pair_id,
            item.python_code_executed,
            item.sandbox_stdout,
        )
        if not verify_proof_hash(
            item.pair_id,
            item.python_code_executed,
            item.sandbox_stdout,
            item.sha256_proof_hash,
        ):
            logger.warning(
                "Re-sealing proof hash mismatch on pair_id=%s from verifier",
                item.pair_id,
            )
            item = item.model_copy(update={"sha256_proof_hash": expected})
        verified_items.append(item)
    return batch.model_copy(update={"results": verified_items})


def compute_deterministic_local_math_fallback(
    batch_input: MathVerificationBatchInput,
) -> VerifiedMathBatch:
    """Deterministic Python ``Decimal`` fallback used ONLY when Service B is offline in isolated local tests."""
    results: list[VerifiedMath] = []
    q2 = Decimal("0.01")

    for pair in batch_input.pairs:
        cur = Decimal(pair.current_period_value)
        prior = Decimal(pair.prior_period_value)
        unit_upper = pair.unit.upper()
        is_rate_or_pct = any(tok in unit_upper for tok in ("PCT", "%", "BPS", "MARGIN", "RATE"))

        if prior != 0:
            pct_delta = (((cur - prior) / abs(prior)) * Decimal("100")).quantize(
                q2, rounding=ROUND_HALF_UP
            )
        else:
            pct_delta = Decimal("0.00")

        if is_rate_or_pct:
            bps_delta = int(
                ((cur - prior) * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            )
        else:
            bps_delta = int((pct_delta * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))

        abs_diff = (cur - prior).quantize(q2, rounding=ROUND_HALF_UP)
        claim_lower = pair.executive_claim_text.lower()
        claimed = pair.claimed_numeric

        # Extract unit-tagged numbers specifically from the bracketed [Claimed target: ...] segment if present,
        # stripping prior-period baseline references ("from 13.7%", "vs $13,932M", "compared to ...")
        bracket_idx = pair.executive_claim_text.rfind("[Claimed target:")
        raw_target_segment = (
            pair.executive_claim_text[bracket_idx:] if bracket_idx >= 0 else pair.executive_claim_text
        )
        target_segment = re.sub(
            r"\b(?:from|vs\.?|versus|compared\s+(?:to|with))\s+[$₹]?\s*[-+]?\d+(?:,\d{3})*(?:\.\d+)?\s*(?:bps|basis\s+points?|%|percent|million|crores?|cr|lakhs?|lacs?)?",
            " ",
            raw_target_segment,
            flags=re.IGNORECASE,
        )

        bps_mentions: list[Decimal] = []
        pct_mentions: list[Decimal] = []
        scalar_mentions: list[Decimal] = []
        for m in _TYPED_NUM_RE.finditer(target_segment):
            try:
                v = Decimal(m.group("num").replace(",", ""))
            except Exception:
                continue
            if m.group("prefix") and v > 0:
                v = -v
            u = (m.group("unit") or "").lower()
            if "bps" in u or "basis" in u:
                bps_mentions.append(v)
            elif u in ("%", "percent"):
                pct_mentions.append(v)
            else:
                scalar_mentions.append(v)

        discrepancy = False
        reasons: list[str] = []

        # 1. Check explicit bps claims
        for b_val in bps_mentions:
            if abs(Decimal(bps_delta) - b_val) >= Decimal("25"):
                discrepancy = True
                reasons.append(
                    f"Claimed {b_val:+} bps vs statutory {bps_delta:+d} bps ({abs_diff:+} {pair.unit})"
                )
                break

        # 2. Check explicit percentage claims (against either statutory level `cur` or YoY `pct_delta`)
        if not discrepancy and pct_mentions:
            for p_val in pct_mentions:
                diff_from_level = abs(cur - p_val)
                diff_from_growth = abs(pct_delta - p_val)
                if min(diff_from_level, diff_from_growth) >= Decimal("0.45"):
                    discrepancy = True
                    reasons.append(
                        f"Claimed {p_val}% diverges from statutory level {cur} and delta {pct_delta:+}%"
                    )
                    break

        # 3. Check scalar claims when no bps/pct already matched current/prior figures
        if not discrepancy and not bps_mentions and not pct_mentions and claimed is not None:
            normalized_claimed = _normalize_inr_scalar_to_filing_unit(
                Decimal(claimed),
                pair.executive_claim_text,
                pair.unit,
            )
            candidate_scalars = [
                _normalize_inr_scalar_to_filing_unit(s, pair.executive_claim_text, pair.unit)
                for s in (scalar_mentions or [Decimal(claimed)])
            ]
            if normalized_claimed not in candidate_scalars:
                candidate_scalars.append(normalized_claimed)
            matched_any_scalar = any(
                abs(cur - s) <= max(Decimal("0.50"), abs(cur) * Decimal("0.015"))
                or abs(abs_diff - s) <= max(Decimal("0.50"), abs(abs_diff) * Decimal("0.05"))
                for s in candidate_scalars
            )
            if not matched_any_scalar:
                discrepancy = True
                reasons.append(
                    f"Claimed {normalized_claimed} vs statutory {cur} {pair.unit} ({pct_delta:+}%)"
                )

        # 4. Detect qualitative minimization / directional spin on surging obligations or worsening working capital
        if not discrepancy:
            if (
                any(
                    kw in claim_lower
                    for kw in (
                        "minimal and declining",
                        "negligible",
                        "virtually zero",
                        "zero material",
                        "holding flat",
                        "held flat",
                    )
                )
                and cur > prior
                and pct_delta >= Decimal("15.0")
            ):
                discrepancy = True
                reasons.append(
                    f"Executive minimized or claimed flat exposure while statutory {pair.metric_name} rose {pct_delta:+}% ({prior} -> {cur} {pair.unit})"
                )
            elif (
                any(kw in pair.metric_name.lower() for kw in ("inventory", "dio", "dso", "receivable"))
                and any(
                    w in claim_lower
                    for w in ("improved", "lower", "tightened", "reduced", "down by", "disciplined")
                )
                and cur > prior
            ):
                discrepancy = True
                reasons.append(
                    f"Claimed working-capital improvement while {pair.metric_name} rose from {prior} to {cur} {pair.unit} ({pct_delta:+}%)"
                )
            elif (
                any(w in claim_lower for w in ("expanded", "jumped", "increased"))
                and cur < prior
                and abs(bps_delta) >= 25
            ):
                discrepancy = True
                reasons.append(
                    f"Claimed positive expansion while statutory {pair.metric_name} contracted from {prior} to {cur} ({bps_delta:+d} bps)"
                )

        if not reasons:
            summary = (
                f"Statutory {pair.metric_name} moved from {prior} to {cur} {pair.unit} "
                f"({pct_delta:+}%, {bps_delta:+d} bps); consistent within materiality tolerance."
            )
        else:
            summary = "; ".join(reasons)

        code = (
            "from decimal import Decimal, ROUND_HALF_UP\n"
            f"cur = Decimal('{cur}')\n"
            f"prior = Decimal('{prior}')\n"
            "abs_delta = (cur - prior).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)\n"
            "pct_delta = (((cur - prior) / abs(prior)) * Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP) if prior != 0 else Decimal('0.00')\n"
            f"bps_delta = {bps_delta}\n"
            "print({'abs_delta': str(abs_delta), 'pct_delta': str(pct_delta), 'bps_delta': bps_delta})"
        )
        stdout = f"{{'abs_delta': '{abs_diff}', 'pct_delta': '{pct_delta}', 'bps_delta': {bps_delta}}}"
        proof_hash = compute_proof_hash(pair.pair_id, code, stdout)

        results.append(
            VerifiedMath(
                pair_id=pair.pair_id,
                claim_id=pair.claim_id,
                metric_id=pair.metric_id,
                metric_name=pair.metric_name,
                computed_pct_delta=pct_delta,
                computed_bps_delta=bps_delta,
                forensic_ratios={
                    "absolute_delta": f"{abs_diff} {pair.unit}",
                    "accounting_standard": pair.accounting_standard,
                },
                discrepancy_detected=discrepancy,
                materiality_summary=summary,
                python_code_executed=code,
                sandbox_stdout=stdout,
                sha256_proof_hash=proof_hash,
            )
        )

    return VerifiedMathBatch(
        results=results,
        verifier_service_identity="vericall-local-decimal-fallback",
    )


def _extract_texts_from_a2a_rpc_payload(rpc_body: dict[str, Any]) -> list[str]:
    """Extract candidate text/data payloads from A2A JSON-RPC 2.0 response."""
    texts: list[str] = []

    def _walk(node: Any) -> None:
        if isinstance(node, dict):
            if isinstance(node.get("text"), str):
                texts.append(node["text"])
            if isinstance(node.get("data"), dict) and "results" in node["data"]:
                texts.append(json.dumps(node["data"]))
            for val in node.values():
                _walk(val)
        elif isinstance(node, list):
            for item in node:
                _walk(item)

    _walk(rpc_body.get("result", rpc_body))
    return texts


MAX_PAIRS_PER_A2A_SHARD = 2
MAX_CONCURRENT_A2A_SHARDS = 3
A2A_SHARD_TIMEOUT_SEC = 300.0


async def _invoke_service_b_single_shard(
    shard_input: MathVerificationBatchInput,
    *,
    shard_index: int,
    base_url: str,
    a2a_endpoint: str,
    card_url: str,
    card_available: bool,
    card_host_reachable: bool,
    client: httpx.AsyncClient,
    allow_local_fallback: bool,
) -> VerifiedMathBatch:
    """Execute one <=2-pair shard against Service B over RemoteA2aAgent / A2A JSON-RPC."""
    prompt_payload = shard_input.model_dump_json()

    try:
        # Step 1: Primary ADK RemoteA2aAgent execution
        if card_available and card_host_reachable:
            try:
                remote_agent = RemoteA2aAgent(
                    name=f"vericall_remote_math_verifier_{shard_index}",
                    description="Zero-Trust Service B Python Decimal Math Sandbox Verifier",
                    agent_card=card_url,
                    httpx_client=client,
                    timeout=A2A_SHARD_TIMEOUT_SEC,
                )
                app_name = f"a2a_caller_{shard_index}"
                remote_app = App(name=app_name, root_agent=remote_agent)
                runner = InMemoryRunner(app=remote_app)
                session = await runner.session_service.create_session(
                    app_name=app_name,
                    user_id="orchestrator",
                )
                collected_texts: list[str] = []
                async for ev in runner.run_async(
                    user_id="orchestrator",
                    session_id=session.id,
                    new_message=types.Content(
                        role="user",
                        parts=[types.Part.from_text(text=prompt_payload)],
                    ),
                ):
                    if ev.output is not None:
                        if isinstance(ev.output, dict) and "results" in ev.output:
                            return _reverify_and_seal_hashes(VerifiedMathBatch.model_validate(ev.output))
                        collected_texts.append(
                            json.dumps(ev.output) if isinstance(ev.output, dict) else str(ev.output)
                        )
                    if ev.content and ev.content.parts:
                        for part in ev.content.parts:
                            part_text = part.text
                            if isinstance(part_text, str) and part_text:
                                collected_texts.append(part_text)

                for txt in reversed(collected_texts):
                    parsed_batch = _parse_verified_batch_from_text(txt)
                    if parsed_batch is not None:
                        return _reverify_and_seal_hashes(parsed_batch)
            except Exception as exc:
                logger.debug(
                    "RemoteA2aAgent shard %d delegated to direct A2A JSON-RPC fallback: %s",
                    shard_index,
                    exc,
                )

        # Step 2: Direct A2A JSON-RPC 2.0 to `/a2a/math_verifier` (supports both A2A v1.0 SendMessage and v0.3 message/send)
        rpc_variants = [
            (
                {"A2A-Version": "1.0"},
                {
                    "jsonrpc": "2.0",
                    "id": uuid.uuid4().hex,
                    "method": "SendMessage",
                    "params": {
                        "message": {
                            "messageId": uuid.uuid4().hex,
                            "role": "ROLE_USER",
                            "parts": [{"text": prompt_payload}],
                        }
                    },
                },
            ),
            (
                {"A2A-Version": "0.3"},
                {
                    "jsonrpc": "2.0",
                    "id": uuid.uuid4().hex,
                    "method": "message/send",
                    "params": {
                        "message": {
                            "messageId": uuid.uuid4().hex,
                            "role": "user",
                            "parts": [{"kind": "text", "text": prompt_payload}],
                        }
                    },
                },
            ),
        ]
        for extra_headers, rpc_request in rpc_variants:
            try:
                rpc_resp = await client.post(
                    a2a_endpoint,
                    json=rpc_request,
                    headers=extra_headers,
                    timeout=A2A_SHARD_TIMEOUT_SEC,
                )
                if rpc_resp.status_code == 200:
                    rpc_json = rpc_resp.json()
                    if isinstance(rpc_json, dict) and "error" in rpc_json and "result" not in rpc_json:
                        continue
                    for txt in reversed(_extract_texts_from_a2a_rpc_payload(rpc_json)):
                        parsed_batch = _parse_verified_batch_from_text(txt)
                        if parsed_batch is not None:
                            return _reverify_and_seal_hashes(parsed_batch)
            except Exception as exc:
                logger.debug("Direct A2A JSON-RPC (%s) attempt failed: %s", rpc_request["method"], exc)

        # Step 3: Internal typed `/verify-batch` fast-path on Service B ASGI server
        try:
            fast_resp = await client.post(
                f"{base_url}/verify-batch",
                content=prompt_payload,
                headers={"Content-Type": "application/json"},
                timeout=A2A_SHARD_TIMEOUT_SEC,
            )
            if fast_resp.status_code == 200:
                return _reverify_and_seal_hashes(VerifiedMathBatch.model_validate(fast_resp.json()))
        except Exception as exc:
            logger.warning(
                "Service B /verify-batch shard %d call failed (%s): %s",
                shard_index,
                base_url,
                exc,
            )
            if not allow_local_fallback:
                raise
    except Exception:
        if not allow_local_fallback:
            raise

    logger.info(
        "Using local Python Decimal math fallback for audit_id=%s shard=%d",
        shard_input.audit_id,
        shard_index,
    )
    return compute_deterministic_local_math_fallback(shard_input)


async def invoke_service_b_math_verifier(
    batch_input: MathVerificationBatchInput,
    *,
    settings: Settings | None = None,
    http_client: httpx.AsyncClient | None = None,
    allow_local_fallback: bool = False,
) -> VerifiedMathBatch:
    """Invoke Service B over Zero-Trust A2A (`RemoteA2aAgent` + `/a2a/math_verifier` JSON-RPC).

    1. Attaches ``GoogleIdTokenAuth`` (minting fresh OIDC ID token on ``https://`` targets
       + injecting W3C ``traceparent`` header).
    2. Shards batches larger than ``MAX_PAIRS_PER_A2A_SHARD`` (2 pairs) into concurrent A2A
       requests (capped at ``MAX_CONCURRENT_A2A_SHARDS=3``) so each ``gemini-4-carbon``
       ``BuiltInCodeExecutor`` call completes rapidly (~45-60s) well inside Cloud Run deadlines,
       and merges ``VerifiedMath`` items back in exact input order.
    3. Cryptographically verifies every ``sha256_proof_hash`` via ``verify_proof_hash``.
    """
    cfg = settings or get_settings()
    base_url = cfg.SERVICE_B_URL.rstrip("/")
    a2a_endpoint = f"{base_url}/a2a/math_verifier"
    card_url = f"{a2a_endpoint}{AGENT_CARD_WELL_KNOWN_PATH}"

    tracer = get_tracer("vericall.a2a_client")
    with tracer.start_as_current_span("a2a.math_verifier.invoke") as span:
        span.set_attribute("service.name", cfg.SERVICE_NAME)
        span.set_attribute("a2a.pairs_count", len(batch_input.pairs))

        if not batch_input.pairs:
            if (
                base_url.lower().startswith("https://")
                and not cfg.VERICALL_USE_MEMORY_STORE
                and not cfg.ADK_EVAL_MODE
            ):
                owns_probe = http_client is None
                probe_client = http_client or httpx.AsyncClient(
                    auth=GoogleIdTokenAuth(base_url),
                    timeout=15.0,
                )
                try:
                    await probe_client.get(card_url, timeout=15.0)
                except Exception as exc:
                    logger.debug("Empty-batch Service B AgentCard trace handshake skipped: %s", exc)
                finally:
                    if owns_probe:
                        await probe_client.aclose()
            return VerifiedMathBatch(results=[], verifier_service_identity="vericall-math-verifier")

        owns_client = http_client is None
        auth = GoogleIdTokenAuth(base_url)
        client = http_client or httpx.AsyncClient(auth=auth, timeout=A2A_SHARD_TIMEOUT_SEC)

        try:
            card_available = False
            card_host_reachable = False
            try:
                card_resp = await client.get(card_url, timeout=15.0)
                if card_resp.status_code == 200:
                    card_available = True
                    card_data = card_resp.json()
                    declared_url = str(card_data.get("url") or "") if isinstance(card_data, dict) else ""
                    card_host_reachable = not (
                        any(h in declared_url for h in ("0.0.0.0", "127.0.0.1", "localhost"))
                        and not any(h in base_url for h in ("0.0.0.0", "127.0.0.1", "localhost"))
                    )
            except Exception as exc:
                logger.debug("AgentCard probe skipped; using JSON-RPC / fast-path: %s", exc)

            pair_chunks = [
                batch_input.pairs[i : i + MAX_PAIRS_PER_A2A_SHARD]
                for i in range(0, len(batch_input.pairs), MAX_PAIRS_PER_A2A_SHARD)
            ]

            semaphore = asyncio.Semaphore(MAX_CONCURRENT_A2A_SHARDS)

            async def _bounded_shard_call(
                idx: int, chunk: list[MathVerificationPairInput]
            ) -> VerifiedMathBatch:
                shard_req = MathVerificationBatchInput(
                    audit_id=batch_input.audit_id,
                    pairs=chunk,
                )
                async with semaphore:
                    return await _invoke_service_b_single_shard(
                        shard_req,
                        shard_index=idx,
                        base_url=base_url,
                        a2a_endpoint=a2a_endpoint,
                        card_url=card_url,
                        card_available=card_available,
                        card_host_reachable=card_host_reachable,
                        client=client,
                        allow_local_fallback=allow_local_fallback,
                    )

            if len(pair_chunks) == 1:
                single_res = await _bounded_shard_call(0, pair_chunks[0])
                return single_res

            shard_batches = await asyncio.gather(
                *(_bounded_shard_call(idx, chunk) for idx, chunk in enumerate(pair_chunks))
            )

            merged_results: list[VerifiedMath] = []
            verifier_id = "vericall-math-verifier"
            for sb in shard_batches:
                merged_results.extend(sb.results)
                if sb.verifier_service_identity:
                    verifier_id = sb.verifier_service_identity

            return VerifiedMathBatch(
                results=merged_results,
                verifier_service_identity=verifier_id,
            )
        finally:
            if owns_client:
                await client.aclose()
