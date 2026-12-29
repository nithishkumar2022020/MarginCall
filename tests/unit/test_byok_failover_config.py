"""Unit tests for opt-in BYOK API-key failover mode and showcase seed snapshot integrity."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from orchestrator.config import Settings, configure_genai_environment, get_settings
from orchestrator.storage_and_cache import build_media_part
from vericall_shared.hashing import verify_proof_hash
from vericall_shared.schemas import AuditReport

HARNESS_ROOT = Path(__file__).resolve().parents[2]
_TEST_BYOK_TOKEN = "byok_dummy_00000000"


def _clean_genai_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for env_key in (
        "GOOGLE_GENAI_USE_ENTERPRISE",
        "GOOGLE_GENAI_USE_VERTEXAI",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "GOOGLE_CLOUD_PROJECT",
        "GOOGLE_CLOUD_LOCATION",
    ):
        monkeypatch.delenv(env_key, raising=False)
    get_settings.cache_clear()


def test_default_enterprise_settings_and_gcs_uri_media_part_preserved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Default Settings() without GEMINI_API_KEY keeps 100% existing Enterprise Vertex behavior."""
    _clean_genai_env(monkeypatch)
    cfg = Settings()

    assert cfg.GEMINI_API_KEY == ""
    assert cfg.GOOGLE_GENAI_USE_ENTERPRISE is True
    assert cfg.effective_use_enterprise is True

    configured = configure_genai_environment(cfg)
    assert configured.effective_use_enterprise is True
    assert os.environ.get("GOOGLE_GENAI_USE_ENTERPRISE") == "true"
    assert os.environ.get("GOOGLE_CLOUD_PROJECT") == "gemini-sprints26hyd-1328"
    assert os.environ.get("GOOGLE_CLOUD_LOCATION") == "global"
    assert "GEMINI_API_KEY" not in os.environ

    # Backward-compatible signature (both with and without explicit settings=cfg)
    part_default = build_media_part(
        gcs_uri="gs://b/f.pdf",
        raw_bytes=b"%PDF-1.4",
        mime_type="application/pdf",
    )
    assert part_default.file_data is not None
    assert part_default.file_data.file_uri == "gs://b/f.pdf"
    assert part_default.inline_data is None


def test_byok_api_key_mode_switches_to_ai_studio_and_prefers_inline_bytes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """BYOK GEMINI_API_KEY auto-disables Enterprise mode and avoids gs:// URIs in build_media_part."""
    _clean_genai_env(monkeypatch)
    cfg = Settings(GEMINI_API_KEY=_TEST_BYOK_TOKEN)

    assert cfg.GOOGLE_GENAI_USE_ENTERPRISE is False
    assert cfg.effective_use_enterprise is False

    configured = configure_genai_environment(cfg)
    assert configured.GOOGLE_GENAI_USE_ENTERPRISE is False
    assert os.environ.get("GOOGLE_GENAI_USE_ENTERPRISE") == "false"
    assert os.environ.get("GOOGLE_GENAI_USE_VERTEXAI") == "false"
    assert os.environ.get("GEMINI_API_KEY") == _TEST_BYOK_TOKEN

    # 1. raw_bytes preferred over gs:// URI in AI Studio BYOK mode
    inline_part = build_media_part(
        gcs_uri="gs://b/f.pdf",
        raw_bytes=b"%PDF-1.4",
        mime_type="application/pdf",
        settings=cfg,
    )
    assert inline_part.inline_data is not None
    assert inline_part.inline_data.data == b"%PDF-1.4"
    assert inline_part.inline_data.mime_type == "application/pdf"
    assert inline_part.file_data is None

    # 2. local_path preferred over gs:// URI when raw_bytes is None
    local_pdf = tmp_path / "local_filing.pdf"
    local_pdf.write_bytes(b"%PDF-1.7-local")
    local_part = build_media_part(
        gcs_uri="gs://b/f.pdf",
        raw_bytes=None,
        local_path=local_pdf,
        mime_type="application/pdf",
        settings=cfg,
    )
    assert local_part.inline_data is not None
    assert local_part.inline_data.data == b"%PDF-1.7-local"
    assert local_part.file_data is None

    # 3. Falls back to gcs_uri only when neither raw_bytes nor existing local_path is supplied
    fallback_uri_part = build_media_part(
        gcs_uri="gs://b/f.pdf",
        raw_bytes=None,
        local_path=tmp_path / "missing.pdf",
        mime_type="application/pdf",
        settings=cfg,
    )
    assert fallback_uri_part.file_data is not None
    assert fallback_uri_part.file_data.file_uri == "gs://b/f.pdf"


