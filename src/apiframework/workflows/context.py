"""Chaining support: a scenario context that carries data between steps, and a
Workflow runner that reports each step separately and validates every step."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import allure


class ScenarioContext:
    """Named values shared between workflow steps (IDs, tokens, created entities)."""

    def __init__(self) -> None:
        self._values: dict[str, Any] = {}

    def set(self, key: str, value: Any) -> None:
        self._values[key] = value

    def get(self, key: str, default: Any = None) -> Any:
        return self._values.get(key, default)

    def require(self, key: str) -> Any:
        """Value produced by an earlier step; a clear error if that step never set it."""
        if key not in self._values:
            known = ", ".join(sorted(self._values)) or "nothing yet"
            raise AssertionError(
                f"Workflow value '{key}' was never produced by an earlier step (have: {known})"
            )
        return self._values[key]

    def __contains__(self, key: str) -> bool:
        return key in self._values

    def snapshot(self) -> dict[str, Any]:
        return dict(self._values)


Step = Callable[[ScenarioContext], None]


@dataclass
class Workflow:
    """Ordered business steps. Each step reads/writes the context and asserts its own
    result, so a failure points at the exact step that broke."""

    name: str
    steps: list[tuple[str, Step]] = field(default_factory=list)

    def step(self, title: str, action: Step) -> Workflow:
        self.steps.append((title, action))
        return self

    def run(self, context: ScenarioContext | None = None) -> ScenarioContext:
        ctx = context or ScenarioContext()
        for index, (title, action) in enumerate(self.steps, 1):
            with allure.step(f"[{self.name}] step {index}: {title}"):
                try:
                    action(ctx)
                except AssertionError as exc:
                    raise AssertionError(
                        f"Workflow '{self.name}' failed at step {index} ('{title}'): {exc}"
                    ) from exc
        return ctx
