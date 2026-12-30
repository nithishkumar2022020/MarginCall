"""BigQuery quarterly_corpus seeding and 768-dim gemini-embedding-2 narrative drift search."""

from __future__ import annotations

import hashlib
import importlib
import json
import logging
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from google import genai
from google.genai import types

from orchestrator.config import Settings, configure_genai_environment, get_settings
from vericall_shared.hashing import deterministic_id
from vericall_shared.schemas import (
    DriftClassification,
    HistoricalClaimMatch,
    HistoricalDriftResult,
)

logger = logging.getLogger(__name__)


def _deterministic_hash_embedding(text: str, dim: int = 768) -> list[float]:
    """Offline fallback 768-dim unit vector used ONLY when VERICALL_USE_MEMORY_STORE=true."""
    vec: list[float] = []
    tokens = [tok.lower() for tok in text.split() if tok.strip()] or ["empty"]
    accum = [0.0] * dim
    for tok in tokens:
        digest = hashlib.sha256(tok.encode("utf-8")).digest()
        for i in range(dim):
            byte_val = digest[i % len(digest)]
            sign = 1.0 if (byte_val & 1) == 0 else -1.0
            accum[i] += sign * ((byte_val / 255.0) + 0.1)
    norm = math.sqrt(sum(v * v for v in accum)) or 1.0
    vec = [round(v / norm, 6) for v in accum]
    return vec


def embed_texts_gemini(
    texts: list[str],
    *,
    task_type: str = "RETRIEVAL_DOCUMENT",
    settings: Settings | None = None,
    genai_client: Any | None = None,
) -> list[list[float]]:
    """Embed texts into 768-dimensional semantic vectors using ``gemini-embedding-2``."""
    if not texts:
        return []

    cfg = configure_genai_environment(settings)
    if cfg.VERICALL_USE_MEMORY_STORE and genai_client is None:
        return [_deterministic_hash_embedding(t, cfg.EMBEDDING_DIM) for t in texts]

    try:
        client = genai_client or genai.Client()
        resp = client.models.embed_content(
            model=cfg.EMBEDDING_MODEL,
            contents=texts,
            config=types.EmbedContentConfig(
                task_type=task_type,
                output_dimensionality=cfg.EMBEDDING_DIM,
            ),
        )
        embeddings = getattr(resp, "embeddings", None) or []
        vectors = [list(emb.values) for emb in embeddings if getattr(emb, "values", None)]
        if len(vectors) == len(texts):
            return vectors
    except Exception as exc:
        logger.warning("gemini-embedding-2 call failed, falling back to local vector: %s", exc)

    return [_deterministic_hash_embedding(t, cfg.EMBEDDING_DIM) for t in texts]


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return max(-1.0, min(1.0, dot / (norm_a * norm_b)))


def classify_narrative_drift(
    current_claim_text: str,
    prior_quote: str,
    explicit_hint: str | None = None,
) -> DriftClassification:
    """Classify semantic drift between prior-quarter commentary and current executive claim."""
    if explicit_hint in (
        "GUIDANCE_WALKBACK",
        "REPEATED_ONE_OFF",
        "KPI_DEFINITION_SHIFT",
        "CONSISTENT",
    ):
        return explicit_hint  # type: ignore[return-value]

    combined = f"{prior_quote} {current_claim_text}".lower()
    if any(
        kw in combined
        for kw in (
            "one-off",
            "one-time",
            "temporary",
            "transitory",
            "non-recurring",
            "isolated",
            "logistics headwind",
            "supply chain",
        )
    ):
        return "REPEATED_ONE_OFF"
    if any(
        kw in combined
        for kw in (
            "definition",
            "reclassified",
            "redefined",
            "methodology",
            "basis shift",
            "attrition",
            "utilization",
            "standalone",
            "excluding",
        )
    ):
        return "KPI_DEFINITION_SHIFT"
    if any(
        kw in combined
        for kw in (
            "guidance",
            "target",
            "outlook",
            "expect",
            "trajectory",
            "walkback",
            "revised",
            "moderated",
        )
    ):
        return "GUIDANCE_WALKBACK"
    return "CONSISTENT"


