"""Allure categories: separate product bugs, test/framework bugs and environment issues."""

from __future__ import annotations

import json
from pathlib import Path

CATEGORIES = [
    {
        "name": "Environment issues (service down / network)",
        "matchedStatuses": ["broken", "failed"],
        "traceRegex": (
            r".*(EnvironmentUnavailableError|ConnectError|ConnectTimeout"
            r"|ReadTimeout|RemoteProtocolError).*"
        ),
    },
    {
        "name": "Test configuration / credentials",
        "matchedStatuses": ["broken", "failed"],
        "traceRegex": r".*(ConfigError|TokenExpiredError|AuthError).*",
    },
    {
        "name": "Known product bugs (xfail)",
        "matchedStatuses": ["skipped"],
        "messageRegex": r".*BUG:.*",
    },
    {"name": "Product defects (assertion failed)", "matchedStatuses": ["failed"]},
    {"name": "Test defects (test code raised an error)", "matchedStatuses": ["broken"]},
]


def write_categories(allure_dir: Path) -> None:
    allure_dir.mkdir(parents=True, exist_ok=True)
    (allure_dir / "categories.json").write_text(json.dumps(CATEGORIES, indent=2), encoding="utf-8")


def write_environment(allure_dir: Path, values: dict[str, str]) -> None:
    allure_dir.mkdir(parents=True, exist_ok=True)
    lines = [f"{k}={v}" for k, v in values.items()]
    (allure_dir / "environment.properties").write_text("\n".join(lines) + "\n", encoding="utf-8")
