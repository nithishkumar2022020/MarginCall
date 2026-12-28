"""ADK_EVAL_MODE=true Conformance Evaluation Suite asserting Recall >= 0.90 and Precision >= 0.95."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest
from google.adk.agents.callback_context import CallbackContext
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types
from pypdf import PdfWriter

from orchestrator.agents.forensic_agents import SynthesizerDraft
from orchestrator.config import Settings, get_settings
from orchestrator.firestore_repo import reset_audit_repository
from orchestrator.workflow import execute_forensic_audit_pipeline
from vericall_shared.hashing import deterministic_id, verify_proof_hash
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
    VerifiedMathBatch,
)

EVAL_DIR = Path(__file__).resolve().parent


def _build_pdf(pages: int) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=612, height=792)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _build_wav() -> bytes:
    pcm = b"\x00\x00" * 160
    size = len(pcm)
    return (
        b"RIFF"
        + (36 + size).to_bytes(4, "little")
        + b"WAVEfmt "
        + (16).to_bytes(4, "little")
        + (1).to_bytes(2, "little")
        + (1).to_bytes(2, "little")
        + (16000).to_bytes(4, "little")
        + (32000).to_bytes(4, "little")
        + (2).to_bytes(2, "little")
        + (16).to_bytes(2, "little")
        + b"data"
        + size.to_bytes(4, "little")
        + pcm
    )


def _json_llm_resp(payload: Any) -> LlmResponse:
    txt = payload.model_dump_json() if hasattr(payload, "model_dump_json") else json.dumps(payload)
    return LlmResponse(content=types.Content(role="model", parts=[types.Part.from_text(text=txt)]))


@pytest.mark.asyncio
async def test_adk_eval_mode_conformance_recall_and_precision(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Evaluate all 3 regulatory regimes (10 planted discrepancies + 6 accurate controls).

    Asserts:
      - ADK_EVAL_MODE=true deterministic ID reproducibility
      - 100% valid SHA-256 non-repudiation proof hashes across every DiscrepancyCard
      - 100% 1-indexed statutory page citation bounds
      - Discrepancy Recall >= 0.90
      - Discrepancy Precision >= 0.95
    """
    monkeypatch.setenv("ADK_EVAL_MODE", "true")
    monkeypatch.setenv("VERICALL_USE_MEMORY_STORE", "true")
    monkeypatch.setenv("VERICALL_SKIP_GCS_UPLOAD", "true")
    monkeypatch.setenv("VERICALL_MEDIA_CACHE_DIR", str(tmp_path / "eval_media"))
    get_settings.cache_clear()

    eval_cfg = json.loads((EVAL_DIR / "eval_config.json").read_text(encoding="utf-8"))
    evalset = json.loads((EVAL_DIR / "golden_discrepancies.evalset.json").read_text(encoding="utf-8"))

    min_recall = float(eval_cfg["criteria"]["min_discrepancy_recall"])
    min_precision = float(eval_cfg["criteria"]["min_discrepancy_precision"])

    # Verify ADK_EVAL_MODE deterministic_id reproducibility
    assert deterministic_id("eval_probe") == deterministic_id("eval_probe")

    settings = Settings(
        VERICALL_USE_MEMORY_STORE=True,
        VERICALL_SKIP_GCS_UPLOAD=True,
        ADK_EVAL_MODE=True,
        THOROUGH_MAX_CRITIC_ITERATIONS=3,
    )
    repo = reset_audit_repository(settings)

    total_true_positives = 0
    total_false_positives = 0
    total_false_negatives = 0

    for case in evalset["eval_cases"]:
        ds_key = case["dataset_key"]
        planted_items = case["planted_discrepancies"]
        control_items = case["control_claims"]
        page_count = int(case["pdf_page_count"])

        expected_discrepancy_claim_ids = {item["claim_id"] for item in planted_items}
        control_claim_ids = {item["claim_id"] for item in control_items}

        all_claims: list[AudioClaim] = []
        all_metrics: list[FilingMetric] = []
        drift_matches: list[HistoricalClaimMatch] = []
        planted_meta_by_claim: dict[str, dict[str, Any]] = {}

        for p in planted_items:
            planted_meta_by_claim[p["claim_id"]] = p
            all_claims.append(
                AudioClaim(
                    claim_id=p["claim_id"],
                    speaker_role=p["speaker_role"],
                    verbatim_quote=p["verbatim_quote"],
                    timestamp_mm_ss=p["timestamp_mm_ss"],
                    audio_timestamp_sec=float(p["audio_timestamp_sec"]),
                    audio_end_sec=float(p["audio_end_sec"]),
                    vocal_hedging_score=float(p["vocal_hedging_score"]),
                    acoustic_markers=p["acoustic_markers"],
                    metric_target=p["metric_target"],
                    claimed_value_raw=p["claimed_value_raw"],
                    comparison_basis=p["comparison_basis"],
                )
            )
            all_metrics.append(FilingMetric.model_validate(p["filing_metric"]))
            if "drift" in p:
                drift_matches.append(HistoricalClaimMatch.model_validate(p["drift"]))

        for c in control_items:
            all_claims.append(
                AudioClaim(
                    claim_id=c["claim_id"],
                    speaker_role=c["speaker_role"],
                    verbatim_quote=c["verbatim_quote"],
                    timestamp_mm_ss=c["timestamp_mm_ss"],
                    audio_timestamp_sec=float(c["audio_timestamp_sec"]),
                    audio_end_sec=float(c["audio_end_sec"]),
                    vocal_hedging_score=float(c["vocal_hedging_score"]),
                    acoustic_markers=c["acoustic_markers"],
                    metric_target=c["metric_target"],
                    claimed_value_raw=c["claimed_value_raw"],
                    comparison_basis=c["comparison_basis"],
                )
            )
            all_metrics.append(FilingMetric.model_validate(c["filing_metric"]))

        audio_extraction = AudioExtractionResult(
            claims=all_claims,
            overall_hedging_index=0.58,
            call_duration_sec=600.0,
        )
        filing_extraction = FilingExtractionResult(
            company_name=case["company_name"],
            ticker=case["ticker"],
            jurisdiction=ds_key,
            fiscal_period=case["fiscal_period"],
            metrics=all_metrics,
        )
        drift_extraction = HistoricalDriftResult(
            matches=drift_matches,
            narrative_drift_summary=f"Evaluated {len(drift_matches)} prior-quarter narrative drift anchors.",
        )

        claims_by_id = {c.claim_id: c for c in all_claims}
        metrics_by_id = {m.metric_id: m for m in all_metrics}

        async def _eval_model_hook(
            agent_name: str,
            callback_context: CallbackContext,
            llm_request: LlmRequest,
            *,
            _audio: AudioExtractionResult = audio_extraction,
            _filing: FilingExtractionResult = filing_extraction,
            _drift: HistoricalDriftResult = drift_extraction,
            _planted_meta: dict[str, dict[str, Any]] = planted_meta_by_claim,
            _claims_map: dict[str, AudioClaim] = claims_by_id,
            _metrics_map: dict[str, FilingMetric] = metrics_by_id,
        ) -> LlmResponse:
            if agent_name == "audio_analyst":
                return _json_llm_resp(_audio)
            if agent_name == "filing_extractor":
                return _json_llm_resp(_filing)
            if agent_name == "historical_drift":
                return _json_llm_resp(_drift)
            if agent_name == "synthesizer":
                vb = VerifiedMathBatch.model_validate(callback_context.state["verified_math_batch"])
                cards: list[DiscrepancyCard] = []
                for vm in vb.results:
                    # Synthesizer emits cards strictly where deterministic math sandbox flagged discrepancy!
                    if not vm.discrepancy_detected:
                        continue
                    p_meta = _planted_meta.get(vm.claim_id, {})
                    cards.append(
                        DiscrepancyCard(
                            card_id=deterministic_id("card", vm.pair_id),
                            severity=p_meta.get("severity", "HIGH"),
                            category=p_meta.get("category", "MARGIN_BRIDGE_SPIN"),
                            headline=f"Forensic Discrepancy on {vm.metric_name}",
                            metric_name=vm.metric_name,
                            audio_claim=_claims_map[vm.claim_id],
                            filing_reality=_metrics_map[vm.metric_id],
                            verified_math=vm,
                            historical_drift=_drift.matches if "drift" in p_meta else [],
                            forensic_analysis=vm.materiality_summary,
                        )
                    )
                cred = max(15, 92 - 18 * len(cards))
                return _json_llm_resp(
                    SynthesizerDraft(
                        executive_credibility_index=cred,
                        executive_summary=f"Detected {len(cards)} material discrepancies.",
                        discrepancy_cards=cards,
                    )
                )
            if agent_name == "critic":
                draft = SynthesizerDraft.model_validate(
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
                rejected = [chk.card_id for chk in checks if not chk.materiality_threshold_met]
                return _json_llm_resp(
                    CriticAuditVerdict(
                        approved=len(rejected) == 0,
                        iteration=int(callback_context.state.get("critic_iteration", 0)) + 1,
                        checks=checks,
                        rejected_card_ids=rejected,
                    )
                )
            raise AssertionError(f"Unknown agent {agent_name}")

        report = await execute_forensic_audit_pipeline(
            dataset_key=ds_key,
            pdf_bytes=_build_pdf(page_count),
            audio_bytes=_build_wav(),
            audit_id=case["eval_id"],
            owner_uid="PUBLIC_SHOWCASE",
            is_showcase=True,
            mode="thorough",
            company_name=case["company_name"],
            ticker=case["ticker"],
            fiscal_period=case["fiscal_period"],
            repository=repo,
            settings=settings,
            allow_local_math_fallback=True,
            mock_model_hook=_eval_model_hook,
        )

        flagged_claim_ids = {card.audio_claim.claim_id for card in report.discrepancy_cards}

        # Verify cryptographic SHA-256 non-repudiation & 1-indexed page numbers on every emitted card
        for card in report.discrepancy_cards:
            assert 1 <= card.filing_reality.page_number <= page_count
            assert verify_proof_hash(
                card.verified_math.pair_id,
                card.verified_math.python_code_executed,
                card.verified_math.sandbox_stdout,
                card.verified_math.sha256_proof_hash,
            )

        tp = len(flagged_claim_ids & expected_discrepancy_claim_ids)
        fp = len(flagged_claim_ids & control_claim_ids) + len(
            flagged_claim_ids - expected_discrepancy_claim_ids - control_claim_ids
        )
        fn = len(expected_discrepancy_claim_ids - flagged_claim_ids)

        total_true_positives += tp
        total_false_positives += fp
        total_false_negatives += fn

    recall = total_true_positives / (total_true_positives + total_false_negatives)
    precision = (
        total_true_positives / (total_true_positives + total_false_positives)
        if (total_true_positives + total_false_positives) > 0
        else 0.0
    )

    print(
        f"\n[VeriCall Conformance Eval] TP={total_true_positives} FP={total_false_positives} "
        f"FN={total_false_negatives} | Recall={recall:.4f} (>= {min_recall:.2f}) | "
        f"Precision={precision:.4f} (>= {min_precision:.2f})"
    )

    assert recall >= min_recall, f"Discrepancy recall {recall:.3f} fell below {min_recall}"
    assert precision >= min_precision, (
        f"Discrepancy precision {precision:.3f} fell below {min_precision}"
    )


def test_showcase_dataset_bundles_extraction_and_pairing_when_built() -> None:
    """Verify PDF page extraction, history JSONL parsing, and end-to-end conformance on real datasets/manifest.json."""
    from orchestrator.agents.a2a_math_client import (
        compute_deterministic_local_math_fallback,
        pair_claims_with_filing_metrics,
    )
    from orchestrator.bigquery_drift import load_local_history_records
    from orchestrator.storage_and_cache import (
        extract_pdf_pages_and_forensics,
        resolve_showcase_dataset_bundle,
    )

    cfg = Settings(VERICALL_USE_MEMORY_STORE=True, ADK_EVAL_MODE=True)
    manifest_path = cfg.datasets_dir / "manifest.json"
    assert manifest_path.is_file(), f"Expected {manifest_path} to exist"

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    history_rows = load_local_history_records(cfg.datasets_dir, settings=cfg)
    assert len(history_rows) == 18

    tp_total = 0
    fp_total = 0
    fn_total = 0

    for ds_entry in manifest["datasets"]:
        ds_key = ds_entry["dataset_key"]
        bundle = resolve_showcase_dataset_bundle(ds_key, settings=cfg)
        pdf_path: Path | None = bundle.get("pdf_resolved_path")
        audio_path: Path | None = bundle.get("audio_resolved_path")
        assert pdf_path is not None and pdf_path.is_file(), f"Missing PDF for {ds_key}"
        assert audio_path is not None and audio_path.is_file(), f"Missing audio for {ds_key}"

        forensics = extract_pdf_pages_and_forensics(pdf_path.read_bytes())
        assert forensics.page_count == int(ds_entry["pdf_page_count"])
        assert len(forensics.combined_paginated_text) > 1000

        claims: list[AudioClaim] = []
        metrics: list[FilingMetric] = []
        planted_ids: set[str] = set()
        control_ids: set[str] = set()

        for p in ds_entry["planted_discrepancies"]:
            cid = p["discrepancy_id"]
            planted_ids.add(cid)
            claims.append(
                AudioClaim(
                    claim_id=cid,
                    speaker_role=p["speaker_role"],
                    verbatim_quote=p["verbatim_quote"],
                    timestamp_mm_ss=p["timestamp_mm_ss"],
                    audio_timestamp_sec=float(p["audio_timestamp_sec"]),
                    audio_end_sec=float(p["audio_end_sec"]),
                    vocal_hedging_score=0.80,
                    acoustic_markers=p["acoustic_markers"],
                    metric_target=p["metric_name"],
                    claimed_value_raw=p["claimed_value_raw"],
                    comparison_basis=p["comparison_basis"],
                )
            )
            metrics.append(
                FilingMetric(
                    metric_id=f"met_{cid}",
                    metric_name=p["metric_name"],
                    statement_or_table=p["statement_or_table"],
                    page_number=int(p["page_number"]),
                    current_period_value=p["current_period_value"],
                    prior_period_value=p["prior_period_value"],
                    comparison_basis=p["comparison_basis"],
                    unit=p["unit"],
                    accounting_standard=p["accounting_standard"],
                    footnote_ref=p.get("footnote_ref"),
                    footnote_disclosure_risk=p.get("footnote_disclosure_risk"),
                )
            )

        for c in ds_entry["control_claims"]:
            cid = c["claim_id"]
            control_ids.add(cid)
            claims.append(
                AudioClaim(
                    claim_id=cid,
                    speaker_role=c["speaker_role"],
                    verbatim_quote=c["verbatim_quote"],
                    timestamp_mm_ss=c["timestamp_mm_ss"],
                    audio_timestamp_sec=float(c["audio_timestamp_sec"]),
                    audio_end_sec=float(c["audio_end_sec"]),
                    vocal_hedging_score=0.08,
                    acoustic_markers=[],
                    metric_target=c["metric_name"],
                    claimed_value_raw=c["claimed_value_raw"],
                    comparison_basis=c["comparison_basis"],
                )
            )
            metrics.append(
                FilingMetric(
                    metric_id=f"met_{cid}",
                    metric_name=c["metric_name"],
                    statement_or_table=c["statement_or_table"],
                    page_number=int(c["page_number"]),
                    current_period_value=c["current_period_value"],
                    prior_period_value=c["prior_period_value"],
                    comparison_basis=c["comparison_basis"],
                    unit=c["unit"],
                    accounting_standard=c["accounting_standard"],
                )
            )

        batch_in = pair_claims_with_filing_metrics(
            f"showcase_{ds_key.lower()}",
            AudioExtractionResult(
                claims=claims,
                overall_hedging_index=0.52,
                call_duration_sec=float(ds_entry["audio_duration_sec"]),
            ),
            FilingExtractionResult(
                company_name=ds_entry["company_name"],
                ticker=ds_entry["ticker"],
                jurisdiction=ds_key,
                fiscal_period=ds_entry["fiscal_period"],
                metrics=metrics,
            ),
        )
        verified = compute_deterministic_local_math_fallback(batch_in)
        flagged = {r.claim_id for r in verified.results if r.discrepancy_detected}

        tp_total += len(flagged & planted_ids)
        fp_total += len(flagged & control_ids)
        fn_total += len(planted_ids - flagged)

    ds_recall = tp_total / (tp_total + fn_total)
    ds_precision = tp_total / (tp_total + fp_total) if (tp_total + fp_total) else 0.0
    assert ds_recall >= 0.90, f"Dataset manifest recall {ds_recall:.3f} < 0.90"
    assert ds_precision >= 0.95, f"Dataset manifest precision {ds_precision:.3f} < 0.95"
