"""Deterministic identifier generation and SHA-256 sandbox proof hashing."""

from __future__ import annotations

import hashlib
import os
import uuid

_TRUTHY_ENV_VALUES = frozenset({"1", "true", "yes", "on"})


def _is_eval_mode() -> bool:
    return os.getenv("ADK_EVAL_MODE", "").strip().lower() in _TRUTHY_ENV_VALUES


def deterministic_id(prefix: str, seed: str | None = None) -> str:
    """Return a prefixed identifier slug.

    When ``seed`` is explicitly supplied or ``ADK_EVAL_MODE=true`` is set in the
    environment, returns a deterministic 12-char SHA-256 hex suffix so ADK eval
    trajectories and golden fixtures stay reproducible across runs. Otherwise
    generates a fresh random UUID4-backed suffix.
    """
    clean_prefix = prefix.strip().rstrip("_-")
    if seed is not None or _is_eval_mode():
        effective_seed = seed if seed is not None else "adk_eval_default"
        digest = hashlib.sha256(
            f"{clean_prefix}:{effective_seed}".encode("utf-8")
        ).hexdigest()[:12]
    else:
        digest = uuid.uuid4().hex[:12]

    if not clean_prefix:
        return digest
    return f"{clean_prefix}_{digest}"


def compute_proof_hash(pair_id: str, python_code: str, stdout: str) -> str:
    """Compute canonical 64-char SHA-256 digest sealing a sandbox math execution."""
    payload = f"{pair_id}\n{python_code.strip()}\n{stdout.strip()}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def verify_proof_hash(
    pair_id: str,
    python_code: str,
    stdout: str,
    expected_hash: str,
) -> bool:
    """Verify that ``expected_hash`` matches the canonical proof digest."""
    if not expected_hash:
        return False
    computed = compute_proof_hash(pair_id, python_code, stdout)
    return computed == expected_hash.strip().lower()
