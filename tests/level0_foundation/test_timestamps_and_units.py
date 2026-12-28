"""Level 0 Adversarial Gatekeeper tests for [MM:SS]/[HH:MM:SS] timestamps and INR unit parity."""

from __future__ import annotations

import importlib
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest
import vericall_shared
from pydantic import ValidationError
from vericall_shared.schemas import AudioClaim


def _base_audio_claim_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "claim_id": "claim_ts_01",
        "speaker_role": "CFO",
        "verbatim_quote": "Operating margin expanded 40 bps sequentially.",
        "timestamp_mm_ss": "02:14",
        "audio_timestamp_sec": 134.0,
        "audio_end_sec": 141.5,
        "vocal_hedging_score": 0.72,
        "acoustic_markers": ["hesitation_cluster"],
        "metric_target": "Operating Margin",
        "claimed_value_raw": "+40 bps",
        "comparison_basis": "QoQ",
    }
    payload.update(overrides)
    return payload


def _resolve_timestamp_parser() -> Callable[[str], float]:
    """Locate canonical timestamp parser in vericall_shared (surfaces crisp Red gap if absent)."""
    candidate_modules = ["vericall_shared", "vericall_shared.schemas", "vericall_shared.timestamps"]
    candidate_names = ("parse_timestamp_to_seconds", "parse_timestamp_mm_ss", "parse_timestamp")

    for mod_name in candidate_modules:
        try:
            mod = importlib.import_module(mod_name)
        except ImportError:
            continue
        for fn_name in candidate_names:
            fn = getattr(mod, fn_name, None)
            if callable(fn):
                return fn  # type: ignore[return-value]

    pytest.fail(
        "Adversarial Red Contract Gap: vericall_shared does not expose "
        "`parse_timestamp_to_seconds(ts: str) -> float` (checked vericall_shared, "
        "vericall_shared.schemas, vericall_shared.timestamps). Expected deterministic "
        "MM:SS and HH:MM:SS parsing with strict <60 second/minute bounds rejection."
    )
    raise AssertionError("unreachable")


def _resolve_inr_normalizer() -> Callable[[Decimal | str | int, str], Decimal]:
    """Locate canonical INR Lakhs->Crores normalizer in vericall_shared."""
    candidate_modules = ["vericall_shared", "vericall_shared.units", "vericall_shared.schemas"]
    candidate_names = (
        "normalize_inr_to_crores",
        "convert_inr_to_crores",
        "normalize_unit_to_crores",
    )

    for mod_name in candidate_modules:
        try:
            mod = importlib.import_module(mod_name)
        except ImportError:
            continue
        for fn_name in candidate_names:
            fn = getattr(mod, fn_name, None)
            if callable(fn):
                return fn  # type: ignore[return-value]

    pytest.fail(
        "Adversarial Red Contract Gap: vericall_shared does not expose "
        "`normalize_inr_to_crores(value: Decimal | str | int, unit: str) -> Decimal` "
        "(checked vericall_shared, vericall_shared.units, vericall_shared.schemas). "
        "Expected exact Decimal conversion (`38,240 Lakhs` -> `Decimal('382.40')` Crores) "
        "and ValueError on unsupported/invalid units."
    )
    raise AssertionError("unreachable")


