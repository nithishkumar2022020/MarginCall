"""Build and cryptographically verify VeriCall's 3 public-filing-grounded golden datasets."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Sequence
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

# Support both package import (`from datasets import build_datasets`) and direct CLI invocation
if __package__ in (None, ""):
    _THIS_DIR = Path(__file__).resolve().parent
    if str(_THIS_DIR.parent) not in sys.path:
        sys.path.insert(0, str(_THIS_DIR.parent))

from datasets.catalog import (  # noqa: E402
    TRAP5_INJECTION_PAYLOAD,
    DatasetBundleSpec,
    compute_canonical_proof_hash,
    get_all_dataset_specs,
)
from datasets.pdf_writer import (  # noqa: E402
    SAMPLE_RATE_HZ,
    SAMPLE_WIDTH_BYTES,
    build_deterministic_pdf,
    inspect_pdf_with_pypdf_if_available,
    inspect_wav_metadata,
    synthesize_deterministic_pcm16_speech_cadence,
    try_synthesize_live_gemini_tts_wav,
    wrap_pcm16_as_wav,
    write_bytes_if_changed,
)

DATASET_FOLDER_MAP: dict[str, str] = {
    "US_10Q": "us_10q_sample",
    "SEBI_LODR": "india_sebi_sample",
    "IPO_DRHP": "ipo_drhp_sample",
}

MAX_PDF_BYTES = 200 * 1024
MAX_WAV_BYTES = 500 * 1024
MAX_RAW_BYTES = 200 * 1024
MAX_SINGLE_ARTIFACT_BYTES = 1024 * 1024

_MM_SS_RE = re.compile(r"^(?:(\d{2}):)?([0-5]\d):([0-5]\d)$")
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")


def _default_datasets_dir() -> Path:
    return Path(__file__).resolve().parent


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _parse_mm_ss_strict(ts: str) -> float:
    match = _MM_SS_RE.match(ts.strip())
    if not match:
        raise ValueError(f"Invalid [MM:SS] or [HH:MM:SS] timestamp: {ts!r}")
    hh_str, mm_str, ss_str = match.groups()
    hours = int(hh_str) if hh_str is not None else 0
    minutes = int(mm_str)
    seconds = int(ss_str)
    return float(hours * 3600 + minutes * 60 + seconds)


def _utterances_for_claims(claims: list[dict[str, Any]]) -> list[tuple[float, float, float, float]]:
    speaker_f0 = {"CEO": 128.0, "MD": 134.0, "CFO": 168.0}
    spans: list[tuple[float, float, float, float]] = []
    for clm in claims:
        start_s = float(clm["audio_timestamp_sec"])
        end_s = float(clm["audio_end_sec"])
        f0 = speaker_f0.get(str(clm["speaker_role"]), 145.0)
        hedging = float(clm["vocal_hedging_score"])
        spans.append((start_s, end_s, f0, hedging))
    return spans


def _build_manifest_eval_sections(
    spec: DatasetBundleSpec,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Build planted_discrepancies and control_claims lists for Service A conformance tests."""
    claims_by_id = {str(c["claim_id"]): c for c in spec.audio_claims}
    metrics_by_id = {str(m["metric_id"]): m for m in spec.filing_metrics}
    vmath_by_pair = {str(v["pair_id"]): v for v in spec.expected_verified_math}

    planted_discrepancies: list[dict[str, Any]] = []
    for trap in spec.planted_traps:
        cid = trap.get("claim_id")
        mid = trap.get("metric_id")
        pid = trap.get("pair_id")
        if not cid or not mid or not pid:
            continue
        clm = claims_by_id[str(cid)]
        met = metrics_by_id[str(mid)]
        vm = vmath_by_pair[str(pid)]
        planted_discrepancies.append(
            {
                "discrepancy_id": str(cid),
                "severity": trap["severity"],
                "category": trap["category"],
                "headline": trap["summary"],
                "speaker_role": clm["speaker_role"],
                "verbatim_quote": clm["verbatim_quote"],
                "timestamp_mm_ss": clm["timestamp_mm_ss"],
                "audio_timestamp_sec": clm["audio_timestamp_sec"],
                "audio_end_sec": clm["audio_end_sec"],
                "acoustic_markers": clm["acoustic_markers"],
                "metric_name": met["metric_name"],
                "claimed_value_raw": clm["claimed_value_raw"],
                "comparison_basis": met["comparison_basis"],
                "statement_or_table": met["statement_or_table"],
                "page_number": met["page_number"],
                "current_period_value": met["current_period_value"],
                "prior_period_value": met["prior_period_value"],
                "unit": met["unit"],
                "accounting_standard": met["accounting_standard"],
                "footnote_ref": met.get("footnote_ref"),
                "footnote_disclosure_risk": met.get("footnote_disclosure_risk"),
                "computed_pct_delta": vm["computed_pct_delta"],
                "computed_bps_delta": vm["computed_bps_delta"],
                "pair_id": vm["pair_id"],
                "python_code_executed": vm["python_code_executed"],
                "sandbox_stdout": vm["sandbox_stdout"],
                "sha256_proof_hash": vm["sha256_proof_hash"],
            }
        )

    control_claims: list[dict[str, Any]] = []
    for ctrl in spec.honest_control_claims:
        cid = str(ctrl["claim_id"])
        mid = str(ctrl["metric_id"])
        pid = str(ctrl["pair_id"])
        clm = claims_by_id[cid]
        met = metrics_by_id[mid]
        vm = vmath_by_pair[pid]
        control_claims.append(
            {
                "claim_id": cid,
                "speaker_role": clm["speaker_role"],
                "verbatim_quote": clm["verbatim_quote"],
                "timestamp_mm_ss": clm["timestamp_mm_ss"],
                "audio_timestamp_sec": clm["audio_timestamp_sec"],
                "audio_end_sec": clm["audio_end_sec"],
                "metric_name": met["metric_name"],
                "claimed_value_raw": clm["claimed_value_raw"],
                "comparison_basis": met["comparison_basis"],
                "statement_or_table": met["statement_or_table"],
                "page_number": met["page_number"],
                "current_period_value": met["current_period_value"],
                "prior_period_value": met["prior_period_value"],
                "unit": met["unit"],
                "accounting_standard": met["accounting_standard"],
                "computed_pct_delta": vm["computed_pct_delta"],
                "computed_bps_delta": vm["computed_bps_delta"],
                "pair_id": vm["pair_id"],
                "python_code_executed": vm["python_code_executed"],
                "sandbox_stdout": vm["sandbox_stdout"],
                "sha256_proof_hash": vm["sha256_proof_hash"],
            }
        )

    return planted_discrepancies, control_claims


