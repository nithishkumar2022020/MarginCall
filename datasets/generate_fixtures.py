"""CLI entrypoint (`--check` / `--generate`) for VeriCall golden dataset fixtures."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

if __package__ in (None, ""):
    _THIS_DIR = Path(__file__).resolve().parent
    if str(_THIS_DIR.parent) not in sys.path:
        sys.path.insert(0, str(_THIS_DIR.parent))

from datasets.build_datasets import (  # noqa: E402
    build_all_datasets,
    verify_all_datasets,
)


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate or verify VeriCall golden forensic fixtures (backed by build_datasets.py)."
    )
    parser.add_argument(
        "--datasets-dir",
        type=Path,
        default=None,
        help="Override target datasets directory (defaults to datasets/).",
    )
    parser.add_argument(
        "--generate",
        action="store_true",
        help="Deterministically generate all golden dataset fixtures and verify integrity.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Check all golden dataset fixtures, Decimal math proofs, PDF streams, and SHA-256 digests.",
    )
    parser.add_argument(
        "--live-tts",
        action="store_true",
        help="Attempt live gemini-3.8-flash-tts synthesis during --generate.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    target_dir = args.datasets_dir or Path(__file__).resolve().parent

    if args.generate or args.live_tts or not args.check:
        build_all_datasets(target_dir, live_tts=args.live_tts)

    summary = verify_all_datasets(target_dir)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
