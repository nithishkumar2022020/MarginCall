"""Level 0 Gatekeeper tests for CoercedDecimal, VerifiedMath SHA-256, deterministic_id, and OTel."""

from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal
from typing import Any

import pytest
from opentelemetry import trace
from pydantic import TypeAdapter, ValidationError
from vericall_shared.hashing import (
    compute_proof_hash,
    deterministic_id,
    verify_proof_hash,
)
from vericall_shared.otel import (
    build_cloud_trace_url,
    extract_trace_context,
    get_current_trace_id,
    get_tracer,
    inject_trace_headers,
    setup_otel,
)
from vericall_shared.schemas import (
    AuditReport,
    CoercedDecimal,
    FilingMetric,
    MathVerificationPairInput,
    VerifiedMath,
)

_DECIMAL_ADAPTER: TypeAdapter[Decimal] = TypeAdapter(CoercedDecimal)


class TestCoercedDecimalEdgeCases:
    """Exhaustive edge-case checks for CoercedDecimal validation and JSON serialization."""

    @pytest.mark.parametrize(
        "bad_value",
        [
            float("nan"),
            float("inf"),
            float("-inf"),
            Decimal("NaN"),
            Decimal("sNaN"),
            Decimal("Infinity"),
            Decimal("-Infinity"),
            "NaN",
            "Infinity",
            "-Infinity",
            "inf",
            "-inf",
            True,
            False,
            "",
            "   \t\n  ",
            "$1,420.50",
            "38.2%",
            "N/A",
            None,
            [1, 2],
            {"amount": 10},
        ],
    )
    def test_rejects_non_finite_booleans_empty_and_malformed_inputs(
        self,
        bad_value: Any,
    ) -> None:
        with pytest.raises(ValidationError):
            _DECIMAL_ADAPTER.validate_python(bad_value)

    def test_rejects_boolean_across_all_schema_decimal_fields(self) -> None:
        with pytest.raises(ValidationError):
            FilingMetric.model_validate(
                {
                    "metric_id": "m_bool_1",
                    "metric_name": "Operating Margin",
                    "statement_or_table": "Income Statement",
                    "page_number": 3,
                    "current_period_value": False,
                    "prior_period_value": "18.20",
                    "unit": "%",
                }
            )

        with pytest.raises(ValidationError):
            MathVerificationPairInput.model_validate(
                {
                    "pair_id": "p_bool_1",
                    "claim_id": "c_1",
                    "metric_id": "m_1",
                    "metric_name": "Inventory",
                    "executive_claim_text": "Inventory remained flat.",
                    "current_period_value": "100.00",
                    "prior_period_value": "95.00",
                    "unit": "USD_MILLIONS",
                    "ancillary_inputs": {"cogs": True},
                }
            )

    @pytest.mark.parametrize(
        ("raw_input", "expected_decimal", "expected_json_str"),
        [
            ("38,240.00", Decimal("38240.00"), "38240"),
            ("  -1,234,567.8900 ", Decimal("-1234567.89"), "-1234567.89"),
            (Decimal("1E+4"), Decimal(10000), "10000"),
            (Decimal("0.0000500"), Decimal("0.00005"), "0.00005"),
            ("2.5e-3", Decimal("0.0025"), "0.0025"),
            (Decimal("-0.00"), Decimal(0), "0"),
            (0, Decimal(0), "0"),
            (42, Decimal(42), "42"),
            (14.2029, Decimal("14.2029"), "14.2029"),
        ],
    )
    def test_scientific_notation_stripping_commas_and_lossless_roundtrip(
        self,
        raw_input: Any,
        expected_decimal: Decimal,
        expected_json_str: str,
    ) -> None:
        metric = FilingMetric.model_validate(
            {
                "metric_id": "m_rt",
                "metric_name": "Forensic Metric",
                "statement_or_table": "Note 7",
                "page_number": 7,
                "current_period_value": raw_input,
                "prior_period_value": "100.00",
                "unit": "USD_MILLIONS",
            }
        )
        assert isinstance(metric.current_period_value, Decimal)
        assert metric.current_period_value == expected_decimal

        raw_json = metric.model_dump_json()
        parsed_json = json.loads(raw_json)
        assert parsed_json["current_period_value"] == expected_json_str
        assert "e" not in parsed_json["current_period_value"].lower()

        restored = FilingMetric.model_validate_json(raw_json)
        assert isinstance(restored.current_period_value, Decimal)
        assert restored.current_period_value == expected_decimal