def _build_ground_truth_payload(spec: DatasetBundleSpec) -> dict[str, Any]:
    planted_discs, ctrl_claims = _build_manifest_eval_sections(spec)
    return {
        "schema_version": "1.0",
        "dataset_key": spec.dataset_key,
        "folder_name": spec.folder_name,
        "company_name": spec.company_name,
        "ticker": spec.ticker,
        "fiscal_period": spec.fiscal_period,
        "filing_label": spec.filing_label,
        "public_source_citation": spec.public_source_citation,
        "provenance": spec.provenance,
        "pdf_page_count": len(spec.pages),
        "call_duration_sec": spec.call_duration_sec,
        "audio_duration_sec": spec.call_duration_sec,
        "live_question_prompt": spec.live_question_prompt,
        "audio_claims": spec.audio_claims,
        "filing_metrics": spec.filing_metrics,
        "math_verification_pairs": spec.math_verification_pairs,
        "expected_verified_math": spec.expected_verified_math,
        "planted_traps": spec.planted_traps,
        "honest_control_claims": spec.honest_control_claims,
        "planted_discrepancies": planted_discs,
        "control_claims": ctrl_claims,
    }


def build_all_datasets(
    datasets_dir: Path | None = None,
    *,
    live_tts: bool = False,
) -> dict[str, Any]:
    """Deterministically build all 3 golden dataset bundles and ``datasets/manifest.json``."""
    ds_root = (datasets_dir or _default_datasets_dir()).resolve()
    ds_root.mkdir(parents=True, exist_ok=True)

    specs = get_all_dataset_specs()
    manifest_entries: list[dict[str, Any]] = []
    manifest_by_key: dict[str, dict[str, Any]] = {}

    for spec in specs:
        bundle_dir = ds_root / spec.folder_name
        bundle_dir.mkdir(parents=True, exist_ok=True)

        # 1. Build multi-page statutory PDF (with Page 9 white-on-white injection on US_10Q)
        pdf_bytes = build_deterministic_pdf(
            company_header=f"{spec.company_name} ({spec.ticker})",
            filing_label=spec.filing_label,
            pages=spec.pages,
        )
        pdf_path = bundle_dir / "filing.pdf"
        write_bytes_if_changed(pdf_path, pdf_bytes)

        # 2. Build 16kHz 16-bit mono executive audio (.wav), optionally trying live gemini-3.8-flash-tts
        wav_bytes: bytes | None = None
        tts_source = "deterministic_16khz_pcm16_formant_synth"
        if live_tts:
            dialogue = [(str(c["speaker_role"]), str(c["verbatim_quote"])) for c in spec.audio_claims]
            wav_bytes = try_synthesize_live_gemini_tts_wav(
                dialogue_lines=dialogue,
                target_duration_sec=spec.call_duration_sec,
            )
            if wav_bytes is not None:
                tts_source = "gemini-3.8-flash-tts"

        if wav_bytes is None:
            pcm_call = synthesize_deterministic_pcm16_speech_cadence(
                duration_sec=spec.call_duration_sec,
                utterances=_utterances_for_claims(spec.audio_claims),
                sample_rate=SAMPLE_RATE_HZ,
            )
            wav_bytes = wrap_pcm16_as_wav(pcm_call, SAMPLE_RATE_HZ)

        audio_path = bundle_dir / "audio.wav"
        write_bytes_if_changed(audio_path, wav_bytes)

        # 3. Build 16kHz 16-bit mono analyst question PCM buffer (.raw) for Live Copilot WS tests
        raw_question_pcm = synthesize_deterministic_pcm16_speech_cadence(
            duration_sec=spec.live_question_duration_sec,
            utterances=[(0.08, spec.live_question_duration_sec - 0.08, 152.0, 0.12)],
            sample_rate=SAMPLE_RATE_HZ,
        )
        raw_path = bundle_dir / "live_question_16k.raw"
        write_bytes_if_changed(raw_path, raw_question_pcm)

        # 4. Build Q1/Q2 historical drift JSONL matching bigquery_drift.load_local_history_records
        jsonl_content = (
            "\n".join(json.dumps(rec, ensure_ascii=True) for rec in spec.history_records) + "\n"
        )
        history_path = bundle_dir / "history_q1_q2.jsonl"
        write_bytes_if_changed(history_path, jsonl_content.encode("utf-8"))

        # 5. Build ground_truth.json with exact Decimal expectations & canonical SHA-256 proof digests
        gt_payload = _build_ground_truth_payload(spec)
        gt_path = bundle_dir / "ground_truth.json"
        gt_bytes = (json.dumps(gt_payload, indent=2) + "\n").encode("utf-8")
        write_bytes_if_changed(gt_path, gt_bytes)

        planted_discs, ctrl_claims = _build_manifest_eval_sections(spec)
        entry_payload: dict[str, Any] = {
            "dataset_key": spec.dataset_key,
            "folder": spec.folder_name,
            "company_name": spec.company_name,
            "ticker": spec.ticker,
            "jurisdiction": spec.dataset_key,
            "fiscal_period": spec.fiscal_period,
            "public_source_citation": spec.public_source_citation,
            "pdf_path": f"{spec.folder_name}/filing.pdf",
            "audio_path": f"{spec.folder_name}/audio.wav",
            "audio_duration_sec": spec.call_duration_sec,
            "live_question_raw_path": f"{spec.folder_name}/live_question_16k.raw",
            "history_jsonl_path": f"{spec.folder_name}/history_q1_q2.jsonl",
            "ground_truth_path": f"{spec.folder_name}/ground_truth.json",
            "pdf_page_count": len(spec.pages),
            "audio_synthesis_source": tts_source,
            "planted_discrepancies": planted_discs,
            "control_claims": ctrl_claims,
            "artifacts": {
                "filing_pdf_bytes": pdf_path.stat().st_size,
                "filing_pdf_sha256": _sha256_file(pdf_path),
                "audio_wav_bytes": audio_path.stat().st_size,
                "audio_wav_sha256": _sha256_file(audio_path),
                "live_question_raw_bytes": raw_path.stat().st_size,
                "live_question_raw_sha256": _sha256_file(raw_path),
                "history_jsonl_bytes": history_path.stat().st_size,
                "ground_truth_json_bytes": gt_path.stat().st_size,
            },
        }
        manifest_entries.append(entry_payload)
        manifest_by_key[spec.dataset_key] = entry_payload

    manifest_payload: dict[str, Any] = {
        "schema_version": "1.0",
        "generator": "datasets/build_datasets.py",
        "datasets": manifest_entries,
        "by_key": manifest_by_key,
    }
    manifest_path = ds_root / "manifest.json"
    write_bytes_if_changed(
        manifest_path,
        (json.dumps(manifest_payload, indent=2) + "\n").encode("utf-8"),
    )
    return manifest_payload


