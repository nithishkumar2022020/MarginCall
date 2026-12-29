"""Offline unit tests for live SEC EDGAR XBRL regulatory feeds and showcase_media MP3/PDF serving."""

from __future__ import annotations

from decimal import Decimal
import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from orchestrator import auth as auth_mod
from orchestrator.config import Settings, get_settings
from orchestrator.firestore_repo import reset_audit_repository
from orchestrator.live_regulatory_feed import (
    SEC_FAIR_ACCESS_USER_AGENT,
    build_statutory_pdf_from_sec_feed,
    clear_sec_feed_cache,
    fetch_sec_edgar_company_feed,
    get_live_regulatory_tape,
)
from orchestrator.main import create_app
from orchestrator.storage_and_cache import (
    extract_pdf_pages_and_forensics,
    load_audit_media_bytes,
)
from vericall_shared.hashing import deterministic_id
from vericall_shared.schemas import (
    AudioClaim,
    AudioExtractionResult,
    AuditReport,
    CriticAuditVerdict,
    CriticCardCheck,
    DiscrepancyCard,
    FilingExtractionResult,
    FilingMetric,
    HistoricalDriftResult,
    VerifiedMathBatch,
)


def _sample_hpq_submissions_json() -> dict[str, Any]:
    return {
        "cik": "47217",
        "name": "HP INC",
        "tickers": ["HPQ"],
        "filings": {
            "recent": {
                "form": ["8-K", "10-Q", "10-K"],
                "filingDate": ["2026-09-02", "2026-08-28", "2025-12-12"],
                "reportDate": ["2026-09-02", "2026-07-31", "2025-10-31"],
                "accessionNumber": [
                    "0000047217-26-000045",
                    "0000047217-26-000042",
                    "0000047217-25-000088",
                ],
                "primaryDocument": [
                    "hpq-8k.htm",
                    "hpq-20260731.htm",
                    "hpq-20251031.htm",
                ],
            }
        },
    }


def _sample_hpq_companyfacts_json() -> dict[str, Any]:
    return {
        "cik": 47217,
        "entityName": "HP INC",
        "facts": {
            "us-gaap": {
                "RevenueFromContractWithCustomerExcludingAssessedTax": {
                    "units": {
                        "USD": [
                            {
                                "start": "2025-05-01",
                                "end": "2025-07-31",
                                "val": 13932000000,
                                "fy": 2025,
                                "fp": "Q3",
                                "form": "10-Q",
                                "filed": "2025-08-29",
                            },
                            {
                                "start": "2026-05-01",
                                "end": "2026-07-31",
                                "val": 15677000000,
                                "fy": 2026,
                                "fp": "Q3",
                                "form": "10-Q",
                                "filed": "2026-08-28",
                            },
                        ]
                    }
                },
                "GrossProfit": {
                    "units": {
                        "USD": [
                            {
                                "start": "2025-05-01",
                                "end": "2025-07-31",
                                "val": 2851000000,
                                "fy": 2025,
                                "fp": "Q3",
                                "form": "10-Q",
                                "filed": "2025-08-29",
                            },
                            {
                                "start": "2026-05-01",
                                "end": "2026-07-31",
                                "val": 2945000000,
                                "fy": 2026,
                                "fp": "Q3",
                                "form": "10-Q",
                                "filed": "2026-08-28",
                            },
                        ]
                    }
                },
                "OperatingIncomeLoss": {
                    "units": {
                        "USD": [
                            {
                                "start": "2025-05-01",
                                "end": "2025-07-31",
                                "val": 1120000000,
                                "fy": 2025,
                                "fp": "Q3",
                                "form": "10-Q",
                                "filed": "2025-08-29",
                            },
                            {
                                "start": "2026-05-01",
                                "end": "2026-07-31",
                                "val": 985000000,
                                "fy": 2026,
                                "fp": "Q3",
                                "form": "10-Q",
                                "filed": "2026-08-28",
                            },
                        ]
                    }
                },
                "NetIncomeLoss": {
                    "units": {
                        "USD": [
                            {
                                "start": "2025-05-01",
                                "end": "2025-07-31",
                                "val": 760000000,
                                "fy": 2025,
                                "fp": "Q3",
                                "form": "10-Q",
                                "filed": "2025-08-29",
                            },
                            {
                                "start": "2026-05-01",
                                "end": "2026-07-31",
                                "val": 695000000,
                                "fy": 2026,
                                "fp": "Q3",
                                "form": "10-Q",
                                "filed": "2026-08-28",
                            },
                        ]
                    }
                },
                "InventoryNet": {
                    "units": {
                        "USD": [
                            {
                                "end": "2025-07-31",
                                "val": 8356000000,
                                "fy": 2025,
                                "fp": "Q3",
                                "form": "10-Q",
                                "filed": "2025-08-29",
                            },
                            {
                                "end": "2026-07-31",
                                "val": 10322000000,
                                "fy": 2026,
                                "fp": "Q3",
                                "form": "10-Q",
                                "filed": "2026-08-28",
                            },
                        ]
                    }
                },
                "NetCashProvidedByUsedInOperatingActivities": {
                    "units": {
                        "USD": [
                            {
                                "start": "2024-11-01",
                                "end": "2025-07-31",
                                "val": 2073000000,
                                "fy": 2025,
                                "fp": "Q3",
                                "form": "10-Q",
                                "filed": "2025-08-29",
                            },
                            {
                                "start": "2025-11-01",
                                "end": "2026-07-31",
                                "val": 3044000000,
                                "fy": 2026,
                                "fp": "Q3",
                                "form": "10-Q",
                                "filed": "2026-08-28",
                            },
                        ]
                    }
                },
            }
        },
    }


