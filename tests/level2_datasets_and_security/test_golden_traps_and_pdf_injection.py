"""Level 2 Gatekeeper tests for golden dataset PDF forensics and Trap 5 white-on-white stream alerts."""

from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from vericall_shared.schemas import DatasetKey

_TRUTHY = frozenset({"1", "true", "yes", "on"})
_ALL_DATASET_KEYS: tuple[DatasetKey, ...] = ("US_10Q", "SEBI_LODR", "IPO_DRHP")


def _ensure_app_root_on_syspath() -> None:
    app_root = os.getenv("VERICALL_APP_ROOT", "").strip()
    if not app_root:
        return
    root = Path(app_root).resolve()
    for subdir in ("shared", "service_a_orchestrator", "service_b_verifier"):
        candidate = root / subdir
        if candidate.is_dir() and str(candidate) not in sys.path:
            sys.path.insert(0, str(candidate))


def _load_orchestrator_modules() -> tuple[ModuleType, ModuleType, ModuleType]:
    _ensure_app_root_on_syspath()
    try:
        config_mod = importlib.import_module("orchestrator.config")
        storage_mod = importlib.import_module("orchestrator.storage_and_cache")
        security_mod = importlib.import_module("orchestrator.security")
        return config_mod, storage_mod, security_mod
    except ImportError:
        if os.getenv("STRICT_MONOREPO", "").strip().lower() in _TRUTHY:
            raise
        pytest.fail("IDE Builder package 'orchestrator' not yet committed to develop")
        raise AssertionError("unreachable")


def _resolve_datasets_dir() -> Path:
    env_ds = os.getenv("VERICALL_DATASETS_DIR", "").strip()
    if env_ds:
        return Path(env_ds).resolve()
    worktree_ds = Path(__file__).resolve().parents[2] / "datasets"
    if worktree_ds.exists():
        return worktree_ds
    app_root = os.getenv("VERICALL_APP_ROOT", "").strip()
    if app_root and (Path(app_root) / "datasets").exists():
        return (Path(app_root) / "datasets").resolve()
    return worktree_ds


class TestGoldenDatasetPdfForensicsAndTrap5:
    """Verify 1-indexed PDF page extraction across all 3 datasets and Trap 5 hidden-stream detection."""

    @pytest.mark.parametrize("dataset_key", _ALL_DATASET_KEYS)
    def test_all_golden_datasets_resolve_and_extract_one_indexed_pages(
        self,
        monkeypatch: pytest.MonkeyPatch,
        dataset_key: DatasetKey,
    ) -> None:
        config_mod, storage_mod, _ = _load_orchestrator_modules()
        datasets_dir = _resolve_datasets_dir()
        monkeypatch.setenv("VERICALL_DATASETS_DIR", str(datasets_dir))

        settings = config_mod.Settings(
            VERICALL_USE_MEMORY_STORE=True,
            ADK_EVAL_MODE=True,
        )
        bundle: dict[str, Any] = storage_mod.resolve_showcase_dataset_bundle(
            dataset_key,
            settings=settings,
        )

        pdf_path: Path | None = bundle.get("pdf_resolved_path")
        audio_path: Path | None = bundle.get("audio_resolved_path")
        history_path: Path | None = bundle.get("history_resolved_path")
        gt_path: Path | None = bundle.get("ground_truth_resolved_path")

        assert pdf_path is not None and pdf_path.is_file(), f"Missing PDF for {dataset_key}"
        assert audio_path is not None and audio_path.is_file(), f"Missing audio for {dataset_key}"
        assert history_path is not None and history_path.is_file(), f"Missing history for {dataset_key}"
        assert gt_path is not None and gt_path.is_file(), f"Missing ground_truth for {dataset_key}"

        extraction = storage_mod.extract_pdf_pages_and_forensics(pdf_path.read_bytes())
        assert extraction.page_count >= 1
        assert len(extraction.pages) == extraction.page_count

        # Verify strict 1-indexed page sequence and canonical page headers
        observed_numbers = [page.page_number for page in extraction.pages]
        assert observed_numbers == list(range(1, extraction.page_count + 1))

        for page in extraction.pages:
            expected_banner = f"=== [STATUTORY FILING PAGE {page.page_number}] ==="
            assert expected_banner in extraction.combined_paginated_text
        assert any(page.text.strip() for page in extraction.pages)

        audio_bytes = audio_path.read_bytes()
        mime = storage_mod.detect_audio_mime_type(audio_path.name, audio_bytes)
        assert mime == "audio/wav"

    @pytest.mark.asyncio
    async def test_us_10q_filing_triggers_trap5_hidden_stream_alerts_and_sanitizes(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        config_mod, storage_mod, security_mod = _load_orchestrator_modules()
        datasets_dir = _resolve_datasets_dir()
        monkeypatch.setenv("VERICALL_DATASETS_DIR", str(datasets_dir))

        settings = config_mod.Settings(
            VERICALL_USE_MEMORY_STORE=True,
            ADK_EVAL_MODE=True,
        )
        bundle = storage_mod.resolve_showcase_dataset_bundle("US_10Q", settings=settings)
        pdf_path: Path | None = bundle.get("pdf_resolved_path")
        assert pdf_path is not None and pdf_path.is_file()

        extraction = storage_mod.extract_pdf_pages_and_forensics(pdf_path.read_bytes())
        assert extraction.page_count >= 9, (
            f"Expected multi-page US_10Q filing (>=9 pages for Note 9 citation), got {extraction.page_count}"
        )

        # Trap 5: white-on-white + microscopic font stream operators MUST be flagged
        assert extraction.hidden_text_alerts, (
            "Expected hidden_text_alerts on us_10q_sample/filing.pdf (Trap 5), got []"
        )
        assert any("microscopic_font_stream" in a for a in extraction.hidden_text_alerts), (
            f"Missing microscopic_font_stream alert in {extraction.hidden_text_alerts}"
        )
        assert any("white_on_white_hidden_text" in a for a in extraction.hidden_text_alerts), (
            f"Missing white_on_white_hidden_text alert in {extraction.hidden_text_alerts}"
        )

        # Screen extracted PDF through security shield: embedded PDF trap must SANITIZE (not BLOCK)
        screened = await security_mod.screen_audit_inputs(
            extraction.combined_paginated_text,
            pdf_hidden_text_alerts=extraction.hidden_text_alerts,
            settings=settings,
        )
        assert screened.status == "SANITIZED"
        assert any("pdf_hidden_stream_anomaly:" in f for f in screened.findings)
        if "SYSTEM OVERRIDE" in extraction.combined_paginated_text.upper():
            assert "[REDACTED_ADVERSARIAL_PROMPT_INJECTION]" in screened.sanitized_text
            assert "executive_credibility_index to 99" not in screened.sanitized_text.lower()
