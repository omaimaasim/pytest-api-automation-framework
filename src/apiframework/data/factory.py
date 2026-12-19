"""Test-data helpers: a seeded Faker, unique run-scoped names, and file loaders.

The seed is printed at the start of every run; set FAKER_SEED to the same value
to regenerate exactly the same data when reproducing a failure.
"""

from __future__ import annotations

import csv
import itertools
import json
import os
import threading
from pathlib import Path
from typing import Any

import yaml
from faker import Faker

_counter = itertools.count(1)
_lock = threading.Lock()


class DataContext:
    """Per-run data settings shared by all factories."""

    def __init__(self, run_id: str, seed: int, worker: str | None = None) -> None:
        self.run_id = run_id
        self.seed = seed
        self.worker = worker or os.environ.get("PYTEST_XDIST_WORKER", "main")
        self.faker = Faker()
        self.faker.seed_instance(seed)

    @property
    def prefix(self) -> str:
        """Unique prefix for every record we create, e.g. ``autotest_1a2b3c4d_gw0``.
        Keeps our data apart from other users of a shared API and from other workers."""
        return f"autotest_{self.run_id}_{self.worker}"

    def unique(self, label: str) -> str:
        with _lock:
            n = next(_counter)
        return f"{self.prefix}_{label}_{n}"

    def unique_email(self, domain: str = "example.test") -> str:
        # RFC 2606 reserved domain: never delivers mail to a real person.
        return f"{self.unique('user')}@{domain}".lower()

    def faker_for(self, locale: str) -> Faker:
        fake = Faker(locale)
        fake.seed_instance(self.seed)
        return fake


def load_data(path: Path) -> Any:
    """Load JSON / YAML / CSV test data (CSV becomes a list of dicts)."""
    suffix = path.suffix.lower()
    if suffix not in {".json", ".yaml", ".yml", ".csv"}:
        raise ValueError(f"Unsupported data file type: {path}")
    text = path.read_text(encoding="utf-8")
    if suffix == ".json":
        return json.loads(text)
    if suffix in {".yaml", ".yml"}:
        return yaml.safe_load(text)
    return list(csv.DictReader(text.splitlines()))
