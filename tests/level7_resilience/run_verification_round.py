#!/usr/bin/env python3
"""Self-contained CLI <-> IDE Verification Loop Runner (Level 7 Resilience & Live E2E).

Executes offline contract/resilience checks plus live HTTP, RFC 9110 Range, Auth,
and headless Chromium Playwright E2E stress suites against `https://gemini-sprints26hyd-1328.web.app`,
writing `/Users/nithishkumarreddy/Projects/vericall-loop/ROUND_<N>_REPORT.md` and
updating `/Users/nithishkumarreddy/Projects/vericall-loop/HANDOFF_STATE.json`.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

import httpx

HARNESS_ROOT = Path(__file__).resolve().parents[2]
for _pkg in ("shared", "service_a_orchestrator", "service_b_verifier"):
    _cand = HARNESS_ROOT / _pkg
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from vericall_shared.hashing import verify_proof_hash  # noqa: E402
from vericall_shared.schemas import AuditReport  # noqa: E402

DEFAULT_TARGET_URL = "https://gemini-sprints26hyd-1328.web.app"
DEFAULT_LOOP_DIR = Path("/Users/nithishkumarreddy/Projects/vericall-loop")
DEFAULT_STATE_PATH = DEFAULT_LOOP_DIR / "HANDOFF_STATE.json"


@dataclass(frozen=True)
class CheckOutcome:
    name: str
    category: str
    passed: bool
    summary: str
    status_code: int | None = None
    response_snippet: str = ""
    remediation: str = ""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _resolve_git_head_sha(repo_root: Path) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _truncate(text: str, limit: int = 900) -> str:
    cleaned = text.strip()
    if len(cleaned) <= limit:
        return cleaned
    return f"{cleaned[:limit]} ... [truncated {len(cleaned) - limit} chars]"


def _run_subprocess_check(
    *,
    name: str,
    category: str,
    cmd: list[str],
    cwd: Path,
    env: dict[str, str],
    remediation: str,
    timeout_sec: int = 180,
) -> CheckOutcome:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout_sec,
        check=False,
    )
    combined = f"{proc.stdout}\n{proc.stderr}".strip()
    passed = proc.returncode == 0
    summary = (
        f"Command exited 0 ({' '.join(cmd[:4])} ...)"
        if passed
        else f"Command failed with exit code {proc.returncode}"
    )
    return CheckOutcome(
        name=name,
        category=category,
        passed=passed,
        summary=summary,
        status_code=proc.returncode,
        response_snippet="" if passed else _truncate(combined, 1400),
        remediation="" if passed else remediation,
    )


def run_offline_checks(harness_root: Path) -> list[CheckOutcome]:
    """Execute deterministic AST, design/Firestore rules, dataset, and offline L7 pytest gates."""
    base_env = dict(os.environ)
    base_env.update(
        {
            "VERICALL_APP_ROOT": str(harness_root),
            "VERICALL_DATASETS_DIR": str(harness_root / "datasets"),
            "ADK_EVAL_MODE": "true",
            "VERICALL_USE_MEMORY_STORE": "true",
            "VERICALL_SKIP_GCS_UPLOAD": "true",
            "OTEL_INSTRUMENTATION_A2A_SDK_ENABLED": "false",
        }
    )

    py = sys.executable
    outcomes: list[CheckOutcome] = [
        _run_subprocess_check(
            name="ast_precision_linter",
            category="Offline Static Guard",
            cmd=[py, "tests/tools/ast_precision_linter.py", "--root", str(harness_root)],
            cwd=harness_root,
            env=base_env,
            remediation=(
                "Replace float() casts on monetary/bps variables with decimal.Decimal in "
                "shared/vericall_shared/ or service_b_verifier/math_verifier/."
            ),
        ),
        _run_subprocess_check(
            name="audit_design_and_rules",
            category="Offline Design & Security Guard",
            cmd=[
                py,
                "tests/tools/audit_design_and_rules.py",
                "--root",
                str(harness_root),
                "--require-frontend",
            ],
            cwd=harness_root,
            env=base_env,
            remediation=(
                "Align DESIGN.json, frontend/src/styles/editorial-sheet.css, and "
                "frontend/firestore.rules with Editorial Sheet v2 & least-privilege rules."
            ),
        ),
        _run_subprocess_check(
            name="golden_datasets_verify",
            category="Offline Dataset Integrity",
            cmd=[py, "datasets/generate_fixtures.py", "--check"],
            cwd=harness_root,
            env=base_env,
            remediation=(
                "Re-build and verify golden statutory PDFs, WAV/PCM audio, and SHA-256 ground "
                "truth via datasets/build_datasets.py --build && --verify."
            ),
        ),
        _run_subprocess_check(
            name="pytest_offline_l7_and_ui_contracts",
            category="Offline Level 7 & UI Contracts",
            cmd=[
                py,
                "-m",
                "pytest",
                "tests/level7_resilience",
                "tests/e2e_ui",
                "--rootdir=.",
                "--import-mode=importlib",
                "-m",
                "not live_gcp and not e2e_ui",
                "-v",
            ],
            cwd=harness_root,
            env=base_env,
            remediation=(
                "Inspect failing test assertions in tests/level7_resilience/ or tests/e2e_ui/ "
                "and fix the underlying handler/schema/component in service_a_orchestrator/ or frontend/src/."
            ),
        ),
    ]
    return outcomes


def run_live_http_probes(target_url: str) -> list[CheckOutcome]:
    """Probe live Firebase Hosting + Cloud Run endpoints on `target_url`."""
    base = target_url.rstrip("/")
    outcomes: list[CheckOutcome] = []
    probe_trace_id = "4bf92f3577b34da6a3ce929d0e0e4736"
    probe_traceparent = f"00-{probe_trace_id}-00f067aa0ba902b7-01"

    with httpx.Client(timeout=25.0, follow_redirects=True) as client:
        # 1. Root SPA HTML shell
        try:
            resp = client.get(f"{base}/")
            html = resp.text
            ok = (
                resp.status_code == 200
                and "text/html" in resp.headers.get("content-type", "").lower()
                and 'id="root"' in html
            )
            outcomes.append(
                CheckOutcome(
                    name="live_spa_root_shell",
                    category="Live Hosting Shell",
                    passed=ok,
                    summary=f"GET {base}/ -> HTTP {resp.status_code}",
                    status_code=resp.status_code,
                    response_snippet="" if ok else _truncate(html),
                    remediation=(
                        ""
                        if ok
                        else "Verify frontend/firebase.json hosting public='dist' and redeploy `firebase deploy --only hosting`."
                    ),
                )
            )
        except Exception as exc:
            outcomes.append(
                CheckOutcome(
                    name="live_spa_root_shell",
                    category="Live Hosting Shell",
                    passed=False,
                    summary=f"GET {base}/ network/TLS error: {exc}",
                    remediation="Ensure Firebase Hosting site gemini-sprints26hyd-1328.web.app is deployed and reachable.",
                )
            )
            return outcomes

        # 2. /api/healthz rewrite -> Cloud Run Service A + traceparent
        try:
            h_resp = client.get(
                f"{base}/api/healthz",
                headers={"traceparent": probe_traceparent},
            )
            h_json = h_resp.json() if h_resp.status_code == 200 else {}
            ok = (
                h_resp.status_code == 200
                and isinstance(h_json, dict)
                and h_json.get("status") == "ok"
                and h_json.get("service") == "vericall-orchestrator"
            )
            outcomes.append(
                CheckOutcome(
                    name="live_api_healthz",
                    category="Live Cloud Run API",
                    passed=ok,
                    summary=f"GET {base}/api/healthz -> HTTP {h_resp.status_code} ({h_json.get('service', 'unknown')})",
                    status_code=h_resp.status_code,
                    response_snippet="" if ok else _truncate(h_resp.text),
                    remediation=(
                        ""
                        if ok
                        else "Check Firebase Hosting `/api/**` rewrite to Cloud Run `vericall-orchestrator` in `frontend/firebase.json` and `service_a_orchestrator/orchestrator/main.py:137`."
                    ),
                )
            )
        except Exception as exc:
            outcomes.append(
                CheckOutcome(
                    name="live_api_healthz",
                    category="Live Cloud Run API",
                    passed=False,
                    summary=f"GET {base}/api/healthz failed: {exc}",
                    remediation="Verify `vericall-orchestrator` Cloud Run service health in `us-central1`.",
                )
            )

        # 3. /api/audits showcase list + AuditReport schema & SHA-256 verification
        showcase_audio_path = "/api/audits/showcase_us_10q/media/audio"
        showcase_pdf_path = "/api/audits/showcase_us_10q/media/pdf"
        try:
            a_resp = client.get(f"{base}/api/audits")
            a_data = a_resp.json() if a_resp.status_code == 200 else {}
            audits_raw = a_data.get("audits", []) if isinstance(a_data, dict) else []
            schema_errors: list[str] = []
            for idx, item in enumerate(audits_raw):
                try:
                    parsed = AuditReport.model_validate(item)
                    if idx == 0:
                        if parsed.audio_url.startswith("/"):
                            showcase_audio_path = parsed.audio_url
                        if parsed.pdf_url.startswith("/"):
                            showcase_pdf_path = parsed.pdf_url
                    for card in parsed.discrepancy_cards:
                        vm = card.verified_math
                        if not verify_proof_hash(
                            vm.pair_id,
                            vm.python_code_executed,
                            vm.sandbox_stdout,
                            vm.sha256_proof_hash,
                        ):
                            schema_errors.append(
                                f"Audit {parsed.audit_id} card {card.card_id} failed SHA-256 proof check"
                            )
                except Exception as val_exc:
                    schema_errors.append(f"Audit index {idx} failed AuditReport schema: {val_exc}")

            ok = a_resp.status_code == 200 and len(audits_raw) >= 3 and not schema_errors
            detail = (
                f"GET {base}/api/audits -> HTTP {a_resp.status_code}, "
                f"{len(audits_raw)} showcase audit(s), {len(schema_errors)} schema/hash error(s)"
            )
            outcomes.append(
                CheckOutcome(
                    name="live_api_showcase_audits_and_hashes",
                    category="Live Showcase & Non-Repudiation",
                    passed=ok,
                    summary=detail,
                    status_code=a_resp.status_code,
                    response_snippet=("" if ok else _truncate("\n".join(schema_errors) or a_resp.text)),
                    remediation=(
                        ""
                        if ok
                        else "Run `python -m orchestrator.seed_showcase` against `gemini-sprints26hyd-1328` and ensure `service_a_orchestrator/orchestrator/seed_showcase.py` seals canonical SHA-256 hashes."
                    ),
                )
            )
        except Exception as exc:
            outcomes.append(
                CheckOutcome(
                    name="live_api_showcase_audits_and_hashes",
                    category="Live Showcase & Non-Repudiation",
                    passed=False,
                    summary=f"GET {base}/api/audits error: {exc}",
                    remediation="Inspect `list_audits` in `service_a_orchestrator/orchestrator/main.py:152` and Firestore connectivity.",
                )
            )

        # 4. RFC 9110 Range `206` & `416` on showcase audio & PDF
        for media_label, rel_path in (("audio", showcase_audio_path), ("pdf", showcase_pdf_path)):
            try:
                r206 = client.get(f"{base}{rel_path}", headers={"Range": "bytes=0-127"})
                r416 = client.get(
                    f"{base}{rel_path}",
                    headers={"Range": "bytes=99999999-100000000"},
                )
                ok_range = (
                    r206.status_code == 206
                    and r206.headers.get("accept-ranges", "").lower() == "bytes"
                    and len(r206.content) == 128
                    and r416.status_code == 416
                )
                outcomes.append(
                    CheckOutcome(
                        name=f"live_http_range_{media_label}",
                        category="Live RFC 9110 Media Streaming",
                        passed=ok_range,
                        summary=(
                            f"GET {rel_path} Range 0-127 -> {r206.status_code} ({len(r206.content)}B), "
                            f"Out-of-bounds -> {r416.status_code}"
                        ),
                        status_code=r206.status_code,
                        response_snippet="" if ok_range else _truncate(r206.text or r416.text),
                        remediation=(
                            ""
                            if ok_range
                            else "Fix `build_http_range_response` / `load_audit_media_bytes` in `service_a_orchestrator/orchestrator/storage_and_cache.py`."
                        ),
                    )
                )
            except Exception as exc:
                outcomes.append(
                    CheckOutcome(
                        name=f"live_http_range_{media_label}",
                        category="Live RFC 9110 Media Streaming",
                        passed=False,
                        summary=f"Range check on {rel_path} failed: {exc}",
                        remediation="Inspect `/api/audits/{id}/media/{kind}` in `service_a_orchestrator/orchestrator/main.py:420`.",
                    )
                )

        # 5. Unauthenticated & Negative-Input Security Guards
        guard_checks: list[tuple[str, str, str, dict[str, Any], set[int], str]] = [
            (
                "live_guard_unauth_run_audit",
                "POST",
                "/api/audits/run",
                {"json": {"dataset_key": "US_10Q"}},
                {401, 403},
                "Ensure `Depends(require_firebase_user)` protects `POST /api/audits/run` in `service_a_orchestrator/orchestrator/main.py:201`.",
            ),
            (
                "live_guard_unauth_feedback",
                "POST",
                "/api/audits/showcase_us_10q/feedback",
                {"json": {"tag": "Better Math Proof", "card_id": "card_1"}},
                {401, 403},
                "Ensure `Depends(require_firebase_user)` protects `POST /api/audits/{id}/feedback` in `service_a_orchestrator/orchestrator/main.py:471`.",
            ),
            (
                "live_guard_invalid_media_kind",
                "GET",
                "/api/audits/showcase_us_10q/media/video",
                {},
                {400, 404, 422},
                "Reject unsupported media `kind` with HTTP 400/404 in `service_a_orchestrator/orchestrator/storage_and_cache.py`.",
            ),
        ]
        for chk_name, method, path, req_kwargs, expected_codes, fix_hint in guard_checks:
            try:
                g_resp = client.request(method, f"{base}{path}", **req_kwargs)
                ok_g = g_resp.status_code in expected_codes
                outcomes.append(
                    CheckOutcome(
                        name=chk_name,
                        category="Live Auth & Boundary Guard",
                        passed=ok_g,
                        summary=(
                            f"{method} {path} -> HTTP {g_resp.status_code} "
                            f"(expected {sorted(expected_codes)})"
                        ),
                        status_code=g_resp.status_code,
                        response_snippet="" if ok_g else _truncate(g_resp.text),
                        remediation="" if ok_g else fix_hint,
                    )
                )
            except Exception as exc:
                outcomes.append(
                    CheckOutcome(
                        name=chk_name,
                        category="Live Auth & Boundary Guard",
                        passed=False,
                        summary=f"{method} {path} raised exception: {exc}",
                        remediation=fix_hint,
                    )
                )

    # 6. Live Playwright E2E + Live L7 Resilience Pytest Suites
    live_env = dict(os.environ)
    live_env.update(
        {
            "VERICALL_APP_ROOT": str(HARNESS_ROOT),
            "VERICALL_DATASETS_DIR": str(HARNESS_ROOT / "datasets"),
            "VERICALL_UI_URL": base,
            "RUN_LIVE_GCP_TESTS": "1",
            "OTEL_INSTRUMENTATION_A2A_SDK_ENABLED": "false",
        }
    )
    outcomes.append(
        _run_subprocess_check(
            name="pytest_live_playwright_and_l7_probes",
            category="Live Playwright E2E & Resilience",
            cmd=[
                sys.executable,
                "-m",
                "pytest",
                "tests/e2e_ui",
                "tests/level7_resilience",
                "--rootdir=.",
                "--import-mode=importlib",
                "-m",
                "e2e_ui or live_gcp",
                "-v",
            ],
            cwd=HARNESS_ROOT,
            env=live_env,
            remediation=(
                "Inspect Playwright DOM/console/layout or live endpoint failures in "
                "`tests/e2e_ui/` and `tests/level7_resilience/` and remediate in "
                "`/Users/nithishkumarreddy/Documents/VeriCall/frontend/src/` or `service_a_orchestrator/`."
            ),
            timeout_sec=240,
        )
    )
    return outcomes


def render_markdown_report(
    *,
    round_num: int,
    target_url: str,
    offline_only: bool,
    cli_commit: str,
    final_status: str,
    outcomes: list[CheckOutcome],
) -> str:
    passed_count = sum(1 for item in outcomes if item.passed)
    failed_items = [item for item in outcomes if not item.passed]
    mode_label = "OFFLINE-ONLY" if offline_only else f"LIVE + OFFLINE ({target_url})"

    lines: list[str] = [
        f"# VeriCall Verification Loop — Round {round_num} Report",
        "",
        f"- **Timestamp (UTC):** `{_utc_now_iso()}`",
        f"- **Execution Mode:** `{mode_label}`",
        f"- **Target URL:** `{target_url}`",
        f"- **CLI Gatekeeper Commit:** `{cli_commit or 'uncommitted'}`",
        f"- **Handoff Status:** **`{final_status}`**",
        f"- **Checks Summary:** `{passed_count}/{len(outcomes)}` passed, `{len(failed_items)}` failed",
        "",
        "## Check Matrix",
        "",
        "| # | Check | Category | Result | Summary |",
        "|---|---|---|---|---|",
    ]
    for idx, item in enumerate(outcomes, start=1):
        badge = "PASS" if item.passed else "FAIL"
        safe_summary = item.summary.replace("|", "\\|")
        lines.append(f"| {idx} | `{item.name}` | {item.category} | **{badge}** | {safe_summary} |")

    lines.append("")
    if not failed_items:
        lines.extend(
            [
                "## Verdict",
                "",
                "Zero failures detected across executed verification checks.",
                "",
            ]
        )
    else:
        lines.extend(
            [
                "## Actionable Failure Diagnostics for IDE Builder (`/Users/nithishkumarreddy/Documents/VeriCall`)",
                "",
            ]
        )
        for idx, item in enumerate(failed_items, start=1):
            lines.extend(
                [
                    f"### {idx}. `{item.name}` ({item.category})",
                    f"- **Summary:** {item.summary}",
                    f"- **Status / Exit Code:** `{item.status_code}`",
                    f"- **Suggested Fix:** {item.remediation}",
                ]
            )
            if item.response_snippet:
                lines.extend(
                    [
                        "- **Diagnostic Output / Response Snippet:**",
                        "```text",
                        item.response_snippet,
                        "```",
                    ]
                )
            lines.append("")

    return "\n".join(lines)


def update_handoff_state(
    *,
    state_path: Path,
    round_num: int,
    target_url: str,
    cli_commit: str,
    report_path: Path,
    open_failures_count: int,
    new_status: str,
) -> dict[str, Any]:
    existing: dict[str, Any] = {}
    if state_path.is_file():
        try:
            loaded = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                existing = loaded
        except Exception:
            existing = {}

    state: dict[str, Any] = {
        "round": round_num,
        "status": new_status,
        "target_url": target_url,
        "repo": existing.get("repo", "nithishkumar2022020/MarginCall"),
        "active_pr": existing.get(
            "active_pr",
            "https://github.com/nithishkumar2022020/MarginCall/pull/30",
        ),
        "last_cli_commit": cli_commit,
        "last_ide_commit": existing.get("last_ide_commit", "883a40e"),
        "open_failures_count": open_failures_count,
        "latest_report_path": str(report_path),
        "updated_at_iso": _utc_now_iso(),
    }
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    return state


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Execute a VeriCall Level 7 offline + live verification loop round."
    )
    parser.add_argument(
        "--url",
        type=str,
        default=os.environ.get("VERICALL_UI_URL", DEFAULT_TARGET_URL),
        help=f"Live VeriCall frontend/API base URL (default: {DEFAULT_TARGET_URL}).",
    )
    parser.add_argument(
        "--round",
        type=int,
        default=None,
        help="Verification round number (defaults to current `round` in HANDOFF_STATE.json or 1).",
    )
    parser.add_argument(
        "--offline-only",
        action="store_true",
        help="Run only deterministic offline contract, AST, dataset, and resilience checks.",
    )
    parser.add_argument(
        "--state-file",
        type=Path,
        default=DEFAULT_STATE_PATH,
        help=f"Path to HANDOFF_STATE.json (default: {DEFAULT_STATE_PATH}).",
    )
    parser.add_argument(
        "--report-dir",
        type=Path,
        default=DEFAULT_LOOP_DIR,
        help=f"Directory for ROUND_<N>_REPORT.md outputs (default: {DEFAULT_LOOP_DIR}).",
    )
    args = parser.parse_args(argv)

    state_path = args.state_file.expanduser().resolve()
    report_dir = args.report_dir.expanduser().resolve()

    round_num = args.round
    if round_num is None:
        if state_path.is_file():
            try:
                round_num = int(json.loads(state_path.read_text(encoding="utf-8")).get("round", 1))
            except Exception:
                round_num = 1
        else:
            round_num = 1

    cli_commit = _resolve_git_head_sha(HARNESS_ROOT)
    outcomes = run_offline_checks(HARNESS_ROOT)
    if not args.offline_only:
        outcomes.extend(run_live_http_probes(args.url))

    failures = [item for item in outcomes if not item.passed]
    if failures:
        final_status = "RED_FOR_IDE"
    elif args.offline_only:
        final_status = "CLI_TESTING"
    else:
        final_status = "ALL_GREEN_COMPLETE"

    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / f"ROUND_{round_num}_REPORT.md"
    report_md = render_markdown_report(
        round_num=round_num,
        target_url=args.url,
        offline_only=args.offline_only,
        cli_commit=cli_commit,
        final_status=final_status,
        outcomes=outcomes,
    )
    report_path.write_text(report_md, encoding="utf-8")

    updated_state = update_handoff_state(
        state_path=state_path,
        round_num=round_num,
        target_url=args.url,
        cli_commit=cli_commit,
        report_path=report_path,
        open_failures_count=len(failures),
        new_status=final_status,
    )

    print(
        json.dumps(
            {
                "round": round_num,
                "status": updated_state["status"],
                "passed": len(outcomes) - len(failures),
                "failed": len(failures),
                "report_path": str(report_path),
                "state_file": str(state_path),
            },
            indent=2,
        )
    )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
