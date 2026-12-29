"""Playwright Chromium E2E tests for In-Website Filing & Call Audio Search, Download & Attach."""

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

_CATALOG_FIXTURES: tuple[dict[str, Any], ...] = (
    {
        "item_id": "registry:hpq",
        "source": "VERIFIED_BUNDLE",
        "dataset_key": "US_10Q",
        "ticker": "HPQ",
        "company_name": "HP Inc.",
        "identifier": "CIK 0000047217",
        "jurisdiction_label": "SEC Form 10-Q · US-GAAP",
        "fiscal_period": "Q3 FY26",
        "has_pdf": True,
        "has_audio": True,
        "pdf_download_url": "/api/feeds/files/pdf?item_id=registry:hpq",
        "pdf_filename": "HPQ_Q3_FY26_Form_10Q.pdf",
        "audio_download_url": "/api/feeds/files/audio?item_id=registry:hpq",
        "audio_filename": "HPQ_Q3_FY26_Earnings_Call.mp3",
        "external_filing_url": "https://www.sec.gov/edgar/browse/?CIK=0000047217",
    },
    {
        "item_id": "registry:infy",
        "source": "VERIFIED_BUNDLE",
        "dataset_key": "SEBI_LODR",
        "ticker": "INFY",
        "company_name": "Infosys Limited",
        "identifier": "CIN L85110KA1981PLC013115",
        "jurisdiction_label": "NSE/BSE SEBI LODR Reg 33 · Ind-AS",
        "fiscal_period": "Q3 FY26",
        "has_pdf": True,
        "has_audio": True,
        "pdf_download_url": "/api/feeds/files/pdf?item_id=registry:infy",
        "pdf_filename": "INFY_Q3_FY26_SEBI_Reg33.pdf",
        "audio_download_url": "/api/feeds/files/audio?item_id=registry:infy",
        "audio_filename": "INFY_Q3_FY26_Earnings_Call.mp3",
        "external_filing_url": "https://www.nseindia.com/",
    },
    {
        "item_id": "registry:fractal",
        "source": "VERIFIED_BUNDLE",
        "dataset_key": "IPO_DRHP",
        "ticker": "FRACTAL",
        "company_name": "Fractal Analytics Limited",
        "identifier": "CIN U72900MH2000PLC125369",
        "jurisdiction_label": "SEBI ICDR DRHP · Restated Ind-AS",
        "fiscal_period": "FY26 DRHP",
        "has_pdf": True,
        "has_audio": True,
        "pdf_download_url": "/api/feeds/files/pdf?item_id=registry:fractal",
        "pdf_filename": "FRACTAL_FY26_SEBI_DRHP.pdf",
        "audio_download_url": "/api/feeds/files/audio?item_id=registry:fractal",
        "audio_filename": "FRACTAL_FY26_Roadshow_Audio.mp3",
        "external_filing_url": "https://www.sebi.gov.in/",
    },
    {
        "item_id": "sec:NVDA",
        "source": "SEC_EDGAR_LIVE",
        "dataset_key": "US_10Q",
        "ticker": "NVDA",
        "company_name": "NVIDIA Corp.",
        "identifier": "CIK 0001045810",
        "jurisdiction_label": "Live SEC EDGAR XBRL · US-GAAP",
        "fiscal_period": "Latest SEC Filing",
        "has_pdf": True,
        "has_audio": False,
        "pdf_download_url": "/api/feeds/files/pdf?item_id=sec:NVDA",
        "pdf_filename": "NVDA_SEC_EDGAR_Statutory_Filing.pdf",
        "audio_download_url": None,
        "audio_filename": None,
        "external_filing_url": "https://www.sec.gov/edgar/browse/?CIK=0001045810",
    },
    {
        "item_id": "sec:AAPL",
        "source": "SEC_EDGAR_LIVE",
        "dataset_key": "US_10Q",
        "ticker": "AAPL",
        "company_name": "Apple Inc.",
        "identifier": "CIK 0000320193",
        "jurisdiction_label": "Live SEC EDGAR XBRL · US-GAAP",
        "fiscal_period": "Latest SEC Filing",
        "has_pdf": True,
        "has_audio": False,
        "pdf_download_url": "/api/feeds/files/pdf?item_id=sec:AAPL",
        "pdf_filename": "AAPL_SEC_EDGAR_Statutory_Filing.pdf",
        "audio_download_url": None,
        "audio_filename": None,
        "external_filing_url": "https://www.sec.gov/edgar/browse/?CIK=0000320193",
    },
)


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


