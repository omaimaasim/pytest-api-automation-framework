"""Cleanup registry: everything a test creates is deleted afterwards, in reverse
order, even when the test fails. Leftovers are reported, never hidden."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass

from apiframework.core.logging import get_logger

log = get_logger("cleanup")


@dataclass(frozen=True)
class OrphanedRecord:
    description: str
    error: str


class OrphanLedger:
    """Run-wide list of records whose cleanup failed (shown in the report summary)."""

    def __init__(self) -> None:
        self._items: list[OrphanedRecord] = []
        self._lock = threading.Lock()

    def add(self, record: OrphanedRecord) -> None:
        with self._lock:
            self._items.append(record)

    @property
    def items(self) -> list[OrphanedRecord]:
        with self._lock:
            return list(self._items)


class CleanupRegistry:
    def __init__(self, ledger: OrphanLedger) -> None:
        self._actions: list[tuple[str, Callable[[], object]]] = []
        self._ledger = ledger

    def add(self, description: str, action: Callable[[], object]) -> None:
        """Register an undo action, e.g. ``add("user 42", lambda: users.delete(42))``."""
        self._actions.append((description, action))

    def run(self) -> list[OrphanedRecord]:
        failed: list[OrphanedRecord] = []
        while self._actions:
            description, action = self._actions.pop()
            try:
                action()
            except Exception as exc:
                record = OrphanedRecord(description, f"{type(exc).__name__}: {exc}")
                log.warning("Cleanup failed for %s: %s", description, record.error)
                self._ledger.add(record)
                failed.append(record)
        return failed