def test_explicit_enterprise_override_honored_even_with_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Explicit GOOGLE_GENAI_USE_ENTERPRISE=True (or =false) overrides GEMINI_API_KEY auto-detection."""
    _clean_genai_env(monkeypatch)
    explicit_true = Settings(
        GEMINI_API_KEY=_TEST_BYOK_TOKEN,
        GOOGLE_GENAI_USE_ENTERPRISE=True,
    )
    assert explicit_true.GOOGLE_GENAI_USE_ENTERPRISE is True
    assert explicit_true.effective_use_enterprise is True

    ent_part = build_media_part(
        gcs_uri="gs://b/f.pdf",
        raw_bytes=b"%PDF-1.4",
        mime_type="application/pdf",
        settings=explicit_true,
    )
    assert ent_part.file_data is not None
    assert ent_part.file_data.file_uri == "gs://b/f.pdf"

    # Env GOOGLE_API_KEY without explicit GOOGLE_GENAI_USE_ENTERPRISE -> BYOK False
    _clean_genai_env(monkeypatch)
    monkeypatch.setenv("GOOGLE_API_KEY", _TEST_BYOK_TOKEN)
    env_byok = Settings()
    assert env_byok.GOOGLE_GENAI_USE_ENTERPRISE is False
    assert env_byok.effective_use_enterprise is False

    # Env GOOGLE_GENAI_USE_ENTERPRISE=true with GOOGLE_API_KEY -> honors True
    monkeypatch.setenv("GOOGLE_GENAI_USE_ENTERPRISE", "true")
    env_forced_ent = Settings()
    assert env_forced_ent.GOOGLE_GENAI_USE_ENTERPRISE is True
    assert env_forced_ent.effective_use_enterprise is True


def test_showcase_seed_snapshot_validates_all_three_audit_reports_and_sha256_proofs() -> None:
    """Verify datasets/showcase_seed_snapshot.json loads all 3 showcases with valid SHA-256 digests."""
    snapshot_path = HARNESS_ROOT / "datasets" / "showcase_seed_snapshot.json"
    assert snapshot_path.is_file(), f"Missing showcase snapshot at {snapshot_path}"

    raw_payload = json.loads(snapshot_path.read_text(encoding="utf-8"))
    raw_items = (
        raw_payload["audits"]
        if isinstance(raw_payload, dict) and "audits" in raw_payload
        else raw_payload
    )
    assert isinstance(raw_items, list) and len(raw_items) == 3

    reports = [AuditReport.model_validate(item) for item in raw_items]
    assert {r.audit_id for r in reports} == {
        "showcase_us_10q",
        "showcase_sebi_lodr",
        "showcase_ipo_drhp",
    }

    total_verified_cards = 0
    for report in reports:
        assert report.is_showcase is True
        assert len(report.discrepancy_cards) >= 1
        for card in report.discrepancy_cards:
            vm = card.verified_math
            assert verify_proof_hash(
                vm.pair_id,
                vm.python_code_executed,
                vm.sandbox_stdout,
                vm.sha256_proof_hash,
            ), f"Invalid SHA-256 proof digest on {report.audit_id}/{card.card_id}"
            total_verified_cards += 1

    assert total_verified_cards >= 9