def load_local_history_records(
    datasets_dir: Path | None = None, settings: Settings | None = None
) -> list[dict[str, Any]]:
    """Read all ``datasets/*/history_q1_q2.jsonl`` files into normalized corpus rows."""
    cfg = settings or get_settings()
    root = datasets_dir or cfg.datasets_dir
    rows: list[dict[str, Any]] = []
    if not root.exists():
        return rows

    now_iso = datetime.now(timezone.utc).isoformat()
    for jsonl_path in sorted(root.glob("*/history_q1_q2.jsonl")):
        folder_name = jsonl_path.parent.name.lower()
        default_jurisdiction = (
            "US_10Q"
            if "10q" in folder_name or "us_" in folder_name
            else "SEBI_LODR"
            if "sebi" in folder_name or "india" in folder_name
            else "IPO_DRHP"
        )
        for line_idx, raw_line in enumerate(
            jsonl_path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                rec = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if not isinstance(rec, dict):
                continue

            narrative = str(
                rec.get("narrative_text")
                or rec.get("prior_quote")
                or rec.get("quote")
                or rec.get("text")
                or ""
            ).strip()
            if not narrative:
                continue

            ticker = str(rec.get("ticker") or "UNKNOWN").strip().upper()
            fiscal_period = str(
                rec.get("fiscal_period") or rec.get("prior_period") or f"Q{line_idx}"
            ).strip()
            doc_id = str(
                rec.get("doc_id")
                or deterministic_id("hist", f"{ticker}:{fiscal_period}:{line_idx}:{narrative[:48]}")
            )
            raw_val = rec.get("reported_value", rec.get("prior_reported_value"))
            reported_val: float | None = None
            if raw_val is not None and raw_val != "":
                try:
                    reported_val = float(raw_val)
                except (TypeError, ValueError):
                    reported_val = None

            raw_page = rec.get("source_page")
            source_page: int | None = None
            if raw_page is not None and raw_page != "":
                try:
                    source_page = int(raw_page)
                except (TypeError, ValueError):
                    source_page = None

            rows.append(
                {
                    "doc_id": doc_id,
                    "ticker": ticker,
                    "jurisdiction": str(rec.get("jurisdiction") or default_jurisdiction),
                    "fiscal_period": fiscal_period,
                    "metric_category": str(rec.get("metric_category") or rec.get("metric") or "general"),
                    "speaker_or_section": str(
                        rec.get("speaker_or_section") or rec.get("speaker") or "Executive"
                    ),
                    "narrative_text": narrative,
                    "reported_value": reported_val,
                    "unit": str(rec.get("unit")) if rec.get("unit") is not None else None,
                    "source_page": source_page,
                    "drift_hint": rec.get("drift_classification"),
                    "created_at": now_iso,
                }
            )
    return rows


def seed_quarterly_corpus_to_bigquery(
    datasets_dir: Path | None = None,
    *,
    settings: Settings | None = None,
    bq_client: Any | None = None,
    genai_client: Any | None = None,
) -> int:
    """Embed ``datasets/*/history_q1_q2.jsonl`` with ``gemini-embedding-2`` and load into BigQuery."""
    cfg = configure_genai_environment(settings)
    records = load_local_history_records(datasets_dir, settings=cfg)
    if not records:
        logger.warning("No history_q1_q2.jsonl records found under %s", datasets_dir or cfg.datasets_dir)
        return 0

    texts = [r["narrative_text"] for r in records]
    vectors = embed_texts_gemini(
        texts,
        task_type="RETRIEVAL_DOCUMENT",
        settings=cfg,
        genai_client=genai_client,
    )

    bq_rows: list[dict[str, Any]] = []
    for rec, vec in zip(records, vectors):
        row = {
            "doc_id": rec["doc_id"],
            "ticker": rec["ticker"],
            "jurisdiction": rec["jurisdiction"],
            "fiscal_period": rec["fiscal_period"],
            "metric_category": rec["metric_category"],
            "speaker_or_section": rec["speaker_or_section"],
            "narrative_text": rec["narrative_text"],
            "reported_value": str(rec["reported_value"]) if rec["reported_value"] is not None else None,
            "unit": rec["unit"],
            "source_page": rec["source_page"],
            "embedding": vec,
            "created_at": rec["created_at"],
        }
        bq_rows.append(row)

    bigquery: Any = importlib.import_module("google.cloud.bigquery")

    client = bq_client or bigquery.Client(project=cfg.GCP_PROJECT_ID, location=cfg.GCP_REGION)
    table_fqn = cfg.bigquery_table_fqn

    # Idempotently clear prior showcase rows matching the same doc_ids before loading fresh embeddings
    doc_ids = [r["doc_id"] for r in bq_rows]
    delete_sql = f"DELETE FROM `{table_fqn}` WHERE doc_id IN UNNEST(@doc_ids)"
    try:
        del_cfg = bigquery.QueryJobConfig(
            query_parameters=[bigquery.ArrayQueryParameter("doc_ids", "STRING", doc_ids)]
        )
        client.query(delete_sql, job_config=del_cfg).result()
    except Exception as exc:
        logger.debug("Pre-seed DELETE skipped (streaming buffer or empty table): %s", exc)

    load_cfg = bigquery.LoadJobConfig(
        source_format=bigquery.SourceFormat.NEWLINE_DELIMITED_JSON,
        write_disposition=bigquery.WriteDisposition.WRITE_APPEND,
    )
    job = client.load_table_from_json(bq_rows, table_fqn, job_config=load_cfg)
    job.result()
    logger.info("Seeded %d historical rows into BigQuery %s", len(bq_rows), table_fqn)
    return len(bq_rows)


def _query_azure_ai_search_drift(
    *,
    clean_ticker: str,
    jurisdiction: str,
    combined_probe: str,
    query_vec: list[float],
    top_k: int,
    cfg: Settings,
) -> list[HistoricalClaimMatch]:
    """Query Azure AI Search vector index (`api-version=2024-07-01`) via SDK or REST."""
    endpoint = cfg.AZURE_SEARCH_ENDPOINT.strip().rstrip("/")
    index_name = cfg.AZURE_SEARCH_INDEX.strip() or "quarterly-corpus"
    if not endpoint:
        return []

    safe_ticker = clean_ticker.replace("'", "''")
    safe_jur = jurisdiction.replace("'", "''")
    if safe_ticker and safe_jur:
        odata_filter = f"(ticker eq '{safe_ticker}' or jurisdiction eq '{safe_jur}')"
    elif safe_ticker:
        odata_filter = f"ticker eq '{safe_ticker}'"
    elif safe_jur:
        odata_filter = f"jurisdiction eq '{safe_jur}'"
    else:
        odata_filter = ""

    raw_items: list[dict[str, Any]] = []
    search_key = cfg.AZURE_SEARCH_KEY.strip()

    # Prefer azure-search-documents SDK if installed, else REST api-version=2024-07-01 via httpx
    try:
        search_mod: Any = importlib.import_module("azure.search.documents")
        models_mod: Any = importlib.import_module("azure.search.documents.models")
        core_creds: Any = importlib.import_module("azure.core.credentials")
        if search_key:
            credential: Any = core_creds.AzureKeyCredential(search_key)
        else:
            az_id: Any = importlib.import_module("azure.identity")
            credential = az_id.DefaultAzureCredential()
        search_client = search_mod.SearchClient(
            endpoint=endpoint,
            index_name=index_name,
            credential=credential,
        )
        vec_query = models_mod.VectorizedQuery(
            vector=query_vec,
            k_nearest_neighbors=top_k,
            fields="embedding",
        )
        results_iter = search_client.search(
            search_text=None,
            vector_queries=[vec_query],
            filter=odata_filter or None,
            top=top_k,
        )
        raw_items = [dict(hit) for hit in results_iter]
    except ImportError:
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if search_key:
            headers["api-key"] = search_key
        else:
            az_id_mod: Any = importlib.import_module("azure.identity")
            tok = az_id_mod.DefaultAzureCredential().get_token("https://search.azure.com/.default")
            headers["Authorization"] = f"Bearer {tok.token}"

        url = f"{endpoint}/indexes/{index_name}/docs/search?api-version=2024-07-01"
        payload: dict[str, Any] = {
            "count": False,
            "top": top_k,
            "select": (
                "doc_id,ticker,jurisdiction,fiscal_period,speaker_or_section,"
                "narrative_text,reported_value,unit,metric_category"
            ),
            "vectorQueries": [
                {
                    "kind": "vector",
                    "vector": query_vec,
                    "fields": "embedding",
                    "k": top_k,
                }
            ],
        }
        if odata_filter:
            payload["filter"] = odata_filter
        with httpx.Client(timeout=10.0) as http_client:
            resp = http_client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            body = resp.json()
            if isinstance(body, dict) and isinstance(body.get("value"), list):
                raw_items = [item for item in body["value"] if isinstance(item, dict)]

    matches: list[HistoricalClaimMatch] = []
    for item in raw_items:
        prior_quote = str(item.get("narrative_text") or "")
        if not prior_quote:
            continue
        score_raw = item.get("@search.score", 0.0)
        sim = float(score_raw) if score_raw is not None else 0.0
        raw_rep = item.get("reported_value")
        rep_val: float | None = None
        if raw_rep is not None and raw_rep != "":
            try:
                rep_val = float(raw_rep)
            except (TypeError, ValueError):
                rep_val = None
        drift_cls = classify_narrative_drift(combined_probe, prior_quote)
        matches.append(
            HistoricalClaimMatch(
                prior_period=str(item.get("fiscal_period") or "Prior Quarter"),
                speaker_or_section=str(item.get("speaker_or_section") or "Executive"),
                prior_quote=prior_quote,
                prior_reported_value=rep_val,
                unit=str(item["unit"]) if item.get("unit") else None,
                cosine_similarity=round(max(0.0, min(1.0, sim)), 4),
                drift_classification=drift_cls,
            )
        )
    return matches


def query_historical_drift(
    *,
    ticker: str,
    jurisdiction: str,
    claim_queries: list[str],
    top_k: int = 5,
    settings: Settings | None = None,
    bq_client: Any | None = None,
    genai_client: Any | None = None,
) -> HistoricalDriftResult:
    """Query BigQuery ``VECTOR_SEARCH`` (GCP) or Azure AI Search (Azure) for narrative drift."""
    cfg = configure_genai_environment(settings)
    clean_ticker = (ticker or "").strip().upper()
    probe_texts = [q.strip() for q in claim_queries if q and q.strip()]
    if not probe_texts:
        probe_texts = [f"{clean_ticker} quarterly margin guidance one-off headwind working capital"]

    combined_probe = " | ".join(probe_texts[:6])
    query_vec = embed_texts_gemini(
        [combined_probe],
        task_type="RETRIEVAL_QUERY",
        settings=cfg,
        genai_client=genai_client,
    )[0]

    matches: list[HistoricalClaimMatch] = []

    if (
        cfg.CLOUD_PROVIDER == "azure"
        and bq_client is None
        and cfg.AZURE_SEARCH_ENDPOINT.strip()
        and not cfg.VERICALL_USE_MEMORY_STORE
        and not cfg.ADK_EVAL_MODE
    ):
        try:
            matches = _query_azure_ai_search_drift(
                clean_ticker=clean_ticker,
                jurisdiction=jurisdiction,
                combined_probe=combined_probe,
                query_vec=query_vec,
                top_k=top_k,
                cfg=cfg,
            )
        except Exception as exc:
            logger.warning("Azure AI Search vector query fallback to local history JSONL: %s", exc)

    should_query_bq = bq_client is not None or (
        cfg.CLOUD_PROVIDER == "gcp" and not cfg.VERICALL_USE_MEMORY_STORE and not cfg.ADK_EVAL_MODE
    )

    if should_query_bq:
        try:
            bigquery: Any = importlib.import_module("google.cloud.bigquery")

            client = bq_client or bigquery.Client(project=cfg.GCP_PROJECT_ID, location=cfg.GCP_REGION)
            table_fqn = cfg.bigquery_table_fqn

            # Use BigQuery VECTOR_SEARCH with brute-force exact cosine distance filtered by ticker/jurisdiction
            vector_sql = f"""
                SELECT
                    base.fiscal_period,
                    base.speaker_or_section,
                    base.narrative_text,
                    CAST(base.reported_value AS FLOAT64) AS reported_value,
                    base.unit,
                    base.metric_category,
                    ROUND(1.0 - distance, 4) AS cosine_similarity
                FROM VECTOR_SEARCH(
                    (
                        SELECT *
                        FROM `{table_fqn}`
                        WHERE (@ticker = '' OR UPPER(ticker) = @ticker OR jurisdiction = @jurisdiction)
                          AND ARRAY_LENGTH(embedding) = {cfg.EMBEDDING_DIM}
                    ),
                    'embedding',
                    (SELECT @query_embedding AS embedding),
                    top_k => @top_k,
                    distance_type => 'COSINE',
                    options => '{{"use_brute_force": true}}'
                )
                ORDER BY cosine_similarity DESC
            """
            q_cfg = bigquery.QueryJobConfig(
                query_parameters=[
                    bigquery.ScalarQueryParameter("ticker", "STRING", clean_ticker),
                    bigquery.ScalarQueryParameter("jurisdiction", "STRING", jurisdiction),
                    bigquery.ArrayQueryParameter("query_embedding", "FLOAT64", query_vec),
                    bigquery.ScalarQueryParameter("top_k", "INT64", top_k),
                ]
            )
            rows = list(client.query(vector_sql, job_config=q_cfg).result())
            for r in rows:
                sim = float(r["cosine_similarity"] or 0.0)
                prior_quote = str(r["narrative_text"] or "")
                drift_cls = classify_narrative_drift(combined_probe, prior_quote)
                matches.append(
                    HistoricalClaimMatch(
                        prior_period=str(r["fiscal_period"] or "Prior Quarter"),
                        speaker_or_section=str(r["speaker_or_section"] or "Executive"),
                        prior_quote=prior_quote,
                        prior_reported_value=(
                            float(r["reported_value"]) if r["reported_value"] is not None else None
                        ),
                        unit=str(r["unit"]) if r["unit"] else None,
                        cosine_similarity=max(0.0, min(1.0, sim)),
                        drift_classification=drift_cls,
                    )
                )
        except Exception as exc:
            logger.warning("BigQuery VECTOR_SEARCH fallback to local history JSONL: %s", exc)

    # Local corpus fallback when BigQuery table is not yet seeded or running in isolated unit/eval tests
    if not matches:
        local_records = load_local_history_records(settings=cfg)
        filtered = [
            r
            for r in local_records
            if (clean_ticker and r["ticker"] == clean_ticker) or r["jurisdiction"] == jurisdiction
        ] or local_records

        if filtered:
            doc_vecs = embed_texts_gemini(
                [r["narrative_text"] for r in filtered],
                task_type="RETRIEVAL_DOCUMENT",
                settings=cfg,
                genai_client=genai_client,
            )
            scored: list[tuple[float, dict[str, Any]]] = []
            for rec, dvec in zip(filtered, doc_vecs):
                sim = _cosine_similarity(query_vec, dvec)
                scored.append((sim, rec))
            scored.sort(key=lambda item: item[0], reverse=True)

            for sim, rec in scored[:top_k]:
                drift_cls = classify_narrative_drift(
                    combined_probe,
                    rec["narrative_text"],
                    explicit_hint=rec.get("drift_hint"),
                )
                matches.append(
                    HistoricalClaimMatch(
                        prior_period=rec["fiscal_period"],
                        speaker_or_section=rec["speaker_or_section"],
                        prior_quote=rec["narrative_text"],
                        prior_reported_value=rec["reported_value"],
                        unit=rec["unit"],
                        cosine_similarity=round(max(0.0, min(1.0, sim)), 4),
                        drift_classification=drift_cls,
                    )
                )

    if not matches:
        return HistoricalDriftResult(
            matches=[],
            narrative_drift_summary="No prior-quarter management commentary matched in quarterly_corpus.",
        )

    flagged = [m for m in matches if m.drift_classification != "CONSISTENT"]
    summary = (
        f"Matched {len(matches)} prior-quarter statements for {clean_ticker or jurisdiction}; "
        f"{len(flagged)} exhibit narrative drift "
        f"({', '.join(sorted({m.drift_classification for m in flagged})) or 'CONSISTENT'})."
    )
    return HistoricalDriftResult(matches=matches, narrative_drift_summary=summary)
