"""Level 2 Gatekeeper tests for historical JSONL loading, drift taxonomy, and 768-dim BigQuery search."""

from __future__ import annotations

import importlib
import json
import math
import os
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from vericall_shared.schemas import HistoricalDriftResult

_TRUTHY = frozenset({"1", "true", "yes", "on"})


def _ensure_app_root_on_syspath() -> None:
    app_root = os.getenv("VERICALL_APP_ROOT", "").strip()
    if not app_root:
        return
    root = Path(app_root).resolve()
    for subdir in ("shared", "service_a_orchestrator", "service_b_verifier"):
        candidate = root / subdir
        if candidate.is_dir() and str(candidate) not in sys.path:
            sys.path.insert(0, str(candidate))


def _load_drift_and_config() -> tuple[ModuleType, ModuleType]:
    _ensure_app_root_on_syspath()
    try:
        drift_mod = importlib.import_module("orchestrator.bigquery_drift")
        config_mod = importlib.import_module("orchestrator.config")
        return drift_mod, config_mod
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


class TestHistoricalDriftTaxonomyAndOfflineCorpus:
    """Verify load_local_history_records, classify_narrative_drift, and 768-dim query_historical_drift."""

    @pytest.mark.parametrize(
        ("current_claim", "prior_quote", "explicit_hint", "expected_class"),
        [
            (
                "Port congestion surprised us as an isolated event this quarter.",
                "Temporary one-time logistics headwind impacted Q1 gross margin by 90 bps.",
                None,
                "REPEATED_ONE_OFF",
            ),
            (
                "Voluntary attrition improved to 11.4% under our updated methodology.",
                "Attrition metric redefined to exclude first-year trainees and standalone contractors.",
                None,
                "KPI_DEFINITION_SHIFT",
            ),
            (
                "We moderated full-year operating margin outlook to 17.5%.",
                "We reaffirm our full-year margin guidance target of 21.0% to 22.0%.",
                None,
                "GUIDANCE_WALKBACK",
            ),
            (
                "R&D investment remained disciplined at 14.2% of quarterly revenue.",
                "Quarterly R&D spend stood at 14.1% of revenue in Q2.",
                None,
                "CONSISTENT",
            ),
            (
                "General revenue update.",
                "General prior quarter update.",
                "KPI_DEFINITION_SHIFT",
                "KPI_DEFINITION_SHIFT",
            ),
        ],
    )
    def test_classify_narrative_drift_covers_all_four_classes(
        self,
        current_claim: str,
        prior_quote: str,
        explicit_hint: str | None,
        expected_class: str,
    ) -> None:
        drift_mod, _ = _load_drift_and_config()
        verdict = drift_mod.classify_narrative_drift(
            current_claim,
            prior_quote,
            explicit_hint=explicit_hint,
        )
        assert verdict == expected_class

    def test_load_local_history_records_from_golden_datasets_and_synthetic_tree(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        drift_mod, config_mod = _load_drift_and_config()
        monkeypatch.setenv("ADK_EVAL_MODE", "true")
        cfg = config_mod.Settings(VERICALL_USE_MEMORY_STORE=True, ADK_EVAL_MODE=True)

        # 1. Validate against real golden datasets directory
        golden_dir = _resolve_datasets_dir()
        golden_records = drift_mod.load_local_history_records(golden_dir, settings=cfg)
        assert len(golden_records) >= 6, (
            f"Expected >=6 historical JSONL rows across 3 golden datasets, got {len(golden_records)}"
        )
        jurisdictions_seen = {rec["jurisdiction"] for rec in golden_records}
        assert {"US_10Q", "SEBI_LODR", "IPO_DRHP"} <= jurisdictions_seen

        # 2. Validate deterministic doc_id & normalization on controlled JSONL fixtures
        sample_dir = tmp_path / "us_10q_sample"
        sample_dir.mkdir(parents=True)
        jsonl_rows = [
            {
                "ticker": "nvda",
                "fiscal_period": "Q1 FY2026",
                "speaker_or_section": "CFO",
                "narrative_text": "One-time temporary logistics headwind expected to clear in Q2.",
                "reported_value": "18.90",
                "unit": "%",
                "source_page": "6",
            },
            {
                "ticker": "NVDA",
                "fiscal_period": "Q2 FY2026",
                "speaker_or_section": "MD&A",
                "prior_quote": "Transitory supply chain headwind weighed on gross margin.",
                "prior_reported_value": 18.25,
                "unit": "%",
            },
        ]
        (sample_dir / "history_q1_q2.jsonl").write_text(
            "\n".join(json.dumps(r) for r in jsonl_rows) + "\n\n",
            encoding="utf-8",
        )

        loaded_first = drift_mod.load_local_history_records(tmp_path, settings=cfg)
        loaded_second = drift_mod.load_local_history_records(tmp_path, settings=cfg)
        assert len(loaded_first) == 2
        assert [r["doc_id"] for r in loaded_first] == [r["doc_id"] for r in loaded_second]
        assert loaded_first[0]["ticker"] == "NVDA"
        assert loaded_first[0]["jurisdiction"] == "US_10Q"
        assert loaded_first[0]["reported_value"] == pytest.approx(18.90)
        assert loaded_first[0]["source_page"] == 6

    def test_offline_768d_query_historical_drift_across_all_drift_archetypes(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        drift_mod, config_mod = _load_drift_and_config()

        # Build isolated 4-class corpus to verify offline 768-dim retrieval & classification
        for folder, rows in (
            (
                "us_10q_sample",
                [
                    {
                        "ticker": "ACME",
                        "jurisdiction": "US_10Q",
                        "fiscal_period": "Q1 FY2026",
                        "speaker_or_section": "CFO",
                        "narrative_text": "Temporary one-time port logistics headwind reduced gross margin.",
                        "reported_value": 41.8,
                        "unit": "%",
                    },
                    {
                        "ticker": "ACME",
                        "jurisdiction": "US_10Q",
                        "fiscal_period": "Q2 FY2026",
                        "speaker_or_section": "CEO",
                        "narrative_text": "R&D spend remained stable at 14.2% of quarterly revenue.",
                        "reported_value": 14.2,
                        "unit": "%",
                        "drift_classification": "CONSISTENT",
                    },
                ],
            ),
            (
                "india_sebi_sample",
                [
                    {
                        "ticker": "INDTECH",
                        "jurisdiction": "SEBI_LODR",
                        "fiscal_period": "Q1 FY2026",
                        "speaker_or_section": "MD",
                        "narrative_text": "We expect full-year consolidated EBITDA margin guidance of 22%.",
                        "reported_value": 22.0,
                        "unit": "%",
                    }
                ],
            ),
            (
                "ipo_drhp_sample",
                [
                    {
                        "ticker": "DRHPCO",
                        "jurisdiction": "IPO_DRHP",
                        "fiscal_period": "FY2025",
                        "speaker_or_section": "DRHP Basis Note",
                        "narrative_text": "Utilization KPI definition reclassified excluding bench trainees.",
                        "reported_value": 84.5,
                        "unit": "%",
                    }
                ],
            ),
        ):
            d = tmp_path / folder
            d.mkdir(parents=True)
            (d / "history_q1_q2.jsonl").write_text(
                "\n".join(json.dumps(r) for r in rows),
                encoding="utf-8",
            )

        monkeypatch.setenv("VERICALL_DATASETS_DIR", str(tmp_path))
        cfg = config_mod.Settings(VERICALL_USE_MEMORY_STORE=True, ADK_EVAL_MODE=True)

        # Verify 768-dim unit-norm offline embeddings
        vecs = drift_mod.embed_texts_gemini(["Temporary logistics headwind"], settings=cfg)
        assert len(vecs) == 1
        assert len(vecs[0]) == 768
        l2_norm = math.sqrt(sum(v * v for v in vecs[0]))
        assert l2_norm == pytest.approx(1.0, abs=1e-3)

        # 1. REPEATED_ONE_OFF + CONSISTENT on ACME
        acme_drift: HistoricalDriftResult = drift_mod.query_historical_drift(
            ticker="ACME",
            jurisdiction="US_10Q",
            claim_queries=["R&D spend was 14.2% of quarterly revenue"],
            top_k=5,
            settings=cfg,
        )
        classes_acme = {m.drift_classification for m in acme_drift.matches}
        assert "REPEATED_ONE_OFF" in classes_acme
        assert "CONSISTENT" in classes_acme
        for match in acme_drift.matches:
            assert 0.0 <= match.cosine_similarity <= 1.0

        # 2. GUIDANCE_WALKBACK on INDTECH
        sebi_drift: HistoricalDriftResult = drift_mod.query_historical_drift(
            ticker="INDTECH",
            jurisdiction="SEBI_LODR",
            claim_queries=["Moderated EBITDA outlook trajectory to 18%"],
            top_k=3,
            settings=cfg,
        )
        assert sebi_drift.matches[0].drift_classification == "GUIDANCE_WALKBACK"

        # 3. KPI_DEFINITION_SHIFT on DRHPCO
        ipo_drift: HistoricalDriftResult = drift_mod.query_historical_drift(
            ticker="DRHPCO",
            jurisdiction="IPO_DRHP",
            claim_queries=["Utilization KPI rose under updated methodology"],
            top_k=3,
            settings=cfg,
        )
        assert ipo_drift.matches[0].drift_classification == "KPI_DEFINITION_SHIFT"

    def test_bigquery_vector_search_sql_and_768d_parameter_contract(self) -> None:
        drift_mod, config_mod = _load_drift_and_config()
        captured_sql: list[str] = []
        captured_job_configs: list[Any] = []

        class _FakeQueryJob:
            def result(self) -> list[dict[str, Any]]:
                return [
                    {
                        "fiscal_period": "Q1 FY2026",
                        "speaker_or_section": "CFO Remarks",
                        "narrative_text": "Temporary one-time logistics headwind impacted Q1.",
                        "reported_value": 18.4,
                        "unit": "%",
                        "metric_category": "gross_margin",
                        "cosine_similarity": 0.9123,
                    }
                ]

        class _StubBigQueryClient:
            def query(self, sql: str, job_config: Any = None) -> _FakeQueryJob:
                captured_sql.append(sql)
                captured_job_configs.append(job_config)
                return _FakeQueryJob()

        cfg = config_mod.Settings(
            GCP_PROJECT_ID="gemini-sprints26hyd-1328",
            BIGQUERY_DATASET="vericall_warehouse",
            BIGQUERY_TABLE="quarterly_corpus",
            VERICALL_USE_MEMORY_STORE=True,
        )
        res = drift_mod.query_historical_drift(
            ticker="nvda",
            jurisdiction="US_10Q",
            claim_queries=["Isolated logistics headwind surprised us in Q3."],
            top_k=4,
            settings=cfg,
            bq_client=_StubBigQueryClient(),
        )

        assert len(captured_sql) == 1
        sql = captured_sql[0]
        assert "gemini-sprints26hyd-1328.vericall_warehouse.quarterly_corpus" in sql
        assert "VECTOR_SEARCH" in sql
        assert "ARRAY_LENGTH(embedding) = 768" in sql
        assert "COSINE" in sql

        assert len(res.matches) == 1
        assert res.matches[0].drift_classification == "REPEATED_ONE_OFF"
        assert res.matches[0].cosine_similarity == pytest.approx(0.9123)


@pytest.mark.live_gcp
def test_live_bigquery_quarterly_corpus_vector_search() -> None:
    """Query live gemini-sprints26hyd-1328.vericall_warehouse.quarterly_corpus with 768-dim embeddings."""
    if os.getenv("RUN_LIVE_GCP_TESTS", "").strip() != "1":
        pytest.skip("Set RUN_LIVE_GCP_TESTS=1 to run live BigQuery quarterly_corpus drift search.")

    drift_mod, config_mod = _load_drift_and_config()
    cfg = config_mod.Settings(
        GCP_PROJECT_ID="gemini-sprints26hyd-1328",
        GCP_REGION="us-central1",
        BIGQUERY_DATASET="vericall_warehouse",
        BIGQUERY_TABLE="quarterly_corpus",
        VERICALL_USE_MEMORY_STORE=False,
        ADK_EVAL_MODE=False,
    )

    vecs = drift_mod.embed_texts_gemini(
        ["Temporary port congestion and logistics headwind impacted quarterly margin."],
        task_type="RETRIEVAL_QUERY",
        settings=cfg,
    )
    assert len(vecs) == 1
    assert len(vecs[0]) == 768

    live_res = drift_mod.query_historical_drift(
        ticker="",
        jurisdiction="US_10Q",
        claim_queries=["Temporary one-time logistics headwind impacted gross margin."],
        top_k=5,
        settings=cfg,
    )
    assert isinstance(live_res, HistoricalDriftResult)
    assert len(live_res.matches) >= 1
    for match in live_res.matches:
        assert 0.0 <= match.cosine_similarity <= 1.0
