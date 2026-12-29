"""Unit tests for the reproducible eval scorecard & institutional statutory UI/README copy."""

from __future__ import annotations

from decimal import Decimal
import importlib.util
from pathlib import Path
import re
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
SCORECARD_SCRIPT = REPO_ROOT / "scripts" / "generate_eval_scorecard.py"
BENCHMARK_REPORT = REPO_ROOT / "docs" / "EVAL_BENCHMARK_REPORT.md"
README_PATH = REPO_ROOT / "README.md"
INSTITUTIONAL_HEADER_PATH = REPO_ROOT / "frontend" / "src" / "components" / "InstitutionalHeader.tsx"


def _load_scorecard_module():
    spec = importlib.util.spec_from_file_location("generate_eval_scorecard", SCORECARD_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["generate_eval_scorecard"] = module
    spec.loader.exec_module(module)
    return module


def test_eval_scorecard_conformance_and_cryptographic_sha256_proofs() -> None:
    """Verify `scripts/generate_eval_scorecard.py --check` and `EVAL_BENCHMARK_REPORT.md`."""
    assert SCORECARD_SCRIPT.is_file(), f"Missing {SCORECARD_SCRIPT}"
    assert BENCHMARK_REPORT.is_file(), f"Missing {BENCHMARK_REPORT}"

    scorecard_mod = _load_scorecard_module()
    summary = scorecard_mod.evaluate_all()

    assert summary.total_cases >= 18
    assert summary.recall >= Decimal("0.90")
    assert summary.precision >= Decimal("0.95")
    assert summary.f1_score >= Decimal("0.92")
    assert summary.actual_direct_blocks == summary.expected_direct_blocks == 2
    assert summary.actual_pdf_sanitized == summary.expected_pdf_sanitized == 2
    assert len(summary.showcase_proof_rows) == 11
    assert len(summary.benchmark_proof_rows) == 11
    assert summary.all_showcase_proofs_valid is True
    assert summary.all_benchmark_proofs_valid is True
    assert summary.passed_all_gates is True

    cli_proc = subprocess.run(
        [sys.executable, str(SCORECARD_SCRIPT), "--check"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert cli_proc.returncode == 0, f"--check failed:\n{cli_proc.stdout}\n{cli_proc.stderr}"
    assert "Passed=True" in cli_proc.stdout

    report_md = BENCHMARK_REPORT.read_text(encoding="utf-8")
    for required_issuer in (
        "HP Inc.",
        "CIK 0000047217",
        "Infosys Limited",
        "CIN L85110KA1981PLC013115",
        "Fractal Analytics Limited",
        "CIN U72900MH2000PLC125369",
        "Lattice Semiconductor Corporation",
        "Dixon Technologies (India) Limited",
        "Ather Energy Limited",
    ):
        assert required_issuer in report_md, f"Missing {required_issuer!r} in {BENCHMARK_REPORT}"

    assert not re.search(r"\b(?:mock|toy|demo)\b", report_md, flags=re.IGNORECASE)


def test_readme_uses_reachable_production_terminal_url() -> None:
    """Ensure README.md points Live Production Terminal to gemini-sprints26hyd-1328.web.app."""
    assert README_PATH.is_file(), f"Missing {README_PATH}"
    readme_text = README_PATH.read_text(encoding="utf-8")

    assert "https://gemini-sprints26hyd-1328.web.app" in readme_text
    assert "https://margincall.web.app" not in readme_text
    assert "docs/EVAL_BENCHMARK_REPORT.md" in readme_text


def test_institutional_header_has_zero_sample_or_demo_copy() -> None:
    """Verify InstitutionalHeader.tsx exposes live SEC EDGAR feed and zero sample/demo copy."""
    assert INSTITUTIONAL_HEADER_PATH.is_file(), f"Missing {INSTITUTIONAL_HEADER_PATH}"
    header_src = INSTITUTIONAL_HEADER_PATH.read_text(encoding="utf-8")

    assert "Optional for sample run" not in header_src
    assert "sample " not in header_src.lower()
    assert not re.search(r"\b(?:demo|mock|toy)\b", header_src, flags=re.IGNORECASE)
    assert 'data-testid="sec-edgar-feed-panel"' in header_src
    assert 'data-testid="sec-edgar-fetch-btn"' in header_src