class TestVerifiedMathAndProofHashing:
    """Verify 64-hex SHA-256 validation, case normalization, and tamper non-repudiation."""

    def _sample_verified_payload(self, proof_hash: str) -> dict[str, Any]:
        return {
            "pair_id": "pair_sebi_01",
            "claim_id": "claim_sebi_01",
            "metric_id": "metric_sebi_ebitda",
            "metric_name": "Consolidated EBITDA",
            "computed_pct_delta": "-8.95",
            "computed_bps_delta": -895,
            "forensic_ratios": {"lakhs_normalized_crores": "382.40"},
            "discrepancy_detected": True,
            "materiality_summary": "Reported ₹382.40 Cr (38,240 Lakhs) vs claimed ₹420 Cr (-8.95%).",
            "python_code_executed": "from decimal import Decimal\nprint(Decimal('382.40') - Decimal('420'))",
            "sandbox_stdout": "-37.60",
            "sha256_proof_hash": proof_hash,
        }

    def test_uppercase_and_padded_sha256_normalized_to_lowercase(self) -> None:
        code = "from decimal import Decimal\nprint(Decimal('382.40') - Decimal('420'))"
        stdout = "-37.60"
        canonical = compute_proof_hash("pair_sebi_01", code, stdout)

        vm = VerifiedMath.model_validate(self._sample_verified_payload(f"  {canonical.upper()}  "))
        assert vm.sha256_proof_hash == canonical
        assert vm.sha256_proof_hash.islower()
        assert len(vm.sha256_proof_hash) == 64

    @pytest.mark.parametrize(
        "bad_hash",
        [
            "",
            "a" * 63,
            "a" * 65,
            "g" * 64,
            ("0" * 63) + "z",
            ("a" * 32) + " " + ("b" * 31),
            "sha256:" + ("a" * 57),
        ],
    )
    def test_invalid_sha256_lengths_and_non_hex_rejected(self, bad_hash: str) -> None:
        with pytest.raises(ValidationError):
            VerifiedMath.model_validate(self._sample_verified_payload(bad_hash))

    def test_proof_hash_detects_tampered_pair_id_code_or_stdout(self) -> None:
        pair_id = "pair_10q_margin"
        code = "from decimal import Decimal\nprint(Decimal('17.40') - Decimal('19.25'))"
        stdout = "-1.85"

        digest = compute_proof_hash(pair_id, f"  {code}\n\n", f"\n{stdout}  ")
        expected = hashlib.sha256(f"{pair_id}\n{code}\n{stdout}".encode()).hexdigest()
        assert digest == expected

        assert verify_proof_hash(pair_id, code, stdout, digest) is True
        assert verify_proof_hash(pair_id, code, stdout, digest.upper()) is True
        assert verify_proof_hash("pair_10q_tampered", code, stdout, digest) is False
        assert (
            verify_proof_hash(
                pair_id,
                "from decimal import Decimal\nprint(Decimal('17.45') - Decimal('19.25'))",
                stdout,
                digest,
            )
            is False
        )
        assert verify_proof_hash(pair_id, code, "+0.40", digest) is False
        assert verify_proof_hash(pair_id, code, stdout, "") is False

    def test_audit_report_credibility_index_bounds(self) -> None:
        base_report: dict[str, Any] = {
            "audit_id": "audit_bounds",
            "dataset_key": "US_10Q",
            "company_name": "Test Corp",
            "ticker": "TEST",
            "fiscal_period": "Q3 FY2026",
            "executive_credibility_index": 50,
            "executive_summary": "Summary.",
            "audio_url": "/api/audits/audit_bounds/media/audio",
            "pdf_url": "/api/audits/audit_bounds/media/pdf",
            "discrepancy_cards": [],
            "created_at_iso": "2026-12-28T09:00:00Z",
        }
        assert (
            AuditReport.model_validate(
                {**base_report, "executive_credibility_index": 0}
            ).executive_credibility_index
            == 0
        )
        assert (
            AuditReport.model_validate(
                {**base_report, "executive_credibility_index": 100}
            ).executive_credibility_index
            == 100
        )

        for out_of_bounds in (-1, 101, 999):
            with pytest.raises(ValidationError):
                AuditReport.model_validate({**base_report, "executive_credibility_index": out_of_bounds})


