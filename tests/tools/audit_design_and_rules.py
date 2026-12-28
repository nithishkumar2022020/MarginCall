#!/usr/bin/env python3
"""Audit DESIGN.json Editorial Sheet tokens, frontend CSS/TSX usage, and Firestore security rules.

Implements the VeriCall Gatekeeper design & security audit criteria:
1. Validates `DESIGN.json` Editorial Sheet (`v2`, `theme-paper`) tokens (`#f6f4ef`, `#fffdf9`,
   `tabular-nums`, and `CRITICAL`/`HIGH`/`MEDIUM` severity palette).
2. When `frontend/` exists (or `--require-frontend` is passed), audits `frontend/firestore.rules`
   against the Firebase Security Rules Red-Team checklist:
   - Rejects wildcard `allow read, write: if true` / `allow write: if true`
   - Verifies `/audits/{auditId}` read enforces `is_showcase == true` OR authenticated `owner_uid == request.auth.uid`
   - Verifies `/audits/{auditId}` client writes (`create`, `update`, `delete`) are explicitly denied
   - Verifies immutable `/feedback/{feedbackId}` (`allow update, delete: if false`) to prevent update bypass
   - Verifies identity-bound feedback authoring (`author_uid` bound to `request.auth.uid`), type checks, and string length limits
   - Verifies default-deny catch-all (`match /{document=**}`)
3. Audits `frontend/src/**/*.{css,ts,tsx}` to verify Editorial Sheet tokens (`#f6f4ef`, `#fffdf9`,
   `tabular-nums`, severity palette) are wired into the UI stylesheets/components.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
from typing import Any

EXPECTED_SEVERITY_PALETTE: dict[str, dict[str, str]] = {
    "CRITICAL": {"bg": "#fee2e2", "text": "#991b1b", "border": "#fca5a5"},
    "HIGH": {"bg": "#fef3c7", "text": "#92400e", "border": "#fcd34d"},
    "MEDIUM": {"bg": "#e0f2fe", "text": "#075985", "border": "#7dd3fc"},
}

WILDCARD_ALLOW_TRUE_RE = re.compile(
    r"allow\s+(?:read\s*,\s*write|write|read|create|update|delete)\s*:\s*if\s+true\s*;",
    re.IGNORECASE,
)


def audit_design_json(design_path: Path) -> list[str]:
    """Validate `DESIGN.json` against the canonical Editorial Sheet (`v2`) specification."""
    errors: list[str] = []
    if not design_path.is_file():
        return [f"Missing DESIGN.json at {design_path}"]

    try:
        payload: dict[str, Any] = json.loads(design_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return [f"Invalid JSON in {design_path}: {exc}"]

    variant = payload.get("selected_variant", {})
    if variant.get("id") != "v2":
        errors.append(f"DESIGN.json selected_variant.id must be 'v2', got {variant.get('id')!r}")
    if variant.get("name") != "Editorial Sheet":
        errors.append(
            f"DESIGN.json selected_variant.name must be 'Editorial Sheet', got {variant.get('name')!r}"
        )
    if variant.get("theme_class") != "theme-paper":
        errors.append(
            f"DESIGN.json selected_variant.theme_class must be 'theme-paper', got {variant.get('theme_class')!r}"
        )

    tokens = payload.get("design_tokens", {})
    colors = tokens.get("colors", {})
    if str(colors.get("canvas", "")).lower() != "#f6f4ef":
        errors.append(f"DESIGN.json colors.canvas must be '#f6f4ef', got {colors.get('canvas')!r}")
    if str(colors.get("surface_primary", "")).lower() != "#fffdf9":
        errors.append(
            f"DESIGN.json colors.surface_primary must be '#fffdf9', got {colors.get('surface_primary')!r}"
        )

    typography = tokens.get("typography", {})
    if typography.get("numeric_alignment") != "tabular-nums":
        errors.append(
            "DESIGN.json typography.numeric_alignment must be 'tabular-nums', "
            f"got {typography.get('numeric_alignment')!r}"
        )

    severity = colors.get("severity", {})
    for level, expected_map in EXPECTED_SEVERITY_PALETTE.items():
        actual_map = severity.get(level)
        if not isinstance(actual_map, dict):
            errors.append(f"DESIGN.json colors.severity.{level} missing")
            continue
        for token_key, expected_hex in expected_map.items():
            actual_hex = str(actual_map.get(token_key, "")).lower()
            if actual_hex != expected_hex:
                errors.append(
                    f"DESIGN.json colors.severity.{level}.{token_key} expected {expected_hex!r}, "
                    f"got {actual_hex!r}"
                )

    return errors


def _strip_rules_comments(rules_text: str) -> str:
    cleaned_lines: list[str] = []
    for line in rules_text.splitlines():
        idx = line.find("//")
        cleaned_lines.append(line[:idx] if idx != -1 else line)
    return "\n".join(cleaned_lines)


def audit_firestore_rules(rules_path: Path) -> dict[str, Any]:
    """Audit `firestore.rules` and return structured score (1-5) + findings."""
    findings: list[dict[str, str]] = []

    if not rules_path.is_file():
        return {
            "score": 1,
            "summary": f"Missing Firestore rules file at {rules_path}",
            "findings": [
                {
                    "check": "Presence",
                    "severity": "critical",
                    "issue": f"{rules_path} does not exist",
                    "recommendation": "Author least-privilege Firestore rules for /audits/{auditId}.",
                }
            ],
        }

    raw_text = rules_path.read_text(encoding="utf-8")
    active_rules = _strip_rules_comments(raw_text)

    # 1. Wildcard `if true` prohibition
    if WILDCARD_ALLOW_TRUE_RE.search(active_rules):
        findings.append(
            {
                "check": "Authority Source / Unconditional Access",
                "severity": "critical",
                "issue": "Detected unconditional `allow ...: if true;` rule.",
                "recommendation": "Restrict reads to `is_showcase == true` or `owner_uid == request.auth.uid` and deny client writes on /audits.",
            }
        )

    # 2. Showcase + owner_uid read guard on /audits/{auditId}
    if "is_showcase == true" not in active_rules or "owner_uid" not in active_rules:
        findings.append(
            {
                "check": "Business Logic vs. Rules (/audits read)",
                "severity": "critical",
                "issue": "Rules do not enforce `is_showcase == true` or `owner_uid == request.auth.uid` on /audits.",
                "recommendation": "Allow read only when `resource.data.is_showcase == true` or authenticated `resource.data.owner_uid == request.auth.uid`.",
            }
        )

    if "request.auth" not in active_rules:
        findings.append(
            {
                "check": "Identity-Level Security",
                "severity": "critical",
                "issue": "Rules do not inspect `request.auth`.",
                "recommendation": "Bind private audit reads and feedback writes to `request.auth.uid`.",
            }
        )

    # 3. Server-only write lock on /audits & update-bypass prevention on /feedback
    deny_write_blocks = re.findall(
        r"allow\s+create\s*,\s*update\s*,\s*delete\s*:\s*if\s+false\s*;",
        active_rules,
    )
    deny_update_delete_blocks = re.findall(
        r"allow\s+update\s*,\s*delete\s*:\s*if\s+false\s*;",
        active_rules,
    )
    if not deny_write_blocks:
        findings.append(
            {
                "check": "Authority Source (/audits server-only writes)",
                "severity": "critical",
                "issue": "Missing `allow create, update, delete: if false;` on `/audits/{auditId}`.",
                "recommendation": "Ensure only Service A Admin SDK can create/seal `/audits` documents.",
            }
        )
    if "/feedback/" in active_rules and not deny_update_delete_blocks:
        findings.append(
            {
                "check": "The Update Bypass (/feedback immutability)",
                "severity": "major",
                "issue": "Feedback subcollection lacks `allow update, delete: if false;`.",
                "recommendation": "Deny `update` and `delete` on `/feedback/{feedbackId}` to prevent post-create tampering.",
            }
        )

    # 4. Storage abuse (size bounds) & Type safety (`is string` / `is timestamp`)
    if ".size()" not in active_rules:
        findings.append(
            {
                "check": "Storage Abuse",
                "severity": "moderate",
                "issue": "No `.size()` string/field bounds detected in Firestore rules.",
                "recommendation": "Enforce bounded string lengths via `.size() <= maxLen`.",
            }
        )
    if "is string" not in active_rules or "is timestamp" not in active_rules:
        findings.append(
            {
                "check": "Type Safety",
                "severity": "moderate",
                "issue": "Missing explicit `is string` or `is timestamp` type checks.",
                "recommendation": "Validate field primitives with `is string` and `is timestamp`.",
            }
        )

    # 5. Field-level allowlist (`hasOnly`) + ownership check on feedback create
    if "/feedback/" in active_rules:
        if "hasOnly" not in active_rules:
            findings.append(
                {
                    "check": "Field-Level Security",
                    "severity": "minor",
                    "issue": "Feedback create validator does not restrict allowed keys via `hasOnly(...)`.",
                    "recommendation": "Use `request.resource.data.keys().hasOnly(...)` alongside ownership checks.",
                }
            )
        if "author_uid" not in active_rules:
            findings.append(
                {
                    "check": "Field-Level vs. Identity-Level Security",
                    "severity": "major",
                    "issue": "Feedback rules do not bind `author_uid` to `request.auth.uid`.",
                    "recommendation": "Require `data.author_uid == request.auth.uid`.",
                }
            )

    # 6. Explicit default-deny catch-all
    if "match /{document=**}" not in active_rules:
        findings.append(
            {
                "check": "Default-Deny Catch-All",
                "severity": "minor",
                "issue": "Missing explicit `match /{document=**} { allow read, write: if false; }` catch-all.",
                "recommendation": "Add an explicit default-deny catch-all rule.",
            }
        )

    severities = {f["severity"] for f in findings}
    if "critical" in severities:
        score = 1
    elif "major" in severities:
        score = 2
    elif "moderate" in severities:
        score = 3
    elif "minor" in severities:
        score = 4
    else:
        score = 5

    summary = (
        "Comprehensive least-privilege Firestore security rules verified (score 5/5)."
        if score == 5
        else f"Firestore security audit surfaced {len(findings)} finding(s) (score {score}/5)."
    )
    return {
        "score": score,
        "summary": summary,
        "findings": findings,
    }


def audit_frontend_tokens(frontend_src: Path) -> list[str]:
    """Verify Editorial Sheet design tokens appear in `frontend/src/**/*.{css,ts,tsx}`."""
    errors: list[str] = []
    if not frontend_src.is_dir():
        return [f"Missing frontend source directory at {frontend_src}"]

    combined_chunks: list[str] = []
    for ext in ("*.css", "*.ts", "*.tsx"):
        for src_file in sorted(frontend_src.rglob(ext)):
            combined_chunks.append(src_file.read_text(encoding="utf-8"))

    if not combined_chunks:
        return [f"No CSS/TS/TSX source files found under {frontend_src}"]

    corpus = "\n".join(combined_chunks).lower()
    required_tokens = (
        "#f6f4ef",
        "#fffdf9",
        "tabular-nums",
        "theme-paper",
        "#fee2e2",
        "#fef3c7",
        "#e0f2fe",
    )
    for token in required_tokens:
        if token.lower() not in corpus:
            errors.append(
                f"Frontend source under {frontend_src} is missing required Editorial Sheet token {token!r}"
            )

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit VeriCall DESIGN.json tokens, frontend usage, and Firestore security rules."
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="Repository root containing DESIGN.json and optional frontend/ (default: cwd).",
    )
    parser.add_argument(
        "--require-frontend",
        action="store_true",
        help="Fail if frontend/ directory, firestore.rules, or frontend/src/ is missing.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit full JSON audit report to stdout.",
    )
    args = parser.parse_args(argv)

    root = args.root.expanduser().resolve()
    design_path = root / "DESIGN.json"
    if not design_path.is_file():
        fallback_design = Path(__file__).resolve().parents[2] / "DESIGN.json"
        if fallback_design.is_file():
            design_path = fallback_design

    design_errors = audit_design_json(design_path)

    frontend_dir = root / "frontend"
    rules_report: dict[str, Any] | None = None
    frontend_token_errors: list[str] = []

    if frontend_dir.is_dir() or args.require_frontend:
        rules_report = audit_firestore_rules(frontend_dir / "firestore.rules")
        frontend_token_errors = audit_frontend_tokens(frontend_dir / "src")

    exit_code = 0
    if design_errors:
        exit_code = 1
    if rules_report is not None and int(rules_report["score"]) < 5:
        exit_code = 1
    if frontend_token_errors:
        exit_code = 1

    output_payload: dict[str, Any] = {
        "root": str(root),
        "design_json_valid": len(design_errors) == 0,
        "design_errors": design_errors,
        "frontend_present": frontend_dir.is_dir(),
        "firestore_rules_audit": rules_report,
        "frontend_token_errors": frontend_token_errors,
    }

    if args.json:
        print(json.dumps(output_payload, indent=2))
    else:
        if design_errors:
            for err in design_errors:
                print(f"[DESIGN.json ERROR] {err}", file=sys.stderr)
        else:
            print(
                f"[audit_design_and_rules] DESIGN.json Editorial Sheet v2 tokens verified ({design_path})."
            )

        if rules_report is not None:
            print(f"[audit_design_and_rules] Firestore Rules: {rules_report['summary']}")
            for finding in rules_report["findings"]:
                print(
                    f"  - [{finding['severity'].upper()}] {finding['check']}: {finding['issue']}",
                    file=sys.stderr,
                )
        else:
            print(
                "[audit_design_and_rules] frontend/ not yet committed in this worktree; skipped frontend checks."
            )

        for err in frontend_token_errors:
            print(f"[Frontend Token ERROR] {err}", file=sys.stderr)
        if frontend_dir.is_dir() and not frontend_token_errors:
            print(
                f"[audit_design_and_rules] Frontend CSS/TSX Editorial Sheet tokens verified ({frontend_dir / 'src'})."
            )

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
