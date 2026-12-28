"""Level 5 Editorial Sheet Static Contract Parity & Headless Chromium Playwright E2E Tests."""

from __future__ import annotations

from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import threading
from typing import Any, Generator, get_args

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


def _require_frontend_root() -> Path:
    """Resolve application root containing frontend/src or fail cleanly when uncommitted."""
    explicit = os.getenv("VERICALL_APP_ROOT", "").strip()
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser().resolve())
    candidates.append(HARNESS_ROOT)

    for cand in candidates:
        if (cand / "frontend" / "src").is_dir():
            return cand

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


class _QuietStaticHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


@contextmanager
def _serve_static_dist(dist_dir: Path) -> Generator[str, None, None]:
    handler = partial(_QuietStaticHandler, directory=str(dist_dir))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    raw_host = server.server_address[0]
    host = raw_host.decode("utf-8") if isinstance(raw_host, bytes) else str(raw_host)
    port = int(server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://{host}:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3.0)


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

    explicit_ui_url = os.getenv("VERICALL_UI_URL", "").strip()
    app_root = _require_frontend_root() if not explicit_ui_url else HARNESS_ROOT
    dist_dir = app_root / "frontend" / "dist"

    if not explicit_ui_url and not (dist_dir / "index.html").is_file():
        pytest.skip(f"Set VERICALL_UI_URL or build {dist_dir}/index.html (`npm run build`) to run E2E.")

    @contextmanager
    def _target_url_ctx() -> Generator[str, None, None]:
        if explicit_ui_url:
            yield explicit_ui_url
        else:
            with _serve_static_dist(dist_dir) as local_url:
                yield local_url

    with _target_url_ctx() as ui_url, playwright_sync.sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 960})
        page = context.new_page()

        try:
            page.goto(ui_url, wait_until="domcontentloaded", timeout=30_000)
            root = page.locator('[data-testid="editorial-sheet-root"]')
            root.wait_for(state="visible", timeout=15_000)

            canvas_bg = root.evaluate("el => getComputedStyle(el).backgroundColor")
            assert canvas_bg == "rgb(246, 244, 239)"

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

            target_pdf_pill.click()
            pdf_input = page.locator('[data-testid="pdf-page-input"]')
            assert pdf_input.input_value() == expected_page

            citation_banner = page.locator('[data-testid="pdf-active-citation-banner"]').inner_text()
            assert f"#page={expected_page}" in citation_banner

            open_link_href = page.locator('[data-testid="pdf-open-new-tab"]').get_attribute("href") or ""
            assert f"#page={expected_page}" in open_link_href

            collapsed_toggles = page.locator(
                '[data-testid^="proof-drawer-toggle-"][aria-expanded="false"]'
            )
            if collapsed_toggles.count() > 0:
                toggle_btn = collapsed_toggles.first
                toggle_btn.click()
            else:
                toggle_btn = page.locator('[data-testid^="proof-drawer-toggle-"]').first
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
        finally:
            context.close()
            browser.close()
