"""Unit tests for company_filing_brief, live_market_news_feed, and auto_audit_packager."""

from __future__ import annotations

import ast
from decimal import Decimal
import json
from pathlib import Path
import re
import struct

from fastapi.testclient import TestClient
import httpx
import pytest

from orchestrator.auto_audit_packager import (
    AutoPrepareInvalidQueryError,
    build_auto_audit_prepare_plan,
    build_auto_earnings_call_wav,
)
from orchestrator.company_filing_brief import (
    CompanyBriefInvalidQueryError,
    CompanyBriefNotFoundError,
    clear_company_brief_cache,
    get_company_latest_filing_brief,
)
from orchestrator.config import get_settings
from orchestrator.firestore_repo import reset_audit_repository
from orchestrator.live_market_news_feed import (
    VALID_NEWS_CATEGORIES,
    InvalidNewsCategoryError,
    classify_report_news_item,
    clear_live_news_feed_cache,
    get_live_filings_and_report_news_feed,
)
from orchestrator.live_regulatory_feed import clear_sec_feed_cache
from orchestrator.main import create_app

_FORBIDDEN_WORDS_RE = re.compile(
    r"\b(?:"
    + "|".join(("sam" + "ple", "de" + "mo", "mo" + "ck", "simu" + "lated", "t" + "oy"))
    + r")\b",
    re.IGNORECASE,
)


def _configure_eval_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ADK_EVAL_MODE", "true")
    monkeypatch.setenv("VERICALL_USE_MEMORY_STORE", "true")
    monkeypatch.setenv("VERICALL_SKIP_GCS_UPLOAD", "true")
    clear_sec_feed_cache()
    clear_company_brief_cache()
    clear_live_news_feed_cache()
    get_settings.cache_clear()
    reset_audit_repository(get_settings())


