"""Shared pytest configuration, sys.path wiring, and fixtures for VeriCall Gatekeeper."""

from __future__ import annotations

import os
from pathlib import Path
import sys
from typing import Iterator

import pytest

HARNESS_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_IDE_APP_ROOT = Path("/Users/nithishkumarreddy/Documents/VeriCall")


def resolve_app_root() -> Path:
    """Resolve target VeriCall application root (`VERICALL_APP_ROOT`, self-contained repo root, or local IDE tree)."""
    explicit = os.environ.get("VERICALL_APP_ROOT", "").strip()
    if explicit:
        candidate = Path(explicit).expanduser().resolve()
        if candidate.exists():
            return candidate
    if (HARNESS_ROOT / "service_a_orchestrator").exists():
        return HARNESS_ROOT
    if os.environ.get("VERICALL_IGNORE_LOCAL_APP_ROOT", "").strip() not in {"1", "true", "yes"}:
        if (DEFAULT_IDE_APP_ROOT / "service_a_orchestrator").exists():
            return DEFAULT_IDE_APP_ROOT
    return HARNESS_ROOT


def _configure_sys_path_and_env() -> Path:
    app_root = resolve_app_root()
    os.environ.setdefault("VERICALL_APP_ROOT", str(app_root))

    harness_datasets = HARNESS_ROOT / "datasets"
    if harness_datasets.exists():
        os.environ.setdefault("VERICALL_DATASETS_DIR", str(harness_datasets))

    os.environ.setdefault("OTEL_INSTRUMENTATION_A2A_SDK_ENABLED", "false")

    candidate_paths: list[Path] = [
        HARNESS_ROOT,
        app_root / "shared",
        HARNESS_ROOT / "shared",
        app_root / "service_b_verifier",
        HARNESS_ROOT / "service_b_verifier",
        app_root / "service_a_orchestrator",
        HARNESS_ROOT / "service_a_orchestrator",
    ]
    for path in reversed(candidate_paths):
        if path.exists():
            path_str = str(path)
            if path_str in sys.path:
                sys.path.remove(path_str)
            sys.path.insert(0, path_str)

    return app_root


ACTIVE_APP_ROOT = _configure_sys_path_and_env()


def pytest_configure(config: pytest.Config) -> None:
    """Register canonical VeriCall Gatekeeper markers."""
    config.addinivalue_line(
        "markers",
        "live_gcp: live Google Cloud / Gemini Enterprise / Cloud Run / BigQuery / Model Armor probes",
    )
    config.addinivalue_line(
        "markers",
        "e2e_ui: headless Chromium Playwright E2E verification against the Editorial Sheet UI",
    )
    config.addinivalue_line(
        "markers",
        "adversarial_red: adversarial contract probes surfacing product gaps",
    )


@pytest.fixture(scope="session")
def harness_root() -> Path:
    """Return the CLI Gatekeeper worktree root."""
    return HARNESS_ROOT


@pytest.fixture(scope="session")
def app_root() -> Path:
    """Return the resolved VeriCall application root under test."""
    return resolve_app_root()


@pytest.fixture(scope="session")
def datasets_root() -> Path:
    """Return the canonical golden datasets directory."""
    harness_ds = HARNESS_ROOT / "datasets"
    if harness_ds.exists():
        return harness_ds
    return resolve_app_root() / "datasets"


@pytest.fixture(scope="session")
def dataset_root(datasets_root: Path) -> Path:
    """Alias fixture for `datasets_root`."""
    return datasets_root


@pytest.fixture()
def adk_eval_mode(monkeypatch: pytest.MonkeyPatch) -> Iterator[bool]:
    """Enable deterministic ADK evaluation & in-memory persistence mode for a test."""
    monkeypatch.setenv("ADK_EVAL_MODE", "true")
    monkeypatch.setenv("VERICALL_USE_MEMORY_STORE", "true")
    monkeypatch.setenv("VERICALL_SKIP_GCS_UPLOAD", "true")
    try:
        from orchestrator.config import get_settings

        get_settings.cache_clear()
    except Exception:
        pass
    yield True
    try:
        from orchestrator.config import get_settings

        get_settings.cache_clear()
    except Exception:
        pass
