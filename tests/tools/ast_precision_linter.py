#!/usr/bin/env python3
"""AST precision, deterministic UUID, and Gatekeeper role-boundary linter for VeriCall.

Enforces three non-negotiable invariants:
1. No `float(...)` casts on monetary, margin, or basis-point expressions inside
   `vericall_shared` or `math_verifier` (all financial math must use `decimal.Decimal`).
2. No unguarded `uuid4()` calls outside `deterministic_id` inside `vericall_shared`
   (preserving 100% deterministic trajectories when `ADK_EVAL_MODE=true`).
3. Role-boundary enforcement (`--check-gatekeeper-diff`): ensures `gatekeeper/*` branches
   never modify IDE Builder application directories (`shared/vericall_shared/`,
   `service_a_orchestrator/orchestrator/`, `service_b_verifier/math_verifier/`, `frontend/src/`).
"""

from __future__ import annotations

import argparse
import ast
from dataclasses import dataclass
from pathlib import Path
import subprocess
import sys

MONETARY_OR_BPS_KEYWORDS: tuple[str, ...] = (
    "amount",
    "asset",
    "balance",
    "bps",
    "capex",
    "cash",
    "cfo",
    "claimed",
    "cogs",
    "cost",
    "crore",
    "currency",
    "debt",
    "delta",
    "dio",
    "dollar",
    "ebit",
    "ebitda",
    "eps",
    "equity",
    "expense",
    "fcf",
    "fee",
    "gaap",
    "income",
    "inr",
    "inventory",
    "lakh",
    "liability",
    "loss",
    "margin",
    "metric",
    "monetary",
    "net_worth",
    "pct",
    "price",
    "profit",
    "rate",
    "ratio",
    "receivable",
    "restated",
    "revenue",
    "rupee",
    "sales",
    "spread",
    "tax",
    "usd",
    "val",
    "value",
)

SAFE_NON_MONETARY_IDENTIFIERS: frozenset[str] = frozenset(
    {
        "audio_end_sec",
        "audio_timestamp_sec",
        "call_duration_sec",
        "cosine_similarity",
        "duration",
        "duration_sec",
        "elapsed",
        "hedging",
        "overall_hedging_index",
        "seconds",
        "similarity",
        "timeout",
        "timestamp",
        "vocal_hedging_score",
    }
)

IDE_BUILDER_PROTECTED_PREFIXES: tuple[str, ...] = (
    "shared/vericall_shared/",
    "service_a_orchestrator/orchestrator/",
    "service_b_verifier/math_verifier/",
    "frontend/src/",
)


@dataclass(frozen=True)
class LintViolation:
    file_path: Path
    line: int
    col: int
    rule: str
    message: str

    def format(self) -> str:
        return f"{self.file_path}:{self.line}:{self.col}: [{self.rule}] {self.message}"


def _extract_names_from_expr(node: ast.AST) -> set[str]:
    names: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            names.add(sub.id.lower())
        elif isinstance(sub, ast.Attribute):
            names.add(sub.attr.lower())
        elif isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            names.add(sub.value.lower())
    return names


def _looks_monetary_or_bps(identifiers: set[str]) -> bool:
    for ident in identifiers:
        if ident in SAFE_NON_MONETARY_IDENTIFIERS:
            continue
        if any(keyword in ident for keyword in MONETARY_OR_BPS_KEYWORDS):
            return True
    return False


