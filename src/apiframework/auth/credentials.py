"""A username/password pair that never shows the password.

pytest prints fixture values in failure tracebacks, and reports keep them: a plain
tuple would publish the password. ``repr`` and ``str`` mask it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from apiframework.core.masking import MASK


@dataclass(frozen=True)
class Credentials:
    username: str
    password: str = field(repr=False)

    def __repr__(self) -> str:
        return f"Credentials(username={self.username!r}, password={MASK!r})"

    __str__ = __repr__
