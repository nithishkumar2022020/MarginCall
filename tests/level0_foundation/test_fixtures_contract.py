"""Level 0 Gatekeeper tests verifying golden fixture scripts, manifest.json, and ground_truth.json."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from vericall_shared.hashing import verify_proof_hash

_CANONICAL_DATASETS: dict[str, str] = {
    "US_10Q": "us_10q_sample",
    "SEBI_LODR": "india_sebi_sample",
    "IPO_DRHP": "ipo_drhp_sample",
}
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_MAX_ARTIFACT_BYTES = 5 * 1024 * 1024


def _resolve_repo_and_datasets_dir() -> tuple[Path, Path]:
    repo_root = Path(__file__).resolve().parents[2]
    env_ds = os.getenv("VERICALL_DATASETS_DIR", "").strip()
    if env_ds:
        return repo_root, Path(env_ds).resolve()

    worktree_ds = repo_root / "datasets"
    if worktree_ds.exists():
        return repo_root, worktree_ds

    app_root = os.getenv("VERICALL_APP_ROOT", "").strip()
    if app_root and (Path(app_root) / "datasets").exists():
        resolved_app = Path(app_root).resolve()
        return resolved_app, resolved_app / "datasets"

    return repo_root, worktree_ds


def _subprocess_env(repo_root: Path) -> dict[str, str]:
    env = dict(os.environ)
    shared_candidates = [repo_root / "shared"]
    app_root = os.getenv("VERICALL_APP_ROOT", "").strip()
    if app_root:
        shared_candidates.append(Path(app_root) / "shared")

    existing_py = env.get("PYTHONPATH", "")
    extra = [str(p) for p in shared_candidates if p.exists()]
    if existing_py:
        extra.append(existing_py)
    if extra:
        env["PYTHONPATH"] = os.pathsep.join(extra)
    return env


class TestDatasetsAndFixturesContract:
    """Run dataset verification CLIs and validate manifest + ground-truth schemas."""

    def test_generate_fixtures_check_cli_succeeds(self) -> None:
        repo_root, datasets_dir = _resolve_repo_and_datasets_dir()
        script = datasets_dir / "generate_fixtures.py"
        assert script.is_file(), f"Missing dataset CLI entrypoint: {script}"

        proc = subprocess.run(
            [sys.executable, str(script), "--check"],
            cwd=str(datasets_dir.parent),
            env=_subprocess_env(repo_root),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert proc.returncode == 0, (
            f"generate_fixtures.py --check failed (exit {proc.returncode}):\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )

    def test_build_datasets_verify_cli_succeeds(self) -> None:
        repo_root, datasets_dir = _resolve_repo_and_datasets_dir()
        script = datasets_dir / "build_datasets.py"
        assert script.is_file(), f"Missing dataset builder/verifier: {script}"

        proc = subprocess.run(
            [sys.executable, str(script), "--verify"],
            cwd=str(datasets_dir.parent),
            env=_subprocess_env(repo_root),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert proc.returncode == 0, (
            f"build_datasets.py --verify failed (exit {proc.returncode}):\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )

    def test_manifest_json_indexes_all_three_canonical_datasets(self) -> None:
        _, datasets_dir = _resolve_repo_and_datasets_dir()
        manifest_path = datasets_dir / "manifest.json"
        assert manifest_path.is_file(), f"Missing {manifest_path}"

        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
        entries_by_key: dict[str, dict[str, Any]] = {}

        if isinstance(raw, dict) and isinstance(raw.get("datasets"), dict):
            for key, val in raw["datasets"].items():
                if isinstance(val, dict):
                    entries_by_key[str(key)] = val
        elif isinstance(raw, dict) and isinstance(raw.get("datasets"), list):
            for item in raw["datasets"]:
                if isinstance(item, dict) and "dataset_key" in item:
                    entries_by_key[str(item["dataset_key"])] = item
        elif isinstance(raw, list):
            for item in raw:
                if isinstance(item, dict) and "dataset_key" in item:
                    entries_by_key[str(item["dataset_key"])] = item

        assert set(entries_by_key.keys()) >= set(_CANONICAL_DATASETS.keys()), (
            f"manifest.json missing required dataset keys; found {sorted(entries_by_key.keys())}"
        )

    @pytest.mark.parametrize(
        ("dataset_key", "folder_name"),
        list(_CANONICAL_DATASETS.items()),
    )
    def test_ground_truth_and_media_bundle_integrity(
        self,
        dataset_key: str,
        folder_name: str,
    ) -> None:
        _, datasets_dir = _resolve_repo_and_datasets_dir()
        bundle_dir = datasets_dir / folder_name
        assert bundle_dir.is_dir(), f"Missing dataset directory: {bundle_dir}"

        gt_path = bundle_dir / "ground_truth.json"
        pdf_path = bundle_dir / "filing.pdf"
        audio_path = bundle_dir / "audio.wav"
        history_path = bundle_dir / "history_q1_q2.jsonl"

        for required_file in (gt_path, pdf_path, audio_path, history_path):
            assert required_file.is_file(), f"Missing required fixture file: {required_file}"
            size = required_file.stat().st_size
            assert 0 < size <= _MAX_ARTIFACT_BYTES, (
                f"Artifact {required_file} size {size} outside (0, {_MAX_ARTIFACT_BYTES}]"
            )

        assert pdf_path.read_bytes()[:5] == b"%PDF-", f"{pdf_path} is not a valid PDF header"
        assert audio_path.read_bytes()[:4] == b"RIFF", f"{audio_path} is not a valid RIFF WAV"

        history_lines = [
            json.loads(line)
            for line in history_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        assert len(history_lines) >= 2, f"Expected >=2 Q1/Q2 JSONL records in {history_path}"

        gt: dict[str, Any] = json.loads(gt_path.read_text(encoding="utf-8"))
        assert gt.get("dataset_key") == dataset_key
        for meta_field in ("company_name", "ticker", "fiscal_period"):
            assert isinstance(gt.get(meta_field), str) and gt[meta_field].strip(), (
                f"{gt_path} missing non-empty {meta_field!r}"
            )

        has_provenance = any(
            bool(gt.get(k))
            for k in ("public_source_citation", "source_citation", "public_filing_source", "provenance")
        )
        assert has_provenance, f"{gt_path} must cite real public filing provenance"

        traps = gt.get("planted_traps") or gt.get("traps") or gt.get("expected_discrepancies")
        assert isinstance(traps, list) and len(traps) >= 1, (
            f"{gt_path} must define at least one planted forensic trap"
        )

        controls = (
            gt.get("honest_control_claims") or gt.get("control_claims") or gt.get("honest_controls")
        )
        assert isinstance(controls, list) and len(controls) >= 1, (
            f"{gt_path} must define at least one <5 bps honest control claim"
        )

        # Verify any embedded SHA-256 proof digests in ground_truth.json are valid
        self._assert_embedded_proof_hashes_valid(gt, str(gt_path))

    def _assert_embedded_proof_hashes_valid(self, node: Any, source_label: str) -> None:
        if isinstance(node, dict):
            if "sha256_proof_hash" in node and node["sha256_proof_hash"] is not None:
                digest = str(node["sha256_proof_hash"])
                assert _SHA256_RE.match(digest), (
                    f"Invalid sha256_proof_hash {digest!r} in {source_label}"
                )
                if all(k in node for k in ("pair_id", "python_code_executed", "sandbox_stdout")):
                    assert verify_proof_hash(
                        str(node["pair_id"]),
                        str(node["python_code_executed"]),
                        str(node["sandbox_stdout"]),
                        digest,
                    ), (
                        f"Tampered or mismatched sha256_proof_hash for {node['pair_id']} in {source_label}"
                    )
            for value in node.values():
                self._assert_embedded_proof_hashes_valid(value, source_label)
        elif isinstance(node, list):
            for elem in node:
                self._assert_embedded_proof_hashes_valid(elem, source_label)