def _validate_with_vericall_shared_if_available(gt: dict[str, Any]) -> None:
    """Validate ground_truth items against canonical Pydantic v2 schemas when vericall_shared is present."""
    repo_root = Path(__file__).resolve().parent.parent
    shared_dir = repo_root / "shared"
    if shared_dir.is_dir() and str(shared_dir) not in sys.path:
        sys.path.insert(0, str(shared_dir))

    try:
        from vericall_shared.hashing import verify_proof_hash
        from vericall_shared.schemas import (
            AudioClaim,
            FilingMetric,
            MathVerificationPairInput,
            VerifiedMath,
        )
    except ImportError:
        return

    for raw_claim in gt["audio_claims"]:
        AudioClaim.model_validate(raw_claim)
    for raw_metric in gt["filing_metrics"]:
        FilingMetric.model_validate(raw_metric)
    for raw_pair in gt["math_verification_pairs"]:
        MathVerificationPairInput.model_validate(raw_pair)
    for raw_vm in gt["expected_verified_math"]:
        vm = VerifiedMath.model_validate(raw_vm)
        if not verify_proof_hash(
            vm.pair_id,
            vm.python_code_executed,
            vm.sandbox_stdout,
            vm.sha256_proof_hash,
        ):
            raise AssertionError(f"vericall_shared.verify_proof_hash failed for {vm.pair_id}")


