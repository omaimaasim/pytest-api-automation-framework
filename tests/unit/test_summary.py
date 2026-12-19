"""Executive summary: verdict rules, numbers and rendering."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from apiframework.reporting.summary import (
    CONFIGURATION,
    ENVIRONMENT,
    PRODUCT_DEFECT,
    TEST_DEFECT,
    ResultRecord,
    RunSummary,
    classify,
    render_html,
    render_markdown,
    short_message,
    write_outputs,
)


def _run(*tests: ResultRecord, orphans: list[str] | None = None) -> RunSummary:
    return RunSummary(
        environment="demo",
        run_id="abc123",
        faker_seed=7,
        started_at="2026-12-20T10:00:00+00:00",
        duration_s=75.2,
        commit="0123456789abcdef",
        report_url="https://example.test/report",
        tests=list(tests),
        orphans=orphans or [],
    )


def _t(name: str, outcome: str = "passed", *markers: str, **kw: object) -> ResultRecord:
    return ResultRecord(f"tests/api/test_x.py::{name}", outcome, 0.5, list(markers), **kw)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("outcome", "when", "text", "expected"),
    [
        ("passed", "call", "", None),
        ("failed", "call", "AssertionError", PRODUCT_DEFECT),
        ("failed", "call", "httpx.ConnectError: refused", ENVIRONMENT),
        ("broken", "setup", "EnvironmentUnavailableError", ENVIRONMENT),
        ("broken", "setup", "ConfigError: Environment variable 'X'", CONFIGURATION),
        ("failed", "call", "TokenExpiredError: expired", CONFIGURATION),
        ("broken", "setup", "KeyError", TEST_DEFECT),
    ],
)
def test_classify(outcome: str, when: str, text: str, expected: str | None) -> None:
    assert classify(outcome, when, text) == expected


def test_short_message_takes_the_first_error_line_and_truncates() -> None:
    text = "def test():\n>   assert x\nE   AssertionError: " + "a" * 300 + "\nE   more"
    message = short_message(text)
    assert message.startswith("AssertionError: aaa")
    assert len(message) == 220
    assert short_message("only line") == "only line"
    assert short_message("") == ""


@pytest.mark.parametrize(
    ("tests", "headline"),
    [
        ((), "NO TESTS RAN"),
        ((_t("a"), _t("b", "skipped")), "READY"),
        ((_t("a"), _t("b", "failed", category=PRODUCT_DEFECT)), "NOT READY"),
        ((_t("a"), _t("b", "xpassed")), "NOT READY"),
        ((_t("a"), _t("b", "failed", category=ENVIRONMENT)), "BLOCKED"),
        ((_t("a"), _t("b", "broken", category=TEST_DEFECT)), "AT RISK"),
        ((_t("a"), _t("b", "xfailed", message="BUG: X-1")), "READY"),
    ],
)
def test_verdict(tests: tuple[ResultRecord, ...], headline: str) -> None:
    assert _run(*tests).verdict()[1] == headline


def test_numbers_exclude_framework_self_tests_from_api_results() -> None:
    run = _run(
        _t("api_ok", "passed", "smoke", "auth", tc_id="A-1"),
        _t("api_bad", "failed", "auth", tc_id="A-2", category=PRODUCT_DEFECT, message="boom"),
        _t("api_bug", "xfailed", tc_id="A-2", message="BUG: X-1"),
        _t("unit_ok", "passed", "unit"),
        _t("unit_ok2", "passed", "unit"),
    )
    assert run.executed == 2
    assert run.pass_rate == 50.0
    assert run.self_tests == (2, 2)
    assert run.requirement_ids == 2
    areas = {a.marker: a for a in run.areas()}
    assert set(areas) == {"smoke", "auth"}
    assert (areas["auth"].passed, areas["auth"].failed) == (1, 1)
    assert areas["auth"].pass_rate == 50.0
    assert [t.title for t in run.known_bugs] == ["api_bug"]
    assert _t("test_user_can_login[admin-1]").readable_title == "User can login [admin-1]"
    assert run.modules() == [("api/test_x", 3, 1, 1)]


def test_only_self_tests_are_reported_as_the_scope() -> None:
    run = _run(_t("u1", "passed", "unit"))
    assert run.executed == 1
    assert run.areas() == []


def test_renders_markdown_and_html_with_problems_bugs_and_orphans(tmp_path: Path) -> None:
    run = _run(
        _t("ok", "passed", "smoke"),
        _t("bad", "failed", "smoke", tc_id="A-2", category=PRODUCT_DEFECT, message="a|b <x>"),
        _t("bug", "xfailed", message="BUG: X-1"),
        _t("u", "passed", "unit"),
        orphans=["user 7: RuntimeError"],
    )
    md = render_markdown(run)
    assert "NOT READY" in md
    assert "a/b <x>" in md
    assert "BUG: X-1" in md
    assert "user 7" in md
    assert "Framework self-tests: 1/1" in md
    assert "commit `0123456`" in md
    page = render_html(run)
    assert "a|b &lt;x&gt;" in page
    assert "https://example.test/report" in page
    assert "Framework self-tests" in page
    paths = write_outputs(run, tmp_path / "out")
    assert json.loads(paths["json"].read_text())["verdict"] == "NOT READY"


def test_renders_clean_run_without_optional_sections() -> None:
    run = _run(_t("ok", "passed", "smoke"))
    run.commit = None
    run.report_url = None
    page = render_html(run)
    assert "Nothing needs attention" in page
    assert "No known product bugs" in page
    assert "Allure report" not in page
    assert "1.0 min" not in page
    assert "1m 15s" in render_markdown(run)