def _make_sec_mock_transport(
    seen_headers: list[httpx.Headers] | None = None,
    *,
    fail_upstream: bool = False,
) -> httpx.MockTransport:
    def _handler(request: httpx.Request) -> httpx.Response:
        if seen_headers is not None:
            seen_headers.append(request.headers)
        if fail_upstream:
            return httpx.Response(503, text="SEC EDGAR upstream maintenance")

        url = str(request.url)
        if url.endswith("/files/company_tickers.json"):
            return httpx.Response(
                200,
                json={
                    "0": {"cik_str": 1730168, "ticker": "AVGO", "title": "Broadcom Inc."},
                },
            )
        if "CIK0000047217.json" in url or "CIK0001730168.json" in url:
            if "/submissions/" in url:
                payload = _sample_hpq_submissions_json()
                if "1730168" in url:
                    payload["name"] = "BROADCOM INC."
                    payload["cik"] = "1730168"
                return httpx.Response(200, json=payload)
            if "/companyfacts/" in url:
                return httpx.Response(200, json=_sample_hpq_companyfacts_json())
        return httpx.Response(404, json={"error": "CIK not found"})

    return httpx.MockTransport(_handler)


@pytest.mark.asyncio
async def test_fetch_sec_edgar_company_feed_decimal_xbrl_and_fallback_ticker() -> None:
    clear_sec_feed_cache()
    seen_headers: list[httpx.Headers] = []
    transport = _make_sec_mock_transport(seen_headers)

    async with httpx.AsyncClient(transport=transport) as mock_client:
        feed = await fetch_sec_edgar_company_feed("hpq", client=mock_client)

        assert len(seen_headers) == 2
        for hdrs in seen_headers:
            assert hdrs.get("user-agent") == SEC_FAIR_ACCESS_USER_AGENT

        assert feed["ticker"] == "HPQ"
        assert feed["cik"] == "0000047217"
        assert feed["company_name"] == "HP INC"
        assert feed["form"] == "10-Q"
        assert feed["filing_date"] == "2026-08-28"
        assert feed["report_date"] == "2026-07-31"
        assert feed["accession_number"] == "0000047217-26-000042"
        assert (
            feed["sec_filing_url"]
            == "https://www.sec.gov/Archives/edgar/data/47217/000004721726000042/hpq-20260731.htm"
        )

        metrics = feed["xbrl_metrics"]
        assert metrics["revenue"]["current_value"] == "15677000000"
        assert metrics["revenue"]["prior_value"] == "13932000000"
        assert metrics["revenue"]["delta_pct"] == "12.53"
        assert metrics["revenue"]["delta_bps"] == 1253

        # Derived Gross Margin %: 2,945 / 15,677 = 18.79% vs 2,851 / 13,932 = 20.46% (-167 bps)
        assert metrics["gross_margin_pct"]["current_value"] == "18.79"
        assert metrics["gross_margin_pct"]["prior_value"] == "20.46"
        assert metrics["gross_margin_pct"]["delta_bps"] == -167

        # Derived Operating Margin %: 985 / 15,677 = 6.28% vs 1,120 / 13,932 = 8.04% (-176 bps)
        assert metrics["operating_margin_pct"]["current_value"] == "6.28"
        assert metrics["operating_margin_pct"]["prior_value"] == "8.04"
        assert metrics["operating_margin_pct"]["delta_bps"] == -176

        assert metrics["inventory_net"]["current_value"] == "10322000000"
        assert metrics["operating_cash_flow"]["current_value"] == "3044000000"
        assert metrics["operating_cash_flow"]["delta_pct"] == "46.84"

        # Verify fallback lookup via company_tickers.json for non-builtin ticker AVGO
        avgo_feed = await fetch_sec_edgar_company_feed("AVGO", client=mock_client)
        assert avgo_feed["cik"] == "0001730168"
        assert avgo_feed["company_name"] == "BROADCOM INC."


