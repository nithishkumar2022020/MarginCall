"""VeriCall Service A Orchestrator package."""

from __future__ import annotations

import sys
from pathlib import Path

# Ensure sibling `shared/` package resolves even on macOS UF_HIDDEN `.pth` virtualenvs
_SHARED_CANDIDATES = (
    Path(__file__).resolve().parent.parent.parent / "shared",
    Path("/app/shared"),
)
for _cand in _SHARED_CANDIDATES:
    if (_cand / "vericall_shared").is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

__version__ = "0.1.0"
