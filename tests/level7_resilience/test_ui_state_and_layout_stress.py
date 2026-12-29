"""Level 7 UI State, Rapid Tab Thrashing, Boundary Navigation & Multi-Viewport Stress Suite."""

from __future__ import annotations

from contextlib import contextmanager
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import threading
from typing import Any, Generator
from urllib.parse import unquote, urlparse

import pytest
from vericall_shared.hashing import compute_proof_hash, verify_proof_hash

HARNESS_ROOT = Path(__file__).resolve().parents[2]
_TRUTHY = frozenset({"1", "true", "yes", "on"})
_SHA256_64_RE = re.compile(r"\b([0-9a-f]{64})\b")
_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")

VIEWPORT_MATRIX: tuple[tuple[int, int, str], ...] = (
    (375, 812, "mobile-375x812"),
    (768, 1024, "tablet-768x1024"),
    (1440, 960, "desktop-1440x960"),
    (2560, 1440, "ultrawide-2560x1440"),
)

EXPECTED_REGIME_MARKERS: dict[str, tuple[str, ...]] = {
    "US_10Q": ("Form 10-Q", "APXC", "Apex Cloud"),
    "SEBI_LODR": ("SEBI LODR", "VANGINF", "Vanguard", "DIXON", "Dixon"),
    "IPO_DRHP": ("DRHP", "BPAERO", "Bharat Precision", "Ather"),
}


def _resolve_frontend_app_root() -> Path:
    """Resolve application root containing frontend/src (preferring worktree when committed)."""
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


def _build_synthetic_wav_bytes(duration_sec: int = 110, sample_rate: int = 8000) -> bytes:
    """Build valid 16-bit mono RIFF WAVE bytes long enough for all showcase [MM:SS] seeks."""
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