def _build_synthetic_wav_bytes(duration_sec: int = 30, sample_rate: int = 8000) -> bytes:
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


def _filter_search_catalog(query: str, limit: int) -> list[dict[str, Any]]:
    needle = query.strip().lower()
    if not needle:
        return list(_CATALOG_FIXTURES[:limit])
    matched = [
        item
        for item in _CATALOG_FIXTURES
        if needle in str(item["ticker"]).lower()
        or needle in str(item["company_name"]).lower()
        or needle in str(item["identifier"]).lower()
        or needle in str(item["item_id"]).lower()
    ]
    return matched[:limit]


def _fulfill_local_search_and_spa_route(
    route: Any,
    *,
    origin: str,
    dist_dir: Path,
    wav_payload: bytes,
    pdf_payload: bytes,
) -> None:
    """Fulfill `/api/feeds/*` search/download routes & static SPA assets offline."""
    req = route.request
    parsed = urlparse(req.url)
    parsed_path = unquote(parsed.path)
    query_params = parse_qs(parsed.query)
    head_only = req.method.upper() == "HEAD"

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

    if parsed_path == "/api/feeds/search":
        q_raw = (query_params.get("q") or [""])[0]
        limit_raw = int((query_params.get("limit") or ["15"])[0])
        items = _filter_search_catalog(q_raw, max(1, min(limit_raw, 50)))
        body = json.dumps(
            {
                "query": q_raw,
                "total": len(items),
                "results": items,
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

    if parsed_path == "/api/feeds/files/pdf":
        item_id = (query_params.get("item_id") or [""])[0]
        matched = next((x for x in _CATALOG_FIXTURES if x["item_id"] == item_id), None)
        if matched is None:
            route.fulfill(status=404, body=b'{"detail":"Item not found"}')
            return
        fname = str(matched["pdf_filename"])
        route.fulfill(
            status=200,
            headers={
                "Content-Type": "application/pdf",
                "Content-Disposition": f'attachment; filename="{fname}"',
                "Cache-Control": "no-store",
                "Content-Length": str(len(pdf_payload)),
                "Access-Control-Allow-Origin": origin,
            },
            body=b"" if head_only else pdf_payload,
        )
        return

    if parsed_path == "/api/feeds/files/audio":
        item_id = (query_params.get("item_id") or [""])[0]
        matched = next((x for x in _CATALOG_FIXTURES if x["item_id"] == item_id), None)
        if matched is None or not matched.get("has_audio"):
            route.fulfill(status=404, body=b'{"detail":"Audio not available"}')
            return
        fname = str(matched["audio_filename"] or "call_audio.mp3")
        mime = "audio/mpeg" if fname.endswith(".mp3") else "audio/wav"
        route.fulfill(
            status=200,
            headers={
                "Content-Type": mime,
                "Content-Disposition": f'attachment; filename="{fname}"',
                "Cache-Control": "no-store",
                "Content-Length": str(len(wav_payload)),
                "Access-Control-Allow-Origin": origin,
            },
            body=b"" if head_only else wav_payload,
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


@pytest.mark.e2e_ui
def test_in_website_filing_search_download_attach_and_mobile_layout_e2e() -> None:
    """Verify in-website filing/audio search, direct download links, 1-click attach & 375px layout."""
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

    page_errors: list[str] = []
    console_errors: list[str] = []

    with playwright_sync.sync_playwright() as p:
        browser = _launch_chromium_headless(p)
        context = browser.new_context(viewport={"width": 1440, "height": 960})
        if is_local_static:
            context.route(
                f"{local_origin}/**",
                lambda route: _fulfill_local_search_and_spa_route(
                    route,
                    origin=local_origin,
                    dist_dir=dist_dir,
                    wav_payload=wav_bytes,
                    pdf_payload=pdf_bytes,
                ),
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
                re.compile(
                    r"^https://(firestore\.googleapis\.com|identitytoolkit\.googleapis\.com|securetoken\.googleapis\.com)/.*"
                ),
                lambda route: route.abort("internetdisconnected"),
            )

        page = context.new_page()
        page.on("pageerror", lambda err: page_errors.append(str(err)))
        page.on(
            "console",
            lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
        )

        try:
            page.goto(ui_url, wait_until="domcontentloaded", timeout=30_000)
            root = page.locator('[data-testid="editorial-sheet-root"]')
            root.wait_for(state="visible", timeout=15_000)

            # 1. Open Filing Vault Search Modal from masthead & assert default items render
            open_search_btn = page.locator('[data-testid="open-filing-search-modal"]')
            open_search_btn.wait_for(state="visible", timeout=10_000)
            open_search_btn.click()

            search_modal = page.locator('[data-testid="filing-vault-search-modal"]')
            search_modal.wait_for(state="visible", timeout=5_000)

            hpq_card = page.locator('[data-testid="filing-search-item-registry:hpq"]')
            nvda_default = page.locator('[data-testid="filing-search-item-sec:NVDA"]')
            hpq_card.wait_for(state="visible", timeout=8_000)
            nvda_default.wait_for(state="visible", timeout=8_000)
            assert page.locator('[data-testid^="filing-search-item-"]').count() >= 4

            # Verify directory filter tabs (Filing + Call Audio vs Live SEC EDGAR vs All Issuers)
            filter_audio = page.locator('[data-testid="filing-filter-audio"]')
            filter_sec = page.locator('[data-testid="filing-filter-sec"]')
            filter_all = page.locator('[data-testid="filing-filter-all"]')
            if filter_audio.count() > 0 and filter_sec.count() > 0:
                filter_audio.click()
                assert hpq_card.is_visible()
                playwright_sync.expect(nvda_default).to_be_hidden(timeout=3_000)
                filter_sec.click()
                assert nvda_default.is_visible()
                playwright_sync.expect(hpq_card).to_be_hidden(timeout=3_000)
                filter_all.click()
                assert hpq_card.is_visible() and nvda_default.is_visible()

            # 2. Assert Escape closes `filing-vault-search-modal` cleanly
            page.keyboard.press("Escape")
            playwright_sync.expect(search_modal).to_be_hidden(timeout=3_000)

            # Re-open search modal and filter by typing "Infosys"
            open_search_btn.click()
            search_modal.wait_for(state="visible", timeout=5_000)

            search_input = page.locator('[data-testid="filing-vault-search-input"]')
            search_input.fill("Infosys")

            infy_card = page.locator('[data-testid="filing-search-item-registry:infy"]')
            infy_card.wait_for(state="visible", timeout=5_000)
            playwright_sync.expect(hpq_card).to_be_hidden(timeout=5_000)

            # Verify direct Download PDF and Download Audio links & download attributes
            dl_pdf = page.locator('[data-testid="download-pdf-registry:infy"]')
            dl_audio = page.locator('[data-testid="download-audio-registry:infy"]')
            assert dl_pdf.is_visible()
            assert dl_audio.is_visible()
            pdf_href = dl_pdf.get_attribute("href") or ""
            audio_href = dl_audio.get_attribute("href") or ""
            assert "/api/feeds/files/pdf?item_id=registry:infy" in pdf_href
            assert "/api/feeds/files/audio?item_id=registry:infy" in audio_href
            assert dl_pdf.get_attribute("download") is not None
            assert dl_audio.get_attribute("download") is not None

            # Also check live SEC EDGAR search ("NVDA"): Download PDF present, Download Audio absent
            search_input.fill("NVDA")
            nvda_card = page.locator('[data-testid="filing-search-item-sec:NVDA"]')
            nvda_card.wait_for(state="visible", timeout=5_000)
            assert page.locator('[data-testid="download-pdf-sec:NVDA"]').is_visible()
            assert page.locator('[data-testid="download-audio-sec:NVDA"]').count() == 0

            # 3. Filter back to "Infosys" and click `attach-item-registry:infy` -> verify handoff
            search_input.fill("Infosys")
            infy_card.wait_for(state="visible", timeout=5_000)
            attach_btn = page.locator('[data-testid="attach-item-registry:infy"]')
            attach_btn.click()

            playwright_sync.expect(search_modal).to_be_hidden(timeout=8_000)

            pdf_badge = page.locator('[data-testid="attached-pdf-badge"]')
            audio_badge = page.locator('[data-testid="attached-audio-badge"]')
            pdf_badge.wait_for(state="visible", timeout=8_000)
            audio_badge.wait_for(state="visible", timeout=8_000)
            assert "INFY" in pdf_badge.inner_text() or ".pdf" in pdf_badge.inner_text().lower()
            assert "INFY" in audio_badge.inner_text() or ".mp3" in audio_badge.inner_text().lower()

            company_input = page.locator("#audit-company-input")
            ticker_input = page.locator("#audit-ticker-input")
            assert "infosys" in company_input.input_value().lower()
            assert ticker_input.input_value().upper() == "INFY"

            # Verify `open-search-from-audit-modal` re-opens the Filing Vault Search modal too
            in_modal_search_btn = page.locator('[data-testid="open-search-from-audit-modal"]')
            if in_modal_search_btn.count() > 0 and in_modal_search_btn.is_visible():
                in_modal_search_btn.click()
                search_modal.wait_for(state="visible", timeout=5_000)
                page.keyboard.press("Escape")
                playwright_sync.expect(search_modal).to_be_hidden(timeout=3_000)

            # Close Audit New Call modal if still open
            audit_modal = page.locator('.modal-backdrop[role="dialog"]')
            if audit_modal.count() > 0 and audit_modal.first.is_visible():
                page.keyboard.press("Escape")
                playwright_sync.expect(audit_modal.first).to_be_hidden(timeout=3_000)

            # 4. Assert 0px horizontal overflow at 375x812 (both masthead & open search modal)
            page.set_viewport_size({"width": 375, "height": 812})
            page.wait_for_timeout(250)
            assert open_search_btn.is_visible()

            masthead_overflow = _measure_horizontal_overflow_px(page)
            assert masthead_overflow["overflowPx"] <= 2, (
                f"Mobile 375x812 masthead overflowed by +{masthead_overflow['overflowPx']}px: "
                f"{masthead_overflow}"
            )

            open_search_btn.click()
            search_modal.wait_for(state="visible", timeout=5_000)
            page.wait_for_timeout(200)
            modal_overflow = _measure_horizontal_overflow_px(page)
            assert modal_overflow["overflowPx"] <= 2, (
                f"Mobile 375x812 FilingVaultSearchModal overflowed by "
                f"+{modal_overflow['overflowPx']}px: {modal_overflow}"
            )

            page.keyboard.press("Escape")
            playwright_sync.expect(search_modal).to_be_hidden(timeout=3_000)

            # 5. Assert zero uncaught pageerror or console.error events
            assert page_errors == [], f"Unexpected pageerror(s): {page_errors}"
            assert console_errors == [], f"Unexpected console.error(s): {console_errors}"
        finally:
            context.close()
            browser.close()