class TestDeterministicIdAndOtelTraceparent:
    """Verify ADK_EVAL_MODE deterministic ID stability and W3C traceparent propagation."""

    @pytest.mark.parametrize("truthy_val", ["true", "TRUE", "1", "yes", "on", " true "])
    def test_deterministic_id_reproducible_across_adk_eval_mode_truthy_values(
        self,
        monkeypatch: pytest.MonkeyPatch,
        truthy_val: str,
    ) -> None:
        monkeypatch.setenv("ADK_EVAL_MODE", truthy_val)
        first = deterministic_id("card")
        second = deterministic_id("card")
        stripped = deterministic_id("card_-")

        assert first == second
        assert first == stripped
        assert re.fullmatch(r"card_[0-9a-f]{12}", first)

        bare = deterministic_id("")
        assert re.fullmatch(r"[0-9a-f]{12}", bare)

    def test_deterministic_id_random_when_adk_eval_mode_false_unless_seeded(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("ADK_EVAL_MODE", "false")
        generated = {deterministic_id("session") for _ in range(20)}
        assert len(generated) == 20
        for item in generated:
            assert re.fullmatch(r"session_[0-9a-f]{12}", item)

        # Explicit seed remains reproducible regardless of ADK_EVAL_MODE
        seeded_a = deterministic_id("pair", seed="NVDA:Q3FY26:operating_margin")
        seeded_b = deterministic_id("pair", seed="NVDA:Q3FY26:operating_margin")
        assert seeded_a == seeded_b

    def test_w3c_traceparent_inject_extract_roundtrip(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("ENABLE_CLOUD_TRACE", "false")
        setup_otel("vericall-l0-test", project_id="gemini-sprints26hyd-1328")

        assert get_current_trace_id() == ""
        fallback_headers = inject_trace_headers({"X-Caller": "orchestrator"})
        assert fallback_headers["X-Caller"] == "orchestrator"
        assert re.fullmatch(
            r"00-[0-9a-f]{32}-[0-9a-f]{16}-01",
            fallback_headers["traceparent"],
        )

        tracer = get_tracer("vericall.l0")
        with tracer.start_as_current_span("service-a-outbound-span") as span:
            span_ctx = span.get_span_context()
            expected_tid = f"{span_ctx.trace_id:032x}"
            expected_sid = f"{span_ctx.span_id:016x}"
            expected_flags = f"{int(span_ctx.trace_flags):02x}"
            assert (int(span_ctx.trace_flags) & 0x01) == 0x01
            assert get_current_trace_id() == expected_tid

            outbound = inject_trace_headers()
            assert outbound["traceparent"] == f"00-{expected_tid}-{expected_sid}-{expected_flags}"

            # Verify case-insensitive extraction on Service B side
            extracted_ctx = extract_trace_context({"TRACEPARENT": outbound["traceparent"]})
            remote_span_ctx = trace.get_current_span(extracted_ctx).get_span_context()
            assert remote_span_ctx.is_valid
            assert f"{remote_span_ctx.trace_id:032x}" == expected_tid
            assert f"{remote_span_ctx.span_id:016x}" == expected_sid
            assert remote_span_ctx.trace_flags == span_ctx.trace_flags

            trace_url = build_cloud_trace_url("gemini-sprints26hyd-1328", expected_tid)
            assert trace_url == (
                "https://console.cloud.google.com/traces/list"
                f"?project=gemini-sprints26hyd-1328&tid={expected_tid}"
            )

        assert build_cloud_trace_url("", "a" * 32) == ""
        assert build_cloud_trace_url("gemini-sprints26hyd-1328", "   ") == ""