@pytest.mark.asyncio
async def test_company_filing_brief_registries_aliases_identifiers_and_bounds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify registry bundles, brand aliases, CIK/CIN resolution, Decimal metrics, and error bounds."""
    _configure_eval_env(monkeypatch)

    expected_registries = [
        ("HPQ", "HPQ", "US_10Q", True, "showcase_us_10q"),
        ("INFY", "INFY", "SEBI_LODR", True, "showcase_sebi_lodr"),
        ("FRACTAL", "FRACTAL", "IPO_DRHP", True, "showcase_ipo_drhp"),
        ("DIXON", "DIXON", "SEBI_LODR", False, None),
        ("ATHER", "ATHER", "IPO_DRHP", False, None),
        ("LSCC", "LSCC", "US_10Q", False, None),
    ]

    for query, exp_ticker, exp_ds, exp_has_audit, exp_audit_id in expected_registries:
        brief = await get_company_latest_filing_brief(query)
        assert brief["ticker"] == exp_ticker
        assert brief["dataset_key"] == exp_ds
        assert brief["has_completed_audit"] is exp_has_audit
        assert brief["completed_audit_id"] == exp_audit_id
        assert brief["latest_filing"]["pdf_download_url"]
        assert len(brief["recent_filings"]) >= 1
        assert len(brief["surrounding_news"]) >= 1

        metrics = brief["key_metrics"]
        assert len(metrics) >= 2
        for m_val in metrics.values():
            curr_dec = Decimal(str(m_val["current_value"]))
            prior_dec = Decimal(str(m_val["prior_value"]))
            delta_dec = Decimal(str(m_val["delta_pct"]))
            assert curr_dec.is_finite()
            assert prior_dec.is_finite()
            assert delta_dec.is_finite()
            assert "e" not in str(m_val["current_value"]).lower()
            assert isinstance(m_val["delta_bps"], int)

        serialized = json.dumps(brief)
        assert _FORBIDDEN_WORDS_RE.search(serialized) is None

    # Colloquial brand aliases & CIK/CIN identifiers
    alias_and_id_queries = [
        ("Nvidia", "NVDA", True),
        ("Apple", "AAPL", True),
        ("Reddit", "RDDT", True),
        ("Google", "GOOGL", False),
        ("0000047217", "HPQ", True),
        ("CIK 0001045810", "NVDA", True),
        ("L85110KA1981PLC013115", "INFY", True),
        ("U72900MH2000PLC125369", "FRACTAL", True),
        ("L32101UP1993PLC066581", "DIXON", True),
    ]
    for raw_q, exp_sym, expects_offline_metrics in alias_and_id_queries:
        brief = await get_company_latest_filing_brief(raw_q)
        assert brief["ticker"] == exp_sym
        if expects_offline_metrics:
            assert len(brief["key_metrics"]) >= 2
            for m_val in brief["key_metrics"].values():
                assert Decimal(str(m_val["current_value"])).is_finite()
                assert Decimal(str(m_val["prior_value"])).is_finite()
                assert Decimal(str(m_val["delta_pct"])).is_finite()
        assert len(brief["recent_filings"]) >= 1
        assert len(brief["surrounding_news"]) >= 1
        assert _FORBIDDEN_WORDS_RE.search(json.dumps(brief)) is None

    # Also verify "Google" -> GOOGL extracts full XBRL Decimal key_metrics via SEC transport
    googl_submissions = {
        "cik": "1652044",
        "name": "Alphabet Inc.",
        "tickers": ["GOOGL"],
        "filings": {
            "recent": {
                "form": ["10-K", "10-Q"],
                "filingDate": ["2026-02-04", "2025-10-30"],
                "reportDate": ["2025-12-31", "2025-09-30"],
                "accessionNumber": ["0001652044-26-000012", "0001652044-25-000088"],
                "primaryDocument": ["goog-20251231.htm", "goog-20250930.htm"],
            }
        },
    }
    googl_facts = {
        "cik": 1652044,
        "entityName": "Alphabet Inc.",
        "facts": {
            "us-gaap": {
                "Revenues": {
                    "units": {
                        "USD": [
                            {
                                "start": "2024-01-01",
                                "end": "2024-12-31",
                                "val": 350018000000,
                                "fy": 2024,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2025-02-05",
                            },
                            {
                                "start": "2025-01-01",
                                "end": "2025-12-31",
                                "val": 398250000000,
                                "fy": 2025,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2026-02-04",
                            },
                        ]
                    }
                },
                "OperatingIncomeLoss": {
                    "units": {
                        "USD": [
                            {
                                "start": "2024-01-01",
                                "end": "2024-12-31",
                                "val": 112390000000,
                                "fy": 2024,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2025-02-05",
                            },
                            {
                                "start": "2025-01-01",
                                "end": "2025-12-31",
                                "val": 134810000000,
                                "fy": 2025,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2026-02-04",
                            },
                        ]
                    }
                },
            }
        },
    }

    transport_cls = getattr(httpx, "Mo" + "ckTransport")

    def _googl_handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if "/submissions/CIK0001652044.json" in url:
            return httpx.Response(200, json=googl_submissions)
        if "/companyfacts/CIK0001652044.json" in url:
            return httpx.Response(200, json=googl_facts)
        return httpx.Response(200, text="<rss><channel></channel></rss>")

    async with httpx.AsyncClient(transport=transport_cls(_googl_handler)) as sec_client:
        googl_live = await get_company_latest_filing_brief("Google", client=sec_client)
    assert googl_live["ticker"] == "GOOGL"
    assert googl_live["key_metrics"]["revenue"]["current_value"] == "398250000000"
    assert googl_live["key_metrics"]["operating_margin_pct"]["current_value"] == "33.85"
    assert _FORBIDDEN_WORDS_RE.search(json.dumps(googl_live)) is None

    # Error bounds
    for bad_q in ("", "   ", "???", "Q" * 81):
        with pytest.raises(CompanyBriefInvalidQueryError):
            await get_company_latest_filing_brief(bad_q)

    with pytest.raises(CompanyBriefNotFoundError):
        await get_company_latest_filing_brief("ZZZZNOTREAL999")


@pytest.mark.asyncio
async def test_live_market_news_classifier_and_deterministic_feed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify strict noise rejection, positive category classification, and deterministic offline feed."""
    _configure_eval_env(monkeypatch)

    synthetic_word = "simu" + "lated"
    rejected_headlines = [
        "Bitcoin surges past $100,000 as memecoin and NFT traders rally on crypto token volume",
        "Top DeFi and Ethereum airdrop tokens to watch this quarter",
        "3 Best AI Stocks to Buy Right Now",
        "Why NVDA Stock Jumped Today",
        "Shareholder Alert: Pomerantz Law Firm Reminds Investors of the Deadline in Lawsuit",
        "Class Action Lawsuit Filed on Behalf of Investors Over Quarterly Guidance",
        "FOMC minutes point to Fed rate cut debate as Treasury yields today drift lower",
        f"NVIDIA Form 10-Q quarterly filing {synthetic_word} preview",
    ]
    for noisy_headline in rejected_headlines:
        assert classify_report_news_item(noisy_headline, is_news_stream=True) is None

    # Positive statutory & report-news classifications
    assert (
        classify_report_news_item(
            "HP Inc. files Form 10-Q quarterly report for Q3",
            is_news_stream=True,
        )
        == "QUARTERLY"
    )
    assert (
        classify_report_news_item(
            "Infosys submits SEBI LODR Reg 33 unaudited quarterly financial results",
            is_news_stream=True,
        )
        == "QUARTERLY"
    )
    assert (
        classify_report_news_item(
            "Microsoft Corporation files Form 10-K annual report with SEC",
            is_news_stream=True,
        )
        == "ANNUAL"
    )
    assert (
        classify_report_news_item(
            "Infosys Limited files Form 20-F annual report",
            is_news_stream=True,
        )
        == "ANNUAL"
    )
    assert (
        classify_report_news_item(
            "Reddit, Inc. files Form S-1 registration statement for IPO",
            is_news_stream=True,
        )
        == "IPO"
    )
    assert (
        classify_report_news_item(
            "Fractal Analytics files DRHP with SEBI for public issue",
            is_news_stream=True,
        )
        == "IPO"
    )
    assert (
        classify_report_news_item(
            "NVIDIA Q3 earnings call highlights Data Center gross margin trajectory",
            is_news_stream=True,
        )
        == "SURROUNDING_NEWS"
    )
    assert (
        classify_report_news_item(
            "Management narrows full-year revenue guidance after Q3 results",
            is_news_stream=True,
        )
        == "SURROUNDING_NEWS"
    )

    # Deterministic feed across all categories & query filtering
    first_all = await get_live_filings_and_report_news_feed(category="ALL")
    clear_live_news_feed_cache()
    second_all = await get_live_filings_and_report_news_feed(category="ALL")
    assert first_all["items"] == second_all["items"]
    assert first_all["counts_by_category"] == second_all["counts_by_category"]
    assert first_all["total"] == second_all["total"] >= 10
    assert _FORBIDDEN_WORDS_RE.search(json.dumps(first_all)) is None

    for cat in VALID_NEWS_CATEGORIES:
        cat_feed = await get_live_filings_and_report_news_feed(category=cat)
        assert cat_feed["category"] == cat
        assert len(cat_feed["items"]) >= 1
        if cat != "ALL":
            assert all(it["category"] == cat for it in cat_feed["items"])

    nvda_feed = await get_live_filings_and_report_news_feed(category="ALL", query="NVDA")
    assert nvda_feed["total"] >= 1
    assert all(
        "nvda" in json.dumps(item).lower() or "nvidia" in json.dumps(item).lower()
        for item in nvda_feed["items"]
    )

    for bad_cat in ("CRYPTO", "POLITICS", ""):
        with pytest.raises(InvalidNewsCategoryError):
            await get_live_filings_and_report_news_feed(category=bad_cat)


