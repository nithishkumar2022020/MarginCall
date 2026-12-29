"""Level 5 Editorial Sheet Static Contract Parity & Headless Chromium Playwright E2E Tests."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
from typing import Any, get_args
from urllib.parse import unquote, urlparse

from pydantic import BaseModel
import pytest
from vericall_shared.hashing import compute_proof_hash, verify_proof_hash
from vericall_shared.schemas import (
    AudioClaim,
    AudioExtractionResult,
    AuditReport,
    CriticAuditVerdict,
    CriticCardCheck,
    DiscrepancyCard,
    FilingExtractionResult,
    FilingMetric,
    HistoricalClaimMatch,
    HistoricalDriftResult,
    MathVerificationBatchInput,
    MathVerificationPairInput,
    PipelineStage,
    PipelineStageEvent,
    VerifiedMath,
    VerifiedMathBatch,
)

HARNESS_ROOT = Path(__file__).resolve().parents[2]
_TRUTHY = frozenset({"1", "true", "yes", "on"})
_SEEDED_FEEDBACK_TAGS = ("Sharpest Density", "Clearer Audio Cue", "Better Math Proof")
_TS_INTERFACE_RE = re.compile(
    r"export\s+interface\s+([A-Za-z0-9_]+)\s*\{([^}]*)\}",
    re.MULTILINE,
)
_TS_FIELD_RE = re.compile(r"^\s*([A-Za-z0-9_]+)\??\s*:", re.MULTILINE)
_SHA256_64_RE = re.compile(r"\b([0-9a-f]{64})\b")
_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def _require_frontend_root() -> Path:
    """Resolve application root containing frontend/src or fail cleanly when uncommitted."""
    explicit = os.getenv("VERICALL_APP_ROOT", "").strip()
    candidates: list[Path] = [HARNESS_ROOT]
    if explicit:
        candidates.insert(0, Path(explicit).expanduser().resolve())

    for cand in candidates:
        try:
            if (cand / "frontend" / "src").is_dir():
                return cand
        except OSError:
            continue

    if os.getenv("STRICT_MONOREPO", "").strip().lower() in _TRUTHY:
        raise FileNotFoundError("frontend/src is missing in STRICT_MONOREPO mode")
    pytest.fail("IDE Builder directory 'frontend/src' not yet committed to develop")
    raise AssertionError("unreachable")


def _parse_ts_interfaces(ts_source: str) -> dict[str, set[str]]:
    interfaces: dict[str, set[str]] = {}
    for match in _TS_INTERFACE_RE.finditer(ts_source):
        iface_name = match.group(1)
        body = match.group(2)
        fields = {m.group(1) for m in _TS_FIELD_RE.finditer(body)}
        interfaces[iface_name] = fields
    return interfaces


def _unescape_ts_string_literal(raw_literal: str) -> str:
    """Decode single- or double-quoted TypeScript string literal escapes."""
    inner = raw_literal[1:-1]
    return (
        inner.replace("\\n", "\n")
        .replace("\\t", "\t")
        .replace("\\'", "'")
        .replace('\\"', '"')
        .replace("\\\\", "\\")
    )


def _extract_fallback_showcase_verified_maths(ts_source: str) -> list[dict[str, str]]:
    """Extract verified_math blocks from frontend/src/data/editorialFallbackShowcases.ts."""
    pattern = re.compile(
        r"pair_id:\s*('(?:\\.|[^'])*'|\"(?:\\.|[^\"])*\").*?"
        r"python_code_executed:\s*\n?\s*('(?:\\.|[^'])*'|\"(?:\\.|[^\"])*\"),\s*"
        r"sandbox_stdout:\s*('(?:\\.|[^'])*'|\"(?:\\.|[^\"])*\"),\s*"
        r"sha256_proof_hash:\s*\n?\s*('(?:\\.|[^'])*'|\"(?:\\.|[^\"])*\")",
        re.DOTALL,
    )
    extracted: list[dict[str, str]] = []
    for m in pattern.finditer(ts_source):
        extracted.append(
            {
                "pair_id": _unescape_ts_string_literal(m.group(1)),
                "python_code_executed": _unescape_ts_string_literal(m.group(2)),
                "sandbox_stdout": _unescape_ts_string_literal(m.group(3)),
                "sha256_proof_hash": _unescape_ts_string_literal(m.group(4)),
            }
        )
    return extracted


def _build_synthetic_wav_bytes(duration_sec: int = 110, sample_rate: int = 8000) -> bytes:
    """Build valid 16-bit mono RIFF WAVE bytes supporting showcase [MM:SS] seeks offline."""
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


def _discover_cached_chromium_executable() -> str | None:
    """Locate an installed Playwright chrome-headless-shell binary when minor versions differ."""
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
    """Launch headless Chromium using default binary or newest cached chrome-headless-shell."""
    try:
        return playwright_instance.chromium.launch(headless=True)
    except Exception as exc:
        if "Executable doesn't exist" not in str(exc):
            raise
        fallback_exe = _discover_cached_chromium_executable()
        if not fallback_exe:
            pytest.skip("Chromium headless binary not installed (`playwright install chromium`).")
        return playwright_instance.chromium.launch(headless=True, executable_path=fallback_exe)


def _fulfill_local_static_route(
    route: Any,
    *,
    origin: str,
    dist_dir: Path,
    wav_payload: bytes,
    pdf_payload: bytes,
) -> None:
    """Serve frontend/dist & /api/* showcase media directly into Chromium when offline."""
    req = route.request
    parsed_path = unquote(urlparse(req.url).path)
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
        if start_s == "":
            start = max(0, total - int(end_s))
            end = total - 1
        else:
            start = int(start_s)
            end = int(end_s) if end_s else total - 1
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


def test_typescript_vericall_ts_matches_pydantic_schemas() -> None:
    """Verify 100% field parity between frontend/src/types/vericall.ts and vericall_shared."""
    app_root = _require_frontend_root()
    ts_path = app_root / "frontend" / "src" / "types" / "vericall.ts"
    assert ts_path.is_file(), f"Missing TypeScript contract file: {ts_path}"

    ts_source = ts_path.read_text(encoding="utf-8")
    ts_interfaces = _parse_ts_interfaces(ts_source)

    expected_models: list[tuple[str, type[BaseModel]]] = [
        ("AudioClaim", AudioClaim),
        ("AudioExtractionResult", AudioExtractionResult),
        ("FilingMetric", FilingMetric),
        ("FilingExtractionResult", FilingExtractionResult),
        ("HistoricalClaimMatch", HistoricalClaimMatch),
        ("HistoricalDriftResult", HistoricalDriftResult),
        ("MathVerificationPairInput", MathVerificationPairInput),
        ("MathVerificationBatchInput", MathVerificationBatchInput),
        ("VerifiedMath", VerifiedMath),
        ("VerifiedMathBatch", VerifiedMathBatch),
        ("CriticCardCheck", CriticCardCheck),
        ("CriticAuditVerdict", CriticAuditVerdict),
        ("PipelineStageEvent", PipelineStageEvent),
        ("DiscrepancyCard", DiscrepancyCard),
        ("AuditReport", AuditReport),
    ]

    for ts_name, py_model in expected_models:
        assert ts_name in ts_interfaces, f"Missing TS interface {ts_name} in vericall.ts"
        py_fields = set(py_model.model_fields.keys())
        ts_fields = ts_interfaces[ts_name]
        assert ts_fields == py_fields, (
            f"Schema drift on {ts_name}: TS={sorted(ts_fields)} vs Python={sorted(py_fields)}"
        )

    for tag in _SEEDED_FEEDBACK_TAGS:
        assert f"'{tag}'" in ts_source or f'"{tag}"' in ts_source

    for stage_name in get_args(PipelineStage):
        assert f"'{stage_name}'" in ts_source or f'"{stage_name}"' in ts_source


def test_design_json_and_editorial_css_tokens_contract() -> None:
    """Verify DESIGN.json Editorial Sheet tokens (#f6f4ef, #fffdf9, tabular-nums) & TSX hooks."""
    design_path = HARNESS_ROOT / "DESIGN.json"
    assert design_path.is_file(), "Missing DESIGN.json"

    design = json.loads(design_path.read_text(encoding="utf-8"))
    assert design["selected_variant"]["id"] == "v2"
    assert design["selected_variant"]["name"] == "Editorial Sheet"
    assert design["selected_variant"]["theme_class"] == "theme-paper"

    colors = design["design_tokens"]["colors"]
    assert colors["canvas"].lower() == "#f6f4ef"
    assert colors["surface_primary"].lower() == "#fffdf9"
    assert design["design_tokens"]["typography"]["numeric_alignment"] == "tabular-nums"

    app_root = _require_frontend_root()
    css_path = app_root / "frontend" / "src" / "styles" / "editorial-sheet.css"
    assert css_path.is_file(), f"Missing {css_path}"
    css_text = css_path.read_text(encoding="utf-8").lower()

    assert "--bg-canvas: #f6f4ef" in css_text
    assert "--surface-primary: #fffdf9" in css_text
    assert "--surface-secondary: #efeae0" in css_text
    assert "--border-hairline: #d8d1c3" in css_text
    assert "font-variant-numeric: tabular-nums" in css_text

    for sev_level, sev_spec in colors["severity"].items():
        for token_hex in sev_spec.values():
            assert str(token_hex).lower() in css_text, (
                f"Missing {sev_level} severity token {token_hex} in editorial-sheet.css"
            )

    src_dir = app_root / "frontend" / "src"
    app_tsx = (src_dir / "App.tsx").read_text(encoding="utf-8")
    wave_tsx = (src_dir / "components" / "WaveformAcousticPane.tsx").read_text(encoding="utf-8")
    cards_tsx = (src_dir / "components" / "DiscrepancyCardList.tsx").read_text(encoding="utf-8")
    pdf_tsx = (src_dir / "components" / "PdfDeepViewer.tsx").read_text(encoding="utf-8")
    proof_tsx = (src_dir / "components" / "SandboxProofInspector.tsx").read_text(encoding="utf-8")

    assert 'data-testid="editorial-sheet-root"' in app_tsx
    assert "theme-paper" in app_tsx
    assert 'data-testid="waveform-timestamp-readout"' in wave_tsx
    assert 'data-testid="wavesurfer-container"' in wave_tsx
    assert "seek-audio-pill-" in cards_tsx
    assert "jump-pdf-pill-" in cards_tsx
    assert 'data-testid="pdf-page-input"' in pdf_tsx
    assert 'data-testid="pdf-active-citation-banner"' in pdf_tsx
    assert "#page=${activePage}" in pdf_tsx
    assert "proof-drawer-toggle-" in proof_tsx
    assert "SHA-256 Non-Repudiation Digest:" in proof_tsx


@pytest.mark.adversarial_red
def test_editorial_fallback_showcases_sha256_non_repudiation_integrity() -> None:
    """Adversarial Red check: fallback showcase cards MUST carry valid compute_proof_hash digests."""
    app_root = _require_frontend_root()
    fallback_ts = app_root / "frontend" / "src" / "data" / "editorialFallbackShowcases.ts"
    assert fallback_ts.is_file(), f"Missing {fallback_ts}"

    entries = _extract_fallback_showcase_verified_maths(fallback_ts.read_text(encoding="utf-8"))
    assert len(entries) >= 3, "Expected showcase VerifiedMath entries in fallback file"

    mismatches: list[str] = []
    for entry in entries:
        expected = compute_proof_hash(
            entry["pair_id"],
            entry["python_code_executed"],
            entry["sandbox_stdout"],
        )
        if not verify_proof_hash(
            entry["pair_id"],
            entry["python_code_executed"],
            entry["sandbox_stdout"],
            entry["sha256_proof_hash"],
        ):
            mismatches.append(
                f"{entry['pair_id']}: hardcoded={entry['sha256_proof_hash']} != canonical={expected}"
            )

    assert not mismatches, (
        "Adversarial Red Product Gap in frontend/src/data/editorialFallbackShowcases.ts: "
        "fabricated SHA-256 hashes do not match compute_proof_hash(pair_id, code, stdout): "
        + "; ".join(mismatches)
    )


def _mm_ss_to_seconds(readout_text: str) -> float:
    left_part = readout_text.split("/", 1)[0].strip()
    parts = [int(p) for p in left_part.split(":")]
    if len(parts) == 2:
        return float(parts[0] * 60 + parts[1])
    if len(parts) == 3:
        return float(parts[0] * 3600 + parts[1] * 60 + parts[2])
    raise ValueError(f"Unrecognized MM:SS readout: {readout_text!r}")


@pytest.mark.e2e_ui
def test_editorial_sheet_playwright_chromium_e2e() -> None:
    """Headless Chromium E2E test verifying tokens, ±0.6s seek, #page=N jump, & SHA-256 drawer."""
    playwright_sync = pytest.importorskip(
        "playwright.sync_api",
        reason="Install playwright (`uv pip install playwright && playwright install chromium`).",
    )

    explicit_ui_url = os.getenv("VERICALL_UI_URL", "").strip().rstrip("/")
    app_root = _require_frontend_root() if not explicit_ui_url else HARNESS_ROOT
    dist_dir = app_root / "frontend" / "dist"

    if not explicit_ui_url and not (dist_dir / "index.html").is_file():
        pytest.skip(f"Set VERICALL_UI_URL or build {dist_dir}/index.html (`npm run build`) to run E2E.")

    is_local_static = not bool(explicit_ui_url)
    local_origin = "http://localhost"
    ui_url = explicit_ui_url if explicit_ui_url else local_origin
    wav_bytes = _build_synthetic_wav_bytes(duration_sec=110, sample_rate=8000)
    pdf_bytes = _load_local_pdf_fixture()

    with playwright_sync.sync_playwright() as p:
        browser = _launch_chromium_headless(p)
        context = browser.new_context(viewport={"width": 1440, "height": 960})
        if is_local_static:
            context.route(
                f"{local_origin}/**",
                lambda route: _fulfill_local_static_route(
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

        try:
            page.goto(ui_url, wait_until="domcontentloaded", timeout=30_000)
            root = page.locator('[data-testid="editorial-sheet-root"]')
            root.wait_for(state="visible", timeout=15_000)

            canvas_bg = root.evaluate("el => getComputedStyle(el).backgroundColor")
            assert canvas_bg == "rgb(246, 244, 239)"

            welcome_hero = page.locator('[data-testid="welcome-landing-hero"]')
            welcome_hero.wait_for(state="visible", timeout=10_000)
            assert welcome_hero.is_visible()
            assert page.locator('[data-testid="discrepancy-card-0"]').count() == 0

            page.locator('[data-testid="dataset-pill-US_10Q"]').click()

            first_card = page.locator('[data-testid="discrepancy-card-0"]')
            first_card.wait_for(state="visible", timeout=10_000)
            card_bg = first_card.evaluate("el => getComputedStyle(el).backgroundColor")
            assert card_bg == "rgb(255, 253, 249)"

            num_cell = page.locator(".statutory-table td.num").first
            font_variant = num_cell.evaluate("el => getComputedStyle(el).fontVariantNumeric")
            assert "tabular-nums" in font_variant

            play_btn = page.locator('[data-testid="waveform-play-pause"]')
            page.wait_for_function(
                "() => { const b = document.querySelector("
                "'[data-testid=\"waveform-play-pause\"]'); return Boolean(b && !b.disabled); }",
                timeout=15_000,
            )
            assert play_btn.is_enabled()

            seek_pills = page.locator('[data-testid^="seek-audio-pill-"]')
            target_pill = seek_pills.nth(1) if seek_pills.count() > 1 else seek_pills.first
            pill_title = target_pill.get_attribute("title") or ""
            sec_match = re.search(r"\((\d+(?:\.\d+)?)s\)", pill_title)
            if sec_match:
                expected_sec = float(sec_match.group(1))
            else:
                pill_text = target_pill.inner_text()
                mm_ss = re.search(r"(\d{2}):(\d{2})", pill_text)
                assert mm_ss is not None, f"No MM:SS timestamp on pill: {pill_text!r}"
                expected_sec = float(int(mm_ss.group(1)) * 60 + int(mm_ss.group(2)))

            target_pill.click()
            readout = page.locator('[data-testid="waveform-timestamp-readout"]')
            page.wait_for_timeout(150)
            actual_sec = _mm_ss_to_seconds(readout.inner_text())
            assert abs(actual_sec - expected_sec) <= 0.6, (
                f"Waveform seek {actual_sec}s outside ±0.6s of {expected_sec}s"
            )

            pdf_pills = page.locator('[data-testid^="jump-pdf-pill-"]')
            target_pdf_pill = pdf_pills.nth(1) if pdf_pills.count() > 1 else pdf_pills.first
            pdf_title = target_pdf_pill.get_attribute("title") or ""
            page_match = re.search(r"#page=(\d+)", pdf_title)
            assert page_match is not None
            expected_page = page_match.group(1)

            target_pdf_pill.evaluate("el => el.scrollIntoView({ block: 'center' })")
            target_pdf_pill.click()
            pdf_input = page.locator('[data-testid="pdf-page-input"]')
            playwright_sync.expect(pdf_input).to_have_value(expected_page, timeout=5_000)
            assert pdf_input.input_value() == expected_page

            citation_banner = page.locator('[data-testid="pdf-active-citation-banner"]').inner_text()
            assert f"#page={expected_page}" in citation_banner

            open_link_href = page.locator('[data-testid="pdf-open-new-tab"]').get_attribute("href") or ""
            assert f"#page={expected_page}" in open_link_href

            all_toggles = page.locator('[data-testid^="proof-drawer-toggle-"]')
            target_idx = 1 if all_toggles.count() > 1 else 0
            toggle_btn = all_toggles.nth(target_idx)
            toggle_btn.evaluate("el => el.scrollIntoView({ block: 'center' })")
            if toggle_btn.get_attribute("aria-expanded") == "true":
                toggle_btn.click()
                assert toggle_btn.get_attribute("aria-expanded") == "false"
            toggle_btn.click()

            assert toggle_btn.get_attribute("aria-expanded") == "true"
            drawer_box = toggle_btn.locator("xpath=..")
            drawer_text = drawer_box.inner_text()
            assert "SHA-256 Non-Repudiation Digest:" in drawer_text
            hash_match = _SHA256_64_RE.search(drawer_text)
            assert hash_match is not None, (
                f"Expected 64-char SHA-256 digest in expanded proof drawer, got: {drawer_text!r}"
            )

            page.locator('[data-testid="brand-home-btn"]').click()
            welcome_hero.wait_for(state="visible", timeout=5_000)
            assert welcome_hero.is_visible()
            assert page.locator('[data-testid="discrepancy-card-0"]').count() == 0
        finally:
            context.close()
            browser.close()