class _EditorialSpaRequestHandler(SimpleHTTPRequestHandler):
    """Serves frontend/dist + clean local /api/* showcase stubs with HTTP Range support."""

    dist_root: Path
    wav_payload: bytes
    pdf_payload: bytes

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send_bytes_with_range(
        self,
        payload: bytes,
        content_type: str,
        *,
        head_only: bool = False,
    ) -> None:
        total = len(payload)
        range_hdr = self.headers.get("Range") or self.headers.get("range")
        if not range_hdr:
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(total))
            self.end_headers()
            if not head_only:
                self.wfile.write(payload)
            return

        match = _RANGE_RE.match(range_hdr.strip())
        if not match:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{total}")
            self.end_headers()
            return

        start_s, end_s = match.groups()
        if start_s == "" and end_s == "":
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{total}")
            self.end_headers()
            return

        if start_s == "":
            suffix = int(end_s)
            start = max(0, total - suffix)
            end = total - 1
        else:
            start = int(start_s)
            end = int(end_s) if end_s else total - 1

        if start >= total or start > end:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{total}")
            self.end_headers()
            return

        end = min(end, total - 1)
        chunk = payload[start : end + 1]
        self.send_response(206)
        self.send_header("Content-Type", content_type)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
        self.send_header("Content-Length", str(len(chunk)))
        self.end_headers()
        if not head_only:
            self.wfile.write(chunk)

    def _handle_request(self, *, head_only: bool) -> None:
        parsed_path = unquote(urlparse(self.path).path)

        if parsed_path in ("/api/healthz", "/healthz"):
            body = json.dumps({"status": "ok", "service": "vericall-local-preview"}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if not head_only:
                self.wfile.write(body)
            return

        if parsed_path == "/api/audits":
            body = json.dumps({"audits": [], "count": 0}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if not head_only:
                self.wfile.write(body)
            return

        if parsed_path.startswith("/api/audits/") and parsed_path.endswith("/media/audio"):
            self._send_bytes_with_range(
                self.wav_payload,
                "audio/wav",
                head_only=head_only,
            )
            return

        if parsed_path.startswith("/api/audits/") and parsed_path.endswith("/media/pdf"):
            self._send_bytes_with_range(
                self.pdf_payload,
                "application/pdf",
                head_only=head_only,
            )
            return

        rel = parsed_path.lstrip("/") or "index.html"
        target_file = (self.dist_root / rel).resolve()
        if not str(target_file).startswith(str(self.dist_root.resolve())):
            self.send_error(403)
            return

        if not target_file.is_file():
            target_file = self.dist_root / "index.html"

        raw = target_file.read_bytes()
        ctype = self.guess_type(str(target_file))
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        if not head_only:
            self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        self._handle_request(head_only=False)

    def do_HEAD(self) -> None:  # noqa: N802
        self._handle_request(head_only=True)


@contextmanager
def _serve_editorial_spa(dist_dir: Path) -> Generator[str, None, None]:
    wav_bytes = _build_synthetic_wav_bytes(duration_sec=110, sample_rate=8000)
    pdf_bytes = _load_local_pdf_fixture()

    class _BoundHandler(_EditorialSpaRequestHandler):
        dist_root = dist_dir
        wav_payload = wav_bytes
        pdf_payload = pdf_bytes

    server = ThreadingHTTPServer(("127.0.0.1", 0), _BoundHandler)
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


def _unescape_ts_str(lit: str) -> str:
    inner = lit[1:-1]
    return (
        inner.replace("\\n", "\n")
        .replace("\\t", "\t")
        .replace("\\'", "'")
        .replace('\\"', '"')
        .replace("\\\\", "\\")
    )


def _mm_ss_to_seconds(readout_text: str) -> float:
    left_part = readout_text.split("/", 1)[0].strip()
    parts = [int(p) for p in left_part.split(":")]
    if len(parts) == 2:
        return float(parts[0] * 60 + parts[1])
    if len(parts) == 3:
        return float(parts[0] * 3600 + parts[1] * 60 + parts[2])
    raise ValueError(f"Unrecognized MM:SS readout: {readout_text!r}")


# ---------------------------------------------------------------------------
# Part A: Fast Deterministic Offline Contract & Build Integrity Checks
# ---------------------------------------------------------------------------


def test_showcase_datasets_state_and_proof_invariants() -> None:
    """Verify all 3 showcase bundles in editorialFallbackShowcases.ts carry distinct state & valid SHA-256."""
    app_root = _resolve_frontend_app_root()
    fallback_path = app_root / "frontend" / "src" / "data" / "editorialFallbackShowcases.ts"
    assert fallback_path.is_file(), f"Missing {fallback_path}"
    source = fallback_path.read_text(encoding="utf-8")

    for ds_key in ("US_10Q", "SEBI_LODR", "IPO_DRHP"):
        assert f"{ds_key}:" in source, f"Missing {ds_key} showcase entry"

    scores = [int(m.group(1)) for m in re.finditer(r"executive_credibility_index:\s*(\d+)", source)]
    assert len(scores) >= 3
    for score in scores:
        assert 0 <= score <= 100, f"Out-of-bounds credibility score {score}"

    pages = [int(m.group(1)) for m in re.finditer(r"page_number:\s*(\d+)", source)]
    assert len(pages) >= 4
    for page_num in pages:
        assert page_num >= 1, f"Invalid 0-indexed page_number {page_num}"

    vm_pattern = re.compile(
        r"pair_id:\s*('(?:\\.|[^'])*'|\"(?:\\.|[^\"])*\").*?"
        r"python_code_executed:\s*\n?\s*('(?:\\.|[^'])*'|\"(?:\\.|[^\"])*\"),\s*"
        r"sandbox_stdout:\s*('(?:\\.|[^'])*'|\"(?:\\.|[^\"])*\"),\s*"
        r"sha256_proof_hash:\s*\n?\s*('(?:\\.|[^'])*'|\"(?:\\.|[^\"])*\")",
        re.DOTALL,
    )
    matches = list(vm_pattern.finditer(source))
    assert len(matches) >= 4
    for m in matches:
        pair_id = _unescape_ts_str(m.group(1))
        code = _unescape_ts_str(m.group(2))
        stdout = _unescape_ts_str(m.group(3))
        digest = _unescape_ts_str(m.group(4))
        assert verify_proof_hash(pair_id, code, stdout, digest), (
            f"Proof hash mismatch on {pair_id}: {digest} != {compute_proof_hash(pair_id, code, stdout)}"
        )


def test_pdf_viewer_density_and_responsive_css_contracts() -> None:
    """Verify PDF page clamping, density switching, responsive CSS breakpoints, and dist asset bundle."""
    app_root = _resolve_frontend_app_root()
    src_dir = app_root / "frontend" / "src"

    app_tsx = (src_dir / "App.tsx").read_text(encoding="utf-8")
    pdf_tsx = (src_dir / "components" / "PdfDeepViewer.tsx").read_text(encoding="utf-8")
    header_tsx = (src_dir / "components" / "InstitutionalHeader.tsx").read_text(encoding="utf-8")
    css_text = (src_dir / "styles" / "editorial-sheet.css").read_text(encoding="utf-8")

    # PDF page lower-bound clamping & NaN/<=0 form guard
    assert "Math.max(1, page)" in app_tsx
    assert "Math.max(1, jumpTarget.page || 1)" in pdf_tsx
    assert "Number.isFinite(parsed) && parsed >= 1" in pdf_tsx

    # Density & finalized G1 Porcelain contract (Reading Density & Halo picker removed from Settings)
    assert "data-density={density}" in app_tsx
    assert 'data-testid="density-comfortable"' not in header_tsx
    assert 'data-testid="density-compact"' not in header_tsx
    assert "Reading Density" not in header_tsx
    assert 'data-testid="toggle-halo-theme"' not in header_tsx
    assert "halo-preset-" not in header_tsx
    assert ".theme-paper[data-density='compact']" in css_text

    # Multi-viewport responsive media queries
    assert "@media (max-width: 1180px)" in css_text
    assert "@media (max-width: 740px)" in css_text
    assert "@media (max-width: 680px)" in css_text

    # Built dist bundle asset verification when frontend/dist exists
    dist_index = app_root / "frontend" / "dist" / "index.html"
    if dist_index.is_file():
        html = dist_index.read_text(encoding="utf-8")
        asset_refs = re.findall(r'(?:src|href)="(/assets/[^"]+)"', html)
        assert len(asset_refs) >= 2, f"Expected bundled JS & CSS assets in {dist_index}"
        for ref in asset_refs:
            asset_file = app_root / "frontend" / "dist" / ref.lstrip("/")
            assert asset_file.is_file() and asset_file.stat().st_size > 0, (
                f"Broken or empty built asset referenced by index.html: {asset_file}"
            )


# ---------------------------------------------------------------------------
# Part B: Headless Chromium Playwright E2E Stress & Multi-Viewport Suite
# ---------------------------------------------------------------------------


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
    """Serve frontend/dist & /api/* showcase media directly into Chromium without TCP sockets."""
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


@contextmanager
def _open_monitored_playwright_page(
    viewport: tuple[int, int] = (1440, 960),
) -> Generator[tuple[Any, str, dict[str, list[str]]], None, None]:
    """Launch headless Chromium, attach error/asset monitors, and yield (page, base_url, telemetry)."""
    playwright_sync = pytest.importorskip(
        "playwright.sync_api",
        reason="Playwright is required for @pytest.mark.e2e_ui tests.",
    )

    explicit_url = os.getenv("VERICALL_UI_URL", "").strip().rstrip("/")
    app_root = _resolve_frontend_app_root() if not explicit_url else HARNESS_ROOT
    dist_dir = app_root / "frontend" / "dist"

    if not explicit_url and not (dist_dir / "index.html").is_file():
        pytest.skip(
            f"Set VERICALL_UI_URL or build {dist_dir}/index.html (`npm run build`) to run E2E stress."
        )

    is_local_static = not bool(explicit_url)
    local_origin = "http://localhost"
    target_url = explicit_url if explicit_url else local_origin
    wav_bytes = _build_synthetic_wav_bytes(duration_sec=110, sample_rate=8000)
    pdf_bytes = _load_local_pdf_fixture()

    with playwright_sync.sync_playwright() as p:
        browser = _launch_chromium_headless(p)
        context = browser.new_context(viewport={"width": viewport[0], "height": viewport[1]})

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
        telemetry: dict[str, list[str]] = {
            "page_errors": [],
            "console_errors": [],
            "server_5xx": [],
            "broken_assets": [],
        }

        def _on_page_error(exc: Any) -> None:
            telemetry["page_errors"].append(str(exc))

        def _on_console(msg: Any) -> None:
            if msg.type == "error":
                text = msg.text or ""
                loc = msg.location or {}
                loc_url = str(loc.get("url") or "") if isinstance(loc, dict) else ""
                if is_local_static and (
                    "@firebase/firestore" in text
                    or "ERR_INTERNET_DISCONNECTED" in text
                    or ("googleapis.com" in loc_url)
                    or ("/media/pdf" in loc_url and "ERR_ACCESS_DENIED" in text)
                ):
                    return
                telemetry["console_errors"].append(f"{text} [{loc_url}]" if loc_url else text)

        def _on_response(resp: Any) -> None:
            status_code = int(resp.status)
            url = str(resp.url)
            if status_code >= 500:
                telemetry["server_5xx"].append(f"{status_code} {url}")
            elif status_code >= 400 and url.startswith(target_url) and "/api/" not in url:
                telemetry["broken_assets"].append(f"{status_code} {url}")

        page.on("pageerror", _on_page_error)
        page.on("console", _on_console)
        page.on("response", _on_response)

        try:
            yield page, target_url, telemetry
        finally:
            context.close()
            browser.close()


def _assert_clean_telemetry(telemetry: dict[str, list[str]]) -> None:
    assert telemetry["page_errors"] == [], f"Uncaught browser pageerror(s): {telemetry['page_errors']}"
    assert telemetry["server_5xx"] == [], f"HTTP 5xx server failure(s): {telemetry['server_5xx']}"
    assert telemetry["broken_assets"] == [], (
        f"Broken static asset response(s): {telemetry['broken_assets']}"
    )
    assert telemetry["console_errors"] == [], (
        f"Unexpected console.error message(s): {telemetry['console_errors']}"
    )


@pytest.mark.e2e_ui
def test_e2e_zero_console_errors_and_rapid_dataset_tab_thrashing() -> None:
    """Rapidly thrash across US_10Q, SEBI_LODR, & IPO_DRHP tabs and assert coherent settled state."""
    with _open_monitored_playwright_page((1440, 960)) as (page, target_url, telemetry):
        page.goto(target_url, wait_until="domcontentloaded", timeout=30_000)
        root = page.locator('[data-testid="editorial-sheet-root"]')
        root.wait_for(state="visible", timeout=15_000)

        thrash_sequence = [
            "SEBI_LODR",
            "IPO_DRHP",
            "US_10Q",
            "IPO_DRHP",
            "SEBI_LODR",
            "US_10Q",
            "SEBI_LODR",
            "IPO_DRHP",
            "US_10Q",
        ]
        # Fire rapid back-to-back clicks without intermediate sleeps to stress React state & effects
        for ds_key in thrash_sequence:
            page.locator(f'[data-testid="dataset-pill-{ds_key}"]').click()

        # Now verify each of the 3 datasets settles cleanly with zero cross-tab state bleed
        seen_company_headers: set[str] = set()
        for ds_key in ("US_10Q", "SEBI_LODR", "IPO_DRHP"):
            active_pill = page.locator(f'[data-testid="dataset-pill-{ds_key}"]')
            active_pill.click()
            page.wait_for_timeout(120)

            active_classes = active_pill.get_attribute("class") or ""
            assert "is-active" in active_classes

            for other_ds in ("US_10Q", "SEBI_LODR", "IPO_DRHP"):
                if other_ds != ds_key:
                    other_classes = (
                        page.locator(f'[data-testid="dataset-pill-{other_ds}"]').get_attribute("class")
                        or ""
                    )
                    assert "is-active" not in other_classes

            scorecard = page.locator('section[aria-label="Executive Credibility Scorecard"]')
            scorecard.wait_for(state="visible", timeout=5_000)
            scorecard_text = scorecard.inner_text()
            seen_company_headers.add(scorecard.locator(".sheet-panel-title").first.inner_text().strip())

            expected_tokens = EXPECTED_REGIME_MARKERS[ds_key]
            assert any(tok in scorecard_text for tok in expected_tokens), (
                f"Stale or mismatched header after switching to {ds_key}: {scorecard_text!r}"
            )

            gauge_svg = scorecard.locator('svg[aria-label^="Executive Credibility Index"]')
            gauge_label = gauge_svg.get_attribute("aria-label") or ""
            score_match = re.search(r"Index\s+(\d+)\s+out\s+of\s+100", gauge_label)
            assert score_match is not None, f"Missing gauge aria-label: {gauge_label!r}"
            score_val = int(score_match.group(1))
            assert 0 <= score_val <= 100

            cards = page.locator('[data-testid^="discrepancy-card-"]')
            assert cards.count() >= 1, f"Expected >=1 discrepancy card on {ds_key}"

            # Verify first card's page citation matches PDF viewer #page=N state
            first_pdf_pill = page.locator('[data-testid^="jump-pdf-pill-"]').first
            pill_title = first_pdf_pill.get_attribute("title") or ""
            p_match = re.search(r"#page=(\d+)", pill_title)
            assert p_match is not None
            expected_page = p_match.group(1)

            assert page.locator('[data-testid="pdf-page-input"]').input_value() == expected_page
            banner_text = page.locator('[data-testid="pdf-active-citation-banner"]').inner_text()
            assert f"#page={expected_page}" in banner_text

        assert len(seen_company_headers) == 3, (
            f"Expected 3 distinct issuer headers across tabs, got {seen_company_headers}"
        )
        _assert_clean_telemetry(telemetry)


@pytest.mark.e2e_ui
def test_e2e_boundary_navigation_seek_pdf_clamping_and_proof_drawer_stress() -> None:
    """Stress every [MM:SS] seek pill, PDF page boundary inputs, SHA-256 drawers, & G1 invariants."""
    with _open_monitored_playwright_page((1440, 960)) as (page, target_url, telemetry):
        page.goto(target_url, wait_until="domcontentloaded", timeout=30_000)
        root = page.locator('[data-testid="editorial-sheet-root"]')
        root.wait_for(state="visible", timeout=15_000)

        welcome_hero = page.locator('[data-testid="welcome-landing-hero"]')
        welcome_hero.wait_for(state="visible", timeout=10_000)
        assert welcome_hero.is_visible()
        assert page.locator('[data-testid="discrepancy-card-0"]').count() == 0

        page.locator('[data-testid="dataset-pill-US_10Q"]').click()

        page.wait_for_function(
            "() => { const b = document.querySelector("
            "'[data-testid=\"waveform-play-pause\"]'); return Boolean(b && !b.disabled); }",
            timeout=15_000,
        )

        # 1. Click every [MM:SS] audio seek pill across all cards and verify ±0.6s readout accuracy
        seek_pills = page.locator('[data-testid^="seek-audio-pill-"]')
        pill_count = seek_pills.count()
        assert pill_count >= 1
        for idx in range(pill_count):
            pill = seek_pills.nth(idx)
            title = pill.get_attribute("title") or ""
            sec_match = re.search(r"\((\d+(?:\.\d+)?)s\)", title)
            if sec_match:
                target_sec = float(sec_match.group(1))
            else:
                mm_ss = re.search(r"(\d{2}):(\d{2})", pill.inner_text())
                assert mm_ss is not None
                target_sec = float(int(mm_ss.group(1)) * 60 + int(mm_ss.group(2)))

            pill.click()
            page.wait_for_timeout(120)
            readout_txt = page.locator('[data-testid="waveform-timestamp-readout"]').inner_text()
            actual_sec = _mm_ss_to_seconds(readout_txt)
            assert abs(actual_sec - target_sec) <= 0.6, (
                f"Card {idx} seek mismatch: readout={actual_sec}s vs target={target_sec}s"
            )

        # Playback speed selector stress (1x -> 1.25x -> 1.5x -> 1x)
        for speed in ("1.25x", "1.5x", "1x"):
            sp_btn = page.locator(f'[data-testid="playback-speed-{speed}"]')
            sp_btn.click()
            assert "is-active" in (sp_btn.get_attribute("class") or "")

        # 2. PDF page input boundary stress: 1, 12, 0, -5, empty, 9999
        pdf_input = page.locator('[data-testid="pdf-page-input"]')
        pdf_form = pdf_input.locator("xpath=ancestor::form[1]")

        pdf_input.fill("1")
        pdf_form.evaluate("f => f.requestSubmit()")
        assert "#page=1" in page.locator('[data-testid="pdf-active-citation-banner"]').inner_text()
        prev_btn = page.locator('button[aria-label="Previous PDF page"]')
        assert prev_btn.is_disabled()

        pdf_input.fill("12")
        pdf_form.evaluate("f => f.requestSubmit()")
        assert "#page=12" in page.locator('[data-testid="pdf-active-citation-banner"]').inner_text()
        assert not prev_btn.is_disabled()

        # Out-of-range <= 0 and empty inputs must NEVER set #page=0, #page=-5, or crash React
        for invalid_val in ("0", "-5", ""):
            pdf_input.fill(invalid_val)
            pdf_form.evaluate("f => f.requestSubmit()")
            banner_now = page.locator('[data-testid="pdf-active-citation-banner"]').inner_text()
            page_anchor = re.search(r"#page=(\d+)", banner_now)
            assert page_anchor is not None and int(page_anchor.group(1)) >= 1
            assert root.is_visible()

        # Upper extreme page input (9999) must render gracefully without crashing React
        pdf_input.fill("9999")
        pdf_form.evaluate("f => f.requestSubmit()")
        assert root.is_visible()
        banner_high = page.locator('[data-testid="pdf-active-citation-banner"]').inner_text()
        high_anchor = re.search(r"#page=(\d+)", banner_high)
        assert high_anchor is not None and int(high_anchor.group(1)) >= 1

        # Reset back to page 1 cleanly
        pdf_input.fill("1")
        pdf_form.evaluate("f => f.requestSubmit()")
        assert "#page=1" in page.locator('[data-testid="pdf-active-citation-banner"]').inner_text()

        # 3. Verify permanently finalized G1 Porcelain & Settings cleanup, plus inline card density
        assert page.evaluate("() => document.body.dataset.haloTheme || ''") == "G1"
        assert page.locator('[data-testid="toggle-halo-theme"]').count() == 0
        assert page.locator('[data-testid^="halo-preset-"]').count() == 0

        page.locator('[data-testid="audit-details-menu-btn"]').click()
        popover = page.locator('.details-popover[role="dialog"]')
        popover.wait_for(state="visible", timeout=4_000)
        assert "Reading Density" not in popover.inner_text()
        assert "Halo Atmosphere" not in popover.inner_text()
        assert popover.locator('[data-testid="density-compact"]').count() == 0
        assert popover.locator('[data-testid="density-comfortable"]').count() == 0
        page.keyboard.press("Escape")

        inline_compact = page.locator('.density-inline-switch [data-testid="density-compact"]')
        inline_comfortable = page.locator('.density-inline-switch [data-testid="density-comfortable"]')
        if inline_compact.count() > 0:
            inline_compact.click()
            assert root.get_attribute("data-density") == "compact"
            inline_comfortable.click()
        assert root.get_attribute("data-density") == "comfortable"

        # 4. Expand & collapse EVERY SandboxProofInspector drawer across all 3 datasets & verify SHA-256
        verified_drawers = 0
        for ds_key in ("US_10Q", "SEBI_LODR", "IPO_DRHP"):
            page.locator(f'[data-testid="dataset-pill-{ds_key}"]').click()
            page.wait_for_timeout(100)

            toggles = page.locator('[data-testid^="proof-drawer-toggle-"]')
            t_count = toggles.count()
            assert t_count >= 1
            for idx in range(t_count):
                toggle = toggles.nth(idx)
                testid = toggle.get_attribute("data-testid") or ""
                pair_id = testid.replace("proof-drawer-toggle-", "", 1)
                assert pair_id

                if toggle.get_attribute("aria-expanded") != "true":
                    toggle.click()
                assert toggle.get_attribute("aria-expanded") == "true"

                drawer = toggle.locator("xpath=..")
                code_blocks = drawer.locator("pre.code-ledger-block")
                assert code_blocks.count() == 2
                executed_code = code_blocks.nth(0).inner_text()
                sandbox_stdout = code_blocks.nth(1).inner_text()

                drawer_text = drawer.inner_text()
                digest_match = _SHA256_64_RE.search(drawer_text)
                assert digest_match is not None, f"Missing 64-hex SHA-256 in drawer {pair_id} ({ds_key})"
                displayed_hash = digest_match.group(1)
                expected_hash = compute_proof_hash(pair_id, executed_code, sandbox_stdout)
                assert verify_proof_hash(pair_id, executed_code, sandbox_stdout, displayed_hash), (
                    f"UI SHA-256 mismatch on {ds_key}/{pair_id}: "
                    f"displayed={displayed_hash} != expected={expected_hash}"
                )
                verified_drawers += 1

                # Collapse and confirm clean state transition
                toggle.click()
                assert toggle.get_attribute("aria-expanded") == "false"

        assert verified_drawers >= 4
        _assert_clean_telemetry(telemetry)


@pytest.mark.e2e_ui
@pytest.mark.parametrize(("width", "height", "label"), VIEWPORT_MATRIX)
def test_e2e_multi_viewport_layout_resilience(width: int, height: int, label: str) -> None:
    """Verify root visibility, clickable controls, and zero horizontal overflow across 4 viewports."""
    with _open_monitored_playwright_page((width, height)) as (page, target_url, telemetry):
        page.goto(target_url, wait_until="domcontentloaded", timeout=30_000)
        root = page.locator('[data-testid="editorial-sheet-root"]')
        root.wait_for(state="visible", timeout=15_000)
        page.wait_for_timeout(150)

        welcome_hero = page.locator('[data-testid="welcome-landing-hero"]')
        welcome_hero.wait_for(state="visible", timeout=10_000)
        assert welcome_hero.is_visible(), f"Welcome landing hero not visible at {label}"
        assert page.locator('[data-testid="discrepancy-card-0"]').count() == 0

        metrics = page.evaluate(
            """() => {
                const iw = window.innerWidth;
                const culprits = [];
                for (const el of document.querySelectorAll('header, section, main, div, article, pre, table')) {
                    const rect = el.getBoundingClientRect();
                    if (rect.width > iw + 2) {
                        const cls = typeof el.className === 'string' && el.className.trim()
                            ? '.' + el.className.trim().split(/\\s+/).slice(0, 2).join('.')
                            : '';
                        culprits.push(`${el.tagName.toLowerCase()}${cls}(width=${Math.round(rect.width)}px)`);
                    }
                }
                return {
                    docScrollWidth: document.documentElement.scrollWidth,
                    bodyScrollWidth: document.body.scrollWidth,
                    innerWidth: iw,
                    culprits: culprits.slice(-8),
                };
            }"""
        )
        overflow_px = max(metrics["docScrollWidth"], metrics["bodyScrollWidth"]) - int(
            metrics["innerWidth"]
        )
        assert overflow_px <= 2, (
            f"Catastrophic horizontal document overflow (+{overflow_px}px) on Welcome Landing at {label}: {metrics}"
        )

        # Verify dataset pills are visible, switch to SEBI_LODR, and re-verify overflow in Audit Workspace
        for testid in ("dataset-pill-SEBI_LODR", "dataset-pill-US_10Q"):
            loc = page.locator(f'[data-testid="{testid}"]')
            loc.scroll_into_view_if_needed()
            assert loc.is_visible(), f"Control {testid} not visible at {label}"

        page.locator('[data-testid="dataset-pill-SEBI_LODR"]').click()
        assert "is-active" in (
            page.locator('[data-testid="dataset-pill-SEBI_LODR"]').get_attribute("class") or ""
        )

        card0 = page.locator('[data-testid="discrepancy-card-0"]')
        card0.wait_for(state="visible", timeout=8_000)
        card0.scroll_into_view_if_needed()
        assert card0.is_visible(), f"discrepancy-card-0 not visible at {label}"

        audit_overflow_px = int(
            page.evaluate(
                "() => Math.max(document.documentElement.scrollWidth, document.body.scrollWidth) - window.innerWidth"
            )
        )
        assert audit_overflow_px <= 2, (
            f"Horizontal overflow (+{audit_overflow_px}px) in Audit Workspace at {label}"
        )

        first_proof = page.locator('[data-testid^="proof-drawer-toggle-"]').first
        first_proof.scroll_into_view_if_needed()
        assert first_proof.is_visible()
        before_state = first_proof.get_attribute("aria-expanded")
        first_proof.click()
        assert first_proof.get_attribute("aria-expanded") != before_state

        _assert_clean_telemetry(telemetry)
