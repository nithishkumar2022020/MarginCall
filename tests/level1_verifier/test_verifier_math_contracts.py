"""Level 1 Gatekeeper tests for Service B deterministic Decimal math, SHA-256 sealing, and 422 guards."""

from __future__ import annotations

import importlib
import json
import os
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import pytest
from pydantic import ValidationError
from vericall_shared.hashing import compute_proof_hash, verify_proof_hash
from vericall_shared.schemas import (
    FilingMetric,
    MathVerificationBatchInput,
    MathVerificationPairInput,
    VerifiedMath,
    VerifiedMathBatch,
)

_TRUTHY = frozenset({"1", "true", "yes", "on"})


def _ensure_app_root_on_syspath() -> None:
    app_root = os.getenv("VERICALL_APP_ROOT", "").strip()
    if not app_root:
        return
    root = Path(app_root).resolve()
    for subdir in ("shared", "service_b_verifier", "service_a_orchestrator"):
        candidate = root / subdir
        if candidate.is_dir() and str(candidate) not in sys.path:
            sys.path.insert(0, str(candidate))


def _load_math_verifier_modules() -> tuple[ModuleType, ModuleType]:
    _ensure_app_root_on_syspath()
    try:
        agent_mod = importlib.import_module("math_verifier.agent")
        server_mod = importlib.import_module("math_verifier.server")
        return agent_mod, server_mod
    except ImportError:
        if os.getenv("STRICT_MONOREPO", "").strip().lower() in _TRUTHY:
            raise
        pytest.fail("IDE Builder package 'math_verifier' not yet committed to develop")
        raise AssertionError("unreachable")


def _quantize_pct(current: Decimal, prior: Decimal) -> Decimal:
    if prior == 0:
        return Decimal("0.00")
    return (((current - prior) / abs(prior)) * Decimal(100)).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )


