"""File helpers for upload/download tests."""

from __future__ import annotations

import hashlib


def sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def make_payload(size_bytes: int, seed: int = 0) -> bytes:
    """Deterministic binary content of a given size (no random data needed)."""
    block = hashlib.sha256(str(seed).encode()).digest()
    repeats = size_bytes // len(block) + 1
    return (block * repeats)[:size_bytes]