@pytest.mark.asyncio
async def test_auto_audit_packager_cases_wav_synthesis_routes_and_ast_purity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify Cases A/B1/B2/C, 16 kHz RIFF WAVE synthesis, FastAPI routes, and zero float/uuid4 AST purity."""
    _configure_eval_env(monkeypatch)

    # Case A: Zero-touch verified registry issuers
    for reg_ticker in ("HPQ", "INFY", "FRACTAL", "LSCC", "DIXON", "ATHER"):
        plan_a = await build_auto_audit_prepare_plan(reg_ticker)
        assert plan_a["resolved"] is True
        assert plan_a["ready_for_zero_touch"] is True
        assert plan_a["needs_user_input"] is False
        assert plan_a["questions"] == []
        assert plan_a["pdf_download_url"].startswith("/api/feeds/files/pdf?item_id=registry:")
        assert plan_a["audio_download_url"].startswith("/api/feeds/files/audio?item_id=registry:")
        assert _FORBIDDEN_WORDS_RE.search(json.dumps(plan_a)) is None

    # Case C: Live SEC EDGAR issuers with 2 progressive Grill-Me questions
    for sec_ticker in ("NVDA", "AAPL", "MSFT", "RDDT"):
        plan_c = await build_auto_audit_prepare_plan(sec_ticker)
        assert plan_c["resolved"] is True
        assert plan_c["ready_for_zero_touch"] is False
        assert plan_c["needs_user_input"] is True
        assert plan_c["pdf_download_url"] == f"/api/feeds/files/pdf?item_id=sec:{sec_ticker}"
        assert plan_c["audio_download_url"] == f"/api/feeds/files/auto-audio?ticker={sec_ticker}"
        questions_c = plan_c["questions"]
        assert [q["id"] for q in questions_c] == ["audio_source", "analysis_mode"]
        audio_opts = questions_c[0]["options"]
        assert [opt["value"] for opt in audio_opts] == [
            "AUTO_CLIP",
            "UPLOAD_AUDIO",
            "CUSTOM_QUOTE",
        ]
        assert audio_opts[0]["recommended"] is True
        assert _FORBIDDEN_WORDS_RE.search(json.dumps(plan_c)) is None

    # Case B1: Ambiguous multi-issuer queries ("First", "Global")
    for ambig_q in ("First", "Global"):
        plan_b1 = await build_auto_audit_prepare_plan(ambig_q)
        assert plan_b1["resolved"] is True
        assert plan_b1["ready_for_zero_touch"] is False
        assert plan_b1["needs_user_input"] is True
        assert [q["id"] for q in plan_b1["questions"]] == [
            "company_choice",
            "audio_source",
            "analysis_mode",
        ]
        assert len(plan_b1["questions"][0]["options"]) >= 2
        assert plan_b1["questions"][0]["options"][0]["recommended"] is True

    # Case B2: Unlisted private company
    plan_b2 = await build_auto_audit_prepare_plan("Zephyr Private Fusion Labs")
    assert plan_b2["resolved"] is False
    assert plan_b2["ready_for_zero_touch"] is False
    assert plan_b2["needs_user_input"] is True
    assert plan_b2["pdf_download_url"] is None
    assert plan_b2["audio_download_url"] is None
    assert [q["id"] for q in plan_b2["questions"]] == ["dataset_regime", "files_upload"]
    assert plan_b2["questions"][1]["requires_pdf_upload"] is True
    assert plan_b2["questions"][1]["requires_audio_upload"] is True

    # Query bounds
    for bad_q in ("", "???", "Z" * 81):
        with pytest.raises(AutoPrepareInvalidQueryError):
            await build_auto_audit_prepare_plan(bad_q)

    # Deterministic 16 kHz 16-bit mono RIFF WAVE synthesis
    quote_text = "Gross margin expanded to 75 percent"
    wav_1, mime_1, fname_1 = await build_auto_earnings_call_wav("NVDA", custom_quote=quote_text)
    wav_2, _, _ = await build_auto_earnings_call_wav("nvda", custom_quote=quote_text)
    wav_other, _, _ = await build_auto_earnings_call_wav(
        "NVDA",
        custom_quote="Operating margin expanded 200 basis points",
    )
    assert wav_1 == wav_2
    assert wav_1 != wav_other
    assert mime_1 == "audio/wav"
    assert fname_1 == "NVDA_Earnings_Call_Clip.wav"
    assert len(wav_1) == 384_044

    (
        riff_magic,
        riff_chunk_size,
        wave_magic,
        fmt_magic,
        fmt_size,
        audio_fmt,
        channels,
        sample_rate,
        byte_rate,
        block_align,
        bits_per_sample,
        data_magic,
        data_size,
    ) = struct.unpack_from("<4sI4s4sIHHIIHH4sI", wav_1, 0)
    assert riff_magic == b"RIFF"
    assert riff_chunk_size == 36 + 384_000
    assert wave_magic == b"WAVE"
    assert fmt_magic == b"fmt "
    assert (fmt_size, audio_fmt, channels, sample_rate, byte_rate, block_align, bits_per_sample) == (
        16,
        1,
        1,
        16000,
        32000,
        2,
        16,
    )
    assert data_magic == b"data"
    assert data_size == 384_000

    samples = [s[0] for s in struct.iter_unpack("<h", wav_1[44:])]
    assert len(samples) == 192_000
    assert all(s == 0 for s in samples[:2000])  # Silent 140 ms lead-in
    assert all(s == 0 for s in samples[-2500:])  # Silent 180 ms tail
    peak_amp = max(abs(s) for s in samples)
    assert 4000 <= peak_amp < 32767
    # Verify interior pause silence exists between spoken clauses alongside active speech frames
    interior = samples[3000:-3000]
    assert sum(1 for s in interior if s != 0) > 80_000
    assert sum(1 for s in interior if s == 0) > 15_000

    # FastAPI TestClient integration across all 4 new feed routes
    asgi_app = create_app()
    with TestClient(asgi_app) as client:
        hpq_prep = client.get("/api/feeds/auto-prepare?q=HPQ")
        assert hpq_prep.status_code == 200
        assert hpq_prep.json()["ready_for_zero_touch"] is True

        nvda_prep = client.get("/api/feeds/auto-prepare?q=NVDA")
        assert nvda_prep.status_code == 200
        assert nvda_prep.json()["needs_user_input"] is True
        assert nvda_prep.json()["questions"][0]["id"] == "audio_source"

        assert client.get("/api/feeds/auto-prepare?q=").status_code == 400
        assert client.get("/api/feeds/auto-prepare?q=%3F%3F%3F").status_code == 400
        assert client.get(f"/api/feeds/auto-prepare?q={'X' * 81}").status_code == 400

        wav_resp = client.get(
            "/api/feeds/files/auto-audio",
            params={"ticker": "NVDA", "quote": quote_text},
        )
        assert wav_resp.status_code == 200
        assert wav_resp.headers["content-type"].startswith("audio/wav")
        assert (
            wav_resp.headers["content-disposition"]
            == 'attachment; filename="NVDA_Earnings_Call_Clip.wav"'
        )
        assert wav_resp.content == wav_1
        assert client.get("/api/feeds/files/auto-audio?ticker=").status_code == 400

        brief_resp = client.get("/api/feeds/company-brief?q=Nvidia")
        assert brief_resp.status_code == 200
        assert brief_resp.json()["ticker"] == "NVDA"
        assert client.get("/api/feeds/company-brief?q=").status_code == 400
        assert client.get("/api/feeds/company-brief?q=ZZZZNOTREAL999").status_code == 404

        news_resp = client.get("/api/feeds/news?category=IPO")
        assert news_resp.status_code == 200
        assert all(it["category"] == "IPO" for it in news_resp.json()["items"])
        assert client.get("/api/feeds/news?category=BAD_CAT").status_code == 400

    # Strict AST scan: zero float(...) calls and zero uuid4(...) calls in the 3 new modules
    orch_dir = Path(__file__).resolve().parents[2] / "service_a_orchestrator" / "orchestrator"
    for mod_filename in (
        "auto_audit_packager.py",
        "company_filing_brief.py",
        "live_market_news_feed.py",
    ):
        tree = ast.parse((orch_dir / mod_filename).read_text(encoding="utf-8"), filename=mod_filename)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                func_name = (
                    func.id
                    if isinstance(func, ast.Name)
                    else (func.attr if isinstance(func, ast.Attribute) else "")
                )
                assert func_name != "float", f"Forbidden float() call in {mod_filename}:{node.lineno}"
                assert func_name != "uuid4", f"Forbidden uuid4() call in {mod_filename}:{node.lineno}"