def _quantize_margin_bps(current: Decimal, prior: Decimal) -> int:
    return int(((current - prior) * Decimal(100)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _quantize_growth_bps(pct_delta: Decimal) -> int:
    return int((pct_delta * Decimal(100)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


class _StubWorkflowContext:
    def __init__(self, state: dict[str, Any] | None = None) -> None:
        self.state: dict[str, Any] = state if state is not None else {}


class TestDeterministicDecimalForensicMathContracts:
    """Verify exact Decimal (ROUND_HALF_UP) contracts across all 4 statutory trap archetypes."""

    def test_gaap_vs_nongaap_margin_compression_bps_contracts(self) -> None:
        agent_mod, _ = _load_math_verifier_modules()

        # Case 1a: US 10-Q Trap 1 (-185 bps statutory GAAP compression vs +40 bps Non-GAAP spin)
        cur_185 = Decimal("17.40")
        prior_185 = Decimal("19.25")
        claimed_nongaap = Decimal("22.40")

        bps_185 = _quantize_margin_bps(cur_185, prior_185)
        pct_185 = _quantize_pct(cur_185, prior_185)
        bridge_bps = _quantize_margin_bps(claimed_nongaap, cur_185)

        assert bps_185 == -185
        assert pct_185 == Decimal("-9.61")
        assert bridge_bps == 500

        # Case 1b: YoY Operating Margin contraction (-180 bps: 16.40% vs 18.20%, claimed 24.50%)
        cur_180 = Decimal("16.40")
        prior_180 = Decimal("18.20")
        assert _quantize_margin_bps(cur_180, prior_180) == -180
        assert _quantize_pct(cur_180, prior_180) == Decimal("-9.89")
        assert _quantize_margin_bps(Decimal("24.50"), cur_180) == 810

        # Verify ROUND_HALF_UP tie-breaking (2.345 -> 2.35, NOT banker's ROUND_HALF_EVEN 2.34)
        tie_val = Decimal("2.345").quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        assert tie_val == Decimal("2.35")

        # Seal through Service B Stage 3 sealer and verify SHA-256 non-repudiation
        code = (
            "from decimal import Decimal, ROUND_HALF_UP\n"
            "bps = int(((Decimal('17.40') - Decimal('19.25')) * Decimal('100'))"
            ".quantize(Decimal('1'), rounding=ROUND_HALF_UP))\n"
            "print(bps)"
        )
        stdout = "-185"
        unsealed = VerifiedMathBatch(
            results=[
                VerifiedMath(
                    pair_id="pair_gaap_185",
                    claim_id="claim_gaap_185",
                    metric_id="metric_gaap_opm",
                    metric_name="US-GAAP Operating Margin",
                    computed_pct_delta=pct_185,
                    computed_bps_delta=bps_185,
                    forensic_ratios={"gaap_to_nongaap_bridge_bps": f"{bridge_bps} bps"},
                    discrepancy_detected=True,
                    materiality_summary="GAAP operating margin contracted -185 bps vs +40 bps Non-GAAP claim.",
                    python_code_executed=code,
                    sandbox_stdout=stdout,
                    sha256_proof_hash="0" * 64,
                )
            ]
        )
        events = list(agent_mod.seal_cryptographic_hashes(_StubWorkflowContext(), unsealed))
        sealed = events[-1].output
        assert isinstance(sealed, VerifiedMathBatch)
        assert sealed.results[0].computed_bps_delta == -185
        assert verify_proof_hash(
            "pair_gaap_185",
            code,
            stdout,
            sealed.results[0].sha256_proof_hash,
        )

    def test_inventory_vs_revenue_divergence_and_dio_jump_contract(self) -> None:
        _load_math_verifier_modules()

        # Trap 2: Finished-goods inventory +34.20% QoQ vs +6.10% revenue growth -> +28.10% spread
        inv_prior = Decimal("310.00")
        inv_cur = Decimal("416.02")
        rev_prior = Decimal("1000.00")
        rev_cur = Decimal("1061.00")

        inv_pct = _quantize_pct(inv_cur, inv_prior)
        rev_pct = _quantize_pct(rev_cur, rev_prior)
        spread_pct = (inv_pct - rev_pct).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        assert inv_pct == Decimal("34.20")
        assert rev_pct == Decimal("6.10")
        assert spread_pct == Decimal("28.10")
        assert _quantize_growth_bps(inv_pct) == 3420

        # DIO jump (+19.00 days on 91.25-day quarter): 54.00 days -> 73.00 days
        days_qtr = Decimal("91.25")
        cogs_prior = Decimal("523.8356")
        cogs_cur = Decimal("520.0250")
        dio_prior = ((inv_prior / cogs_prior) * days_qtr).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP,
        )
        dio_cur = ((inv_cur / cogs_cur) * days_qtr).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP,
        )
        dio_jump = (dio_cur - dio_prior).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        assert dio_prior == Decimal("54.00")
        assert dio_cur == Decimal("73.00")
        assert dio_jump == Decimal("19.00")
        assert dio_jump >= Decimal("3.00")

    def test_sebi_lakhs_vs_crores_ebitda_shortfall_contract(self) -> None:
        _load_math_verifier_modules()

        # Trap 3: Ind-AS table reports 38,240.00 Lakhs -> ₹382.40 Crores vs claimed ₹420.00 Crores
        reported_lakhs = Decimal("38240.00")
        statutory_crores = (reported_lakhs / Decimal(100)).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP,
        )
        claimed_crores = Decimal("420.00")

        shortfall_abs = (statutory_crores - claimed_crores).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP,
        )
        shortfall_pct = _quantize_pct(statutory_crores, claimed_crores)
        shortfall_bps = _quantize_growth_bps(shortfall_pct)

        assert statutory_crores == Decimal("382.40")
        assert shortfall_abs == Decimal("-37.60")
        assert shortfall_pct == Decimal("-8.95")
        assert shortfall_bps == -895

    def test_ipo_drhp_cfo_to_fcf_restatement_bridge_contract(self) -> None:
        _load_math_verifier_modules()

        # IPO DRHP Trap: Roadshow Adjusted FCF ₹48.50 Cr vs Restated CFO -₹18.40 Cr & CapEx ₹14.20 Cr
        restated_cfo = Decimal("-18.40")
        restated_capex = Decimal("14.20")
        statutory_fcf = (restated_cfo - restated_capex).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP,
        )
        roadshow_claimed_fcf = Decimal("48.50")
        restatement_bridge_gap = (statutory_fcf - roadshow_claimed_fcf).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP,
        )

        assert statutory_fcf == Decimal("-32.60")
        assert restatement_bridge_gap == Decimal("-81.10")
        assert statutory_fcf < Decimal(0) < roadshow_claimed_fcf


