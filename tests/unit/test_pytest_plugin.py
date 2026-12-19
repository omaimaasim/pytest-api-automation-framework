"""End-to-end checks of the pytest plugin itself, run in a separate pytest process."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

pytest_plugins = ["pytester"]

DEAD_SERVICE_CONFIG = """
services:
  dead:
    base_url: "http://127.0.0.1:9"
    health_path: /health
    timeout_s: 1
"""


SRC = Path(__file__).resolve().parents[2] / "src"


@pytest.fixture
def project(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch) -> pytest.Pytester:
    # Make the framework importable in the child process without relying on the
    # editable-install .pth file (macOS can flag it hidden, and Python 3.13 skips those).
    monkeypatch.setenv(
        "PYTHONPATH", os.pathsep.join(filter(None, [str(SRC), os.environ.get("PYTHONPATH")]))
    )
    for var in ("ENV", "FAKER_SEED", "RUN_ID"):
        monkeypatch.delenv(var, raising=False)
    pytester.makeconftest('pytest_plugins = ["apiframework.pytest_plugin"]')
    pytester.mkdir("config")
    pytester.mkdir("config/environments")
    (pytester.path / "config/environments/dead.yaml").write_text(
        DEAD_SERVICE_CONFIG, encoding="utf-8"
    )
    return pytester


def test_run_stops_with_clear_message_when_a_service_is_down(project: pytest.Pytester) -> None:
    project.makepyfile(
        """
        def test_one(clients):
            clients.rest("dead")

        def test_two(clients):
            clients.rest("dead")
        """
    )
    result = project.runpytest_subprocess("--env", "dead", "-p", "no:cacheprovider")

    assert result.ret == 3
    result.stdout.fnmatch_lines(["*ENVIRONMENT UNAVAILABLE*", "*Service 'dead' is unreachable*"])
    assert "test_two" not in result.stdout.str()  # stopped before running hundreds of red tests


def test_header_prints_env_and_reproducible_seed(project: pytest.Pytester) -> None:
    project.makepyfile("def test_ok(data):\n    assert data.seed == 4242\n")

    result = project.runpytest_subprocess(
        "--env", "dead", "--faker-seed", "4242", "-p", "no:cacheprovider"
    )

    result.assert_outcomes(passed=1)
    result.stdout.fnmatch_lines(["*env=dead*faker_seed=4242*", "*FAKER_SEED=4242*"])


def test_quarantine_without_ticket_is_a_usage_error(project: pytest.Pytester) -> None:
    project.makeini("[pytest]\nmarkers =\n    quarantine(ticket): flaky\n")
    project.makepyfile("import pytest\n\n@pytest.mark.quarantine\ndef test_flaky():\n    pass\n")

    result = project.runpytest_subprocess("--env", "dead", "-p", "no:cacheprovider")

    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines(["*needs a ticket*"])


def test_failed_cleanup_is_reported_as_orphaned_data(project: pytest.Pytester) -> None:
    project.makepyfile(
        """
        def test_creates_data(cleanup):
            def fail():
                raise RuntimeError("delete returned 500")
            cleanup.add("user 7", fail)
        """
    )
    result = project.runpytest_subprocess("--env", "dead", "-p", "no:cacheprovider")

    result.assert_outcomes(passed=1)
    result.stdout.fnmatch_lines(
        ["*orphaned test data*", "*user 7: RuntimeError: delete returned 500*"]
    )
