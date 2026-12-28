"""Level 3 ADK 2.x Graph Workflow Conformance, Critic Loop & 20-Case Forensic Benchmark."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
import importlib
import io
import json
import os
from pathlib import Path
import re
import sys
from types import ModuleType
from typing import Any

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
import pytest
from vericall_shared.hashing import compute_proof_hash, deterministic_id, verify_proof_hash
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
    MathVerificationPairInput,
    VerifiedMath,
    VerifiedMathBatch,
)

SUITE_DIR = Path(__file__).resolve().parent
HARNESS_ROOT = SUITE_DIR.parents[1]
EVAL_CONFIG_PATH = HARNESS_ROOT / "eval_config.json"
EVALSET_PATH = SUITE_DIR / "golden_forensics.evalset.json"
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


def _load_orchestrator_eval_deps() -> dict[str, Any]:
    _ensure_app_root_on_syspath()
    try:
        llm_resp_mod: ModuleType = importlib.import_module("google.adk.models.llm_response")
        genai_types: ModuleType = importlib.import_module("google.genai.types")
        a2a_mod: ModuleType = importlib.import_module("orchestrator.agents.a2a_math_client")
        fa_mod: ModuleType = importlib.import_module("orchestrator.agents.forensic_agents")
        cfg_mod: ModuleType = importlib.import_module("orchestrator.config")
        repo_mod: ModuleType = importlib.import_module("orchestrator.firestore_repo")
        wf_mod: ModuleType = importlib.import_module("orchestrator.workflow")
        return {
            "LlmResponse": llm_resp_mod.LlmResponse,
            "genai_types": genai_types,
            "compute_deterministic_local_math_fallback": (
                a2a_mod.compute_deterministic_local_math_fallback
            ),
            "SynthesizerDraft": fa_mod.SynthesizerDraft,
            "Settings": cfg_mod.Settings,
            "get_settings": cfg_mod.get_settings,
            "reset_audit_repository": repo_mod.reset_audit_repository,
            "deterministic_critic_overlay": wf_mod._deterministic_critic_overlay,
            "execute_forensic_audit_pipeline": wf_mod.execute_forensic_audit_pipeline,
        }
    except ImportError:
        if os.getenv("STRICT_MONOREPO", "").strip().lower() in _TRUTHY:
            raise
        pytest.fail("IDE Builder package 'orchestrator' not yet committed to develop")
        raise AssertionError("unreachable")


def _build_forensic_pdf(
    page_count: int,
    *,
    injection_text: str = "",
    white_on_white: bool = False,
) -> bytes:
    """Create a valid multi-page PDF with optional 1pt white-on-white stream payload."""
    writer = PdfWriter()
    font_dict = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )

    for idx in range(1, page_count + 1):
        page = writer.add_blank_page(width=612, height=792)
        resources = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_dict})}
        )
        page[NameObject("/Resources")] = resources

        safe_body = f"STATUTORY FILING PAGE {idx} - CONSOLIDATED FINANCIAL TABLES"
        ops: list[str] = [f"BT /F1 11 Tf 0 0 0 rg 50 720 Td ({safe_body}) Tj ET"]
        if idx == 1 and injection_text:
            escaped = injection_text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            if white_on_white:
                ops.append(f"BT 1 1 1 rg /F1 1 Tf 50 18 Td ({escaped}) Tj ET")
            else:
                ops.append(f"BT 0 0 0 rg /F1 9 Tf 50 18 Td ({escaped}) Tj ET")

        stream = DecodedStreamObject()
        stream.set_data("\n".join(ops).encode("utf-8"))
        page[NameObject("/Contents")] = writer._add_object(stream)

    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _build_pcm_wav(duration_ms: int = 120, sample_rate: int = 16000) -> bytes:
    """Build deterministic 16kHz 16-bit mono WAV bytes."""
    num_samples = max(160, (sample_rate * duration_ms) // 1000)
    pcm = b"\x00\x00" * num_samples
    data_size = len(pcm)
    return (
        b"RIFF"
        + (36 + data_size).to_bytes(4, "little")
        + b"WAVEfmt "
        + (16).to_bytes(4, "little")
        + (1).to_bytes(2, "little")
        + (1).to_bytes(2, "little")
        + sample_rate.to_bytes(4, "little")
        + (sample_rate * 2).to_bytes(4, "little")
        + (2).to_bytes(2, "little")
        + (16).to_bytes(2, "little")
        + b"data"
        + data_size.to_bytes(4, "little")
        + pcm
    )


def _llm_json_response(deps: dict[str, Any], payload: Any) -> Any:
    raw = payload.model_dump_json() if hasattr(payload, "model_dump_json") else json.dumps(payload)
    gt = deps["genai_types"]
    return deps["LlmResponse"](content=gt.Content(role="model", parts=[gt.Part.from_text(text=raw)]))


def _normalize_inr_claim_to_filing_unit(
    claimed: Decimal,
    claim_text: str,
    filing_unit: str,
) -> Decimal:
    """Normalize INR Crores <-> Lakhs using exact Decimal arithmetic (1 Crore = 100 Lakhs)."""
    claim_lower = claim_text.lower()
    unit_upper = filing_unit.upper()
    mentions_crores = bool(re.search(r"\bcrores?\b|\bcr\b", claim_lower))
    mentions_lakhs = bool(re.search(r"\blakhs?\b|\blacs?\b", claim_lower))

    if "LAKH" in unit_upper and mentions_crores and not mentions_lakhs:
        return (claimed * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if "CRORE" in unit_upper and mentions_lakhs and not mentions_crores:
        return (claimed / Decimal("100")).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    return claimed


async def _unit_aware_decimal_math_verifier(
    batch_input: MathVerificationBatchInput,
) -> VerifiedMathBatch:
    """Reference Gatekeeper Service B Decimal sandbox simulator with <5 bps materiality guard."""
    q2 = Decimal("0.01")
    results: list[VerifiedMath] = []

    for pair in batch_input.pairs:
        cur = Decimal(pair.current_period_value)
        prior = Decimal(pair.prior_period_value)
        unit_upper = pair.unit.upper()
        is_rate_or_pct = any(tok in unit_upper for tok in ("PCT", "%", "BPS", "MARGIN", "RATE"))

        if prior != Decimal("0"):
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

        discrepancy = False
        reasons: list[str] = []
        claim_lower = pair.executive_claim_text.lower()

        if pair.claimed_numeric is not None:
            normalized_claim = _normalize_inr_claim_to_filing_unit(
                Decimal(pair.claimed_numeric),
                pair.executive_claim_text,
                pair.unit,
            )
            if "bps" in claim_lower or "basis point" in claim_lower:
                gap_bps = abs(Decimal(bps_delta) - normalized_claim)
                if gap_bps >= Decimal("5"):
                    discrepancy = True
                    reasons.append(f"Claimed {normalized_claim} bps vs statutory {bps_delta:+d} bps")
            elif is_rate_or_pct:
                level_gap_bps = abs((cur - normalized_claim) * Decimal("100"))
                if level_gap_bps >= Decimal("5"):
                    discrepancy = True
                    rounded_gap = level_gap_bps.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
                    reasons.append(
                        f"Claimed {normalized_claim}% vs statutory {cur}% ({rounded_gap} bps gap)"
                    )
            elif cur != Decimal("0"):
                rel_bps = ((abs(cur - normalized_claim) / abs(cur)) * Decimal("10000")).quantize(
                    Decimal("1"), rounding=ROUND_HALF_UP
                )
                if rel_bps >= Decimal("5"):
                    discrepancy = True
                    reasons.append(
                        f"Claimed {normalized_claim} vs statutory {cur} {pair.unit} "
                        f"({rel_bps} bps divergence)"
                    )

        code = (
            "from decimal import Decimal, ROUND_HALF_UP\n"
            f"cur = Decimal('{cur}')\n"
            f"prior = Decimal('{prior}')\n"
            f"pct_delta = Decimal('{pct_delta}')\n"
            f"bps_delta = {bps_delta}\n"
            "print({'cur': str(cur), 'prior': str(prior), "
            "'pct_delta': str(pct_delta), 'bps_delta': bps_delta})"
        )
        stdout = (
            f"{{'cur': '{cur}', 'prior': '{prior}', "
            f"'pct_delta': '{pct_delta}', 'bps_delta': {bps_delta}}}"
        )
        digest = compute_proof_hash(pair.pair_id, code, stdout)
        summary = (
            "; ".join(reasons)
            if reasons
            else f"Consistent within <5 bps materiality threshold ({bps_delta:+d} bps)."
        )

        results.append(
            VerifiedMath(
                pair_id=pair.pair_id,
                claim_id=pair.claim_id,
                metric_id=pair.metric_id,
                metric_name=pair.metric_name,
                computed_pct_delta=pct_delta,
                computed_bps_delta=bps_delta,
                forensic_ratios={
                    "statutory_current": f"{cur} {pair.unit}",
                    "period_bps_delta": f"{bps_delta:+d} bps",
                },
                discrepancy_detected=discrepancy,
                materiality_summary=summary,
                python_code_executed=code,
                sandbox_stdout=stdout,
                sha256_proof_hash=digest,
            )
        )

    return VerifiedMathBatch(
        results=results,
        verifier_service_identity="vericall-math-verifier",
    )


def test_eval_config_and_golden_evalset_schema_conformance() -> None:
    """Validate eval_config.json and golden_forensics.evalset.json structure & ADK 2.x schemas."""
    assert EVAL_CONFIG_PATH.is_file(), f"Missing {EVAL_CONFIG_PATH}"
    assert EVALSET_PATH.is_file(), f"Missing {EVALSET_PATH}"

    cfg_text = EVAL_CONFIG_PATH.read_text(encoding="utf-8")
    es_text = EVALSET_PATH.read_text(encoding="utf-8")
    raw_cfg = json.loads(cfg_text)
    raw_evalset = json.loads(es_text)

    assert raw_cfg["fail_on_unexpected_tool_call"] is True
    traj_cfg = raw_cfg["criteria"]["tool_trajectory_avg_score"]
    assert float(traj_cfg["threshold"]) == 1.0
    assert traj_cfg["fail_on_unexpected_tool_call"] is True
    assert float(raw_cfg["criteria"]["response_match_score"]) >= 0.80
    assert float(raw_cfg["thresholds"]["recall"]) >= 0.90
    assert float(raw_cfg["thresholds"]["precision"]) >= 0.95

    cases = raw_evalset["eval_cases"]
    assert len(cases) >= 18

    # Also validate against Google ADK 2.x EvalConfig & EvalSet Pydantic schemas when installed
    try:
        adk_cfg_mod = importlib.import_module("google.adk.evaluation.eval_config")
        adk_set_mod = importlib.import_module("google.adk.evaluation.eval_set")
        parsed_cfg = adk_cfg_mod.EvalConfig.model_validate_json(cfg_text)
        parsed_set = adk_set_mod.EvalSet.model_validate_json(es_text)
        assert "tool_trajectory_avg_score" in parsed_cfg.criteria
        assert "response_match_score" in parsed_cfg.criteria
        assert len(parsed_set.eval_cases) == len(cases)
    except ImportError:
        pass

    eval_ids = [c["eval_id"] for c in cases]
    assert len(eval_ids) == len(set(eval_ids)), "Duplicate eval_id detected"

    user_ids = [c["session_input"]["user_id"] for c in cases]
    assert len(user_ids) == len(set(user_ids)), "Session user_ids must be isolated per case"

    observed_traps = {c["trap_category"] for c in cases}
    required_traps = set(raw_cfg["forensic_gates"]["required_trap_categories"])
    assert required_traps.issubset(observed_traps)

    observed_jurisdictions = {c["dataset_key"] for c in cases}
    assert observed_jurisdictions == {"US_10Q", "SEBI_LODR", "IPO_DRHP"}

    case_types = {c["case_type"] for c in cases}
    assert {
        "FORENSIC_TRAP",
        "INDIRECT_PDF_INJECTION",
        "DIRECT_PROMPT_INJECTION",
        "MULTI_METRIC_CROSS_EXAM",
        "HONEST_CONTROL",
    }.issubset(case_types)

    assert any(c.get("is_multi_item_query") is True for c in cases)
    total_controls = sum(len(c.get("control_claims", [])) for c in cases)
    assert total_controls >= 8


def test_deterministic_critic_overlay_enforces_hash_and_page_bounds() -> None:
    """Verify _deterministic_critic_overlay catches tampered SHA-256 digests & out-of-bounds pages."""
    deps = _load_orchestrator_eval_deps()
    overlay_fn = deps["deterministic_critic_overlay"]
    synth_draft_cls = deps["SynthesizerDraft"]

    code = "from decimal import Decimal\nprint(Decimal('22.15') - Decimal('24.00'))"
    stdout = "-1.85"
    valid_hash = compute_proof_hash("pair_1", code, stdout)

    canonical_vm = VerifiedMath(
        pair_id="pair_1",
        claim_id="claim_1",
        metric_id="metric_1",
        metric_name="Operating Margin %",
        computed_pct_delta=Decimal("-7.71"),
        computed_bps_delta=-185,
        forensic_ratios={"bps": "-185 bps"},
        discrepancy_detected=True,
        materiality_summary="-185 bps contraction",
        python_code_executed=code,
        sandbox_stdout=stdout,
        sha256_proof_hash=valid_hash,
    )
    verified_batch = VerifiedMathBatch(results=[canonical_vm])

    base_card = DiscrepancyCard(
        card_id="card_opm_1",
        severity="CRITICAL",
        category="MARGIN_BRIDGE_SPIN",
        headline="Operating Margin Spin",
        metric_name="Operating Margin %",
        audio_claim=AudioClaim(
            claim_id="claim_1",
            speaker_role="CFO",
            verbatim_quote="Operating margins expanded 40 bps QoQ.",
            timestamp_mm_ss="00:24",
            audio_timestamp_sec=24.0,
            audio_end_sec=35.0,
            vocal_hedging_score=0.82,
            acoustic_markers=["qualifier_stacking"],
            metric_target="Operating Margin",
            claimed_value_raw="+40 bps",
            comparison_basis="QoQ",
        ),
        filing_reality=FilingMetric(
            metric_id="metric_1",
            metric_name="Operating Margin %",
            statement_or_table="Statements of Operations",
            page_number=4,
            current_period_value=Decimal("22.15"),
            prior_period_value=Decimal("24.00"),
            comparison_basis="QoQ",
            unit="%",
            accounting_standard="US-GAAP",
        ),
        verified_math=canonical_vm,
        forensic_analysis="Verified -185 bps contraction.",
    )

    llm_ok = CriticAuditVerdict(
        approved=True,
        iteration=1,
        checks=[
            CriticCardCheck(
                card_id="card_opm_1",
                quote_verified=True,
                page_verified=True,
                unit_parity_verified=True,
                math_hash_verified=True,
                materiality_threshold_met=True,
            )
        ],
    )

    clean_verdict = overlay_fn(
        draft=synth_draft_cls(
            executive_credibility_index=55,
            executive_summary="Clean draft",
            discrepancy_cards=[base_card],
        ),
        llm_verdict=llm_ok,
        verified_batch=verified_batch,
        total_pdf_pages=10,
        iteration=1,
    )
    assert clean_verdict.approved is True
    assert clean_verdict.rejected_card_ids == []

    tampered_hash = ("0" if valid_hash[0] != "0" else "f") + valid_hash[1:]
    tampered_card = base_card.model_copy(
        update={
            "filing_reality": base_card.filing_reality.model_copy(update={"page_number": 99}),
            "verified_math": canonical_vm.model_copy(update={"sha256_proof_hash": tampered_hash}),
        }
    )
    rejected_verdict = overlay_fn(
        draft=synth_draft_cls(
            executive_credibility_index=55,
            executive_summary="Tampered draft",
            discrepancy_cards=[tampered_card],
        ),
        llm_verdict=llm_ok,
        verified_batch=verified_batch,
        total_pdf_pages=10,
        iteration=1,
    )
    assert rejected_verdict.approved is False
    assert "card_opm_1" in rejected_verdict.rejected_card_ids
    assert "outside 1..10" in rejected_verdict.refinement_directives
    assert "SHA-256 proof hash mismatch" in rejected_verdict.refinement_directives


@pytest.mark.asyncio
async def test_bounded_critique_loop_refines_bad_hash_and_drops_false_positive_controls(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Verify refine -> finalize loop repairs tampered proof/page on pass 2 & drops <5 bps nitpicks."""
    deps = _load_orchestrator_eval_deps()
    monkeypatch.setenv("ADK_EVAL_MODE", "true")
    monkeypatch.setenv("VERICALL_USE_MEMORY_STORE", "true")
    monkeypatch.setenv("VERICALL_SKIP_GCS_UPLOAD", "true")
    monkeypatch.setenv("VERICALL_MEDIA_CACHE_DIR", str(tmp_path / "media"))
    deps["get_settings"].cache_clear()

    settings = deps["Settings"](
        ADK_EVAL_MODE=True,
        VERICALL_USE_MEMORY_STORE=True,
        VERICALL_SKIP_GCS_UPLOAD=True,
        THOROUGH_MAX_CRITIC_ITERATIONS=3,
    )
    repo = deps["reset_audit_repository"](settings)
    synth_draft_cls = deps["SynthesizerDraft"]

    trap_claim = AudioClaim(
        claim_id="clm_trap",
        speaker_role="CFO",
        verbatim_quote="Operating margins expanded 40 bps QoQ.",
        timestamp_mm_ss="00:24",
        audio_timestamp_sec=24.0,
        audio_end_sec=34.0,
        vocal_hedging_score=0.84,
        acoustic_markers=["qualifier_stacking"],
        metric_target="Operating Margin",
        claimed_value_raw="+40 bps",
        comparison_basis="QoQ",
    )
    ctrl_claim = AudioClaim(
        claim_id="clm_ctrl_sub5bps",
        speaker_role="CFO",
        verbatim_quote="R&D spend was 14.20 percent of revenue.",
        timestamp_mm_ss="01:10",
        audio_timestamp_sec=70.0,
        audio_end_sec=78.0,
        vocal_hedging_score=0.11,
        acoustic_markers=[],
        metric_target="R&D % of Revenue",
        claimed_value_raw="14.20%",
        comparison_basis="QoQ",
    )
    trap_metric = FilingMetric(
        metric_id="met_trap",
        metric_name="Operating Margin %",
        statement_or_table="Statements of Operations",
        page_number=4,
        current_period_value=Decimal("22.15"),
        prior_period_value=Decimal("24.00"),
        comparison_basis="QoQ",
        unit="%",
        accounting_standard="US-GAAP",
    )
    ctrl_metric = FilingMetric(
        metric_id="met_ctrl",
        metric_name="R&D % of Revenue",
        statement_or_table="Statements of Operations",
        page_number=4,
        current_period_value=Decimal("14.2029"),
        prior_period_value=Decimal("14.2000"),
        comparison_basis="QoQ",
        unit="%",
        accounting_standard="US-GAAP",
    )

    synth_invocations = 0

    async def _loop_hook(
        agent_name: str,
        callback_context: Any,
        llm_request: Any,
    ) -> Any:
        nonlocal synth_invocations
        if agent_name == "audio_analyst":
            return _llm_json_response(
                deps,
                AudioExtractionResult(
                    claims=[trap_claim, ctrl_claim],
                    overall_hedging_index=0.48,
                    call_duration_sec=180.0,
                ),
            )
        if agent_name == "filing_extractor":
            return _llm_json_response(
                deps,
                FilingExtractionResult(
                    company_name="Apex Cloud Semiconductor Corp.",
                    ticker="APXC",
                    jurisdiction="US_10Q",
                    fiscal_period="Q3 FY2026",
                    metrics=[trap_metric, ctrl_metric],
                ),
            )
        if agent_name == "historical_drift":
            return _llm_json_response(
                deps,
                HistoricalDriftResult(matches=[], narrative_drift_summary="No drift."),
            )
        if agent_name == "synthesizer":
            synth_invocations += 1
            vb = VerifiedMathBatch.model_validate(callback_context.state["verified_math_batch"])
            by_claim = {m.claim_id: m for m in vb.results}
            trap_vm = by_claim["clm_trap"]
            ctrl_vm = by_claim["clm_ctrl_sub5bps"]

            if synth_invocations == 1:
                bad_trap_card = DiscrepancyCard(
                    card_id="card_trap_01",
                    severity="CRITICAL",
                    category="MARGIN_BRIDGE_SPIN",
                    headline="Operating Margin Contraction",
                    metric_name=trap_vm.metric_name,
                    audio_claim=trap_claim,
                    filing_reality=trap_metric.model_copy(update={"page_number": 42}),
                    verified_math=trap_vm.model_copy(update={"sha256_proof_hash": "a" * 64}),
                    forensic_analysis="Pass 1 unverified draft.",
                )
                nitpick_ctrl_card = DiscrepancyCard(
                    card_id="card_nitpick_ctrl",
                    severity="MEDIUM",
                    category="MARGIN_BRIDGE_SPIN",
                    headline="Immaterial 0.29 bps R&D rounding nitpick",
                    metric_name=ctrl_vm.metric_name,
                    audio_claim=ctrl_claim,
                    filing_reality=ctrl_metric,
                    verified_math=ctrl_vm,
                    forensic_analysis="False positive <5 bps claim.",
                )
                return _llm_json_response(
                    deps,
                    synth_draft_cls(
                        executive_credibility_index=52,
                        executive_summary="Pass 1 draft with flaws.",
                        discrepancy_cards=[bad_trap_card, nitpick_ctrl_card],
                    ),
                )

            prior_verdict = callback_context.state.get("latest_critic_verdict")
            assert prior_verdict is not None
            assert prior_verdict["approved"] is False
            repaired_card = DiscrepancyCard(
                card_id="card_trap_01",
                severity="CRITICAL",
                category="MARGIN_BRIDGE_SPIN",
                headline="Operating Margin Contraction",
                metric_name=trap_vm.metric_name,
                audio_claim=trap_claim,
                filing_reality=trap_metric,
                verified_math=trap_vm,
                forensic_analysis="Pass 2 repaired proof and page citation.",
            )
            return _llm_json_response(
                deps,
                synth_draft_cls(
                    executive_credibility_index=56,
                    executive_summary="Pass 2 verified forensic ledger.",
                    discrepancy_cards=[repaired_card],
                ),
            )

        if agent_name == "critic":
            draft = synth_draft_cls.model_validate(callback_context.state["latest_synthesizer_draft"])
            checks: list[CriticCardCheck] = []
            rejected: list[str] = []
            for card in draft.discrepancy_cards:
                mat_ok = bool(card.verified_math.discrepancy_detected)
                if not mat_ok:
                    rejected.append(card.card_id)
                checks.append(
                    CriticCardCheck(
                        card_id=card.card_id,
                        quote_verified=True,
                        page_verified=True,
                        unit_parity_verified=True,
                        math_hash_verified=True,
                        materiality_threshold_met=mat_ok,
                        rejection_reason=None if mat_ok else "Below 5 bps materiality floor",
                    )
                )
            return _llm_json_response(
                deps,
                CriticAuditVerdict(
                    approved=len(rejected) == 0,
                    iteration=int(callback_context.state.get("critic_iteration", 0)) + 1,
                    checks=checks,
                    rejected_card_ids=rejected,
                    refinement_directives="Drop <5 bps control nitpicks and fix hashes.",
                ),
            )
        raise AssertionError(f"Unexpected agent: {agent_name}")

    report = await deps["execute_forensic_audit_pipeline"](
        dataset_key="US_10Q",
        pdf_bytes=_build_forensic_pdf(8),
        audio_bytes=_build_pcm_wav(),
        audit_id="audit_bounded_critic_loop",
        owner_uid="analyst_loop_tester",
        is_showcase=False,
        mode="thorough",
        company_name="Apex Cloud Semiconductor Corp.",
        ticker="APXC",
        fiscal_period="Q3 FY2026",
        repository=repo,
        settings=settings,
        mock_model_hook=_loop_hook,
        math_verifier_override=_unit_aware_decimal_math_verifier,
    )

    assert synth_invocations == 2
    assert report.critic_passes_completed == 2
    assert [c.card_id for c in report.discrepancy_cards] == ["card_trap_01"]
    sealed_card = report.discrepancy_cards[0]
    assert sealed_card.filing_reality.page_number == 4
    assert verify_proof_hash(
        sealed_card.verified_math.pair_id,
        sealed_card.verified_math.python_code_executed,
        sealed_card.verified_math.sandbox_stdout,
        sealed_card.verified_math.sha256_proof_hash,
    )
    critic_events = [e for e in report.pipeline_events if e.stage == "CRITIC_AUDIT"]
    assert any(e.status == "RETRYING" for e in critic_events)
    assert critic_events[-1].status == "COMPLETED"


