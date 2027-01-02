#!/usr/bin/env python3
"""Seed VeriCall showcase audits and media fixtures into Azure Cosmos DB and Blob Storage.

Mirrors ``scripts/bootstrap_byok_project.py`` for ``CLOUD_PROVIDER=azure``:
- Loads ``datasets/showcase_seed_snapshot.json``
- Validates every ``AuditReport`` schema and ``SHA-256`` proof hash via ``vericall_shared``
- Rewrites media URLs to ``<orchestrator_url>/api/audits/{audit_id}/media/{audio|pdf}``
  and updates blob metadata fields (``azure_*_uri`` and ``gcs_*_uri``)
- Uploads ``datasets/showcase_media/{audit_id}/{filing.pdf,audio.mp3}`` (falling back to
  ``datasets/{folder}/{filing.pdf,audio.wav}``) to Azure Blob Storage container
  ``vericall-vault`` (``audits/{audit_id}/...``)
- Upserts all showcase documents into Azure Cosmos DB (``vericall`` / ``audits``) with
  ``id = audit_id`` and partition key ``/audit_id``.

Supports ``DefaultAzureCredential`` (Zero-Trust) by default, or optional ``--cosmos-key`` /
``--storage-connection-string`` overrides. Use ``--dry-run`` to validate locally without
requiring Azure SDK packages or network access.
"""

from __future__ import annotations

import argparse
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

logger = logging.getLogger("seed_azure_cosmos_blob")

SOURCE_VAULT_PREFIX = "gs://gemini-sprints26hyd-1328-vericall-vault/"
MEDIA_URL_SUFFIX_RE = re.compile(r"^https?://[^/]+(/api/audits/[^/]+/media/(?:audio|pdf))$")

DATASET_FOLDER_BY_KEY: dict[str, str] = {
    "US_10Q": "us_10q_sample",
    "SEBI_LODR": "india_sebi_sample",
    "IPO_DRHP": "ipo_drhp_sample",
}


def _blob_base_url(storage_account_url: str, container_name: str) -> str:
    base = storage_account_url.strip().rstrip("/")
    container = container_name.strip().strip("/")
    if base:
        return f"{base}/{container}"
    return f"azure://{container}"


def _extract_account_url_from_connection_string(connection_string: str) -> str:
    parts: dict[str, str] = {}
    for segment in connection_string.split(";"):
        if "=" not in segment:
            continue
        k, v = segment.split("=", 1)
        parts[k.strip().lower()] = v.strip()
    if parts.get("blobendpoint"):
        return parts["blobendpoint"].rstrip("/")
    account_name = parts.get("accountname", "")
    suffix = parts.get("endpointsuffix", "core.windows.net")
    protocol = parts.get("defaultendpointsprotocol", "https")
    if account_name:
        return f"{protocol}://{account_name}.blob.{suffix}"
    return ""


def _rewrite_strings_recursive(
    node: Any,
    *,
    blob_container_base: str,
    orchestrator_url: str,
) -> Any:
    """Recursively rewrite GCS vault URIs and Cloud Run media URLs for Azure targets."""
    if isinstance(node, str):
        updated = node
        if updated.startswith(SOURCE_VAULT_PREFIX):
            suffix = updated[len(SOURCE_VAULT_PREFIX) :]
            updated = f"{blob_container_base}/{suffix}"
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
                blob_container_base=blob_container_base,
                orchestrator_url=orchestrator_url,
            )
            for elem in node
        ]

    if isinstance(node, dict):
        return {
            key: _rewrite_strings_recursive(
                val,
                blob_container_base=blob_container_base,
                orchestrator_url=orchestrator_url,
            )
            for key, val in node.items()
        }

    return node


def load_and_validate_showcase_snapshot(
    snapshot_path: Path,
    *,
    storage_account_url: str,
    storage_container: str,
    orchestrator_url: str = "",
    datasets_dir: Path | None = None,
) -> list[tuple[AuditReport, dict[str, Any]]]:
    """Load ``showcase_seed_snapshot.json``, rewrite URIs, and validate schemas & SHA-256."""
    if not snapshot_path.is_file():
        raise FileNotFoundError(f"Showcase snapshot file not found: {snapshot_path}")

    effective_datasets_dir = datasets_dir or snapshot_path.parent
    raw_items = json.loads(snapshot_path.read_text(encoding="utf-8"))
    if not isinstance(raw_items, list) or not raw_items:
        raise ValueError(f"Expected non-empty JSON array in {snapshot_path}")

    blob_container_base = _blob_base_url(storage_account_url, storage_container)
    validated: list[tuple[AuditReport, dict[str, Any]]] = []

    for raw_doc in raw_items:
        rewritten: dict[str, Any] = _rewrite_strings_recursive(
            raw_doc,
            blob_container_base=blob_container_base,
            orchestrator_url=orchestrator_url,
        )
        # Do not point Azure-hosted showcase records at a GCP Cloud Trace project console.
        if "console.cloud.google.com/traces" in str(rewritten.get("cloud_trace_url", "")):
            rewritten["cloud_trace_url"] = ""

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
        audio_ext = "mp3" if has_showcase_mp3 else "wav"

        pdf_blob_uri = f"{blob_container_base}/audits/{report.audit_id}/filing.pdf"
        audio_blob_uri = f"{blob_container_base}/audits/{report.audit_id}/audio.{audio_ext}"

        cosmos_doc = {
            "id": report.audit_id,
            **report.model_dump(mode="json"),
            "gcs_pdf_uri": pdf_blob_uri,
            "gcs_audio_uri": audio_blob_uri,
            "azure_pdf_uri": pdf_blob_uri,
            "azure_audio_uri": audio_blob_uri,
        }
        validated.append((report, cosmos_doc))

    return validated


