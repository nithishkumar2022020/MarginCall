"""Deterministic Golden Forensic Datasets Builder & Verifier for VeriCall."""

from __future__ import annotations

__all__ = [
    "DATASET_FOLDER_MAP",
    "build_all_datasets",
    "verify_all_datasets",
]

from datasets.build_datasets import (
    DATASET_FOLDER_MAP,
    build_all_datasets,
    verify_all_datasets,
)
