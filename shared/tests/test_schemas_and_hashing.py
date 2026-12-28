"""Comprehensive unit tests for vericall_shared schemas, hashing, and OTel helpers."""

from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal

import pytest
from opentelemetry import trace
from pydantic import ValidationError

from vericall_shared import (
    AudioClaim,
    AudioExtractionResult,
    AuditReport,
    CriticAuditVerdict,
    CriticCardCheck,
    DiscrepancyCard,
    FilingExtractionResult,
    FilingMetric,
    HistoricalClaimMatch,
    HistoricalDriftResult,
    MathVerificationBatchInput,
    MathVerificationPairInput,
    PipelineStageEvent,
    VerifiedMath,
    VerifiedMathBatch,
    build_cloud_trace_url,
    compute_proof_hash,
    deterministic_id,
    extract_trace_context,
    get_current_trace_id,
    get_tracer,
    inject_trace_headers,
    normalize_inr_to_crores,
    parse_timestamp_to_seconds,
    setup_otel,
    verify_proof_hash,
)


class TestHashing:
    def test_deterministic_id_with_explicit_seed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("ADK_EVAL_MODE", raising=False)
        first = deterministic_id("audit", seed="US_10Q:2026Q3")
        second = deterministic_id("audit", seed="US_10Q:2026Q3")
        different = deterministic_id("audit", seed="SEBI_LODR:2026Q3")

        assert first == second
        assert first != different
        assert first.startswith("audit_")
        assert len(first) == len("audit_") + 12

    def test_deterministic_id_in_adk_eval_mode(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("ADK_EVAL_MODE", "true")
        first = deterministic_id("card")
        second = deterministic_id("card")
        assert first == second
        assert first.startswith("card_")

    def test_deterministic_id_random_when_not_eval_and_no_seed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("ADK_EVAL_MODE", "false")
        first = deterministic_id("claim")
        second = deterministic_id("claim")
        assert first != second
        assert first.startswith("claim_")

    def test_compute_proof_hash_exact_formula(self) -> None:
        pair_id = "pair_gm_01"
        code = "  from decimal import Decimal\nprint(Decimal('41.2') - Decimal('42.05'))  \n"
        stdout = "  -0.85\n"

        digest = compute_proof_hash(pair_id, code, stdout)
        expected = hashlib.sha256(
            f"{pair_id}\n{code.strip()}\n{stdout.strip()}".encode("utf-8")
        ).hexdigest()

        assert digest == expected
        assert len(digest) == 64
        assert verify_proof_hash(pair_id, code, stdout, digest.upper()) is True
        assert verify_proof_hash(pair_id, code, "tampered", digest) is False


class TestOtel:
    def test_setup_otel_offline_and_active_span_propagation(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("ENABLE_CLOUD_TRACE", "false")
        setup_otel("vericall-test-service", project_id="gemini-sprints26hyd-1328")

        assert get_current_trace_id() == ""

        tracer = get_tracer("vericall-test")
        with tracer.start_as_current_span("unit-test-span"):
            active_tid = get_current_trace_id()
            assert re.fullmatch(r"[0-9a-f]{32}", active_tid)

            headers = inject_trace_headers({"X-Custom": "1"})
            assert headers["X-Custom"] == "1"
            assert "traceparent" in headers
            assert f"00-{active_tid}-" in headers["traceparent"]

            extracted_ctx = extract_trace_context({"Traceparent": headers["traceparent"]})
            extracted_span = trace.get_current_span(extracted_ctx)
            assert f"{extracted_span.get_span_context().trace_id:032x}" == active_tid

            url = build_cloud_trace_url("gemini-sprints26hyd-1328", active_tid)
            assert (
                url
                == f"https://console.cloud.google.com/traces/list?project=gemini-sprints26hyd-1328&tid={active_tid}"
            )

    def test_inject_trace_headers_without_active_span(self) -> None:
        headers = inject_trace_headers()
        assert "traceparent" in headers
        assert re.fullmatch(r"00-[0-9a-f]{32}-[0-9a-f]{16}-01", headers["traceparent"])
        assert build_cloud_trace_url("gemini-sprints26hyd-1328", "") == ""


class TestSchemasAndDecimals:
    def test_decimal_coercion_and_clean_json_roundtrip(self) -> None:
        metric = FilingMetric(
            metric_id="m_gm_gaap",
            metric_name="GAAP Gross Margin (%)",
            statement_or_table="Condensed Consolidated Statements of Operations",
            page_number=7,
            current_period_value=41.25,
            prior_period_value="42.10",
            comparison_basis="YoY",
            unit="%",
            accounting_standard="US-GAAP",
            footnote_ref="Note 14",
            footnote_disclosure_risk="Uncommitted supplier finance facility rose 38% YoY.",
        )

        assert isinstance(metric.current_period_value, Decimal)
        assert metric.current_period_value == Decimal("41.25")
        assert metric.prior_period_value == Decimal("42.10")

        dumped_json = json.loads(metric.model_dump_json())
        assert dumped_json["current_period_value"] == "41.25"
        assert dumped_json["prior_period_value"] == "42.1"

        rehydrated = FilingMetric.model_validate(dumped_json)
        assert rehydrated.current_period_value == Decimal("41.25")
        assert rehydrated.prior_period_value == Decimal("42.1")

        # Verify thousand-comma string and integer coercion
        pair_in = MathVerificationPairInput(
            pair_id="p_1",
            claim_id="c_1",
            metric_id="m_1",
            metric_name="Revenue",
            executive_claim_text="Revenue reached $1,420.5M",
            claimed_numeric="1,420.50",
            current_period_value=1420,
            prior_period_value=Decimal("1310.25"),
            unit="USD_MILLIONS",
            ancillary_inputs={"inventory": "215.40", "cogs": 890},
        )
        assert pair_in.claimed_numeric == Decimal("1420.50")
        assert pair_in.current_period_value == Decimal("1420")
        assert pair_in.ancillary_inputs["inventory"] == Decimal("215.40")
        assert pair_in.ancillary_inputs["cogs"] == Decimal("890")

        batch_in = MathVerificationBatchInput(audit_id="aud_01", pairs=[pair_in])
        assert len(batch_in.pairs) == 1

    def test_invalid_decimal_and_page_and_sha256_rejected(self) -> None:
        with pytest.raises(ValidationError):
            FilingMetric(
                metric_id="m_bad",
                metric_name="Bad Page",
                statement_or_table="Table 1",
                page_number=0,
                current_period_value=10,
                prior_period_value=9,
                unit="USD_MILLIONS",
            )

        with pytest.raises(ValidationError):
            FilingMetric(
                metric_id="m_bool",
                metric_name="Bool Decimal",
                statement_or_table="Table 1",
                page_number=1,
                current_period_value=True,  # type: ignore[arg-type]
                prior_period_value=9,
                unit="USD_MILLIONS",
            )

        with pytest.raises(ValidationError):
            VerifiedMath(
                pair_id="p_1",
                claim_id="c_1",
                metric_id="m_1",
                metric_name="Gross Margin",
                computed_pct_delta="-0.85",
                computed_bps_delta=-85,
                discrepancy_detected=True,
                materiality_summary="85 bps compression vs claimed +120 bps expansion",
                python_code_executed="print(-85)",
                sandbox_stdout="-85",
                sha256_proof_hash="not-a-64-char-hex-hash",
            )

    def test_full_audit_report_contract_and_json_schemas(self) -> None:
        claim = AudioClaim(
            claim_id="claim_01",
            speaker_role="CFO",
            verbatim_quote="Uh, broadly speaking on an adjusted basis our gross margin expanded 120 bps.",
            timestamp_mm_ss="02:14",
            audio_timestamp_sec=134.0,
            audio_end_sec=143.5,
            vocal_hedging_score=0.84,
            acoustic_markers=["hesitation_cluster", "qualifier_stacking"],
            metric_target="Gross Margin",
            claimed_value_raw="+120 bps",
            comparison_basis="YoY",
        )
        audio_res = AudioExtractionResult(
            claims=[claim],
            overall_hedging_index=0.62,
            call_duration_sec=98.4,
        )
        assert len(audio_res.claims) == 1

        metric = FilingMetric(
            metric_id="metric_01",
            metric_name="US-GAAP Gross Margin",
            statement_or_table="Condensed Consolidated Statements of Operations",
            page_number=4,
            current_period_value="41.15",
            prior_period_value="42.00",
            comparison_basis="YoY",
            unit="%",
            accounting_standard="US-GAAP",
        )
        filing_res = FilingExtractionResult(
            company_name="Acme Semiconductor Corp.",
            ticker="ACME",
            jurisdiction="US_10Q",
            fiscal_period="Q3 FY2026",
            metrics=[metric],
        )
        assert filing_res.jurisdiction == "US_10Q"

        drift_match = HistoricalClaimMatch(
            prior_period="Q2 FY2026",
            speaker_or_section="CFO Remarks",
            prior_quote="Temporary one-off freight headwind expected to normalize next quarter.",
            prior_reported_value=41.8,
            unit="%",
            cosine_similarity=0.91,
            drift_classification="REPEATED_ONE_OFF",
        )
        drift_res = HistoricalDriftResult(
            matches=[drift_match],
            narrative_drift_summary="Third consecutive quarter citing temporary freight headwinds.",
        )
        assert len(drift_res.matches) == 1

        code = "from decimal import Decimal\nprint((Decimal('41.15') - Decimal('42.00')) * 100)"
        stdout = "-85.00"
        proof_hash = compute_proof_hash("pair_01", code, stdout)

        vmath = VerifiedMath(
            pair_id="pair_01",
            claim_id="claim_01",
            metric_id="metric_01",
            metric_name="US-GAAP Gross Margin",
            computed_pct_delta=Decimal("-0.85"),
            computed_bps_delta=-85,
            forensic_ratios={"gaap_vs_nongaap_bps_spread": "205 bps"},
            discrepancy_detected=True,
            materiality_summary="Executive cited +120 bps Non-GAAP expansion while statutory GAAP margin compressed -85 bps.",
            python_code_executed=code,
            sandbox_stdout=stdout,
            sha256_proof_hash=proof_hash.upper(),
        )
        assert vmath.sha256_proof_hash == proof_hash
        batch = VerifiedMathBatch(results=[vmath])
        assert batch.verifier_service_identity == "vericall-math-verifier"

        verdict = CriticAuditVerdict(
            approved=True,
            iteration=1,
            checks=[
                CriticCardCheck(
                    card_id="card_01",
                    quote_verified=True,
                    page_verified=True,
                    unit_parity_verified=True,
                    math_hash_verified=True,
                    materiality_threshold_met=True,
                )
            ],
        )
        assert verdict.approved is True

        card = DiscrepancyCard(
            card_id="card_01",
            severity="CRITICAL",
            category="MARGIN_BRIDGE_SPIN",
            headline="GAAP Gross Margin Compressed 85 bps Despite +120 bps Executive Spin",
            metric_name="US-GAAP Gross Margin",
            audio_claim=claim,
            filing_reality=metric,
            verified_math=vmath,
            historical_drift=[drift_match],
            forensic_analysis="Stock-based compensation and restructuring exclusions masked an 85 bps statutory contraction.",
        )

        report = AuditReport(
            audit_id="audit_us_10q_showcase",
            is_showcase=True,
            dataset_key="US_10Q",
            company_name="Acme Semiconductor Corp.",
            ticker="ACME",
            fiscal_period="Q3 FY2026",
            executive_credibility_index=44,
            executive_summary="Material divergence between Non-GAAP commentary and GAAP gross margin.",
            audio_url="/api/audits/audit_us_10q_showcase/media/audio",
            pdf_url="/api/audits/audit_us_10q_showcase/media/pdf",
            discrepancy_cards=[card],
            all_audio_claims=[claim],
            pipeline_events=[
                PipelineStageEvent(
                    stage="SEALED",
                    status="COMPLETED",
                    detail="Audit report cryptographically sealed.",
                    timestamp_iso="2026-12-28T08:35:00Z",
                    critic_pass=1,
                )
            ],
            critic_passes_completed=1,
            model_armor_status="CLEAN",
            cloud_trace_id="a" * 32,
            cloud_trace_url="https://console.cloud.google.com/traces/list?project=gemini-sprints26hyd-1328&tid="
            + ("a" * 32),
            feedback_counts={"Sharpest Density": 1},
            created_at_iso="2026-12-28T08:35:00Z",
        )

        serialized = report.model_dump(mode="json")
        restored = AuditReport.model_validate(serialized)
        assert restored.audit_id == "audit_us_10q_showcase"
        assert restored.discrepancy_cards[0].verified_math.computed_pct_delta == Decimal("-0.85")

        # Ensure Gemini structured output JSON schemas generate cleanly
        for schema_cls in (
            AudioExtractionResult,
            FilingExtractionResult,
            HistoricalDriftResult,
            VerifiedMathBatch,
            CriticAuditVerdict,
        ):
            json_schema = schema_cls.model_json_schema()
            assert "properties" in json_schema

    def test_timestamps_inr_normalization_and_pair_page_bounds(self) -> None:
        assert parse_timestamp_to_seconds("02:14") == pytest.approx(134.0)
        assert parse_timestamp_to_seconds("[01:02:05]") == pytest.approx(3725.0)
        for bad_ts in ("02:60", "01:60:00", "-01:00", "", "bad", 123):
            with pytest.raises(ValueError):
                parse_timestamp_to_seconds(bad_ts)  # type: ignore[arg-type]

        assert normalize_inr_to_crores("38,240", "Lakhs") == Decimal("382.40")
        assert normalize_inr_to_crores("382.40", "INR_CRORES") == Decimal("382.40")
        for bad_unit in ("", "USD_MILLIONS", 99):
            with pytest.raises(ValueError):
                normalize_inr_to_crores("100", bad_unit)  # type: ignore[arg-type]

        neg_zero = FilingMetric(
            metric_id="m_nz",
            metric_name="Zero Check",
            statement_or_table="Table 1",
            page_number=1,
            current_period_value=Decimal("-0.00"),
            prior_period_value=0,
            unit="%",
        )
        assert json.loads(neg_zero.model_dump_json())["current_period_value"] == "0"

        with pytest.raises(ValidationError):
            MathVerificationPairInput(
                pair_id="p_bad_page",
                claim_id="c_1",
                metric_id="m_1",
                metric_name="Margin",
                executive_claim_text="Expanded 40 bps",
                page_number=0,
                current_period_value=Decimal("10.0"),
                prior_period_value=Decimal("9.0"),
                unit="%",
            )