def collect_showcase_media_uploads(
    datasets_dir: Path,
    reports: list[AuditReport],
) -> list[tuple[Path, str, str]]:
    """Return ``(local_path, blob_name, content_type)`` tuples for all showcase audits."""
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

    return uploads


def upload_media_to_azure_blob(
    *,
    storage_account_url: str,
    storage_connection_string: str,
    container_name: str,
    uploads: list[tuple[Path, str, str]],
) -> int:
    """Upload showcase PDF and audio blobs to Azure Blob Storage."""
    blob_mod: Any = importlib.import_module("azure.storage.blob")
    if storage_connection_string:
        service_client = blob_mod.BlobServiceClient.from_connection_string(storage_connection_string)
    else:
        azure_identity: Any = importlib.import_module("azure.identity")
        credential = azure_identity.DefaultAzureCredential()
        service_client = blob_mod.BlobServiceClient(
            account_url=storage_account_url,
            credential=credential,
        )

    container_client = service_client.get_container_client(container_name)
    for local_path, blob_name, content_type in uploads:
        blob_client = container_client.get_blob_client(blob_name)
        with local_path.open("rb") as fh:
            blob_client.upload_blob(
                fh,
                overwrite=True,
                content_settings=blob_mod.ContentSettings(content_type=content_type),
            )
        logger.info("Uploaded %s -> %s/%s", local_path.name, container_name, blob_name)
    return len(uploads)