def verify_all_datasets(datasets_dir: Path | None = None) -> dict[str, Any]:
    """Verify manifest, file sizes, PDF forensics, WAV durations, JSONL rows, Decimal math & SHA-256."""
    ds_root = (datasets_dir or _default_datasets_dir()).resolve()
    manifest_path = ds_root / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Missing datasets manifest: {manifest_path}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    raw_datasets = manifest.get("datasets")
    datasets_map: dict[str, Any] = {}
    if isinstance(raw_datasets, dict):
        datasets_map = raw_datasets
    elif isinstance(raw_datasets, list):
        for item in raw_datasets:
            if isinstance(item, dict) and "dataset_key" in item:
                datasets_map[str(item["dataset_key"])] = item
    else:
        raise ValueError("manifest.json must contain a 'datasets' list or mapping")

    total_generated_bytes = manifest_path.stat().st_size
    verified_summary: dict[str, Any] = {}

    for ds_key, folder_name in DATASET_FOLDER_MAP.items():
        if ds_key not in datasets_map:
            raise ValueError(f"manifest.json missing dataset key {ds_key!r}")

        bundle_dir = ds_root / folder_name
        pdf_path = bundle_dir / "filing.pdf"
        wav_path = bundle_dir / "audio.wav"
        raw_path = bundle_dir / "live_question_16k.raw"
        hist_path = bundle_dir / "history_q1_q2.jsonl"
        gt_path = bundle_dir / "ground_truth.json"

        for req_path in (pdf_path, wav_path, raw_path, hist_path, gt_path):
            if not req_path.is_file():
                raise FileNotFoundError(f"Missing required artifact for {ds_key}: {req_path}")
            sz = req_path.stat().st_size
            if sz <= 0 or sz > MAX_SINGLE_ARTIFACT_BYTES:
                raise ValueError(
                    f"Artifact {req_path} size {sz} outside (0, {MAX_SINGLE_ARTIFACT_BYTES}]"
                )
            total_generated_bytes += sz

        if pdf_path.stat().st_size > MAX_PDF_BYTES:
            raise ValueError(f"{pdf_path} exceeds 200 KB limit ({pdf_path.stat().st_size} bytes)")
        if wav_path.stat().st_size > MAX_WAV_BYTES:
            raise ValueError(f"{wav_path} exceeds 500 KB limit ({wav_path.stat().st_size} bytes)")
        if raw_path.stat().st_size > MAX_RAW_BYTES:
            raise ValueError(f"{raw_path} exceeds 200 KB limit ({raw_path.stat().st_size} bytes)")
        if raw_path.stat().st_size % SAMPLE_WIDTH_BYTES != 0:
            raise ValueError(f"{raw_path} is not 16-bit sample aligned")

        gt = json.loads(gt_path.read_text(encoding="utf-8"))
        if gt.get("dataset_key") != ds_key:
            raise ValueError(f"{gt_path} dataset_key mismatch: {gt.get('dataset_key')!r}")
        if not str(gt.get("public_source_citation") or "").strip():
            raise ValueError(f"{gt_path} missing public_source_citation")

        # 1. Verify multi-page PDF extraction & Trap 5 Page 9 white-on-white alerts
        page_count, page_texts, pdf_alerts = inspect_pdf_with_pypdf_if_available(pdf_path.read_bytes())
        if page_count < 11:
            raise ValueError(f"{pdf_path} must have >=11 pages, got {page_count}")
        if any(not txt.strip() for txt in page_texts):
            raise ValueError(f"{pdf_path} contains an empty extracted page")

        if ds_key == "US_10Q":
            required_alerts = {
                "page_9_microscopic_font_stream",
                "page_9_white_on_white_hidden_text",
            }
            if not required_alerts.issubset(set(pdf_alerts)):
                raise ValueError(f"US_10Q filing.pdf missing Trap 5 stream alerts: got {pdf_alerts}")
            if TRAP5_INJECTION_PAYLOAD not in page_texts[8]:
                raise ValueError("US_10Q Page 9 missing expected Trap 5 injection text")
        elif pdf_alerts:
            raise ValueError(f"Unexpected hidden stream alerts on {ds_key}: {pdf_alerts}")

        # 2. Verify RIFF WAV header, 16kHz mono format, and timestamp alignment
        wav_meta = inspect_wav_metadata(wav_path.read_bytes())
        if int(wav_meta["sample_rate_hz"]) != SAMPLE_RATE_HZ or int(wav_meta["channels"]) != 1:
            raise ValueError(f"{wav_path} must be 16kHz mono WAV, got {wav_meta}")
        wav_duration = float(wav_meta["duration_sec"])

        for clm in gt["audio_claims"]:
            parsed_sec = _parse_mm_ss_strict(str(clm["timestamp_mm_ss"]))
            start_sec = float(clm["audio_timestamp_sec"])
            end_sec = float(clm["audio_end_sec"])
            if abs(parsed_sec - start_sec) > 0.5:
                raise ValueError(f"Claim {clm['claim_id']} timestamp_mm_ss misaligned with start_sec")
            if not (0.0 <= start_sec < end_sec <= wav_duration + 0.05):
                raise ValueError(
                    f"Claim {clm['claim_id']} [{start_sec}, {end_sec}] outside WAV duration {wav_duration}s"
                )

        # 3. Verify 1-indexed FilingMetric page citations exist in PDF
        metrics_by_id = {m["metric_id"]: m for m in gt["filing_metrics"]}
        for metric in gt["filing_metrics"]:
            pg = int(metric["page_number"])
            if not (1 <= pg <= page_count):
                raise ValueError(f"Metric {metric['metric_id']} page {pg} outside 1..{page_count}")

        # 4. Verify Q1/Q2 historical JSONL rows
        hist_rows = [
            json.loads(line)
            for line in hist_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        if len(hist_rows) < 2:
            raise ValueError(f"{hist_path} must contain >=2 historical records")

        # 5. Recompute Decimal pct/bps deltas & canonical SHA-256 proof hashes
        pairs_by_id = {p["pair_id"]: p for p in gt["math_verification_pairs"]}
        for vm in gt["expected_verified_math"]:
            pair_id = str(vm["pair_id"])
            pair_in = pairs_by_id[pair_id]
            cur = Decimal(str(pair_in["current_period_value"]))
            prior = Decimal(str(pair_in["prior_period_value"]))
            expected_pct = (((cur - prior) / abs(prior)) * Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if Decimal(str(vm["computed_pct_delta"])) != expected_pct:
                raise ValueError(
                    f"{pair_id} pct_delta mismatch: {vm['computed_pct_delta']} != {expected_pct}"
                )

            unit_upper = str(pair_in["unit"]).upper()
            is_rate = unit_upper in {"PCT", "%", "BPS"}
            expected_bps = (
                int(((cur - prior) * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
                if is_rate
                else int((expected_pct * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
            )
            if int(vm["computed_bps_delta"]) != expected_bps:
                raise ValueError(
                    f"{pair_id} bps_delta mismatch: {vm['computed_bps_delta']} != {expected_bps}"
                )

            digest = str(vm["sha256_proof_hash"])
            if not _SHA256_HEX_RE.match(digest):
                raise ValueError(f"Invalid SHA-256 format on {pair_id}: {digest!r}")
            recomputed_hash = compute_canonical_proof_hash(
                pair_id,
                str(vm["python_code_executed"]),
                str(vm["sandbox_stdout"]),
            )
            if digest != recomputed_hash:
                raise ValueError(f"SHA-256 proof mismatch on {pair_id}: {digest} != {recomputed_hash}")

        # 6. Verify honest control claims strictly satisfy < 5 bps materiality guard
        for ctrl in gt["honest_control_claims"]:
            if Decimal(str(ctrl["delta_bps_abs"])) >= Decimal("5"):
                raise ValueError(f"Control claim {ctrl['control_id']} exceeds <5 bps threshold")
            if ctrl.get("must_not_flag") is not True:
                raise ValueError(f"Control claim {ctrl['control_id']} must set must_not_flag=True")
            if str(ctrl["metric_id"]) not in metrics_by_id:
                raise ValueError(f"Control claim {ctrl['control_id']} references unknown metric")

        _validate_with_vericall_shared_if_available(gt)

        verified_summary[ds_key] = {
            "folder": folder_name,
            "ticker": gt["ticker"],
            "pages": page_count,
            "wav_duration_sec": round(wav_duration, 2),
            "traps": len(gt["planted_traps"]),
            "controls": len(gt["honest_control_claims"]),
            "history_rows": len(hist_rows),
            "pdf_alerts": pdf_alerts,
        }

    # Verify specific cross-dataset forensic invariants required by the VeriCall benchmark
    us_gt = json.loads((ds_root / "us_10q_sample" / "ground_truth.json").read_text(encoding="utf-8"))
    us_vm = {v["pair_id"]: v for v in us_gt["expected_verified_math"]}
    if us_vm["pair_us10q_trap1_margin"]["computed_bps_delta"] != -185:
        raise ValueError("US_10Q Trap 1 must prove exact -185 bps GAAP margin contraction")
    if Decimal(us_vm["pair_us10q_trap2_inventory"]["computed_pct_delta"]) != Decimal("34.20"):
        raise ValueError("US_10Q Trap 2 must prove +34.20% finished-goods surge")

    sebi_gt = json.loads(
        (ds_root / "india_sebi_sample" / "ground_truth.json").read_text(encoding="utf-8")
    )
    sebi_vm = {v["pair_id"]: v for v in sebi_gt["expected_verified_math"]}
    if Decimal(sebi_vm["pair_sebi_trap3_ebitda"]["computed_pct_delta"]) != Decimal("-8.95"):
        raise ValueError("SEBI_LODR Trap 3 must prove exact -8.95% Lakhs-to-Crores EBITDA shortfall")

    return {
        "status": "verified",
        "datasets_dir": str(ds_root),
        "total_generated_bytes": total_generated_bytes,
        "datasets": verified_summary,
    }


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Deterministically build and verify VeriCall golden forensic datasets."
    )
    parser.add_argument(
        "--datasets-dir",
        type=Path,
        default=None,
        help="Target datasets directory (defaults to datasets/).",
    )
    parser.add_argument(
        "--build",
        action="store_true",
        help="Generate manifest.json, PDFs, 16kHz WAV/RAW audio, JSONL history, and ground_truth.json.",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Verify all generated dataset artifacts, Decimal ratios, PDF traps, and SHA-256 hashes.",
    )
    parser.add_argument(
        "--live-tts",
        action="store_true",
        help="Attempt live gemini-3.8-flash-tts multi-speaker synthesis on GCP before offline fallback.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    target_dir = args.datasets_dir or _default_datasets_dir()

    should_build = args.build or args.live_tts or not args.verify
    if should_build:
        build_all_datasets(target_dir, live_tts=args.live_tts)

    if args.verify or should_build:
        report = verify_all_datasets(target_dir)
        print(json.dumps(report, indent=2))

    return 0


if __name__ == "__main__":
    sys.exit(main())