@pytest.mark.asyncio
async def test_build_statutory_pdf_from_sec_feed_readable_by_pypdf_forensics() -> None:
    clear_sec_feed_cache()
    async with httpx.AsyncClient(transport=_make_sec_mock_transport()) as mock_client:
        feed = await fetch_sec_edgar_company_feed("HPQ", client=mock_client)

    pdf_bytes = build_statutory_pdf_from_sec_feed(feed)
    assert pdf_bytes.startswith(b"%PDF-1.4")

    forensics = extract_pdf_pages_and_forensics(pdf_bytes)
    assert forensics.page_count == 3
    assert forensics.hidden_text_alerts == []
    assert "0000047217" in forensics.combined_paginated_text
    assert "0000047217-26-000042" in forensics.combined_paginated_text
    assert "15677000000" in forensics.combined_paginated_text
    assert "-167 bps" in forensics.combined_paginated_text


def test_sec_edgar_lookup_live_tape_and_run_audit_endpoints(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    clear_sec_feed_cache()
    monkeypatch.setenv("ADK_EVAL_MODE", "true")
    monkeypatch.setenv("VERICALL_USE_MEMORY_STORE", "true")
    monkeypatch.setenv("VERICALL_SKIP_GCS_UPLOAD", "true")
    monkeypatch.setenv("VERICALL_MEDIA_CACHE_DIR", str(tmp_path / "sec_feed_media"))
    get_settings.cache_clear()

    monkeypatch.setattr(auth_mod, "ensure_firebase_initialized", lambda settings=None: None)
    monkeypatch.setattr(
        auth_mod.firebase_auth,
        "verify_id_token",
        lambda token, check_revoked=False: {
            "uid": "analyst_sec_01",
            "email": "analyst@margincall.org",
            "firebase": {"sign_in_provider": "anonymous"},
        },
    )
    reset_audit_repository(get_settings())

    from google.adk.models.llm_response import LlmResponse
    from google.genai import types as genai_types
    from orchestrator.agents.forensic_agents import SynthesizerDraft

    claim = AudioClaim(
        claim_id="clm_hpq_01",
        speaker_role="CFO",
        verbatim_quote="Gross margin expanded 120 bps YoY to 21.7%.",
        timestamp_mm_ss="00:37",
        audio_timestamp_sec=37.0,
        audio_end_sec=49.0,
        vocal_hedging_score=0.84,
        acoustic_markers=["hesitation_cluster"],
        metric_target="Gross Margin",
        claimed_value_raw="21.7%",
        comparison_basis="YoY",
    )
    metric = FilingMetric(
        metric_id="met_hpq_gm",
        metric_name="US-GAAP Gross Margin %",
        statement_or_table="Consolidated Statements of Operations",
        page_number=2,
        current_period_value=Decimal("18.79"),
        prior_period_value=Decimal("20.46"),
        comparison_basis="YoY",
        unit="PCT",
        accounting_standard="US-GAAP",
    )

    def _wrap(obj: Any) -> LlmResponse:
        txt = obj.model_dump_json() if hasattr(obj, "model_dump_json") else json.dumps(obj)
        return LlmResponse(
            content=genai_types.Content(
                role="model",
                parts=[genai_types.Part.from_text(text=txt)],
            )
        )

    async def _hook(agent_name: str, callback_context: Any, _req: Any) -> LlmResponse:
        if agent_name == "audio_analyst":
            return _wrap(
                AudioExtractionResult(claims=[claim], overall_hedging_index=0.6, call_duration_sec=90.0)
            )
        if agent_name == "filing_extractor":
            return _wrap(
                FilingExtractionResult(
                    company_name="HP INC",
                    ticker="HPQ",
                    jurisdiction="US_10Q",
                    fiscal_period="10-Q (2026-07-31)",
                    metrics=[metric],
                )
            )
        if agent_name == "historical_drift":
            return _wrap(HistoricalDriftResult(matches=[], narrative_drift_summary="Consistent."))
        if agent_name == "synthesizer":
            vb = VerifiedMathBatch.model_validate(callback_context.state["verified_math_batch"])
            vm = vb.results[0]
            return _wrap(
                SynthesizerDraft(
                    executive_credibility_index=34,
                    executive_summary="Detected -167 bps US-GAAP gross margin contraction.",
                    discrepancy_cards=[
                        DiscrepancyCard(
                            card_id=deterministic_id("card", vm.pair_id),
                            severity="CRITICAL",
                            category="MARGIN_BRIDGE_SPIN",
                            headline="GAAP Gross Margin Contracted 167 bps",
                            metric_name=vm.metric_name,
                            audio_claim=claim,
                            filing_reality=metric,
                            verified_math=vm,
                            forensic_analysis=vm.materiality_summary,
                        )
                    ],
                )
            )
        if agent_name == "critic":
            draft = SynthesizerDraft.model_validate(callback_context.state["latest_synthesizer_draft"])
            return _wrap(
                CriticAuditVerdict(
                    approved=True,
                    iteration=1,
                    checks=[
                        CriticCardCheck(
                            card_id=draft.discrepancy_cards[0].card_id,
                            quote_verified=True,
                            page_verified=True,
                            unit_parity_verified=True,
                            math_hash_verified=True,
                            materiality_threshold_met=True,
                        )
                    ],
                )
            )
        raise AssertionError(agent_name)

    asgi_app = create_app()
    asgi_app.state.sec_feed_http_client = httpx.AsyncClient(transport=_make_sec_mock_transport())
    asgi_app.state.workflow_overrides = {
        "allow_local_math_fallback": True,
        "mock_model_hook": _hook,
    }

    with TestClient(asgi_app) as client:
        # 1. GET /api/feeds/live-tape -> 200
        tape_resp = client.get("/api/feeds/live-tape")
        assert tape_resp.status_code == 200
        tape = tape_resp.json()
        assert tape["status"] == "ACTIVE"
        ds_keys = {r["dataset_key"] for r in tape["registries"]}
        assert ds_keys == {"US_10Q", "SEBI_LODR", "IPO_DRHP"}
        assert get_live_regulatory_tape()["builtin_cik_count"] >= 16

        # 2. GET /api/feeds/sec-edgar/lookup?ticker=HPQ -> 200
        hpq_resp = client.get("/api/feeds/sec-edgar/lookup?ticker=HPQ")
        assert hpq_resp.status_code == 200
        hpq_data = hpq_resp.json()
        assert hpq_data["cik"] == "0000047217"
        assert hpq_data["xbrl_metrics"]["gross_margin_pct"]["delta_bps"] == -167

        # 3. Invalid ticker -> 400
        assert client.get("/api/feeds/sec-edgar/lookup?ticker=").status_code == 400
        assert client.get("/api/feeds/sec-edgar/lookup?ticker=BAD$SYM!").status_code == 400
        assert client.get("/api/feeds/sec-edgar/lookup?ticker=TOOLONGTICKER99").status_code == 400

        # 4. Unknown ticker -> 404
        assert client.get("/api/feeds/sec-edgar/lookup?ticker=ZZZZZZ").status_code == 404

        # 5. POST /api/audits/run with use_live_sec_feed=True synthesizes statutory PDF
        run_resp = client.post(
            "/api/audits/run",
            headers={"Authorization": "Bearer valid-sec-token"},
            json={
                "dataset_key": "US_10Q",
                "mode": "fast",
                "ticker": "HPQ",
                "use_live_sec_feed": True,
            },
        )
        assert run_resp.status_code == 200, run_resp.text
        report = AuditReport.model_validate(run_resp.json())
        assert report.company_name == "HP INC"
        assert report.fiscal_period == "10-Q (2026-07-31)"

        # 6. Upstream SEC outage -> 502 with JSON detail
        asgi_app.state.sec_feed_http_client = httpx.AsyncClient(
            transport=_make_sec_mock_transport(fail_upstream=True)
        )
        outage_resp = client.get("/api/feeds/sec-edgar/lookup?ticker=HPQ")
        assert outage_resp.status_code == 502
        assert "SEC EDGAR" in outage_resp.json()["detail"]


def test_showcase_media_mp3_and_range_streaming(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("ADK_EVAL_MODE", "true")
    monkeypatch.setenv("VERICALL_USE_MEMORY_STORE", "true")
    monkeypatch.setenv("VERICALL_SKIP_GCS_UPLOAD", "true")
    monkeypatch.setenv("VERICALL_MEDIA_CACHE_DIR", str(tmp_path / "empty_media_cache"))
    get_settings.cache_clear()

    settings = Settings(
        ADK_EVAL_MODE=True,
        VERICALL_USE_MEMORY_STORE=True,
        VERICALL_SKIP_GCS_UPLOAD=True,
    )
    reset_audit_repository(settings)

    raw_mp3, mime_type, filename = load_audit_media_bytes(
        "showcase_us_10q",
        "audio",
        settings=settings,
    )
    expected_mp3_path = settings.datasets_dir / "showcase_media" / "showcase_us_10q" / "audio.mp3"
    assert expected_mp3_path.is_file()
    assert mime_type == "audio/mpeg"
    assert filename == "showcase_us_10q-audio.mp3"
    assert raw_mp3 == expected_mp3_path.read_bytes()

    asgi_app = create_app()
    with TestClient(asgi_app) as client:
        range_resp = client.get(
            "/api/audits/showcase_us_10q/media/audio",
            headers={"Range": "bytes=0-1023"},
        )
        assert range_resp.status_code == 206
        assert range_resp.headers["content-type"].startswith("audio/mpeg")
        assert int(range_resp.headers["content-length"]) == 1024
        assert range_resp.content == raw_mp3[:1024]


def test_in_website_filing_search_verified_bundles_and_sec_directory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_sec_feed_cache()
    monkeypatch.setenv("ADK_EVAL_MODE", "true")
    monkeypatch.setenv("VERICALL_USE_MEMORY_STORE", "true")
    monkeypatch.setenv("VERICALL_SKIP_GCS_UPLOAD", "true")
    get_settings.cache_clear()
    reset_audit_repository(get_settings())

    asgi_app = create_app()
    asgi_app.state.sec_feed_http_client = httpx.AsyncClient(transport=_make_sec_mock_transport())

    with TestClient(asgi_app) as client:
        # 1. Default featured catalog (empty query)
        default_resp = client.get("/api/feeds/search")
        assert default_resp.status_code == 200
        default_body = default_resp.json()
        assert default_body["query"] == ""
        assert default_body["total"] == 15
        results = default_body["results"]
        assert len(results) == 15

        verified_items = [r for r in results if r["source"] == "VERIFIED_BUNDLE"]
        sec_live_items = [r for r in results if r["source"] == "SEC_EDGAR_LIVE"]
        assert [r["item_id"] for r in verified_items] == [
            "registry:hpq",
            "registry:infy",
            "registry:fractal",
            "registry:lscc",
            "registry:dixon",
            "registry:ather",
        ]
        assert all(r["has_pdf"] is True and r["has_audio"] is True for r in verified_items)
        assert len(sec_live_items) == 9
        assert all(
            r["has_pdf"] is True
            and r["has_audio"] is False
            and r["audio_download_url"] is None
            and r["audio_filename"] is None
            for r in sec_live_items
        )

        # Ensure zero prohibited placeholder words in user-facing search payload
        raw_catalog_text = json.dumps(default_body).lower()
        for banned_word in ("sample", "demo", "mock", "simulated"):
            assert banned_word not in raw_catalog_text

        # 2. Search by company name ("infosys") -> verified SEBI bundle deduplicates sec:INFY
        infy_resp = client.get("/api/feeds/search?q=infosys")
        assert infy_resp.status_code == 200
        infy_results = infy_resp.json()["results"]
        assert infy_results[0]["item_id"] == "registry:infy"
        assert infy_results[0]["dataset_key"] == "SEBI_LODR"
        assert infy_results[0]["audio_filename"] == "INFY_Q3_FY26_Earnings_Call.mp3"
        assert "sec:INFY" not in {r["item_id"] for r in infy_results}

        # 3. Explicit "sec:" prefix forces live SEC EDGAR entry even for bundled tickers
        sec_hpq_resp = client.get("/api/feeds/search?q=sec:HPQ")
        assert sec_hpq_resp.status_code == 200
        sec_hpq_results = sec_hpq_resp.json()["results"]
        assert sec_hpq_results[0]["item_id"] == "sec:HPQ"
        assert sec_hpq_results[0]["source"] == "SEC_EDGAR_LIVE"

        # 4. Search built-in SEC issuer ("NVDA") and SEC company_tickers.json issuer ("Broadcom")
        nvda_resp = client.get("/api/feeds/search?q=NVDA")
        assert nvda_resp.status_code == 200
        assert nvda_resp.json()["results"][0]["item_id"] == "sec:NVDA"
        assert nvda_resp.json()["results"][0]["identifier"] == "CIK 0001045810"

        avgo_resp = client.get("/api/feeds/search?q=Broadcom")
        assert avgo_resp.status_code == 200
        avgo_top = avgo_resp.json()["results"][0]
        assert avgo_top["item_id"] == "sec:AVGO"
        assert avgo_top["company_name"] == "Broadcom Inc."
        assert avgo_top["identifier"] == "CIK 0001730168"

        # 5. Search by SEC CIK digits and Indian CIN
        cik_resp = client.get("/api/feeds/search?q=0000047217")
        assert cik_resp.status_code == 200
        assert cik_resp.json()["results"][0]["item_id"] == "registry:hpq"

        cin_resp = client.get("/api/feeds/search?q=L32101UP1993PLC066581")
        assert cin_resp.status_code == 200
        assert cin_resp.json()["results"][0]["item_id"] == "registry:dixon"


def test_direct_pdf_and_audio_file_downloads_and_error_boundaries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_sec_feed_cache()
    monkeypatch.setenv("ADK_EVAL_MODE", "true")
    monkeypatch.setenv("VERICALL_USE_MEMORY_STORE", "true")
    monkeypatch.setenv("VERICALL_SKIP_GCS_UPLOAD", "true")
    get_settings.cache_clear()
    reset_audit_repository(get_settings())

    asgi_app = create_app()
    asgi_app.state.sec_feed_http_client = httpx.AsyncClient(transport=_make_sec_mock_transport())

    with TestClient(asgi_app) as client:
        # 1. Verified bundle PDF download (registry:hpq)
        reg_pdf = client.get("/api/feeds/files/pdf?item_id=registry:hpq")
        assert reg_pdf.status_code == 200
        assert reg_pdf.headers["content-type"].startswith("application/pdf")
        assert (
            reg_pdf.headers["content-disposition"] == 'attachment; filename="HPQ_Q3_FY26_Form_10Q.pdf"'
        )
        assert reg_pdf.headers["cache-control"] == "no-store"
        assert reg_pdf.content.startswith(b"%PDF-")

        # 2. Verified bundle MP3 audio download (registry:infy)
        reg_mp3 = client.get("/api/feeds/files/audio?item_id=registry:infy")
        assert reg_mp3.status_code == 200
        assert reg_mp3.headers["content-type"].startswith("audio/mpeg")
        assert (
            reg_mp3.headers["content-disposition"]
            == 'attachment; filename="INFY_Q3_FY26_Earnings_Call.mp3"'
        )
        assert reg_mp3.headers["cache-control"] == "no-store"
        assert len(reg_mp3.content) > 1024

        # 3. Verified bundle WAV audio download (registry:lscc)
        reg_wav = client.get("/api/feeds/files/audio?item_id=registry:lscc")
        assert reg_wav.status_code == 200
        assert reg_wav.headers["content-type"].startswith("audio/wav")
        assert (
            reg_wav.headers["content-disposition"]
            == 'attachment; filename="LSCC_Q3_FY25_Earnings_Call.wav"'
        )
        assert reg_wav.content.startswith(b"RIFF")

        # 4. On-the-fly synthesized live SEC EDGAR PDF download (sec:HPQ)
        sec_pdf = client.get("/api/feeds/files/pdf?item_id=sec:HPQ")
        assert sec_pdf.status_code == 200
        assert sec_pdf.headers["content-type"].startswith("application/pdf")
        assert (
            sec_pdf.headers["content-disposition"]
            == 'attachment; filename="HPQ_SEC_EDGAR_Statutory_Filing.pdf"'
        )
        assert sec_pdf.headers["cache-control"] == "no-store"
        assert sec_pdf.content.startswith(b"%PDF-1.4")
        sec_forensics = extract_pdf_pages_and_forensics(sec_pdf.content)
        assert sec_forensics.page_count == 3
        assert "0000047217" in sec_forensics.combined_paginated_text
        assert "15677000000" in sec_forensics.combined_paginated_text

        # 5. Boundary errors: 400 on missing/malformed item_id
        for bad_id in ("", "unknown:hpq", "registry:", "sec:", "sec:BAD$SYM!"):
            assert client.get(f"/api/feeds/files/pdf?item_id={bad_id}").status_code == 400
            assert client.get(f"/api/feeds/files/audio?item_id={bad_id}").status_code == 400

        # 6. Boundary errors: 404 on sec:* audio, unknown registry slug, or unknown SEC ticker
        sec_audio_404 = client.get("/api/feeds/files/audio?item_id=sec:HPQ")
        assert sec_audio_404.status_code == 404
        assert "sec:HPQ" in sec_audio_404.json()["detail"]

        assert client.get("/api/feeds/files/pdf?item_id=registry:unknown_issuer").status_code == 404
        assert client.get("/api/feeds/files/audio?item_id=registry:unknown_issuer").status_code == 404
        assert client.get("/api/feeds/files/pdf?item_id=sec:ZZZZZZ").status_code == 404

        # 7. Boundary error: 502 on SEC EDGAR upstream outage during PDF download
        clear_sec_feed_cache()
        asgi_app.state.sec_feed_http_client = httpx.AsyncClient(
            transport=_make_sec_mock_transport(fail_upstream=True)
        )
        sec_outage = client.get("/api/feeds/files/pdf?item_id=sec:HPQ")
        assert sec_outage.status_code == 502
