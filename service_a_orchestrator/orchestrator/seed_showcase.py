"""CLI seeder populating BigQuery quarterly_corpus, GCS media vault, and all 3 showcase AuditReports."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path
from typing import Sequence

from orchestrator.bigquery_drift import seed_quarterly_corpus_to_bigquery
from orchestrator.config import Settings, configure_genai_environment
from orchestrator.firestore_repo import get_audit_repository
from orchestrator.storage_and_cache import resolve_showcase_dataset_bundle
from orchestrator.workflow import execute_forensic_audit_pipeline
from vericall_shared.schemas import AuditReport, DatasetKey

logger = logging.getLogger(__name__)

SHOWCASE_DATASETS: tuple[DatasetKey, ...] = ("US_10Q", "SEBI_LODR", "IPO_DRHP")

SHOWCASE_AUDIT_IDS: dict[DatasetKey, str] = {
    "US_10Q": "showcase_us_10q",
    "SEBI_LODR": "showcase_sebi_lodr",
    "IPO_DRHP": "showcase_ipo_drhp",
}


async def seed_all_showcases(
    *,
    datasets: Sequence[DatasetKey] = SHOWCASE_DATASETS,
    mode: str = "thorough",
    skip_bigquery: bool = False,
    allow_local_math_fallback: bool = False,
    settings: Settings | None = None,
) -> list[AuditReport]:
    """Seed BigQuery ``quarterly_corpus``, upload PDF/audio to GCS, and seal showcase AuditReports in Firestore."""
    cfg = configure_genai_environment(settings)
    repo = get_audit_repository()

    if not skip_bigquery and not cfg.VERICALL_USE_MEMORY_STORE:
        seeded_rows = seed_quarterly_corpus_to_bigquery(cfg.datasets_dir, settings=cfg)
        logger.info("BigQuery quarterly_corpus seeded with %d rows.", seeded_rows)

    sealed_reports: list[AuditReport] = []
    for ds_key in datasets:
        bundle = resolve_showcase_dataset_bundle(ds_key, settings=cfg)
        pdf_path: Path | None = bundle.get("pdf_resolved_path")
        audio_path: Path | None = bundle.get("audio_resolved_path")

        if not pdf_path or not pdf_path.is_file():
            raise FileNotFoundError(
                f"Showcase PDF missing for {ds_key} under {cfg.datasets_dir} (got {pdf_path})"
            )
        if not audio_path or not audio_path.is_file():
            raise FileNotFoundError(
                f"Showcase audio missing for {ds_key} under {cfg.datasets_dir} (got {audio_path})"
            )

        audit_id = SHOWCASE_AUDIT_IDS[ds_key]
        company_name = str(bundle.get("company_name") or "")
        ticker = str(bundle.get("ticker") or "")
        fiscal_period = str(bundle.get("fiscal_period") or "")

        logger.info(
            "Running full ADK 2.x showcase audit for %s (%s / %s) -> %s",
            ds_key,
            company_name,
            ticker,
            audit_id,
        )
        report = await execute_forensic_audit_pipeline(
            dataset_key=ds_key,
            pdf_bytes=pdf_path.read_bytes(),
            audio_bytes=audio_path.read_bytes(),
            audio_filename=audio_path.name,
            audit_id=audit_id,
            owner_uid="PUBLIC_SHOWCASE",
            is_showcase=True,
            mode=mode,
            company_name=company_name,
            ticker=ticker,
            fiscal_period=fiscal_period,
            repository=repo,
            settings=cfg,
            allow_local_math_fallback=allow_local_math_fallback,
        )
        sealed_reports.append(report)
        logger.info(
            "Sealed %s (%s): credibility=%d, cards=%d, critic_passes=%d, trace=%s",
            report.audit_id,
            report.dataset_key,
            report.executive_credibility_index,
            len(report.discrepancy_cards),
            report.critic_passes_completed,
            report.cloud_trace_id or "local",
        )

    return sealed_reports


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Seed VeriCall BigQuery corpus, GCS media vault, and Firestore showcase AuditReports."
    )
    parser.add_argument(
        "--dataset",
        action="append",
        choices=list(SHOWCASE_DATASETS),
        help="Optional subset of showcase dataset keys to seed (defaults to all 3).",
    )
    parser.add_argument(
        "--mode",
        choices=["fast", "thorough"],
        default="thorough",
        help="Critique depth mode (default: thorough).",
    )
    parser.add_argument(
        "--skip-bigquery",
        action="store_true",
        help="Skip seeding BigQuery quarterly_corpus.",
    )
    parser.add_argument(
        "--allow-local-math-fallback",
        action="store_true",
        help="Allow deterministic local Python Decimal fallback if Service B URL is unreachable.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    args = _parse_args(argv)
    target_datasets: Sequence[DatasetKey] = tuple(args.dataset) if args.dataset else SHOWCASE_DATASETS

    reports = asyncio.run(
        seed_all_showcases(
            datasets=target_datasets,
            mode=args.mode,
            skip_bigquery=args.skip_bigquery,
            allow_local_math_fallback=args.allow_local_math_fallback,
        )
    )

    summary = [
        {
            "audit_id": r.audit_id,
            "dataset_key": r.dataset_key,
            "company_name": r.company_name,
            "ticker": r.ticker,
            "executive_credibility_index": r.executive_credibility_index,
            "discrepancy_card_count": len(r.discrepancy_cards),
            "critic_passes_completed": r.critic_passes_completed,
            "model_armor_status": r.model_armor_status,
            "cloud_trace_url": r.cloud_trace_url,
        }
        for r in reports
    ]
    print(json.dumps({"seeded_showcases": summary}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