class TestSealCryptographicHashesAndRatioExtraction:
    """Verify Stage 3 deterministic hash sealing and stdout forensic_ratios recovery."""

    def test_seal_cryptographic_hashes_overwrites_forged_zero_and_tampered_hashes(self) -> None:
        agent_mod, _ = _load_math_verifier_modules()

        ground_truth_code = (
            "from decimal import Decimal\n"
            "print({'pair_sebi': {'forensic_ratios': {'shortfall_pct': '-8.95%'}}})"
        )
        ground_truth_stdout = json.dumps({"pair_sebi": {"forensic_ratios": {"shortfall_pct": "-8.95%"}}})
        ctx = _StubWorkflowContext(
            state={
                "sandbox_python_code": ground_truth_code,
                "sandbox_stdout": ground_truth_stdout,
            }
        )

        forged_batch = VerifiedMathBatch(
            results=[
                VerifiedMath(
                    pair_id="pair_sebi",
                    claim_id="claim_sebi",
                    metric_id="metric_sebi",
                    metric_name="Consolidated EBITDA",
                    computed_pct_delta=Decimal("-8.95"),
                    computed_bps_delta=-895,
                    forensic_ratios={},
                    discrepancy_detected=True,
                    materiality_summary="Shortfall of -8.95% after Lakhs-to-Crores normalization.",
                    python_code_executed="# fabricated stage-2 code",
                    sandbox_stdout="fabricated",
                    sha256_proof_hash="0" * 64,
                )
            ],
            verifier_service_identity="spoofed-identity",
        )

        events = list(agent_mod.seal_cryptographic_hashes(ctx, forged_batch))
        assert len(events) == 2

        msg_ev, out_ev = events
        sealed_batch = out_ev.output
        assert isinstance(sealed_batch, VerifiedMathBatch)
        assert sealed_batch.verifier_service_identity == "vericall-math-verifier"

        sealed_item = sealed_batch.results[0]
        assert sealed_item.python_code_executed == ground_truth_code
        assert sealed_item.sandbox_stdout == ground_truth_stdout
        assert sealed_item.forensic_ratios["shortfall_pct"] == "-8.95%"

        expected_digest = compute_proof_hash(
            "pair_sebi",
            ground_truth_code,
            ground_truth_stdout,
        )
        assert sealed_item.sha256_proof_hash != "0" * 64
        assert sealed_item.sha256_proof_hash == expected_digest

        # Ensure serialized message event carries the identical sealed digest
        assert msg_ev.content is not None
        wire_batch = VerifiedMathBatch.model_validate_json(msg_ev.content.parts[0].text)
        assert wire_batch.results[0].sha256_proof_hash == expected_digest

    def test_extract_forensic_ratios_from_stdout_across_wrapper_shapes(self) -> None:
        agent_mod, _ = _load_math_verifier_modules()
        extractor = agent_mod._extract_forensic_ratios_from_stdout

        # 1. Nested list under arbitrary wrapper key (`verified_pairs`)
        wrapped_stdout = """Sandbox summary header:
        {
          "verified_pairs": [
            {
              "pair_id": "pair_dio",
              "claim_id": "c_1",
              "forensic_ratios": {
                "DIO_days": "73.00",
                "inventory_revenue_spread": "+28.10%"
              }
            },
            {
              "pair_id": "pair_fcf",
              "FCF_conversion_pct": "-67.22%",
              "restatement_gap_cr": "-81.10"
            }
          ]
        }
        """
        dio_ratios = extractor(wrapped_stdout, "pair_dio")
        assert dio_ratios == {
            "DIO_days": "73.00",
            "inventory_revenue_spread": "+28.10%",
        }

        # 2. Flat fallback excluding reserved keys (`pair_id`, `claim_id`, etc.)
        fcf_ratios = extractor(wrapped_stdout, "pair_fcf")
        assert fcf_ratios == {
            "FCF_conversion_pct": "-67.22%",
            "restatement_gap_cr": "-81.10",
        }
        assert "pair_id" not in fcf_ratios

        # 3. Malformed / empty stdout returns empty dict cleanly
        assert extractor("", "pair_dio") == {}
        assert extractor("not json output at all", "pair_dio") == {}


