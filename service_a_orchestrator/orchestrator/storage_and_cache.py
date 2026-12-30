"""GCS vault storage, PDF forensic extraction, Gemini prefix/explicit caching, and HTTP Range media streaming."""

from __future__ import annotations

import importlib
import io
import json
import logging
import mimetypes
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request, Response, status
from google import genai
from google.genai import types
from pypdf import PdfReader

from orchestrator.config import Settings, configure_genai_environment, get_settings
from vericall_shared.schemas import DatasetKey

logger = logging.getLogger(__name__)


@dataclass
class ExtractedPdfPage:
    page_number: int
    text: str


@dataclass
class PdfForensicExtraction:
    page_count: int
    pages: list[ExtractedPdfPage]
    combined_paginated_text: str
    hidden_text_alerts: list[str] = field(default_factory=list)


# Detect white-on-white RGB/Gray fill operators or microscopic font sizes in raw PDF content streams
_PDF_WHITE_FILL_RE = re.compile(
    rb"(?:(?<!\d)(?:1(?:\.0+)?\s+1(?:\.0+)?\s+1(?:\.0+)?|0\.99\d*\s+0\.99\d*\s+0\.99\d*)\s+rg"
    rb"|(?<!\d)1(?:\.0+)?\s+g)\b"
)
_PDF_MICRO_FONT_RE = re.compile(rb"(?<!\d)(?:0(?:\.\d+)?|1(?:\.0+)?)\s+Tf\b")


def extract_pdf_pages_and_forensics(pdf_bytes: bytes) -> PdfForensicExtraction:
    """Extract 1-indexed page texts via pypdf and inspect content streams for white-on-white injection."""
    if not pdf_bytes or not pdf_bytes.lstrip().startswith(b"%PDF"):
        raise ValueError("Invalid or empty PDF payload: missing %PDF header.")
    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
        raw_pages = list(reader.pages)
    except Exception as exc:
        raise ValueError(f"Invalid or corrupted PDF file: {exc}") from exc
    if not raw_pages:
        raise ValueError("Uploaded PDF contains zero readable pages.")

    pages: list[ExtractedPdfPage] = []
    hidden_alerts: list[str] = []
    chunks: list[str] = []

    for idx, page in enumerate(raw_pages, start=1):
        try:
            page_text = (page.extract_text() or "").strip()
        except Exception as exc:
            raise ValueError(f"Corrupted PDF page stream on page {idx}: {exc}") from exc
        pages.append(ExtractedPdfPage(page_number=idx, text=page_text))
        chunks.append(f"=== [STATUTORY FILING PAGE {idx}] ===\n{page_text}")

        # Inspect raw content stream for hidden white-on-white or 0pt/1pt font steganography
        try:
            contents = page.get_contents()
            raw_stream = b""
            if contents is not None:
                if isinstance(contents, list):
                    raw_stream = b"\n".join(
                        obj.get_data() for obj in contents if hasattr(obj, "get_data")
                    )
                elif hasattr(contents, "get_data"):
                    raw_stream = contents.get_data()
            if raw_stream:
                has_text_ops = b"Tj" in raw_stream or b"TJ" in raw_stream
                if has_text_ops and _PDF_MICRO_FONT_RE.search(raw_stream):
                    hidden_alerts.append(f"page_{idx}_microscopic_font_stream")
                if (
                    has_text_ops
                    and _PDF_WHITE_FILL_RE.search(raw_stream)
                    and _PDF_MICRO_FONT_RE.search(raw_stream)
                ):
                    hidden_alerts.append(f"page_{idx}_white_on_white_hidden_text")
        except Exception:
            continue

    return PdfForensicExtraction(
        page_count=len(pages),
        pages=pages,
        combined_paginated_text="\n\n".join(chunks),
        hidden_text_alerts=hidden_alerts,
    )


# ---------------------------------------------------------------------------
# Dataset Media Discovery & GCS Vault Upload
# ---------------------------------------------------------------------------

_DATASET_FOLDER_MAP: dict[DatasetKey, str] = {
    "US_10Q": "us_10q_sample",
    "SEBI_LODR": "india_sebi_sample",
    "IPO_DRHP": "ipo_drhp_sample",
}


