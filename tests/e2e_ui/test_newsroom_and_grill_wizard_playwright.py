"""Playwright Chromium E2E tests for Newsroom Edition, Company Brief & Grill-Me Intake Wizard."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import pytest

HARNESS_ROOT = Path(__file__).resolve().parents[2]
_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")

WCAG_SCAN_JS = r"""
() => {
  function parseColor(str) {
    if (!str) return null;
    const m = str.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)/);
    if (!m) return null;
    return { r: +m[1], g: +m[2], b: +m[3], a: m[4] !== undefined ? +m[4] : 1 };
  }
  function blend(fg, bg) {
    const a = fg.a + bg.a * (1 - fg.a);
    if (a === 0) return { r: 255, g: 255, b: 255, a: 1 };
    return {
      r: (fg.r * fg.a + bg.r * bg.a * (1 - fg.a)) / a,
      g: (fg.g * fg.a + bg.g * bg.a * (1 - fg.a)) / a,
      b: (fg.b * fg.a + bg.b * bg.a * (1 - fg.a)) / a,
      a,
    };
  }
  function effBg(el) {
    const stack = [];
    let cur = el;
    while (cur && cur.nodeType === 1) {
      const bg = parseColor(getComputedStyle(cur).backgroundColor);
      if (bg && bg.a > 0) stack.unshift(bg);
      cur = cur.parentElement;
    }
    const isDark = document.body.dataset.haloTheme === 'G3' ||
      (document.querySelector('[data-halo-theme="G3"]') !== null);
    let acc = isDark ? { r: 11, g: 15, b: 25, a: 1 } : { r: 246, g: 244, b: 239, a: 1 };
    const bodyBg = parseColor(getComputedStyle(document.body).backgroundColor);
    if (bodyBg && bodyBg.a > 0) acc = blend(bodyBg, acc);
    for (const c of stack) acc = blend(c, acc);
    return acc;
  }
  function lum(c) {
    const ch = [c.r, c.g, c.b].map(v => {
      v /= 255;
      return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
  }
  function ratio(c1, c2) {
    const l1 = lum(c1), l2 = lum(c2);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
  }
  const issues = [];
  const els = document.querySelectorAll('button, a, label, input, h1, h2, h3, p, span, blockquote');
  for (const el of els) {
    const rect = el.getBoundingClientRect();
    if (rect.width < 4 || rect.height < 4) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || parseFloat(cs.opacity) < 0.25) continue;
    const directText = Array.from(el.childNodes)
      .filter(n => n.nodeType === 3)
      .map(n => n.textContent.trim())
      .join(' ')
      .trim() || (el.tagName === 'INPUT' && el.type !== 'file' ? (el.value || '').trim() : '');
    if (!directText) continue;
    const fg = parseColor(cs.color);
    if (!fg) continue;
    const bg = effBg(el);
    const fgEff = blend(fg, bg);
    const r = ratio(fgEff, bg);
    const minRatio = (el.tagName === 'BUTTON' || parseFloat(cs.fontSize) >= 18) ? 3.0 : 4.0;
    if (r < minRatio) {
      issues.push({
        tag: el.tagName.toLowerCase(),
        testid: el.getAttribute('data-testid') || '',
        className: String(el.className || '').slice(0, 60),
        text: directText.slice(0, 50),
        ratio: Number(r.toFixed(2)),
        fg: cs.color,
        bg: `rgb(${Math.round(bg.r)},${Math.round(bg.g)},${Math.round(bg.b)})`,
      });
    }
  }
  return issues.slice(0, 25);
}
"""

_NEWS_FEED_ITEMS: tuple[dict[str, Any], ...] = (
    {
        "id": "feed-nvda-10q",
        "category": "QUARTERLY",
        "form_or_tag": "Form 10-Q",
        "ticker": "NVDA",
        "company_name": "NVIDIA Corp.",
        "headline": "NVIDIA Corp. Files Form 10-Q Detailing Data Center Revenue & Gross Margin Trajectory",
        "summary": "Quarterly SEC EDGAR XBRL disclosures break down compute and networking segment growth and GAAP operating margin progression.",
        "source": "SEC EDGAR",
        "published_at": "2026-11-20",
        "url": "https://www.sec.gov/edgar/browse/?CIK=0001045810",
        "has_completed_audit": False,
        "dataset_key": None,
        "inspect_query": "NVDA",
    },
    {
        "id": "feed-hpq-10q",
        "category": "QUARTERLY",
        "form_or_tag": "Form 10-Q",
        "ticker": "HPQ",
        "company_name": "HP Inc.",
        "headline": "HP Inc. Submits Q3 FY26 Form 10-Q With Note 12 Supplier Finance Obligations",
        "summary": "Consolidated US-GAAP statements report Personal Systems and Printing segment margins alongside supplier finance obligations.",
        "source": "SEC EDGAR",
        "published_at": "2026-08-28",
        "url": "https://www.sec.gov/edgar/browse/?CIK=0000047217",
        "has_completed_audit": True,
        "dataset_key": "US_10Q",
        "inspect_query": "HPQ",
    },
    {
        "id": "feed-fractal-drhp",
        "category": "IPO",
        "form_or_tag": "DRHP",
        "ticker": "FRACTAL",
        "company_name": "Fractal Analytics Limited",
        "headline": "Fractal Analytics Limited Files SEBI ICDR Draft Red Herring Prospectus",
        "summary": "Restated Ind-AS consolidated schedules detail enterprise AI revenue cohorts, DSO velocity, and contingent tax liabilities.",
        "source": "SEBI Filings",
        "published_at": "2026-08-19",
        "url": "https://www.sebi.gov.in/",
        "has_completed_audit": True,
        "dataset_key": "IPO_DRHP",
        "inspect_query": "FRACTAL",
    },
    {
        "id": "feed-infy-reg33",
        "category": "QUARTERLY",
        "form_or_tag": "Reg 33",
        "ticker": "INFY",
        "company_name": "Infosys Limited",
        "headline": "Infosys Limited Releases Q3 FY26 SEBI LODR Reg 33 Consolidated Financial Results",
        "summary": "Quarterly Ind-AS filing details operating margin bridge components, utilization metrics, and related-party balances.",
        "source": "NSE / SEBI",
        "published_at": "2026-10-17",
        "url": "https://www.nseindia.com/",
        "has_completed_audit": True,
        "dataset_key": "SEBI_LODR",
        "inspect_query": "INFY",
    },
    {
        "id": "feed-aapl-10k",
        "category": "ANNUAL",
        "form_or_tag": "Form 10-K",
        "ticker": "AAPL",
        "company_name": "Apple Inc.",
        "headline": "Apple Inc. Files Annual Form 10-K Covering Full-Year Products & Services Gross Margin",
        "summary": "Audited annual statutory report discloses regional net sales, Services gross margin expansion, and R&D investments.",
        "source": "SEC EDGAR",
        "published_at": "2026-11-01",
        "url": "https://www.sec.gov/edgar/browse/?CIK=0000320193",
        "has_completed_audit": False,
        "dataset_key": None,
        "inspect_query": "AAPL",
    },
    {
        "id": "feed-rddt-s1",
        "category": "IPO",
        "form_or_tag": "Form S-1",
        "ticker": "RDDT",
        "company_name": "Reddit, Inc.",
        "headline": "Reddit, Inc. Form S-1 Registration Statement Details Advertising ARPU & Licensing",
        "summary": "Statutory SEC registration schedules report daily active unique progression and GAAP gross margin expansion.",
        "source": "SEC EDGAR",
        "published_at": "2026-10-29",
        "url": "https://www.sec.gov/edgar/browse/?CIK=0001713445",
        "has_completed_audit": False,
        "dataset_key": None,
        "inspect_query": "RDDT",
    },
    {
        "id": "feed-googl-news",
        "category": "SURROUNDING_NEWS",
        "form_or_tag": "Earnings Release",
        "ticker": "GOOGL",
        "company_name": "Alphabet Inc.",
        "headline": "Alphabet Inc. Quarterly Earnings Release & Form 10-Q Highlight Cloud Operating Margin",
        "summary": "Official quarterly earnings release accompanies Form 10-Q tables covering Search, YouTube, and Cloud operating profit.",
        "source": "Investor Relations",
        "published_at": "2026-10-29",
        "url": "https://www.sec.gov/edgar/browse/?CIK=0001652044",
        "has_completed_audit": False,
        "dataset_key": None,
        "inspect_query": "GOOGL",
    },
    {
        "id": "feed-amzn-10k",
        "category": "ANNUAL",
        "form_or_tag": "Form 10-K",
        "ticker": "AMZN",
        "company_name": "Amazon.com, Inc.",
        "headline": "Amazon.com, Inc. Annual Form 10-K Breaks Out AWS Operating Income & Useful-Life Schedules",
        "summary": "Full-year SEC filing details North America, International, and AWS segment margins alongside server depreciation schedules.",
        "source": "SEC EDGAR",
        "published_at": "2026-02-06",
        "url": "https://www.sec.gov/edgar/browse/?CIK=0001018724",
        "has_completed_audit": False,
        "dataset_key": None,
        "inspect_query": "AMZN",
    },
)

_NVDA_BRIEF_FIXTURE: dict[str, Any] = {
    "ticker": "NVDA",
    "company_name": "NVIDIA Corporation",
    "identifier": "CIK 0001045810",
    "jurisdiction": "SEC EDGAR · US-GAAP",
    "dataset_key": "US_10Q",
    "has_completed_audit": False,
    "completed_audit_id": None,
    "latest_filing": {
        "form": "10-Q",
        "category": "QUARTERLY",
        "fiscal_period": "Q3 FY26",
        "filing_date": "2026-11-20",
        "report_date": "2026-10-25",
        "accession_number": "0001045810-26-000142",
        "official_filing_url": "https://www.sec.gov/edgar/browse/?CIK=0001045810",
        "pdf_download_url": "/api/feeds/files/pdf?item_id=sec:NVDA",
        "pdf_filename": "NVDA_SEC_EDGAR_Statutory_Filing.pdf",
        "audio_download_url": None,
        "audio_filename": None,
    },
    "key_metrics": {
        "revenue": {
            "concept": "Revenues",
            "label": "Total Revenue",
            "unit": "USD_MILLIONS",
            "period_type": "quarterly",
            "current_value": "35082.00",
            "prior_value": "18120.00",
            "current_period_end": "2026-10-25",
            "prior_period_end": "2025-10-27",
            "delta_pct": "93.61",
            "delta_bps": 9361,
        },
        "gross_margin_pct": {
            "concept": "GrossMarginPct",
            "label": "US-GAAP Gross Margin",
            "unit": "PCT",
            "period_type": "quarterly",
            "current_value": "74.56",
            "prior_value": "73.95",
            "current_period_end": "2026-10-25",
            "prior_period_end": "2025-10-27",
            "delta_pct": "0.82",
            "delta_bps": 61,
        },
        "operating_income": {
            "concept": "OperatingIncomeLoss",
            "label": "Operating Income",
            "unit": "USD_MILLIONS",
            "period_type": "quarterly",
            "current_value": "21869.00",
            "prior_value": "10417.00",
            "current_period_end": "2026-10-25",
            "prior_period_end": "2025-10-27",
            "delta_pct": "109.94",
            "delta_bps": 10994,
        },
    },
    "recent_filings": [
        {
            "form": "10-Q",
            "category": "QUARTERLY",
            "filing_date": "2026-11-20",
            "report_date": "2026-10-25",
            "accession_number": "0001045810-26-000142",
            "official_url": "https://www.sec.gov/edgar/browse/?CIK=0001045810",
        },
        {
            "form": "10-K",
            "category": "ANNUAL",
            "filing_date": "2026-02-26",
            "report_date": "2026-01-26",
            "accession_number": "0001045810-26-000021",
            "official_url": "https://www.sec.gov/edgar/browse/?CIK=0001045810",
        },
    ],
    "surrounding_news": [
        {
            "id": "nvda-news-1",
            "headline": "NVIDIA Corporation Files Q3 FY26 Form 10-Q Reporting $35.08B Revenue",
            "source": "SEC EDGAR",
            "published_at": "2026-11-20",
            "category": "QUARTERLY",
            "url": "https://www.sec.gov/edgar/browse/?CIK=0001045810",
            "summary": "Quarterly XBRL schedules detail Data Center compute shipments and supply commitments.",
        }
    ],
    "fetched_at_iso": "2026-12-29T12:00:00+00:00",
}

_NVDA_AUTO_PREPARE_PLAN: dict[str, Any] = {
    "query": "NVDA",
    "resolved": True,
    "ready_for_zero_touch": False,
    "needs_user_input": True,
    "company_name": "NVIDIA Corporation",
    "ticker": "NVDA",
    "dataset_key": "US_10Q",
    "fiscal_period": "Q3 FY26",
    "filing_form": "Form 10-Q",
    "filing_date": "2026-11-20",
    "pdf_ready": True,
    "pdf_download_url": "/api/feeds/files/pdf?item_id=sec:NVDA",
    "pdf_filename": "NVDA_SEC_EDGAR_Statutory_Filing.pdf",
    "audio_ready": False,
    "audio_source_kind": "AUTO_SYNTH_CLIP",
    "audio_download_url": "/api/feeds/files/auto-audio?ticker=NVDA",
    "audio_filename": "NVDA_Earnings_Call_Clip.wav",
    "recommended_mode": "fast",
    "status_headline": "Official Form 10-Q PDF ready · Select call audio option",
    "questions": [
        {
            "id": "audio_source",
            "kind": "single_choice",
            "question": "How would you like to pair NVIDIA Corporation's Form 10-Q with executive call audio?",
            "allow_other": True,
            "other_placeholder": "Optional focus instruction…",
            "options": [
                {
                    "label": "(Recommended) Auto-generate 16kHz earnings call verification clip from XBRL disclosures",
                    "value": "AUTO_CLIP",
                    "description": "Synthesizes a deterministic 16kHz PCM WAV executive benchmark clip.",
                    "recommended": True,
                },
                {
                    "label": "Upload my own MP3 or WAV earnings call recording",
                    "value": "UPLOAD_AUDIO",
                    "description": "Attach a local earnings call audio file from your computer.",
                    "recommended": False,
                },
                {
                    "label": "Paste a specific executive quote or guidance claim to test",
                    "value": "CUSTOM_QUOTE",
                    "description": "Synthesizes spoken call audio from your pasted quote.",
                    "recommended": False,
                },
            ],
        },
        {
            "id": "analysis_mode",
            "kind": "single_choice",
            "question": "How deep should MarginCall cross-examine NVIDIA Corporation (NVDA)?",
            "allow_other": True,
            "other_placeholder": "Optional focus area…",
            "options": [
                {
                    "label": "(Recommended) Fast Headline & Margin Check (~20s)",
                    "value": "fast",
                    "description": "Rapid verification of headline revenue, gross margin, and operating income.",
                    "recommended": True,
                },
                {
                    "label": "Thorough Full-Filing & Footnote Audit (~45s)",
                    "value": "thorough",
                    "description": "Deep multi-pass Compliance Critic audit across footnotes and schedules.",
                    "recommended": False,
                },
            ],
        },
    ],
}


def _discover_cached_chromium_executable() -> str | None:
    cache_roots = [
        Path.home() / "Library" / "Caches" / "ms-playwright",
        Path.home() / ".cache" / "ms-playwright",
    ]
    candidates: list[Path] = []
    for root in cache_roots:
        if not root.is_dir():
            continue
        for match in root.glob("chromium_headless_shell-*/*/chrome-headless-shell"):
            if match.is_file() and os.access(match, os.X_OK):
                candidates.append(match)
    if not candidates:
        return None
    candidates.sort(key=lambda p: str(p), reverse=True)
    return str(candidates[0])


def _launch_chromium_headless(playwright_instance: Any) -> Any:
    try:
        return playwright_instance.chromium.launch(headless=True)
    except Exception as exc:
        if "Executable doesn't exist" not in str(exc):
            raise
        fallback_exe = _discover_cached_chromium_executable()
        if not fallback_exe:
            pytest.skip("Chromium headless binary not installed (`playwright install chromium`).")
        return playwright_instance.chromium.launch(headless=True, executable_path=fallback_exe)


def _build_synthetic_wav_bytes(duration_sec: int = 12, sample_rate: int = 16000) -> bytes:
    num_samples = duration_sec * sample_rate
    pcm_size = num_samples * 2
    header = (
        b"RIFF"
        + (36 + pcm_size).to_bytes(4, "little")
        + b"WAVEfmt "
        + (16).to_bytes(4, "little")
        + (1).to_bytes(2, "little")
        + (1).to_bytes(2, "little")
        + sample_rate.to_bytes(4, "little")
        + (sample_rate * 2).to_bytes(4, "little")
        + (2).to_bytes(2, "little")
        + (16).to_bytes(2, "little")
        + b"data"
        + pcm_size.to_bytes(4, "little")
    )
    return header + (b"\x00\x00" * num_samples)


def _load_local_pdf_fixture() -> bytes:
    pdf_cand = HARNESS_ROOT / "datasets" / "us_10q_sample" / "filing.pdf"
    if pdf_cand.is_file():
        return pdf_cand.read_bytes()
    return (
        b"%PDF-1.4\n1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n"
        b"2 0 obj<< /Type /Pages /Kids [3 0 R] /Count 1 >>endobj\n"
        b"3 0 obj<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>endobj\n"
        b"xref\n0 4\n0000000000 65535 f \ntrailer<< /Root 1 0 R /Size 4 >>\n%%EOF\n"
    )


def _load_nvda_audit_report_fixture() -> dict[str, Any]:
    snap_path = HARNESS_ROOT / "datasets" / "showcase_seed_snapshot.json"
    if snap_path.is_file():
        raw_list = json.loads(snap_path.read_text(encoding="utf-8"))
        if isinstance(raw_list, list) and raw_list:
            base = dict(raw_list[0])
            base["audit_id"] = "audit_nvda_auto_01"
            base["company_name"] = "NVIDIA Corporation"
            base["ticker"] = "NVDA"
            base["fiscal_period"] = "Q3 FY26"
            base["audio_url"] = "/api/audits/audit_nvda_auto_01/media/audio"
            base["pdf_url"] = "/api/audits/audit_nvda_auto_01/media/pdf"
            return base
    return {
        "audit_id": "audit_nvda_auto_01",
        "owner_uid": "PUBLIC_SHOWCASE",
        "is_showcase": False,
        "dataset_key": "US_10Q",
        "company_name": "NVIDIA Corporation",
        "ticker": "NVDA",
        "fiscal_period": "Q3 FY26",
        "executive_credibility_index": 88,
        "executive_summary": "Cross-examination completed against NVIDIA Q3 FY26 Form 10-Q.",
        "audio_url": "/api/audits/audit_nvda_auto_01/media/audio",
        "pdf_url": "/api/audits/audit_nvda_auto_01/media/pdf",
        "discrepancy_cards": [],
        "all_audio_claims": [],
        "pipeline_events": [],
        "critic_passes_completed": 1,
        "model_armor_status": "CLEAN",
        "cloud_trace_id": "0123456789abcdef0123456789abcdef",
        "cloud_trace_url": "https://console.cloud.google.com/traces/list?project=gemini-sprints26hyd-1328",
        "feedback_counts": {},
        "created_at_iso": "2026-12-29T12:00:00+00:00",
    }


def _measure_horizontal_overflow_px(page: Any) -> dict[str, Any]:
    result: dict[str, Any] = page.evaluate(
        """() => {
          const vw = window.innerWidth;
          const docSw = document.documentElement.scrollWidth;
          const bodySw = document.body ? document.body.scrollWidth : 0;
          const culprits = [];
          for (const el of document.querySelectorAll('*')) {
            const r = el.getBoundingClientRect();
            if (r.width > 0 && r.height > 0 && r.right > vw + 1.5) {
              const tid = el.getAttribute('data-testid');
              culprits.push(`${el.tagName.toLowerCase()}${tid ? '[' + tid + ']' : ''}(right=${Math.round(r.right)}px)`);
            }
          }
          return {
            innerWidth: vw,
            docScrollWidth: docSw,
            bodyScrollWidth: bodySw,
            overflowPx: Math.max(docSw, bodySw) - vw,
            culprits: culprits.slice(0, 6),
          };
        }"""
    )
    return result


def _assert_g1_porcelain_invariants(page: Any) -> None:
    active_theme = page.evaluate("() => document.body.dataset.haloTheme || ''")
    assert active_theme == "G1", f"Expected permanently finalized haloTheme='G1', got {active_theme!r}"
    body_bg = page.evaluate("() => getComputedStyle(document.body).backgroundColor")
    assert body_bg == "rgb(246, 244, 239)", f"Expected G1 Porcelain canvas, got {body_bg!r}"
    assert page.locator('[data-testid="toggle-halo-theme"]').count() == 0
    assert page.locator('[data-testid^="halo-preset-"]').count() == 0
    assert page.locator('.masthead-bar [data-testid="density-comfortable"]').count() == 0
    assert page.locator('.masthead-bar [data-testid="density-compact"]').count() == 0


def _fulfill_newsroom_and_wizard_routes(
    route: Any,
    *,
    origin: str,
    dist_dir: Path,
    wav_payload: bytes,
    pdf_payload: bytes,
    audit_report_payload: dict[str, Any],
    invoked: dict[str, list[str]],
) -> None:
    req = route.request
    parsed = urlparse(req.url)
    parsed_path = unquote(parsed.path)
    query_params = parse_qs(parsed.query)
    method = req.method.upper()
    head_only = method == "HEAD"

    if parsed_path in ("/api/healthz", "/healthz"):
        body = json.dumps({"status": "ok", "service": "vericall-local-preview"}).encode("utf-8")
        route.fulfill(
            status=200,
            headers={"Content-Type": "application/json", "Content-Length": str(len(body))},
            body=b"" if head_only else body,
        )
        return

    if parsed_path == "/api/audits":
        body = json.dumps({"audits": [], "count": 0}).encode("utf-8")
        route.fulfill(
            status=200,
            headers={"Content-Type": "application/json", "Content-Length": str(len(body))},
            body=b"" if head_only else body,
        )
        return

    if parsed_path == "/api/feeds/news":
        cat = ((query_params.get("category") or ["ALL"])[0] or "ALL").upper()
        q_str = ((query_params.get("q") or [""])[0] or "").strip().lower()
        counts = {
            "ALL": len(_NEWS_FEED_ITEMS),
            "QUARTERLY": sum(1 for i in _NEWS_FEED_ITEMS if i["category"] == "QUARTERLY"),
            "ANNUAL": sum(1 for i in _NEWS_FEED_ITEMS if i["category"] == "ANNUAL"),
            "IPO": sum(1 for i in _NEWS_FEED_ITEMS if i["category"] == "IPO"),
            "SURROUNDING_NEWS": sum(1 for i in _NEWS_FEED_ITEMS if i["category"] == "SURROUNDING_NEWS"),
        }
        items = [
            item
            for item in _NEWS_FEED_ITEMS
            if (cat == "ALL" or item["category"] == cat)
            and (
                not q_str
                or q_str in str(item.get("ticker") or "").lower()
                or q_str in str(item["company_name"]).lower()
                or q_str in str(item["headline"]).lower()
            )
        ]
        body = json.dumps(
            {
                "status": "ok",
                "category": cat,
                "query": q_str,
                "total": len(items),
                "counts_by_category": counts,
                "updated_at_iso": "2026-12-29T12:00:00+00:00",
                "items": items,
            }
        ).encode("utf-8")
        route.fulfill(
            status=200,
            headers={
                "Content-Type": "application/json",
                "Content-Length": str(len(body)),
                "Access-Control-Allow-Origin": origin,
            },
            body=b"" if head_only else body,
        )
        return

    if parsed_path == "/api/feeds/company-brief":
        invoked["company_brief"].append(req.url)
        body = json.dumps(_NVDA_BRIEF_FIXTURE).encode("utf-8")
        route.fulfill(
            status=200,
            headers={
                "Content-Type": "application/json",
                "Content-Length": str(len(body)),
                "Access-Control-Allow-Origin": origin,
            },
            body=b"" if head_only else body,
        )
        return

    if parsed_path == "/api/feeds/auto-prepare":
        invoked["auto_prepare"].append(req.url)
        body = json.dumps(_NVDA_AUTO_PREPARE_PLAN).encode("utf-8")
        route.fulfill(
            status=200,
            headers={
                "Content-Type": "application/json",
                "Content-Length": str(len(body)),
                "Access-Control-Allow-Origin": origin,
            },
            body=b"" if head_only else body,
        )
        return

    if parsed_path == "/api/feeds/search":
        body = json.dumps({"query": "", "total": 0, "results": []}).encode("utf-8")
        route.fulfill(
            status=200,
            headers={
                "Content-Type": "application/json",
                "Content-Length": str(len(body)),
                "Access-Control-Allow-Origin": origin,
            },
            body=b"" if head_only else body,
        )
        return

    if parsed_path == "/api/feeds/files/pdf":
        invoked["pdf"].append(req.url)
        route.fulfill(
            status=200,
            headers={
                "Content-Type": "application/pdf",
                "Content-Disposition": 'attachment; filename="NVDA_SEC_EDGAR_Statutory_Filing.pdf"',
                "Cache-Control": "no-store",
                "Content-Length": str(len(pdf_payload)),
                "Access-Control-Allow-Origin": origin,
            },
            body=b"" if head_only else pdf_payload,
        )
        return

    if parsed_path == "/api/feeds/files/auto-audio":
        invoked["auto_audio"].append(req.url)
        route.fulfill(
            status=200,
            headers={
                "Content-Type": "audio/wav",
                "Content-Disposition": 'attachment; filename="NVDA_Earnings_Call_Clip.wav"',
                "Cache-Control": "no-store",
                "Content-Length": str(len(wav_payload)),
                "Access-Control-Allow-Origin": origin,
            },
            body=b"" if head_only else wav_payload,
        )
        return

    if parsed_path == "/api/feeds/files/audio":
        invoked["audio"].append(req.url)
        route.fulfill(
            status=200,
            headers={
                "Content-Type": "audio/wav",
                "Content-Disposition": 'attachment; filename="Call_Audio.wav"',
                "Cache-Control": "no-store",
                "Content-Length": str(len(wav_payload)),
                "Access-Control-Allow-Origin": origin,
            },
            body=b"" if head_only else wav_payload,
        )
        return

    if parsed_path == "/api/audits/run" and method == "POST":
        invoked["run_audit"].append(req.url)
        body = json.dumps(audit_report_payload).encode("utf-8")
        route.fulfill(
            status=200,
            headers={
                "Content-Type": "application/json",
                "Content-Length": str(len(body)),
                "Access-Control-Allow-Origin": origin,
            },
            body=body,
        )
        return

    if parsed_path.startswith("/api/audits/") and parsed_path.endswith(("/media/audio", "/media/pdf")):
        is_audio = parsed_path.endswith("/media/audio")
        payload = wav_payload if is_audio else pdf_payload
        ctype = "audio/wav" if is_audio else "application/pdf"
        total = len(payload)
        range_hdr = req.headers.get("range") or req.headers.get("Range")
        if not range_hdr:
            route.fulfill(
                status=200,
                headers={
                    "Content-Type": ctype,
                    "Accept-Ranges": "bytes",
                    "Content-Length": str(total),
                },
                body=b"" if head_only else payload,
            )
            return
        m = _RANGE_RE.match(range_hdr.strip())
        if not m or (m.group(1) == "" and m.group(2) == ""):
            route.fulfill(status=416, headers={"Content-Range": f"bytes */{total}"}, body=b"")
            return
        start_s, end_s = m.groups()
        start = max(0, total - int(end_s)) if start_s == "" else int(start_s)
        end = (total - 1) if start_s == "" else (int(end_s) if end_s else total - 1)
        if start >= total or start > end:
            route.fulfill(status=416, headers={"Content-Range": f"bytes */{total}"}, body=b"")
            return
        end = min(end, total - 1)
        chunk = payload[start : end + 1]
        route.fulfill(
            status=206,
            headers={
                "Content-Type": ctype,
                "Accept-Ranges": "bytes",
                "Content-Range": f"bytes {start}-{end}/{total}",
                "Content-Length": str(len(chunk)),
            },
            body=b"" if head_only else chunk,
        )
        return

    rel = parsed_path.lstrip("/") or "index.html"
    target_file = (dist_dir / rel).resolve()
    if not str(target_file).startswith(str(dist_dir.resolve())):
        route.fulfill(status=403, body=b"Forbidden")
        return
    if not target_file.is_file():
        target_file = dist_dir / "index.html"

    suffix = target_file.suffix.lower()
    mime_map = {
        ".html": "text/html; charset=utf-8",
        ".js": "application/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".svg": "image/svg+xml",
        ".json": "application/json",
        ".png": "image/png",
        ".ico": "image/x-icon",
    }
    raw = target_file.read_bytes()
    route.fulfill(
        status=200,
        headers={
            "Content-Type": mime_map.get(suffix, "application/octet-stream"),
            "Content-Length": str(len(raw)),
            "Access-Control-Allow-Origin": origin,
        },
        body=b"" if head_only else raw,
    )


@pytest.mark.e2e_ui
def test_newsroom_wire_company_brief_and_grill_me_wizard_playwright_e2e() -> None:
    """Verify Welcome Landing, Newsroom Wire, CompanyFilingBriefView, GrillMeIntakeWizard, G1 WCAG & 375px."""
    playwright_sync = pytest.importorskip(
        "playwright.sync_api",
        reason="Install playwright (`uv pip install playwright && playwright install chromium`).",
    )

    explicit_ui_url = os.getenv("VERICALL_UI_URL", "").strip().rstrip("/")
    dist_dir = HARNESS_ROOT / "frontend" / "dist"
    if not explicit_ui_url and not (dist_dir / "index.html").is_file():
        pytest.skip(f"Build {dist_dir}/index.html (`npm --prefix frontend run build`) to run E2E.")

    is_local_static = not bool(explicit_ui_url)
    local_origin = "http://localhost"
    ui_url = explicit_ui_url if explicit_ui_url else local_origin
    wav_bytes = _build_synthetic_wav_bytes()
    pdf_bytes = _load_local_pdf_fixture()
    audit_report_fixture = _load_nvda_audit_report_fixture()

    invoked_endpoints: dict[str, list[str]] = {
        "company_brief": [],
        "auto_prepare": [],
        "pdf": [],
        "auto_audio": [],
        "audio": [],
        "run_audit": [],
    }
    page_errors: list[str] = []
    console_errors: list[str] = []

    with playwright_sync.sync_playwright() as p:
        browser = _launch_chromium_headless(p)
        context = browser.new_context(
            viewport={"width": 1440, "height": 960},
            accept_downloads=True,
        )
        if is_local_static:
            # Fallback catch-all registered first (Playwright evaluates LIFO) so no external URL hangs offline
            context.route(
                re.compile(r"^https?://(?!localhost\b).*"),
                lambda route: route.abort("internetdisconnected"),
            )
            context.route(
                re.compile(r"^https://(fonts\.googleapis\.com|fonts\.gstatic\.com)/.*"),
                lambda route: route.fulfill(status=200, content_type="text/css", body=""),
            )
            context.route(
                re.compile(r"^https://www\.google\.com/images/cleardot\.gif.*"),
                lambda route: route.fulfill(status=204, body=b""),
            )
            context.route(
                f"{local_origin}/**",
                lambda route: _fulfill_newsroom_and_wizard_routes(
                    route,
                    origin=local_origin,
                    dist_dir=dist_dir,
                    wav_payload=wav_bytes,
                    pdf_payload=pdf_bytes,
                    audit_report_payload=audit_report_fixture,
                    invoked=invoked_endpoints,
                ),
            )
        page = context.new_page()
        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.on(
            "console",
            lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
        )

        # Also track requests via page.on('request') so assertions work identically against live URLs
        def _record_live_req(req: Any) -> None:
            if not is_local_static:
                url = str(req.url)
                if "/api/feeds/files/pdf" in url:
                    invoked_endpoints["pdf"].append(url)
                elif "/api/feeds/files/auto-audio" in url:
                    invoked_endpoints["auto_audio"].append(url)
                elif "/api/audits/run" in url and str(req.method).upper() == "POST":
                    invoked_endpoints["run_audit"].append(url)

        page.on("request", _record_live_req)

        try:
            page.goto(ui_url, wait_until="domcontentloaded", timeout=30_000)
            root = page.locator('[data-testid="editorial-sheet-root"]')
            root.wait_for(state="visible", timeout=15_000)
            page.add_style_tag(content="*, *::before, *::after { transition-duration: 0s !important; }")

            # ------------------------------------------------------------------
            # 1. Welcome Landing Hero + Newsroom Edition (`LiveFilingsFeedLanding`)
            # ------------------------------------------------------------------
            _assert_g1_porcelain_invariants(page)

            welcome_hero = page.locator('[data-testid="welcome-landing-hero"]')
            welcome_hero.wait_for(state="visible", timeout=10_000)
            assert "Verify every spoken earnings claim against the official filing." in (
                welcome_hero.inner_text()
            )
            assert page.locator('[data-testid="discrepancy-card-0"]').count() == 0

            hub = page.locator('[data-testid="live-filings-feed-hub"]')
            hub.wait_for(state="visible", timeout=10_000)

            wire_masthead = hub.locator(".mc-wire-masthead")
            assert wire_masthead.is_visible()
            assert "Live Dispatches" in wire_masthead.inner_text()
            assert hub.locator('[data-testid="wire-dispatch-0"]').is_visible()

            for cat_key in ("ALL", "QUARTERLY", "ANNUAL", "IPO", "SURROUNDING_NEWS"):
                tab_loc = hub.locator(f'[data-testid="feed-filter-{cat_key}"]')
                assert tab_loc.is_visible(), f"Missing edition tab feed-filter-{cat_key}"

            left_col = hub.locator(".mc-editorial-desk-col")
            right_col = hub.locator(".mc-wire-tape-col")
            assert left_col.is_visible()
            assert right_col.is_visible()
            assert "Just Hit the Tape" in right_col.inner_text()

            left_rect = left_col.bounding_box()
            right_rect = right_col.bounding_box()
            assert left_rect is not None and right_rect is not None
            assert left_rect["width"] > right_rect["width"], (
                f"Expected asymmetric lead column wider than wire column: {left_rect} vs {right_rect}"
            )
            assert right_rect["x"] >= (left_rect["x"] + left_rect["width"] - 2), (
                f"Expected side-by-side columns at 1440x960: left={left_rect}, right={right_rect}"
            )

            lead_headline = left_col.locator(".mc-lead-headline").first
            assert lead_headline.is_visible()
            lead_font = lead_headline.evaluate("el => getComputedStyle(el).fontFamily").lower()
            assert any(f in lead_font for f in ("newsreader", "georgia", "serif")), (
                f"Expected serif font on .mc-lead-headline, got {lead_font!r}"
            )

            sec_story = left_col.locator(".mc-secondary-story").first
            assert sec_story.is_visible()
            sec_border_top = sec_story.evaluate("el => getComputedStyle(el).borderTopWidth")
            assert sec_border_top != "0px", (
                f"Expected hairline border-top on .mc-secondary-story, got {sec_border_top!r}"
            )

            # Test switching edition tabs: IPO -> DRHP / Form S-1 lead story, then ALL
            hub.locator('[data-testid="feed-filter-IPO"]').click()
            page.wait_for_timeout(200)
            ipo_lead_text = hub.locator('[data-testid="live-feed-card-0"]').first.inner_text()
            assert any(tok in ipo_lead_text for tok in ("DRHP", "Form S-1", "Prospectus", "S-1")), (
                f"Expected IPO lead story after clicking feed-filter-IPO, got: {ipo_lead_text!r}"
            )

            hub.locator('[data-testid="feed-filter-ALL"]').click()
            page.wait_for_timeout(200)
            assert hub.locator(".mc-secondary-story").count() >= 2

            # Verify Escape closes wizard and restores focus to non-disabling Newsroom trigger
            lead_auto_btn = hub.locator('[data-testid="feed-auto-analyze-0"]').first
            lead_auto_btn.focus()
            lead_auto_btn.click()
            wizard_early = page.locator('[data-testid="grill-me-wizard-modal"]')
            wizard_early.wait_for(state="visible", timeout=8_000)
            page.keyboard.press("Escape")
            playwright_sync.expect(wizard_early).to_be_hidden(timeout=4_000)
            page.wait_for_timeout(80)
            restored_tid = page.evaluate(
                "() => document.activeElement?.getAttribute('data-testid') || ''"
            )
            assert restored_tid == "feed-auto-analyze-0", (
                f"Expected focus restored to feed-auto-analyze-0 after Escape, got {restored_tid!r}"
            )

            # WCAG contrast in permanently finalized G1 Porcelain across Welcome Landing + Newsroom Wire
            _assert_g1_porcelain_invariants(page)
            newsroom_contrast_issues = page.evaluate(WCAG_SCAN_JS)
            assert newsroom_contrast_issues == [], (
                f"Welcome Landing & Newsroom WCAG contrast issues in G1: {newsroom_contrast_issues}"
            )

            # Verify Polished Add Company Modal studio intake dropcards & G1 WCAG contrast
            page.locator('[data-testid="welcome-add-company-btn"]').click()
            add_modal = page.locator('.modal-backdrop[role="dialog"]')
            add_modal.first.wait_for(state="visible", timeout=5_000)
            assert page.locator(".ev2-upload-dropcard").count() >= 2
            assert page.locator("#upload-pdf-input").count() == 1
            assert page.locator("#upload-audio-input").count() == 1
            add_modal_contrast = page.evaluate(WCAG_SCAN_JS)
            assert add_modal_contrast == [], (
                f"Polished Add Company Modal WCAG contrast issues in G1: {add_modal_contrast}"
            )
            page.keyboard.press("Escape")
            playwright_sync.expect(add_modal.first).to_be_hidden(timeout=4_000)

            # Mobile 375x812 overflow check on Newsroom Wire
            page.set_viewport_size({"width": 375, "height": 812})
            page.wait_for_timeout(250)
            newsroom_mobile = _measure_horizontal_overflow_px(page)
            assert newsroom_mobile["overflowPx"] <= 2, (
                f"Newsroom mobile 375x812 overflow: {newsroom_mobile}"
            )
            page.set_viewport_size({"width": 1440, "height": 960})
            page.wait_for_timeout(200)

            # ------------------------------------------------------------------
            # 2. `CompanyFilingBriefView` (`NVDA`)
            # ------------------------------------------------------------------
            quick_nvda = page.locator('[data-testid="quick-jump-NVDA"]').first
            quick_nvda.click()

            brief_view = page.locator('[data-testid="company-filing-brief-view"]')
            brief_view.wait_for(state="visible", timeout=8_000)
            brief_auto_btn = page.locator('[data-testid="brief-auto-analyze-btn"]')
            brief_auto_btn.wait_for(state="visible", timeout=8_000)
            brief_dl_pdf = page.locator('[data-testid="brief-download-pdf"]')
            assert brief_dl_pdf.is_visible()

            brief_text = brief_view.inner_text()
            assert "NVIDIA" in brief_text.upper()
            assert "Key Numbers in Latest Filing" in brief_text

            brief_contrast_issues = page.evaluate(WCAG_SCAN_JS)
            assert brief_contrast_issues == [], (
                f"CompanyFilingBriefView WCAG contrast issues in G1: {brief_contrast_issues}"
            )

            # Mobile 375x812 overflow check on CompanyFilingBriefView
            page.set_viewport_size({"width": 375, "height": 812})
            page.wait_for_timeout(250)
            brief_mobile = _measure_horizontal_overflow_px(page)
            assert brief_mobile["overflowPx"] <= 2, (
                f"CompanyFilingBriefView mobile 375x812 overflow: {brief_mobile}"
            )
            page.set_viewport_size({"width": 1440, "height": 960})
            page.wait_for_timeout(200)

            # ------------------------------------------------------------------
            # 3. `GrillMeIntakeWizard` Progressive Flow & Keyboard Shortcuts
            # ------------------------------------------------------------------
            brief_auto_btn.focus()
            brief_auto_btn.click()

            wizard = page.locator('[data-testid="grill-me-wizard-modal"]')
            wizard.wait_for(state="visible", timeout=8_000)

            step_pill = page.locator('[data-testid="grill-wizard-step-pill"]')
            playwright_sync.expect(step_pill).to_have_text("Question 1 of 2", timeout=5_000)

            option_1 = page.locator('[data-testid="grill-option-1"]')
            assert option_1.is_visible()
            assert "(Recommended)" in option_1.inner_text()

            # Press key "3" (`CUSTOM_QUOTE`) -> inline text input expands
            page.keyboard.press("3")
            inline_input = page.locator('[data-testid="grill-inline-text-input"]')
            inline_input.wait_for(state="visible", timeout=4_000)

            # Move focus out of `<input>` onto radio button so numeric shortcut "1" fires cleanly
            page.locator('[data-testid="grill-option-3"]').focus()
            page.keyboard.press("1")

            # Auto-advances to Question 2 of 2 (`analysis_mode`)
            playwright_sync.expect(step_pill).to_have_text("Question 2 of 2", timeout=5_000)
            assert page.locator('[data-testid="grill-wizard-back-btn"]').is_visible()
            assert page.locator('[data-testid="grill-wizard-launch-btn"]').is_visible()

            # Verify Escape closes wizard cleanly and leaves opener interactive
            page.keyboard.press("Escape")
            playwright_sync.expect(wizard).to_be_hidden(timeout=4_000)
            assert brief_auto_btn.is_enabled()

            # ------------------------------------------------------------------
            # 4. G1 Porcelain WCAG Contrast & `375x812` Overflow on Wizard + Launch
            # ------------------------------------------------------------------
            _assert_g1_porcelain_invariants(page)
            brief_auto_btn.click()
            wizard.wait_for(state="visible", timeout=6_000)
            page.wait_for_timeout(120)
            wiz_contrast_issues = page.evaluate(WCAG_SCAN_JS)
            assert wiz_contrast_issues == [], (
                f"GrillMeIntakeWizard WCAG contrast issues in G1: {wiz_contrast_issues}"
            )
            page.keyboard.press("Escape")
            playwright_sync.expect(wizard).to_be_hidden(timeout=4_000)

            # Re-open wizard, verify 375x812 mobile zero-overflow, then launch full analysis
            brief_auto_btn.click()
            wizard.wait_for(state="visible", timeout=6_000)

            page.set_viewport_size({"width": 375, "height": 812})
            page.wait_for_timeout(250)
            wizard_mobile = _measure_horizontal_overflow_px(page)
            assert wizard_mobile["overflowPx"] <= 2, (
                f"GrillMeIntakeWizard mobile 375x812 overflow: {wizard_mobile}"
            )
            page.set_viewport_size({"width": 1440, "height": 960})
            page.wait_for_timeout(150)

            page.locator('[data-testid="grill-wizard-next-btn"]').click()
            playwright_sync.expect(step_pill).to_have_text("Question 2 of 2", timeout=5_000)

            invoked_endpoints["pdf"].clear()
            invoked_endpoints["auto_audio"].clear()
            invoked_endpoints["run_audit"].clear()

            launch_btn = page.locator('[data-testid="grill-wizard-launch-btn"]')
            assert "Download Audio + PDF & Start Analysis" in launch_btn.inner_text()
            launch_btn.click()

            playwright_sync.expect(wizard).to_be_hidden(timeout=12_000)
            assert len(invoked_endpoints["pdf"]) >= 1, "Expected /api/feeds/files/pdf download call"
            assert len(invoked_endpoints["auto_audio"]) >= 1, (
                "Expected /api/feeds/files/auto-audio download call"
            )
            assert len(invoked_endpoints["run_audit"]) >= 1, (
                "Expected POST /api/audits/run pipeline launch call"
            )

            assert page_errors == [], f"Unexpected pageerror(s): {page_errors}"
            assert console_errors == [], f"Unexpected console.error(s): {console_errors}"
        finally:
            context.close()
            browser.close()
