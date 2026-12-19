"""wait_until: the only allowed way to wait for async / eventually-consistent results.

It polls with a timeout and a clear failure message, instead of fixed sleeps that
are either too short (flaky) or too long (slow).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TypeVar

from apiframework.core.errors import PollingTimeoutError

T = TypeVar("T")


def wait_until[T](
    probe: Callable[[], T],
    condition: Callable[[T], bool],
    *,
    timeout_s: float = 10.0,
    interval_s: float = 0.2,
    max_interval_s: float = 2.0,
    description: str = "condition",
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Call ``probe()`` until ``condition(result)`` is true, then return the result.
    The interval grows by 1.5x up to ``max_interval_s``."""
    deadline = clock() + timeout_s
    attempts = 0
    last: T | None = None
    interval = interval_s
    while True:
        attempts += 1
        last = probe()
        if condition(last):
            return last
        remaining = deadline - clock()
        if remaining <= 0:
            raise PollingTimeoutError(
                f"Timed out after {timeout_s:.1f}s ({attempts} attempts) "
                f"waiting for {description}. "
                f"Last value: {last!r}"
            )
        sleep(min(interval, remaining))
        interval = min(interval * 1.5, max_interval_s)