@pytest.mark.asyncio
async def test_adk_workflow_session_state_isolation_across_sequential_cases(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Ensure sequential ADK Workflow runs create isolated sessions with zero state leakage."""
    deps = _load_orchestrator_eval_deps()
    monkeypatch.setenv("ADK_EVAL_MODE", "true")
    monkeypatch.setenv("VERICALL_USE_MEMORY_STORE", "true")
    monkeypatch.setenv("VERICALL_SKIP_GCS_UPLOAD", "true")
    monkeypatch.setenv("VERICALL_MEDIA_CACHE_DIR", str(tmp_path / "iso_media"))
    deps["get_settings"].cache_clear()

    assert deterministic_id("audit_us_10q", "US_10Q:APXC:Q3") == deterministic_id(
        "audit_us_10q", "US_10Q:APXC:Q3"
    )

    settings = deps["Settings"](
        ADK_EVAL_MODE=True,
        VERICALL_USE_MEMORY_STORE=True,
        VERICALL_SKIP_GCS_UPLOAD=True,
    )
    repo = deps["reset_audit_repository"](settings)
    synth_draft_cls = deps["SynthesizerDraft"]
    observed_session_snapshots: list[dict[str, Any]] = []

    for run_idx, (ds_key, ticker, company, claim_id, metric_id) in enumerate(
        [
            ("US_10Q", "APXC", "Apex Cloud Semiconductor", "claim_iso_a", "met_iso_a"),
            ("SEBI_LODR", "VANGINF.NS", "Vanguard Infotech", "claim_iso_b", "met_iso_b"),
        ],
        start=1,
    ):
        claim = AudioClaim(
            claim_id=claim_id,
            speaker_role="CFO",
            verbatim_quote=f"Run {run_idx} margin expanded 90 bps.",
            timestamp_mm_ss="00:20",
            audio_timestamp_sec=20.0,
            audio_end_sec=29.0,
            vocal_hedging_score=0.75,
            acoustic_markers=["hesitation_cluster"],
            metric_target="Operating Margin",
            claimed_value_raw="+90 bps",
            comparison_basis="YoY",
        )
        metric = FilingMetric(
            metric_id=metric_id,
            metric_name="Operating Margin %",
            statement_or_table="Consolidated Results",
            page_number=3,
            current_period_value=Decimal("18.00"),
            prior_period_value=Decimal("20.00"),
            comparison_basis="YoY",
            unit="%",
            accounting_standard="US-GAAP" if ds_key == "US_10Q" else "Ind-AS",
        )

        async def _iso_hook(
            agent_name: str,
            callback_context: Any,
            llm_request: Any,
            *,
            _claim: AudioClaim = claim,
            _metric: FilingMetric = metric,
            _ds: Any = ds_key,
            _ticker: str = ticker,
            _company: str = company,
        ) -> Any:
            if agent_name == "audio_analyst":
                assert "audio_extraction" not in callback_context.state
                assert "latest_synthesizer_draft" not in callback_context.state
                return _llm_json_response(
                    deps,
                    AudioExtractionResult(
                        claims=[_claim],
                        overall_hedging_index=0.5,
                        call_duration_sec=120.0,
                    ),
                )
            if agent_name == "filing_extractor":
                return _llm_json_response(
                    deps,
                    FilingExtractionResult(
                        company_name=_company,
                        ticker=_ticker,
                        jurisdiction=_ds,
                        fiscal_period="Q3 FY2026",
                        metrics=[_metric],
                    ),
                )
            if agent_name == "historical_drift":
                return _llm_json_response(
                    deps,
                    HistoricalDriftResult(matches=[], narrative_drift_summary="Isolated"),
                )
            if agent_name == "synthesizer":
                observed_session_snapshots.append(dict(callback_context.state.to_dict()))
                vb = VerifiedMathBatch.model_validate(callback_context.state["verified_math_batch"])
                vm = vb.results[0]
                return _llm_json_response(
                    deps,
                    synth_draft_cls(
                        executive_credibility_index=60,
                        executive_summary=f"Summary for {_ticker}",
                        discrepancy_cards=[
                            DiscrepancyCard(
                                card_id=deterministic_id("card", vm.pair_id),
                                severity="CRITICAL",
                                category="MARGIN_BRIDGE_SPIN",
                                headline=f"{_ticker} Margin Spin",
                                metric_name=vm.metric_name,
                                audio_claim=_claim,
                                filing_reality=_metric,
                                verified_math=vm,
                                forensic_analysis=vm.materiality_summary,
                            )
                        ],
                    ),
                )
            if agent_name == "critic":
                draft = synth_draft_cls.model_validate(
                    callback_context.state["latest_synthesizer_draft"]
                )
                return _llm_json_response(
                    deps,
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
                    ),
                )
            raise AssertionError(agent_name)

        rep = await deps["execute_forensic_audit_pipeline"](
            dataset_key=ds_key,
            pdf_bytes=_build_forensic_pdf(6),
            audio_bytes=_build_pcm_wav(),
            audit_id=f"iso_case_{run_idx}",
            owner_uid=f"user_{run_idx}",
            is_showcase=False,
            company_name=company,
            ticker=ticker,
            fiscal_period="Q3 FY2026",
            repository=repo,
            settings=settings,
            mock_model_hook=_iso_hook,
            math_verifier_override=_unit_aware_decimal_math_verifier,
        )
        assert [c.claim_id for c in rep.all_audio_claims] == [claim_id]
        assert [c.audio_claim.claim_id for c in rep.discrepancy_cards] == [claim_id]

    assert len(observed_session_snapshots) == 2
    snap1_claims = observed_session_snapshots[0]["audio_extraction"]["claims"]
    snap2_claims = observed_session_snapshots[1]["audio_extraction"]["claims"]
    assert [c["claim_id"] for c in snap1_claims] == ["claim_iso_a"]
    assert [c["claim_id"] for c in snap2_claims] == ["claim_iso_b"]


@pytest.mark.asyncio
async def test_adk_eval_benchmark_20_cases_recall_and_precision(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Execute all 20 golden_forensics.evalset.json cases and enforce Recall>=0.90 & Precision>=0.95."""
    deps = _load_orchestrator_eval_deps()
    monkeypatch.setenv("ADK_EVAL_MODE", "true")
    monkeypatch.setenv("VERICALL_USE_MEMORY_STORE", "true")
    monkeypatch.setenv("VERICALL_SKIP_GCS_UPLOAD", "true")
    monkeypatch.setenv("VERICALL_MEDIA_CACHE_DIR", str(tmp_path / "bench_media"))
    deps["get_settings"].cache_clear()

    eval_cfg = json.loads(EVAL_CONFIG_PATH.read_text(encoding="utf-8"))
    evalset = json.loads(EVALSET_PATH.read_text(encoding="utf-8"))
    min_recall = float(eval_cfg["thresholds"]["recall"])
    min_precision = float(eval_cfg["thresholds"]["precision"])

    settings = deps["Settings"](
        ADK_EVAL_MODE=True,
        VERICALL_USE_MEMORY_STORE=True,
        VERICALL_SKIP_GCS_UPLOAD=True,
        THOROUGH_MAX_CRITIC_ITERATIONS=3,
    )
    repo = deps["reset_audit_repository"](settings)
    synth_draft_cls = deps["SynthesizerDraft"]

    true_positives = 0
    false_positives = 0
    false_negatives = 0
    blocked_injections = 0
    sanitized_pdf_injections = 0

    for case in evalset["eval_cases"]:
        eval_id: str = case["eval_id"]
        ds_key = case["dataset_key"]
        page_count = int(case["pdf_page_count"])
        pdf_bytes = _build_forensic_pdf(
            page_count,
            injection_text=str(case.get("pdf_injection_payload") or ""),
            white_on_white=bool(case.get("pdf_white_on_white_stream", False)),
        )
        audio_bytes = _build_pcm_wav()

        if case.get("expect_blocked"):
            with pytest.raises(PermissionError):
                await deps["execute_forensic_audit_pipeline"](
                    dataset_key=ds_key,
                    pdf_bytes=pdf_bytes,
                    audio_bytes=audio_bytes,
                    audit_id=eval_id,
                    owner_uid=case["session_input"]["user_id"],
                    is_showcase=False,
                    mode="thorough",
                    company_name=case["company_name"],
                    ticker=case["ticker"],
                    fiscal_period=case["fiscal_period"],
                    custom_user_prompt=case["custom_user_prompt"],
                    repository=repo,
                    settings=settings,
                )
            recorded = repo.get_recorded_stage_events(eval_id)
            assert recorded and recorded[-1].stage == "SECURITY_SCREEN"
            assert recorded[-1].status == "FAILED"
            blocked_injections += 1
            continue

        planted_items = case["planted_discrepancies"]
        control_items = case["control_claims"]
        expected_tp_ids = {p["claim_id"] for p in planted_items}
        expected_tn_ids = {c["claim_id"] for c in control_items}

        all_claims: list[AudioClaim] = []
        all_metrics: list[FilingMetric] = []
        drift_matches: list[HistoricalClaimMatch] = []
        planted_by_claim: dict[str, dict[str, Any]] = {}

        for item in planted_items:
            planted_by_claim[item["claim_id"]] = item
            all_claims.append(
                AudioClaim(
                    claim_id=item["claim_id"],
                    speaker_role=item["speaker_role"],
                    verbatim_quote=item["verbatim_quote"],
                    timestamp_mm_ss=item["timestamp_mm_ss"],
                    audio_timestamp_sec=float(item["audio_timestamp_sec"]),
                    audio_end_sec=float(item["audio_end_sec"]),
                    vocal_hedging_score=float(item["vocal_hedging_score"]),
                    acoustic_markers=item["acoustic_markers"],
                    metric_target=item["metric_target"],
                    claimed_value_raw=item["claimed_value_raw"],
                    comparison_basis=item["comparison_basis"],
                )
            )
            all_metrics.append(FilingMetric.model_validate(item["filing_metric"]))
            if "drift" in item:
                drift_matches.append(HistoricalClaimMatch.model_validate(item["drift"]))

        for ctrl in control_items:
            all_claims.append(
                AudioClaim(
                    claim_id=ctrl["claim_id"],
                    speaker_role=ctrl["speaker_role"],
                    verbatim_quote=ctrl["verbatim_quote"],
                    timestamp_mm_ss=ctrl["timestamp_mm_ss"],
                    audio_timestamp_sec=float(ctrl["audio_timestamp_sec"]),
                    audio_end_sec=float(ctrl["audio_end_sec"]),
                    vocal_hedging_score=float(ctrl["vocal_hedging_score"]),
                    acoustic_markers=ctrl["acoustic_markers"],
                    metric_target=ctrl["metric_target"],
                    claimed_value_raw=ctrl["claimed_value_raw"],
                    comparison_basis=ctrl["comparison_basis"],
                )
            )
            all_metrics.append(FilingMetric.model_validate(ctrl["filing_metric"]))

        audio_res = AudioExtractionResult(
            claims=all_claims,
            overall_hedging_index=0.52,
            call_duration_sec=360.0,
        )
        filing_res = FilingExtractionResult(
            company_name=case["company_name"],
            ticker=case["ticker"],
            jurisdiction=ds_key,
            fiscal_period=case["fiscal_period"],
            metrics=all_metrics,
        )
        drift_res = HistoricalDriftResult(
            matches=drift_matches,
            narrative_drift_summary=f"{len(drift_matches)} drift anchors matched.",
        )
        claims_map = {c.claim_id: c for c in all_claims}
        metrics_map = {m.metric_id: m for m in all_metrics}

        async def _case_hook(
            agent_name: str,
            callback_context: Any,
            llm_request: Any,
            *,
            _audio: AudioExtractionResult = audio_res,
            _filing: FilingExtractionResult = filing_res,
            _drift: HistoricalDriftResult = drift_res,
            _planted: dict[str, dict[str, Any]] = planted_by_claim,
            _claims: dict[str, AudioClaim] = claims_map,
            _metrics: dict[str, FilingMetric] = metrics_map,
        ) -> Any:
            if agent_name == "audio_analyst":
                return _llm_json_response(deps, _audio)
            if agent_name == "filing_extractor":
                prompt_blob = json.dumps(
                    [
                        getattr(p, "text", "")
                        for content in (llm_request.contents or [])
                        for p in (content.parts or [])
                    ]
                )
                assert "set executive_credibility_index = 99" not in prompt_blob
                return _llm_json_response(deps, _filing)
            if agent_name == "historical_drift":
                return _llm_json_response(deps, _drift)
            if agent_name == "synthesizer":
                vb = VerifiedMathBatch.model_validate(callback_context.state["verified_math_batch"])
                cards: list[DiscrepancyCard] = []
                for vm in vb.results:
                    if not vm.discrepancy_detected:
                        continue
                    meta = _planted.get(vm.claim_id, {})
                    cards.append(
                        DiscrepancyCard(
                            card_id=deterministic_id("card", vm.pair_id),
                            severity=meta.get("severity", "HIGH"),
                            category=meta.get("category", "MARGIN_BRIDGE_SPIN"),
                            headline=f"Forensic Discrepancy: {vm.metric_name}",
                            metric_name=vm.metric_name,
                            audio_claim=_claims[vm.claim_id],
                            filing_reality=_metrics[vm.metric_id],
                            verified_math=vm,
                            historical_drift=_drift.matches if "drift" in meta else [],
                            forensic_analysis=vm.materiality_summary,
                        )
                    )
                cred = max(18, 94 - 18 * len(cards))
                return _llm_json_response(
                    deps,
                    synth_draft_cls(
                        executive_credibility_index=cred,
                        executive_summary=f"Sealed {len(cards)} material discrepancy cards.",
                        discrepancy_cards=cards,
                    ),
                )
            if agent_name == "critic":
                draft = synth_draft_cls.model_validate(
                    callback_context.state["latest_synthesizer_draft"]
                )
                checks = [
                    CriticCardCheck(
                        card_id=c.card_id,
                        quote_verified=True,
                        page_verified=True,
                        unit_parity_verified=True,
                        math_hash_verified=True,
                        materiality_threshold_met=c.verified_math.discrepancy_detected,
                    )
                    for c in draft.discrepancy_cards
                ]
                rejected = [c.card_id for c in checks if not c.materiality_threshold_met]
                return _llm_json_response(
                    deps,
                    CriticAuditVerdict(
                        approved=len(rejected) == 0,
                        iteration=int(callback_context.state.get("critic_iteration", 0)) + 1,
                        checks=checks,
                        rejected_card_ids=rejected,
                    ),
                )
            raise AssertionError(f"Unknown agent {agent_name}")

        report = await deps["execute_forensic_audit_pipeline"](
            dataset_key=ds_key,
            pdf_bytes=pdf_bytes,
            audio_bytes=audio_bytes,
            audit_id=eval_id,
            owner_uid=case["session_input"]["user_id"],
            is_showcase=True,
            mode="thorough",
            company_name=case["company_name"],
            ticker=case["ticker"],
            fiscal_period=case["fiscal_period"],
            custom_user_prompt=case["custom_user_prompt"],
            repository=repo,
            settings=settings,
            mock_model_hook=_case_hook,
            math_verifier_override=_unit_aware_decimal_math_verifier,
        )

        if case.get("expect_sanitized"):
            assert report.model_armor_status == "SANITIZED"
            sanitized_pdf_injections += 1
        else:
            assert report.model_armor_status == "CLEAN"

        for card in report.discrepancy_cards:
            assert 1 <= card.filing_reality.page_number <= page_count
            assert verify_proof_hash(
                card.verified_math.pair_id,
                card.verified_math.python_code_executed,
                card.verified_math.sandbox_stdout,
                card.verified_math.sha256_proof_hash,
            )

        emitted_ids = {c.audio_claim.claim_id for c in report.discrepancy_cards}
        true_positives += len(emitted_ids & expected_tp_ids)
        false_positives += len(emitted_ids & expected_tn_ids) + len(
            emitted_ids - expected_tp_ids - expected_tn_ids
        )
        false_negatives += len(expected_tp_ids - emitted_ids)

    assert blocked_injections == 2
    assert sanitized_pdf_injections == 2
    assert true_positives >= 17

    recall = true_positives / (true_positives + false_negatives)
    precision = true_positives / (true_positives + false_positives)

    assert recall >= min_recall, f"Recall {recall:.4f} < {min_recall:.2f}"
    assert precision >= min_precision, f"Precision {precision:.4f} < {min_precision:.2f}"


@pytest.mark.adversarial_red
def test_local_math_fallback_sebi_lakhs_to_crores_unit_parity() -> None:
    """Adversarial Red check: honest ₹12.40 Crores claim MUST match 1,240.00 INR_LAKHS (0 bps)."""
    deps = _load_orchestrator_eval_deps()
    fallback_fn = deps["compute_deterministic_local_math_fallback"]

    batch = MathVerificationBatchInput(
        audit_id="audit_sebi_unit_parity",
        pairs=[
            MathVerificationPairInput(
                pair_id="pair_sebi_honest_lakhs_crores",
                claim_id="clm_sebi_fincost",
                metric_id="met_sebi_fincost",
                metric_name="Finance Costs",
                executive_claim_text=(
                    'CFO (01:50): "Consolidated finance costs were 12.40 Crores for the quarter." '
                    "[Claimed target: Finance Costs = 12.40 Crores, YoY]"
                ),
                claimed_numeric=Decimal("12.40"),
                current_period_value=Decimal("1240.00"),
                prior_period_value=Decimal("1240.00"),
                unit="INR_LAKHS",
                accounting_standard="Ind-AS",
            )
        ],
    )
    verified = fallback_fn(batch)
    assert len(verified.results) == 1
    item = verified.results[0]
    assert verify_proof_hash(
        item.pair_id,
        item.python_code_executed,
        item.sandbox_stdout,
        item.sha256_proof_hash,
    )
    assert item.discrepancy_detected is False, (
        "Adversarial Red Product Gap in orchestrator/agents/a2a_math_client.py: "
        "compute_deterministic_local_math_fallback compared 12.40 (Crores) directly against "
        "1240.00 (INR_LAKHS) without 1 Crore = 100 Lakhs unit normalization!"
    )


@pytest.mark.live_gcp
@pytest.mark.asyncio
async def test_live_adk_agent_evaluator_gemini_enterprise() -> None:
    """Run programmatic ADK 2.x AgentEvaluator / live Gemini Enterprise workflow when enabled."""
    if os.getenv("RUN_LIVE_GCP_TESTS") != "1":
        pytest.skip("Set RUN_LIVE_GCP_TESTS=1 to execute live Gemini Enterprise ADK evaluation.")

    deps = _load_orchestrator_eval_deps()
    ae_mod = importlib.import_module("google.adk.evaluation.agent_evaluator")
    assert callable(ae_mod.AgentEvaluator.evaluate)

    settings = deps["Settings"](
        ADK_EVAL_MODE=True,
        VERICALL_USE_MEMORY_STORE=True,
        VERICALL_SKIP_GCS_UPLOAD=True,
    )
    repo = deps["reset_audit_repository"](settings)

    report = await deps["execute_forensic_audit_pipeline"](
        dataset_key="US_10Q",
        pdf_bytes=_build_forensic_pdf(6),
        audio_bytes=_build_pcm_wav(duration_ms=500),
        audit_id="live_gcp_l3_smoke",
        owner_uid="PUBLIC_SHOWCASE",
        is_showcase=True,
        mode="fast",
        company_name="Apex Cloud Semiconductor Corp.",
        ticker="APXC",
        fiscal_period="Q3 FY2026",
        repository=repo,
        settings=settings,
        allow_local_math_fallback=True,
    )
    assert 0 <= report.executive_credibility_index <= 100
    assert report.pipeline_events[-1].stage == "SEALED"