class _PrecisionAstVisitor(ast.NodeVisitor):
    def __init__(self, file_path: Path, package_kind: str) -> None:
        self.file_path = file_path
        self.package_kind = package_kind  # "vericall_shared" | "math_verifier"
        self.violations: list[LintViolation] = []
        self._function_stack: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
        self._lhs_target_names: set[str] = set()

    @property
    def current_function(self) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
        return self._function_stack[-1] if self._function_stack else None

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._function_stack.append(node)
        self.generic_visit(node)
        self._function_stack.pop()

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._function_stack.append(node)
        self.generic_visit(node)
        self._function_stack.pop()

    def visit_Assign(self, node: ast.Assign) -> None:
        prev = self._lhs_target_names
        targets: set[str] = set()
        for target in node.targets:
            targets |= _extract_names_from_expr(target)
        self._lhs_target_names = targets
        self.visit(node.value)
        self._lhs_target_names = prev

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        prev = self._lhs_target_names
        self._lhs_target_names = _extract_names_from_expr(node.target)
        if node.value is not None:
            self.visit(node.value)
        self._lhs_target_names = prev

    def visit_Call(self, node: ast.Call) -> None:
        call_name = self._resolve_call_name(node.func)

        # Rule 1: Ban float(...) casts on monetary/bps variables (and all float() casts in math_verifier)
        if call_name == "float":
            arg_names: set[str] = set(self._lhs_target_names)
            for arg in node.args:
                arg_names |= _extract_names_from_expr(arg)
            if self.package_kind == "math_verifier":
                if not (arg_names and arg_names <= SAFE_NON_MONETARY_IDENTIFIERS):
                    self.violations.append(
                        LintViolation(
                            file_path=self.file_path,
                            line=node.lineno,
                            col=node.col_offset + 1,
                            rule="VC-DEC-001",
                            message=(
                                "Forbidden `float(...)` call inside `math_verifier`; "
                                "use `decimal.Decimal` (`ROUND_HALF_UP`) for deterministic precision."
                            ),
                        )
                    )
            elif _looks_monetary_or_bps(arg_names):
                self.violations.append(
                    LintViolation(
                        file_path=self.file_path,
                        line=node.lineno,
                        col=node.col_offset + 1,
                        rule="VC-DEC-001",
                        message=(
                            f"Forbidden `float(...)` cast on monetary/bps expression "
                            f"({sorted(arg_names)}); use `decimal.Decimal`."
                        ),
                    )
                )

        # Rule 2: Ban unguarded uuid4() outside `deterministic_id` (and W3C OTel traceparent fallback)
        if self.package_kind == "vericall_shared" and call_name in {"uuid4", "uuid.uuid4"}:
            fn = self.current_function
            is_allowed_deterministic_id = (
                fn is not None and fn.name == "deterministic_id" and self._has_eval_guard(fn)
            )
            is_allowed_w3c_traceparent = (
                self.file_path.name == "otel.py" and fn is not None and fn.name == "inject_trace_headers"
            )
            if not (is_allowed_deterministic_id or is_allowed_w3c_traceparent):
                self.violations.append(
                    LintViolation(
                        file_path=self.file_path,
                        line=node.lineno,
                        col=node.col_offset + 1,
                        rule="VC-DET-002",
                        message=(
                            "Unguarded `uuid4()` in `vericall_shared`; route ID generation "
                            "through `deterministic_id(prefix, seed)` for `ADK_EVAL_MODE=true`."
                        ),
                    )
                )

        self.generic_visit(node)

    @staticmethod
    def _resolve_call_name(func: ast.AST) -> str:
        if isinstance(func, ast.Name):
            return func.id
        if isinstance(func, ast.Attribute):
            if isinstance(func.value, ast.Name):
                return f"{func.value.id}.{func.attr}"
            return func.attr
        return ""

    @staticmethod
    def _has_eval_guard(fn_node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
        for child in ast.walk(fn_node):
            if isinstance(child, ast.Name) and child.id in {"_is_eval_mode", "ADK_EVAL_MODE"}:
                return True
            if isinstance(child, ast.Constant) and child.value == "ADK_EVAL_MODE":
                return True
        return False


def lint_python_file(file_path: Path, package_kind: str) -> list[LintViolation]:
    """Parse and inspect a single Python file for Decimal and UUID determinism rules."""
    source = file_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(file_path))
    visitor = _PrecisionAstVisitor(file_path=file_path, package_kind=package_kind)
    visitor.visit(tree)
    return visitor.violations


def lint_repository_packages(root: Path) -> list[LintViolation]:
    """Scan `vericall_shared` and `math_verifier` under `root`."""
    violations: list[LintViolation] = []
    targets: list[tuple[Path, str]] = [
        (root / "shared" / "vericall_shared", "vericall_shared"),
        (root / "service_b_verifier" / "math_verifier", "math_verifier"),
    ]
    for pkg_dir, kind in targets:
        if not pkg_dir.exists():
            continue
        for py_file in sorted(pkg_dir.rglob("*.py")):
            violations.extend(lint_python_file(py_file, package_kind=kind))
    return violations


def check_gatekeeper_diff(repo_root: Path, base_ref: str | None = None) -> list[str]:
    """Verify no files owned by the IDE Builder were modified on a Gatekeeper branch."""
    changed_files: set[str] = set()

    commands: list[list[str]] = [
        ["git", "-C", str(repo_root), "diff", "--cached", "--name-only"],
        ["git", "-C", str(repo_root), "diff", "--name-only"],
    ]
    if base_ref:
        commands.append(["git", "-C", str(repo_root), "diff", "--name-only", f"{base_ref}...HEAD"])

    for cmd in commands:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                cleaned = line.strip()
                if cleaned:
                    changed_files.add(cleaned)

    errors: list[str] = []
    for rel_path in sorted(changed_files):
        if any(rel_path.startswith(prefix) for prefix in IDE_BUILDER_PROTECTED_PREFIXES):
            errors.append(
                f"{rel_path}:1:1: [VC-BND-003] Gatekeeper branch modified IDE Builder path '{rel_path}'"
            )
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="VeriCall AST Decimal-precision, UUID-determinism & role-boundary linter."
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="Repository root containing shared/ and service_b_verifier/ (default: cwd).",
    )
    parser.add_argument(
        "--check-gatekeeper-diff",
        action="store_true",
        help="Verify git diff contains zero modifications to IDE Builder directories.",
    )
    parser.add_argument(
        "--base",
        type=str,
        default=None,
        help="Optional git base ref/SHA for --check-gatekeeper-diff.",
    )
    args = parser.parse_args(argv)

    root = args.root.expanduser().resolve()
    exit_code = 0

    if args.check_gatekeeper_diff:
        boundary_errors = check_gatekeeper_diff(root, base_ref=args.base)
        for err in boundary_errors:
            print(err, file=sys.stderr)
        if boundary_errors:
            exit_code = 1
        else:
            print(f"[ast_precision_linter] Gatekeeper role-boundary diff clean at {root}.")

    violations = lint_repository_packages(root)
    for violation in violations:
        print(violation.format(), file=sys.stderr)

    if violations:
        exit_code = 1
    else:
        print(f"[ast_precision_linter] Decimal & UUID AST checks passed at {root}.")

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
