#!/usr/bin/env python3
"""Bootstrap and hydrate a VeriCall BYOK failover Google Cloud / Firebase project.

Rewrites showcase GCS vault URIs, Cloud Run media URLs, and Cloud Trace project links
from the sealed `datasets/showcase_seed_snapshot.json` snapshot, validates every
`AuditReport` and `SHA-256` proof digest via `vericall_shared`, uploads compact PDF/WAV
fixtures from `datasets/**` to GCS, upserts `audits/{audit_id}` in Firestore, and
optionally seeds `vericall_warehouse.quarterly_corpus` in BigQuery (gracefully skipping
with a warning if BigQuery API or free-tier load/DML is unavailable).
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import logging
import os
from pathlib import Path
import re
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SHARED_DIR = REPO_ROOT / "shared"
if SHARED_DIR.is_dir() and str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))

from vericall_shared.hashing import verify_proof_hash  # noqa: E402
from vericall_shared.schemas import AuditReport  # noqa: E402

logger = logging.getLogger("bootstrap_byok_project")

SOURCE_VAULT_PREFIX = "gs://gemini-sprints26hyd-1328-vericall-vault/"
SOURCE_PROJECT_ID = "gemini-sprints26hyd-1328"
MEDIA_URL_SUFFIX_RE = re.compile(r"^https?://[^/]+(/api/audits/[^/]+/media/(?:audio|pdf))$")

DATASET_FOLDER_BY_KEY: dict[str, str] = {
    "US_10Q": "us_10q_sample",
    "SEBI_LODR": "india_sebi_sample",
    "IPO_DRHP": "ipo_drhp_sample",
}


def _rewrite_strings_recursive(
    node: Any,
    *,
    target_bucket: str,
    target_project_id: str,
    orchestrator_url: str,
) -> Any:
    """Recursively rewrite GCS vault prefixes, media URLs, and Cloud Trace project IDs."""
    if isinstance(node, str):
        updated = node
        if updated.startswith(SOURCE_VAULT_PREFIX):
            suffix = updated[len(SOURCE_VAULT_PREFIX) :]
            updated = f"gs://{target_bucket}/{suffix}"
        if f"project={SOURCE_PROJECT_ID}" in updated:
            updated = updated.replace(
                f"project={SOURCE_PROJECT_ID}",
                f"project={target_project_id}",
            )
        match = MEDIA_URL_SUFFIX_RE.match(updated)
        if match:
            rel_media_path = match.group(1)
            clean_base = orchestrator_url.strip().rstrip("/")
            updated = f"{clean_base}{rel_media_path}" if clean_base else rel_media_path
        return updated

    if isinstance(node, list):
        return [
            _rewrite_strings_recursive(
                elem,
                target_bucket=target_bucket,
                target_project_id=target_project_id,
                orchestrator_url=orchestrator_url,
            )
            for elem in node
        ]

    if isinstance(node, dict):
        return {
            key: _rewrite_strings_recursive(
                val,
                target_bucket=target_bucket,
                target_project_id=target_project_id,
                orchestrator_url=orchestrator_url,
            )
            for key, val in node.items()
        }

    return node


def load_and_validate_showcase_snapshot(
    snapshot_path: Path,
    *,
    target_bucket: str,
    target_project_id: str,
    orchestrator_url: str = "",
    datasets_dir: Path | None = None,
) -> list[tuple[AuditReport, dict[str, Any]]]:
    """Load `showcase_seed_snapshot.json`, rewrite target URIs, and validate schemas & SHA-256."""
    if not snapshot_path.is_file():
        raise FileNotFoundError(f"Showcase snapshot file not found: {snapshot_path}")

    effective_datasets_dir = datasets_dir or snapshot_path.parent
    raw_items = json.loads(snapshot_path.read_text(encoding="utf-8"))
    if not isinstance(raw_items, list) or not raw_items:
        raise ValueError(f"Expected non-empty JSON array in {snapshot_path}")

    validated: list[tuple[AuditReport, dict[str, Any]]] = []
    for raw_doc in raw_items:
        rewritten: dict[str, Any] = _rewrite_strings_recursive(
            raw_doc,
            target_bucket=target_bucket,
            target_project_id=target_project_id,
            orchestrator_url=orchestrator_url,
        )
        report = AuditReport.model_validate(rewritten)
        for card in report.discrepancy_cards:
            vm = card.verified_math
            if not verify_proof_hash(
                vm.pair_id,
                vm.python_code_executed,
                vm.sandbox_stdout,
                vm.sha256_proof_hash,
            ):
                raise ValueError(
                    f"SHA-256 non-repudiation mismatch in {report.audit_id} card {card.card_id}"
                )

        showcase_dir = effective_datasets_dir / "showcase_media" / report.audit_id
        has_showcase_mp3 = (showcase_dir / "filing.pdf").is_file() and (
            showcase_dir / "audio.mp3"
        ).is_file()
        audio_object_ext = "mp3" if has_showcase_mp3 else "wav"

        firestore_doc = report.model_dump(mode="json")
        firestore_doc["gcs_pdf_uri"] = f"gs://{target_bucket}/audits/{report.audit_id}/filing.pdf"
        firestore_doc["gcs_audio_uri"] = (
            f"gs://{target_bucket}/audits/{report.audit_id}/audio.{audio_object_ext}"
        )
        validated.append((report, firestore_doc))

    return validated


def collect_showcase_media_uploads(
    datasets_dir: Path,
    reports: list[AuditReport],
) -> list[tuple[Path, str, str]]:
    """Return `(local_path, gcs_object_name, content_type)` tuples for all showcase bundles."""
    uploads: list[tuple[Path, str, str]] = []
    for report in reports:
        folder_name = DATASET_FOLDER_BY_KEY.get(report.dataset_key)
        if not folder_name:
            raise ValueError(f"Unsupported dataset_key in snapshot: {report.dataset_key}")

        showcase_dir = datasets_dir / "showcase_media" / report.audit_id
        showcase_pdf = showcase_dir / "filing.pdf"
        showcase_mp3 = showcase_dir / "audio.mp3"

        bundle_dir = datasets_dir / folder_name
        bundle_pdf = bundle_dir / "filing.pdf"
        bundle_wav = bundle_dir / "audio.wav"

        if showcase_pdf.is_file() and showcase_mp3.is_file():
            uploads.append((showcase_pdf, f"audits/{report.audit_id}/filing.pdf", "application/pdf"))
            uploads.append((showcase_mp3, f"audits/{report.audit_id}/audio.mp3", "audio/mpeg"))
        else:
            if not bundle_pdf.is_file():
                raise FileNotFoundError(f"Missing showcase PDF fixture: {bundle_pdf}")
            if not bundle_wav.is_file():
                raise FileNotFoundError(f"Missing showcase WAV fixture: {bundle_wav}")
            uploads.append((bundle_pdf, f"audits/{report.audit_id}/filing.pdf", "application/pdf"))
            uploads.append((bundle_wav, f"audits/{report.audit_id}/audio.wav", "audio/wav"))

        if bundle_pdf.is_file():
            uploads.append((bundle_pdf, f"datasets/{folder_name}/filing.pdf", "application/pdf"))
        if bundle_wav.is_file():
            uploads.append((bundle_wav, f"datasets/{folder_name}/audio.wav", "audio/wav"))
    return uploads


def collect_history_jsonl_rows(datasets_dir: Path) -> list[dict[str, Any]]:
    """Read all `history_*.jsonl` rows across the 3 golden dataset folders."""
    rows: list[dict[str, Any]] = []
    for folder_name in DATASET_FOLDER_BY_KEY.values():
        bundle_dir = datasets_dir / folder_name
        if not bundle_dir.is_dir():
            continue
        for jsonl_file in sorted(bundle_dir.glob("history_*.jsonl")):
            for raw_line in jsonl_file.read_text(encoding="utf-8").splitlines():
                cleaned = raw_line.strip()
                if not cleaned:
                    continue
                parsed = json.loads(cleaned)
                if isinstance(parsed, dict):
                    rows.append(parsed)
    return rows


def _deterministic_768d_unit_vector(text: str) -> list[float]:
    """Generate a deterministic 768-dimensional normalized vector when live embedding API is skipped."""
    values: list[int] = []
    counter = 0
    while len(values) < 768:
        digest = hashlib.sha256(f"{counter}:{text}".encode("utf-8")).digest()
        for b in digest:
            values.append(b - 128)
            if len(values) == 768:
                break
        counter += 1
    norm_sq = sum(v * v for v in values) or 1
    scale = norm_sq**0.5
    return [round(v / scale, 6) for v in values]


def upload_media_to_gcs(
    *,
    project_id: str,
    bucket_name: str,
    uploads: list[tuple[Path, str, str]],
) -> int:
    storage_mod: Any = importlib.import_module("google.cloud.storage")
    client = storage_mod.Client(project=project_id)
    bucket = client.bucket(bucket_name)
    for local_path, object_name, content_type in uploads:
        blob = bucket.blob(object_name)
        blob.upload_from_filename(str(local_path), content_type=content_type)
        logger.info("Uploaded %s -> gs://%s/%s", local_path.name, bucket_name, object_name)
    return len(uploads)


def upsert_showcase_reports_to_firestore(
    *,
    project_id: str,
    collection_name: str,
    validated_docs: list[tuple[AuditReport, dict[str, Any]]],
) -> int:
    firestore_mod: Any = importlib.import_module("google.cloud.firestore")
    client = firestore_mod.Client(project=project_id)
    col_ref = client.collection(collection_name)
    for report, doc_payload in validated_docs:
        col_ref.document(report.audit_id).set(doc_payload)
        logger.info(
            "Upserted Firestore %s/%s (%s - %d discrepancy cards)",
            collection_name,
            report.audit_id,
            report.company_name,
            len(report.discrepancy_cards),
        )
    return len(validated_docs)


def try_seed_bigquery_corpus(
    *,
    project_id: str,
    region: str,
    dataset_name: str,
    table_name: str,
    history_rows: list[dict[str, Any]],
) -> int:
    """Optionally seed BigQuery `quarterly_corpus`; log warning and return 0 if unavailable."""
    if not history_rows:
        return 0
    try:
        bigquery_mod: Any = importlib.import_module("google.cloud.bigquery")
        client = bigquery_mod.Client(project=project_id, location=region)

        dataset_fqn = f"{project_id}.{dataset_name}"
        ds_obj = bigquery_mod.Dataset(dataset_fqn)
        ds_obj.location = region
        client.create_dataset(ds_obj, exists_ok=True)

        table_fqn = f"{dataset_fqn}.{table_name}"
        schema = [
            bigquery_mod.SchemaField("doc_id", "STRING"),
            bigquery_mod.SchemaField("ticker", "STRING"),
            bigquery_mod.SchemaField("jurisdiction", "STRING"),
            bigquery_mod.SchemaField("fiscal_period", "STRING"),
            bigquery_mod.SchemaField("metric_category", "STRING"),
            bigquery_mod.SchemaField("speaker_or_section", "STRING"),
            bigquery_mod.SchemaField("narrative_text", "STRING"),
            bigquery_mod.SchemaField("reported_value", "NUMERIC"),
            bigquery_mod.SchemaField("unit", "STRING"),
            bigquery_mod.SchemaField("source_page", "INT64"),
            bigquery_mod.SchemaField("embedding", "FLOAT64", mode="REPEATED"),
            bigquery_mod.SchemaField("created_at", "TIMESTAMP"),
        ]
        table_obj = bigquery_mod.Table(table_fqn, schema=schema)
        client.create_table(table_obj, exists_ok=True)

        bq_payload: list[dict[str, Any]] = []
        for idx, rec in enumerate(history_rows):
            narrative = str(rec.get("narrative_text") or rec.get("prior_quote") or "")
            raw_val = rec.get("reported_value", rec.get("prior_reported_value"))
            bq_payload.append(
                {
                    "doc_id": str(rec.get("doc_id") or f"hist_{idx:03d}"),
                    "ticker": str(rec.get("ticker") or ""),
                    "jurisdiction": str(rec.get("jurisdiction") or "US_10Q"),
                    "fiscal_period": str(rec.get("fiscal_period") or rec.get("prior_period") or ""),
                    "metric_category": str(rec.get("metric_category") or "general"),
                    "speaker_or_section": str(rec.get("speaker_or_section") or "Filing"),
                    "narrative_text": narrative,
                    "reported_value": str(raw_val) if raw_val is not None else None,
                    "unit": str(rec.get("unit") or "") or None,
                    "source_page": int(rec["source_page"]) if rec.get("source_page") else None,
                    "embedding": _deterministic_768d_unit_vector(narrative),
                    "created_at": str(rec.get("created_at") or "2026-12-28T00:00:00Z"),
                }
            )

        load_cfg = bigquery_mod.LoadJobConfig(
            write_disposition=bigquery_mod.WriteDisposition.WRITE_TRUNCATE,
        )
        job = client.load_table_from_json(bq_payload, table_fqn, job_config=load_cfg)
        job.result()
        logger.info("Seeded %d historical rows into BigQuery %s", len(bq_payload), table_fqn)
        return len(bq_payload)
    except Exception as exc:
        logger.warning(
            "Optional BigQuery seeding skipped on project %s (Service A falls back cleanly to local JSONL): %s",
            project_id,
            exc,
        )
        return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Hydrate GCS media vault, Firestore showcase AuditReports, and optional BigQuery corpus for a BYOK failover project."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate snapshot schemas, SHA-256 hashes, URI rewrites, and local fixtures without calling GCP.",
    )
    parser.add_argument(
        "--project-id",
        type=str,
        default=os.environ.get("GCP_PROJECT_ID", "").strip(),
        help="Target Google Cloud / Firebase project ID.",
    )
    parser.add_argument(
        "--region",
        type=str,
        default=os.environ.get("GCP_REGION", "us-central1").strip() or "us-central1",
        help="Target GCP region (default: us-central1).",
    )
    parser.add_argument(
        "--bucket",
        type=str,
        default=os.environ.get("GCS_VAULT_BUCKET", "").strip(),
        help="Target GCS vault bucket name (defaults to <project-id>-vericall-vault).",
    )
    parser.add_argument(
        "--collection",
        type=str,
        default="audits",
        help="Target Firestore collection name (default: audits).",
    )
    parser.add_argument(
        "--bigquery-dataset",
        type=str,
        default="vericall_warehouse",
        help="Optional BigQuery dataset name (default: vericall_warehouse).",
    )
    parser.add_argument(
        "--bigquery-table",
        type=str,
        default="quarterly_corpus",
        help="Optional BigQuery table name (default: quarterly_corpus).",
    )
    parser.add_argument(
        "--skip-bigquery",
        action="store_true",
        help="Skip optional BigQuery corpus seeding.",
    )
    parser.add_argument(
        "--orchestrator-url",
        type=str,
        default="",
        help="Optional deployed Service A base URL; defaults to origin-relative /api/audits/... paths.",
    )
    parser.add_argument(
        "--snapshot",
        type=Path,
        default=REPO_ROOT / "datasets" / "showcase_seed_snapshot.json",
        help="Path to showcase_seed_snapshot.json.",
    )
    parser.add_argument(
        "--datasets-dir",
        type=Path,
        default=REPO_ROOT / "datasets",
        help="Path to datasets directory containing PDF/WAV/JSONL fixtures.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    args = parse_args(argv)

    project_id = args.project_id.strip() or ("vericall-byok-dry-run" if args.dry_run else "")
    if not project_id:
        raise SystemExit("ERROR: --project-id (or GCP_PROJECT_ID) is required.")

    bucket_name = args.bucket.strip()
    if bucket_name.startswith("gs://"):
        bucket_name = bucket_name[5:].rstrip("/")
    if not bucket_name:
        bucket_name = f"{project_id}-vericall-vault"

    snapshot_path = args.snapshot.expanduser().resolve()
    datasets_dir = args.datasets_dir.expanduser().resolve()

    validated_docs = load_and_validate_showcase_snapshot(
        snapshot_path,
        target_bucket=bucket_name,
        target_project_id=project_id,
        orchestrator_url=args.orchestrator_url,
        datasets_dir=datasets_dir,
    )
    reports = [pair[0] for pair in validated_docs]
    uploads = collect_showcase_media_uploads(datasets_dir, reports)
    history_rows = collect_history_jsonl_rows(datasets_dir)

    if args.dry_run:
        summary = {
            "mode": "dry_run",
            "project_id": project_id,
            "bucket": bucket_name,
            "collection": args.collection,
            "validated_audits": [
                {
                    "audit_id": r.audit_id,
                    "dataset_key": r.dataset_key,
                    "company_name": r.company_name,
                    "cards": len(r.discrepancy_cards),
                    "audio_url": r.audio_url,
                    "pdf_url": r.pdf_url,
                    "gcs_pdf_uri": doc["gcs_pdf_uri"],
                    "gcs_audio_uri": doc["gcs_audio_uri"],
                }
                for r, doc in validated_docs
            ],
            "planned_gcs_uploads": len(uploads),
            "history_jsonl_rows_ready": len(history_rows),
        }
        print(json.dumps(summary, indent=2))
        return 0

    uploaded_count = upload_media_to_gcs(
        project_id=project_id,
        bucket_name=bucket_name,
        uploads=uploads,
    )
    firestore_count = upsert_showcase_reports_to_firestore(
        project_id=project_id,
        collection_name=args.collection,
        validated_docs=validated_docs,
    )
    bq_count = 0
    if not args.skip_bigquery:
        bq_count = try_seed_bigquery_corpus(
            project_id=project_id,
            region=args.region,
            dataset_name=args.bigquery_dataset,
            table_name=args.bigquery_table,
            history_rows=history_rows,
        )

    print(
        json.dumps(
            {
                "mode": "live_seed",
                "project_id": project_id,
                "bucket": bucket_name,
                "gcs_objects_uploaded": uploaded_count,
                "firestore_docs_upserted": firestore_count,
                "bigquery_rows_seeded": bq_count,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