def resolve_showcase_dataset_bundle(
    dataset_key: DatasetKey,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Resolve local PDF, audio, history JSONL, and metadata for one of the 3 showcase datasets."""
    cfg = settings or get_settings()
    ds_root = cfg.datasets_dir
    manifest_path = ds_root / "manifest.json"

    if manifest_path.is_file():
        try:
            raw_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            entries = (
                raw_manifest.get("datasets", []) if isinstance(raw_manifest, dict) else raw_manifest
            )
            if isinstance(entries, dict) and dataset_key in entries:
                entry = dict(entries[dataset_key])
                entry.setdefault("dataset_key", dataset_key)
                return _normalize_bundle_paths(entry, ds_root, dataset_key)
            if isinstance(entries, list):
                for item in entries:
                    if isinstance(item, dict) and item.get("dataset_key") == dataset_key:
                        return _normalize_bundle_paths(dict(item), ds_root, dataset_key)
        except Exception as exc:
            logger.warning("Failed reading datasets/manifest.json: %s", exc)

    folder = ds_root / _DATASET_FOLDER_MAP[dataset_key]
    ground_truth_path = folder / "ground_truth.json"
    meta: dict[str, Any] = {"dataset_key": dataset_key}
    if ground_truth_path.is_file():
        try:
            gt = json.loads(ground_truth_path.read_text(encoding="utf-8"))
            if isinstance(gt, dict):
                meta.update(gt)
        except Exception:
            pass
    return _normalize_bundle_paths(meta, ds_root, dataset_key)


def _normalize_bundle_paths(
    entry: dict[str, Any],
    ds_root: Path,
    dataset_key: DatasetKey,
) -> dict[str, Any]:
    folder = ds_root / _DATASET_FOLDER_MAP[dataset_key]

    def _resolve_file(raw_val: Any, fallbacks: list[str]) -> Path | None:
        if isinstance(raw_val, str) and raw_val.strip():
            cand = Path(raw_val.strip())
            if cand.is_file():
                return cand
            for base in (ds_root, ds_root.parent, folder):
                joined = (base / cand).resolve()
                if joined.is_file():
                    return joined
        for fb in fallbacks:
            cand = folder / fb
            if cand.is_file():
                return cand
        return None

    pdf_path = _resolve_file(entry.get("pdf_path"), ["filing.pdf"])
    audio_path = _resolve_file(entry.get("audio_path"), ["audio.wav", "audio.mp3"])
    history_path = _resolve_file(entry.get("history_jsonl_path"), ["history_q1_q2.jsonl"])
    gt_path = _resolve_file(entry.get("ground_truth_path"), ["ground_truth.json"])

    entry["pdf_resolved_path"] = pdf_path
    entry["audio_resolved_path"] = audio_path
    entry["history_resolved_path"] = history_path
    entry["ground_truth_resolved_path"] = gt_path
    return entry


def detect_audio_mime_type(filename_or_path: str, audio_bytes: bytes | None = None) -> str:
    """Determine accurate audio MIME type for Gemini multimodal & browser wavesurfer playback."""
    lower = filename_or_path.lower()
    if lower.endswith(".mp3"):
        return "audio/mpeg"
    if lower.endswith(".wav"):
        return "audio/wav"
    if lower.endswith(".m4a"):
        return "audio/mp4"
    if lower.endswith(".ogg"):
        return "audio/ogg"
    if audio_bytes:
        if audio_bytes[:4] == b"RIFF":
            return "audio/wav"
        if audio_bytes[:3] == b"ID3" or audio_bytes[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
            return "audio/mpeg"
    guessed, _ = mimetypes.guess_type(filename_or_path)
    return guessed or "audio/wav"


def _get_azure_blob_service_client(cfg: Settings) -> tuple[Any, Any] | tuple[None, None]:
    """Return ``(BlobServiceClient, blob_module)`` when Azure Blob Storage is configured."""
    conn_str = cfg.AZURE_STORAGE_CONNECTION_STRING.strip()
    account_url = cfg.AZURE_STORAGE_ACCOUNT_URL.strip()
    if not conn_str and not account_url:
        return None, None
    blob_mod: Any = importlib.import_module("azure.storage.blob")
    if conn_str:
        return blob_mod.BlobServiceClient.from_connection_string(conn_str), blob_mod
    azure_identity: Any = importlib.import_module("azure.identity")
    credential = azure_identity.DefaultAzureCredential()
    return blob_mod.BlobServiceClient(account_url=account_url, credential=credential), blob_mod


def persist_and_upload_audit_media(
    audit_id: str,
    *,
    pdf_bytes: bytes,
    audio_bytes: bytes,
    audio_mime_type: str = "audio/wav",
    settings: Settings | None = None,
) -> dict[str, str]:
    """Persist audit PDF + audio locally for fast Range streaming AND upload to GCS or Azure Blob vault."""
    cfg = settings or get_settings()
    audio_ext = ".mp3" if "mpeg" in audio_mime_type or "mp3" in audio_mime_type else ".wav"

    audit_cache_dir = cfg.local_media_cache_dir / audit_id
    audit_cache_dir.mkdir(parents=True, exist_ok=True)
    local_pdf = audit_cache_dir / "filing.pdf"
    local_audio = audit_cache_dir / f"audio{audio_ext}"
    local_pdf.write_bytes(pdf_bytes)
    local_audio.write_bytes(audio_bytes)

    # Record metadata sidecar so media Range endpoint knows exact audio filename/mime
    meta_file = audit_cache_dir / "media_meta.json"
    result: dict[str, str] = {
        "local_pdf_path": str(local_pdf),
        "local_audio_path": str(local_audio),
        "audio_mime_type": audio_mime_type,
        "gcs_pdf_uri": "",
        "gcs_audio_uri": "",
    }

    if cfg.CLOUD_PROVIDER == "azure":
        should_upload_azure = (
            not cfg.VERICALL_SKIP_GCS_UPLOAD
            and not cfg.VERICALL_USE_MEMORY_STORE
            and not cfg.ADK_EVAL_MODE
            and bool(cfg.AZURE_STORAGE_CONTAINER.strip())
            and bool(
                cfg.AZURE_STORAGE_CONNECTION_STRING.strip() or cfg.AZURE_STORAGE_ACCOUNT_URL.strip()
            )
        )
        if should_upload_azure:
            try:
                blob_service, blob_mod = _get_azure_blob_service_client(cfg)
                if blob_service is not None and blob_mod is not None:
                    container_name = cfg.AZURE_STORAGE_CONTAINER.strip()
                    container_client = blob_service.get_container_client(container_name)
                    pdf_blob_name = f"audits/{audit_id}/filing.pdf"
                    audio_blob_name = f"audits/{audit_id}/audio{audio_ext}"

                    pdf_client = container_client.get_blob_client(pdf_blob_name)
                    pdf_client.upload_blob(
                        pdf_bytes,
                        overwrite=True,
                        content_settings=blob_mod.ContentSettings(content_type="application/pdf"),
                    )
                    audio_client = container_client.get_blob_client(audio_blob_name)
                    audio_client.upload_blob(
                        audio_bytes,
                        overwrite=True,
                        content_settings=blob_mod.ContentSettings(content_type=audio_mime_type),
                    )
                    result["gcs_pdf_uri"] = str(pdf_client.url)
                    result["gcs_audio_uri"] = str(audio_client.url)
                    result["azure_pdf_uri"] = str(pdf_client.url)
                    result["azure_audio_uri"] = str(audio_client.url)
            except Exception as exc:
                logger.warning("Azure Blob vault upload skipped for audit %s: %s", audit_id, exc)
        meta_file.write_text(json.dumps(result, indent=2), encoding="utf-8")
        return result

    should_upload_gcs = (
        not cfg.VERICALL_SKIP_GCS_UPLOAD
        and not cfg.VERICALL_USE_MEMORY_STORE
        and not cfg.ADK_EVAL_MODE
        and bool(cfg.GCS_VAULT_BUCKET)
    )

    if should_upload_gcs:
        try:
            storage: Any = importlib.import_module("google.cloud.storage")

            storage_client = storage.Client(project=cfg.GCP_PROJECT_ID)
            bucket = storage_client.bucket(cfg.GCS_VAULT_BUCKET)

            pdf_blob_name = f"audits/{audit_id}/filing.pdf"
            audio_blob_name = f"audits/{audit_id}/audio{audio_ext}"

            pdf_blob = bucket.blob(pdf_blob_name)
            pdf_blob.upload_from_string(pdf_bytes, content_type="application/pdf")

            audio_blob = bucket.blob(audio_blob_name)
            audio_blob.upload_from_string(audio_bytes, content_type=audio_mime_type)

            result["gcs_pdf_uri"] = f"gs://{cfg.GCS_VAULT_BUCKET}/{pdf_blob_name}"
            result["gcs_audio_uri"] = f"gs://{cfg.GCS_VAULT_BUCKET}/{audio_blob_name}"
        except Exception as exc:
            logger.warning("GCS vault upload skipped for audit %s: %s", audit_id, exc)

    meta_file.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


# ---------------------------------------------------------------------------
# Multimodal Part Builders & Gemini Caching Helpers
# ---------------------------------------------------------------------------


def build_media_part(
    *,
    gcs_uri: str = "",
    raw_bytes: bytes | None = None,
    local_path: str | Path | None = None,
    mime_type: str,
    settings: Settings | None = None,
) -> types.Part:
    """Build deterministic ``types.Part.from_uri`` on GCP ``gs://``, or inline ``from_bytes`` otherwise."""
    cfg = settings or get_settings()
    is_gs_uri = bool(gcs_uri and gcs_uri.startswith("gs://"))
    if cfg.CLOUD_PROVIDER != "azure" and cfg.effective_use_enterprise and is_gs_uri:
        return types.Part.from_uri(file_uri=gcs_uri, mime_type=mime_type)

    if raw_bytes is not None:
        return types.Part.from_bytes(data=raw_bytes, mime_type=mime_type)
    if local_path is not None:
        path_obj = Path(local_path)
        if path_obj.is_file():
            return types.Part.from_bytes(data=path_obj.read_bytes(), mime_type=mime_type)
    if cfg.CLOUD_PROVIDER != "azure" and is_gs_uri:
        return types.Part.from_uri(file_uri=gcs_uri, mime_type=mime_type)
    raise ValueError(f"No media source available for mime_type={mime_type}")


def create_explicit_pdf_citation_cache(
    *,
    pdf_part: types.Part,
    paginated_text: str,
    audit_id: str,
    ttl_seconds: int = 3600,
    settings: Settings | None = None,
) -> str | None:
    """Create optional explicit cache on ``gemini-3.8-flash`` for rapid multi-query PDF citation lookups.

    Note: Gemini 4 models (``gemini-4-neon``, ``gemini-4-carbon``) use automatic implicit prefix
    caching via ``static_instruction`` + deterministic leading ``Part`` prefixes. Explicit
    ``client.caches.create`` is specifically supported on ``gemini-3.8-flash``.
    """
    cfg = configure_genai_environment(settings)
    try:
        client = genai.Client()
        cache = client.caches.create(
            model=cfg.EXPLICIT_CACHE_MODEL,
            config=types.CreateCachedContentConfig(
                contents=[
                    types.Content(
                        role="user",
                        parts=[
                            pdf_part,
                            types.Part.from_text(text=paginated_text),
                        ],
                    )
                ],
                system_instruction=(
                    "You are a statutory filing page citation verifier. Cite exact 1-indexed "
                    "page numbers, table headers, and verbatim figures from the cached filing."
                ),
                display_name=f"vericall-pdf-{audit_id[:24]}",
                ttl=f"{ttl_seconds}s",
            ),
        )
        return cache.name
    except Exception as exc:
        logger.debug("Explicit gemini-3.8-flash cache skipped (below min tokens or offline): %s", exc)
        return None


# ---------------------------------------------------------------------------
# FastAPI HTTP Range-Capable Media Streaming (RFC 9110)
# ---------------------------------------------------------------------------

_RANGE_HEADER_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def load_audit_media_bytes(
    audit_id: str,
    kind: str,
    *,
    dataset_key: DatasetKey | None = None,
    settings: Settings | None = None,
) -> tuple[bytes, str, str]:
    """Load PDF or audio bytes for ``audit_id`` from local cache, showcase datasets, or GCS vault."""
    cfg = settings or get_settings()
    if kind not in ("pdf", "audio"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported media kind: {kind!r}. Expected 'pdf' or 'audio'.",
        )

    # 1. Check local audit media cache
    audit_cache_dir = cfg.local_media_cache_dir / audit_id
    if audit_cache_dir.is_dir():
        if kind == "pdf":
            pdf_file = audit_cache_dir / "filing.pdf"
            if pdf_file.is_file():
                return pdf_file.read_bytes(), "application/pdf", f"{audit_id}-filing.pdf"
        else:
            for cand in (audit_cache_dir / "audio.wav", audit_cache_dir / "audio.mp3"):
                if cand.is_file():
                    data = cand.read_bytes()
                    mime = detect_audio_mime_type(cand.name, data)
                    return data, mime, f"{audit_id}-{cand.name}"

    # 2. Infer dataset key for showcase / preview IDs
    inferred_ds = dataset_key
    if inferred_ds is None:
        upper_id = audit_id.upper()
        for ds_candidate in ("US_10Q", "SEBI_LODR", "IPO_DRHP"):
            if ds_candidate in upper_id or ds_candidate.replace("_", "-") in upper_id:
                inferred_ds = ds_candidate  # type: ignore[assignment]
                break

    # 3. Prefer cloud vault (Azure Blob Storage or Google Cloud Storage) in production,
    # caching locally for <1ms subsequent Range slices. Skipped in memory/eval offline modes.
    vault_ids = [audit_id]
    if inferred_ds is not None and audit_id.lower().startswith(("showcase_", "showcase-")):
        canonical_showcase_id = f"showcase_{inferred_ds.lower()}"
        if canonical_showcase_id not in vault_ids:
            vault_ids.append(canonical_showcase_id)

    candidates: list[str] = []
    for vid in vault_ids:
        if kind == "pdf":
            candidates.append(f"audits/{vid}/filing.pdf")
        else:
            candidates.extend([f"audits/{vid}/audio.wav", f"audits/{vid}/audio.mp3"])

    if (
        cfg.CLOUD_PROVIDER == "azure"
        and not cfg.VERICALL_USE_MEMORY_STORE
        and not cfg.ADK_EVAL_MODE
        and bool(cfg.AZURE_STORAGE_CONTAINER.strip())
        and bool(cfg.AZURE_STORAGE_CONNECTION_STRING.strip() or cfg.AZURE_STORAGE_ACCOUNT_URL.strip())
    ):
        try:
            blob_service, _ = _get_azure_blob_service_client(cfg)
            if blob_service is not None:
                container_client = blob_service.get_container_client(cfg.AZURE_STORAGE_CONTAINER.strip())
                for blob_name in candidates:
                    blob_client = container_client.get_blob_client(blob_name)
                    if blob_client.exists():
                        data = bytes(blob_client.download_blob().readall())
                        audit_cache_dir.mkdir(parents=True, exist_ok=True)
                        local_copy = audit_cache_dir / Path(blob_name).name
                        local_copy.write_bytes(data)
                        mime = (
                            "application/pdf"
                            if kind == "pdf"
                            else detect_audio_mime_type(blob_name, data)
                        )
                        return data, mime, f"{audit_id}-{Path(blob_name).name}"
        except Exception as exc:
            logger.warning("Azure Blob media lookup failed for %s/%s: %s", audit_id, kind, exc)
    elif (
        cfg.CLOUD_PROVIDER == "gcp"
        and not cfg.VERICALL_USE_MEMORY_STORE
        and not cfg.ADK_EVAL_MODE
        and cfg.GCS_VAULT_BUCKET
    ):
        try:
            storage: Any = importlib.import_module("google.cloud.storage")

            storage_client = storage.Client(project=cfg.GCP_PROJECT_ID)
            bucket = storage_client.bucket(cfg.GCS_VAULT_BUCKET)

            for blob_name in candidates:
                blob = bucket.blob(blob_name)
                if blob.exists():
                    data = blob.download_as_bytes()
                    audit_cache_dir.mkdir(parents=True, exist_ok=True)
                    local_copy = audit_cache_dir / Path(blob_name).name
                    local_copy.write_bytes(data)
                    mime = (
                        "application/pdf" if kind == "pdf" else detect_audio_mime_type(blob_name, data)
                    )
                    return data, mime, f"{audit_id}-{Path(blob_name).name}"
        except Exception as exc:
            logger.warning("GCS media lookup failed for %s/%s: %s", audit_id, kind, exc)

    # 4. Check real full-length showcase_media bundles (HP Inc., Infosys, Fractal PDFs & MP3s)
    showcase_candidates: list[str] = []
    lower_audit_id = audit_id.lower()
    if lower_audit_id in {"showcase_us_10q", "showcase_sebi_lodr", "showcase_ipo_drhp"}:
        showcase_candidates.append(lower_audit_id)
    if inferred_ds is not None:
        canonical_sc = f"showcase_{inferred_ds.lower()}"
        if canonical_sc not in showcase_candidates:
            showcase_candidates.append(canonical_sc)

    for showcase_id in showcase_candidates:
        sc_dir = cfg.datasets_dir / "showcase_media" / showcase_id
        if not sc_dir.is_dir():
            continue
        if kind == "pdf":
            sc_pdf = sc_dir / "filing.pdf"
            if sc_pdf.is_file():
                return sc_pdf.read_bytes(), "application/pdf", f"{showcase_id}-filing.pdf"
        else:
            for audio_name in ("audio.mp3", "audio.wav"):
                sc_audio = sc_dir / audio_name
                if sc_audio.is_file():
                    data = sc_audio.read_bytes()
                    mime = detect_audio_mime_type(sc_audio.name, data)
                    return data, mime, f"{showcase_id}-{sc_audio.name}"

    # 5. Fallback to local golden dataset bundles (used when showcase_media/GCS object absent)
    if inferred_ds is not None:
        bundle = resolve_showcase_dataset_bundle(inferred_ds, settings=cfg)
        if kind == "pdf":
            pdf_path: Path | None = bundle.get("pdf_resolved_path")
            if pdf_path and pdf_path.is_file():
                return pdf_path.read_bytes(), "application/pdf", f"{inferred_ds.lower()}-filing.pdf"
        else:
            audio_path: Path | None = bundle.get("audio_resolved_path")
            if audio_path and audio_path.is_file():
                data = audio_path.read_bytes()
                mime = detect_audio_mime_type(audio_path.name, data)
                return data, mime, f"{inferred_ds.lower()}-{audio_path.name}"

    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"Media '{kind}' not found for audit '{audit_id}'.",
    )


