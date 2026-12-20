"""DummyJSON (https://dummyjson.com): service objects, models and JSON schemas."""

from __future__ import annotations

from pathlib import Path

SCHEMAS = Path(__file__).resolve().parent / "schemas"


def schema(name: str) -> Path:
    """Path of a DummyJSON schema. Paths (not bare names) avoid clashes with other APIs."""
    return SCHEMAS / name