class TestTimestampContract:
    """Verify [MM:SS] and [HH:MM:SS] parsing and strict bounds enforcement."""

    @pytest.mark.parametrize(
        ("ts_str", "expected_sec"),
        [
            ("00:00", 0.0),
            ("00:59", 59.0),
            ("02:14", 134.0),
            ("59:59", 3599.0),
            ("01:02:05", 3725.0),
            ("02:00:00", 7200.0),
        ],
    )
    def test_audio_claim_accepts_valid_mm_ss_and_hh_mm_ss(
        self,
        ts_str: str,
        expected_sec: float,
    ) -> None:
        claim = AudioClaim.model_validate(
            _base_audio_claim_payload(
                timestamp_mm_ss=ts_str,
                audio_timestamp_sec=expected_sec,
                audio_end_sec=expected_sec + 6.0,
            )
        )
        assert claim.timestamp_mm_ss.strip("[]") == ts_str
        assert claim.audio_timestamp_sec == pytest.approx(expected_sec)

    def test_vericall_shared_timestamp_parser_converts_and_enforces_bounds(self) -> None:
        parser = _resolve_timestamp_parser()

        assert parser("02:14") == pytest.approx(134.0)
        assert parser("[02:14]") == pytest.approx(134.0)
        assert parser("01:02:05") == pytest.approx(3725.0)
        assert parser("[01:02:05]") == pytest.approx(3725.0)
        assert parser("00:00") == pytest.approx(0.0)

        for bad_ts in (
            "02:60",
            "02:75",
            "01:60:00",
            "01:65:00",
            "01:02:60",
            "-02:14",
            "02:-05",
            "",
            "   ",
            "134",
            "invalid",
        ):
            with pytest.raises(ValueError, match=r".+"):
                parser(bad_ts)

    @pytest.mark.parametrize(
        "invalid_timestamp",
        [
            "02:60",
            "02:75",
            "00:99",
            "01:60:00",
            "01:65:00",
            "01:02:60",
            "-02:14",
            "02:-10",
            "-01:02:05",
            "",
            "   ",
            "not-a-timestamp",
            "1:2:3:4",
        ],
    )
    def test_audio_claim_rejects_out_of_bounds_or_malformed_timestamps(
        self,
        invalid_timestamp: str,
    ) -> None:
        """AudioClaim MUST reject seconds >= 60, HH:MM:SS minutes >= 60, and negative timestamps."""
        with pytest.raises(ValidationError):
            AudioClaim.model_validate(_base_audio_claim_payload(timestamp_mm_ss=invalid_timestamp))

    def test_audio_claim_rejects_negative_or_inverted_audio_window(self) -> None:
        """AudioClaim MUST reject negative start/end seconds or audio_end_sec < audio_timestamp_sec."""
        with pytest.raises(ValidationError):
            AudioClaim.model_validate(
                _base_audio_claim_payload(
                    timestamp_mm_ss="00:10",
                    audio_timestamp_sec=-5.0,
                    audio_end_sec=10.0,
                )
            )

        with pytest.raises(ValidationError):
            AudioClaim.model_validate(
                _base_audio_claim_payload(
                    timestamp_mm_ss="02:14",
                    audio_timestamp_sec=134.0,
                    audio_end_sec=120.0,
                )
            )


class TestInrUnitNormalizationContract:
    """Verify Indian statutory SEBI Ind-AS Lakhs -> Crores Decimal normalization contract."""

    def test_shared_package_exports_loaded(self) -> None:
        assert hasattr(vericall_shared, "AudioClaim")

    def test_sebi_lakhs_to_crores_exact_decimal_parity(self) -> None:
        normalize_inr = _resolve_inr_normalizer()

        # Trap 3 canonical figure: 38,240 Lakhs == ₹382.40 Crores (1 Crore = 100 Lakhs)
        normalized = normalize_inr("38,240", "Lakhs")
        assert isinstance(normalized, Decimal)
        assert normalized == Decimal("382.40")

        assert normalize_inr(Decimal("38240.00"), "Lakhs") == Decimal("382.40")
        assert normalize_inr(100, "Lakhs") == Decimal("1.00")
        assert normalize_inr("12,345.67", "Lakhs") == Decimal("123.4567")

    @pytest.mark.parametrize(
        ("raw_val", "unit_variant", "expected_crores"),
        [
            ("38,240", "Lakhs", Decimal("382.40")),
            ("38,240.00", " ₹ in lakhs ", Decimal("382.40")),
            ("38240", "INR_LAKHS", Decimal("382.40")),
            ("38240", "lakhs", Decimal("382.40")),
            ("38240", "Rs. in Lakhs", Decimal("382.40")),
            ("382.40", "INR_CRORES", Decimal("382.40")),
            ("382.40", " ₹ in crores ", Decimal("382.40")),
            ("382.40", "Crores", Decimal("382.40")),
            ("382.40", "crores", Decimal("382.40")),
        ],
    )
    def test_inr_unit_case_and_whitespace_variants(
        self,
        raw_val: str,
        unit_variant: str,
        expected_crores: Decimal,
    ) -> None:
        normalize_inr = _resolve_inr_normalizer()
        result = normalize_inr(raw_val, unit_variant)
        assert isinstance(result, Decimal)
        assert result == expected_crores

    @pytest.mark.parametrize(
        "invalid_unit",
        [
            "",
            "   ",
            "USD_MILLIONS",
            "EUR_BILLIONS",
            "PERCENT",
            "BPS",
            "SHARES",
            "GALLONS",
            "UNKNOWN_UNIT",
        ],
    )
    def test_invalid_or_non_inr_unit_rejected(self, invalid_unit: str) -> None:
        normalize_inr = _resolve_inr_normalizer()
        with pytest.raises(ValueError, match=r".+"):
            normalize_inr("38240", invalid_unit)