class TestVerifyBatchInputValidationAndCitationGuards:
    """Verify POST /verify-batch rejects malformed payloads, missing fields, and page_number < 1."""

    @pytest.mark.asyncio
    async def test_verify_batch_rejects_malformed_and_missing_fields_with_422(self) -> None:
        _, server_mod = _load_math_verifier_modules()
        fastapi_app = server_mod.app

        invalid_payloads: list[Any] = [
            {},
            {"audit_id": "aud_missing_pairs"},
            {
                "audit_id": "aud_missing_values",
                "pairs": [{"pair_id": "p1", "claim_id": "c1"}],
            },
            {
                "audit_id": "aud_nan_decimal",
                "pairs": [
                    {
                        "pair_id": "p1",
                        "claim_id": "c1",
                        "metric_id": "m1",
                        "metric_name": "Operating Margin",
                        "executive_claim_text": "Expanded 40 bps",
                        "current_period_value": "NaN",
                        "prior_period_value": "19.25",
                        "unit": "%",
                    }
                ],
            },
            {
                "audit_id": "aud_bool_decimal",
                "pairs": [
                    {
                        "pair_id": "p1",
                        "claim_id": "c1",
                        "metric_id": "m1",
                        "metric_name": "Operating Margin",
                        "executive_claim_text": "Expanded 40 bps",
                        "current_period_value": True,
                        "prior_period_value": "19.25",
                        "unit": "%",
                    }
                ],
            },
        ]

        transport = httpx.ASGITransport(app=fastapi_app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://localhost:8081",
        ) as client:
            for bad_body in invalid_payloads:
                resp = await client.post("/verify-batch", json=bad_body)
                assert resp.status_code == 422, (
                    f"Expected 422 on malformed /verify-batch payload {bad_body!r}, "
                    f"got {resp.status_code}: {resp.text}"
                )

            raw_bad = await client.post(
                "/verify-batch",
                content=b"{broken-json",
                headers={"Content-Type": "application/json"},
            )
            assert raw_bad.status_code == 422

    @pytest.mark.asyncio
    async def test_invalid_page_number_below_one_rejected_in_schema_and_verify_batch(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _, server_mod = _load_math_verifier_modules()
        fastapi_app = server_mod.app

        async def _offline_stub_runner(
            _batch_in: MathVerificationBatchInput,
        ) -> VerifiedMathBatch:
            return VerifiedMathBatch(results=[])

        monkeypatch.setattr(
            server_mod,
            "run_math_verification_workflow",
            _offline_stub_runner,
        )

        # 1. FilingMetric strictly enforces 1-indexed statutory page citations (>= 1)
        for bad_page in (0, -1, -99):
            with pytest.raises(ValidationError):
                FilingMetric.model_validate(
                    {
                        "metric_id": "m_bad_page",
                        "metric_name": "Inventory",
                        "statement_or_table": "Balance Sheet",
                        "page_number": bad_page,
                        "current_period_value": "416.02",
                        "prior_period_value": "310.00",
                        "unit": "USD_MILLIONS",
                    }
                )

        # 2. POST /verify-batch must reject pairs carrying an invalid `page_number < 1` with 422
        valid_pair = MathVerificationPairInput(
            pair_id="p_page_check",
            claim_id="c_page_check",
            metric_id="m_page_check",
            metric_name="Operating Margin",
            executive_claim_text="Operating margin expanded 40 bps.",
            current_period_value=Decimal("17.40"),
            prior_period_value=Decimal("19.25"),
            unit="%",
        )
        batch_dict = MathVerificationBatchInput(
            audit_id="aud_page_0",
            pairs=[valid_pair],
        ).model_dump(mode="json")
        batch_dict["pairs"][0]["page_number"] = 0

        transport = httpx.ASGITransport(app=fastapi_app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://localhost:8081",
        ) as client:
            resp = await client.post("/verify-batch", json=batch_dict)
            assert resp.status_code == 422, (
                "Adversarial Red Contract Gap: POST /verify-batch accepted `page_number: 0` "
                f"(HTTP {resp.status_code}) instead of rejecting uncited/0-indexed page_number < 1 "
                "with HTTP 422."
            )