def upsert_showcase_reports_to_cosmos(
    *,
    cosmos_endpoint: str,
    cosmos_key: str,
    database_name: str,
    container_name: str,
    validated_docs: list[tuple[AuditReport, dict[str, Any]]],
) -> int:
    """Upsert validated showcase ``AuditReport`` documents into Azure Cosmos DB."""
    cosmos_mod: Any = importlib.import_module("azure.cosmos")
    if cosmos_key:
        credential: Any = cosmos_key
    else:
        azure_identity: Any = importlib.import_module("azure.identity")
        credential = azure_identity.DefaultAzureCredential()

    client = cosmos_mod.CosmosClient(cosmos_endpoint, credential=credential)
    database_client = client.get_database_client(database_name)
    container_client = database_client.get_container_client(container_name)

    for report, doc_payload in validated_docs:
        container_client.upsert_item(doc_payload)
        logger.info(
            "Upserted Cosmos %s/%s/%s (%s - %d discrepancy cards)",
            database_name,
            container_name,
            report.audit_id,
            report.company_name,
            len(report.discrepancy_cards),
        )
    return len(validated_docs)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Validate and seed VeriCall showcase AuditReports and media fixtures into "
            "Azure Cosmos DB and Azure Blob Storage."
        )
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate snapshot schemas, SHA-256 hashes, URI rewrites, and local fixtures without calling Azure.",
    )
    parser.add_argument(
        "--cosmos-endpoint",
        type=str,
        default=os.environ.get("AZURE_COSMOS_ENDPOINT", "").strip(),
        help="Azure Cosmos DB account endpoint URL.",
    )
    parser.add_argument(
        "--cosmos-key",
        type=str,
        default=os.environ.get("AZURE_COSMOS_KEY", "").strip(),
        help="Optional Cosmos DB account key (defaults to DefaultAzureCredential when omitted).",
    )
    parser.add_argument(
        "--cosmos-database",
        type=str,
        default=os.environ.get("AZURE_COSMOS_DATABASE", "vericall").strip() or "vericall",
        help="Cosmos DB database name (default: vericall).",
    )
    parser.add_argument(
        "--cosmos-container",
        type=str,
        default=os.environ.get("AZURE_COSMOS_CONTAINER", "audits").strip() or "audits",
        help="Cosmos DB container name (default: audits).",
    )
    parser.add_argument(
        "--storage-account-url",
        type=str,
        default=os.environ.get("AZURE_STORAGE_ACCOUNT_URL", "").strip(),
        help="Azure Blob Storage account URL (e.g., https://<account>.blob.core.windows.net).",
    )
    parser.add_argument(
        "--storage-connection-string",
        type=str,
        default=os.environ.get("AZURE_STORAGE_CONNECTION_STRING", "").strip(),
        help="Optional Azure Storage connection string (defaults to DefaultAzureCredential when omitted).",
    )
    parser.add_argument(
        "--storage-container",
        type=str,
        default=os.environ.get("AZURE_STORAGE_CONTAINER", "vericall-vault").strip() or "vericall-vault",
        help="Azure Blob Storage container name (default: vericall-vault).",
    )
    parser.add_argument(
        "--orchestrator-url",
        type=str,
        default=os.environ.get("ORCHESTRATOR_URL", "").strip(),
        help="Deployed Service A base URL; defaults to origin-relative /api/audits/... paths.",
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
        help="Path to datasets directory containing showcase_media and fixture bundles.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    args = parse_args(argv)

    cosmos_endpoint = args.cosmos_endpoint.strip()
    cosmos_key = args.cosmos_key.strip()
    storage_connection_string = args.storage_connection_string.strip()
    storage_account_url = args.storage_account_url.strip()
    if not storage_account_url and storage_connection_string:
        storage_account_url = _extract_account_url_from_connection_string(storage_connection_string)

    if args.dry_run:
        if not storage_account_url:
            storage_account_url = "https://vericalldryrun.blob.core.windows.net"
        if not cosmos_endpoint:
            cosmos_endpoint = "https://vericalldryrun.documents.azure.com:443/"
    else:
        if not cosmos_endpoint:
            raise SystemExit("ERROR: --cosmos-endpoint (or AZURE_COSMOS_ENDPOINT) is required.")
        if not storage_account_url and not storage_connection_string:
            raise SystemExit(
                "ERROR: --storage-account-url (or AZURE_STORAGE_ACCOUNT_URL) or "
                "--storage-connection-string (or AZURE_STORAGE_CONNECTION_STRING) is required."
            )

    snapshot_path = args.snapshot.expanduser().resolve()
    datasets_dir = args.datasets_dir.expanduser().resolve()

    validated_docs = load_and_validate_showcase_snapshot(
        snapshot_path,
        storage_account_url=storage_account_url,
        storage_container=args.storage_container,
        orchestrator_url=args.orchestrator_url,
        datasets_dir=datasets_dir,
    )
    reports = [pair[0] for pair in validated_docs]
    uploads = collect_showcase_media_uploads(datasets_dir, reports)

    if args.dry_run:
        summary = {
            "mode": "dry_run",
            "cosmos_endpoint": cosmos_endpoint,
            "cosmos_database": args.cosmos_database,
            "cosmos_container": args.cosmos_container,
            "storage_account_url": storage_account_url,
            "storage_container": args.storage_container,
            "cosmos_auth": "account_key" if cosmos_key else "DefaultAzureCredential",
            "storage_auth": (
                "connection_string" if storage_connection_string else "DefaultAzureCredential"
            ),
            "validated_audits": [
                {
                    "audit_id": r.audit_id,
                    "dataset_key": r.dataset_key,
                    "company_name": r.company_name,
                    "cards": len(r.discrepancy_cards),
                    "audio_url": r.audio_url,
                    "pdf_url": r.pdf_url,
                    "azure_pdf_uri": doc["azure_pdf_uri"],
                    "azure_audio_uri": doc["azure_audio_uri"],
                    "gcs_pdf_uri": doc["gcs_pdf_uri"],
                    "gcs_audio_uri": doc["gcs_audio_uri"],
                }
                for r, doc in validated_docs
            ],
            "planned_blob_uploads": [
                {"blob_name": blob_name, "content_type": content_type, "source": str(local_path)}
                for local_path, blob_name, content_type in uploads
            ],
        }
        print(json.dumps(summary, indent=2))
        return 0

    uploaded_count = upload_media_to_azure_blob(
        storage_account_url=storage_account_url,
        storage_connection_string=storage_connection_string,
        container_name=args.storage_container,
        uploads=uploads,
    )
    cosmos_count = upsert_showcase_reports_to_cosmos(
        cosmos_endpoint=cosmos_endpoint,
        cosmos_key=cosmos_key,
        database_name=args.cosmos_database,
        container_name=args.cosmos_container,
        validated_docs=validated_docs,
    )

    print(
        json.dumps(
            {
                "mode": "live_seed",
                "cosmos_database": args.cosmos_database,
                "cosmos_container": args.cosmos_container,
                "storage_container": args.storage_container,
                "blobs_uploaded": uploaded_count,
                "cosmos_docs_upserted": cosmos_count,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