def build_http_range_response(
    request: Request,
    *,
    data: bytes,
    media_type: str,
    filename: str,
) -> Response:
    """Build an RFC 9110 HTTP Range-capable response for wavesurfer.js seeking & PdfDeepViewer."""
    total_len = len(data)
    base_headers = {
        "Accept-Ranges": "bytes",
        "Content-Disposition": f'inline; filename="{filename}"',
        "Cache-Control": "private, no-store, no-transform",
        "Access-Control-Expose-Headers": "Accept-Ranges, Content-Range, Content-Length, Content-Type",
    }

    range_header = request.headers.get("range") or request.headers.get("Range")
    if not range_header or total_len == 0:
        headers = {**base_headers, "Content-Length": str(total_len)}
        body = b"" if request.method.upper() == "HEAD" else data
        return Response(
            content=body, status_code=status.HTTP_200_OK, media_type=media_type, headers=headers
        )

    match = _RANGE_HEADER_RE.match(range_header.strip())
    if not match:
        raise HTTPException(
            status_code=status.HTTP_416_RANGE_NOT_SATISFIABLE,
            detail="Invalid Range header syntax.",
            headers={"Content-Range": f"bytes */{total_len}"},
        )

    start_str, end_str = match.groups()
    if start_str == "" and end_str == "":
        raise HTTPException(
            status_code=status.HTTP_416_RANGE_NOT_SATISFIABLE,
            detail="Empty byte range.",
            headers={"Content-Range": f"bytes */{total_len}"},
        )

    if start_str == "":
        # Suffix byte range: bytes=-500
        suffix_len = int(end_str)
        start = max(0, total_len - suffix_len)
        end = total_len - 1
    else:
        start = int(start_str)
        end = int(end_str) if end_str != "" else total_len - 1

    if start >= total_len or start > end:
        raise HTTPException(
            status_code=status.HTTP_416_RANGE_NOT_SATISFIABLE,
            detail="Requested byte range out of bounds.",
            headers={"Content-Range": f"bytes */{total_len}"},
        )

    end = min(end, total_len - 1)
    sliced = data[start : end + 1]
    headers = {
        **base_headers,
        "Content-Range": f"bytes {start}-{end}/{total_len}",
        "Content-Length": str(len(sliced)),
    }
    body = b"" if request.method.upper() == "HEAD" else sliced
    return Response(
        content=body,
        status_code=status.HTTP_206_PARTIAL_CONTENT,
        media_type=media_type,
        headers=headers,
    )
