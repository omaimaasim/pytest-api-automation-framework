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


def test_executive_summary_classifies_every_outcome(project: pytest.Pytester) -> None:
    project.makepyfile(
        """
        import json
        import pytest

        @pytest.fixture
        def broken_fixture():
            raise KeyError("fixture bug")

        @pytest.mark.smoke
        @pytest.mark.tc("T-1")
        def test_passes():
            pass

        @pytest.mark.tc("T-2")
        def test_product_defect():
            assert 500 == 200, "expected 200 from GET /users"

        def test_test_defect(broken_fixture):
            pass

        def test_environment_issue():
            raise ConnectionError("httpx.ConnectError: connection refused")

        @pytest.mark.xfail(strict=True, reason="BUG: JIRA-9 total ignores discount")
        def test_known_bug():
            assert False

        @pytest.mark.skip(reason="not applicable")
        def test_skipped():
            pass
        """
    )
    result = project.runpytest_subprocess(
        "--env", "dead", "-p", "no:cacheprovider", "--summary-dir", "out"
    )
    result.assert_outcomes(passed=1, failed=2, errors=1, xfailed=1, skipped=1)

    import json  # noqa: PLC0415

    summary = json.loads((project.path / "out/summary.json").read_text(encoding="utf-8"))
    by_name = {t["nodeid"].split("::")[-1]: t for t in summary["tests"]}
    assert by_name["test_passes"]["tc_id"] == "T-1"
    assert "smoke" in by_name["test_passes"]["markers"]
    assert by_name["test_product_defect"]["category"] == "Product defect"
    assert "expected 200" in by_name["test_product_defect"]["message"]
    assert by_name["test_test_defect"]["outcome"] == "broken"
    assert by_name["test_test_defect"]["category"] == "Test defect"
    assert by_name["test_known_bug"]["outcome"] == "xfailed"
    assert by_name["test_known_bug"]["message"] == "BUG: JIRA-9 total ignores discount"
    assert by_name["test_skipped"]["outcome"] == "skipped"
    assert by_name["test_environment_issue"]["category"] == "Environment issue"
    assert summary["verdict"] == "BLOCKED"  # an environment issue outranks product defects
    page = (project.path / "out/executive-summary.html").read_text(encoding="utf-8")
    assert "BLOCKED" in page
    assert "JIRA-9" in page
    result.stdout.fnmatch_lines(["*executive summary: out*executive-summary.html*"])


def test_suites_run_only_in_environments_that_define_their_service(
    project: pytest.Pytester,
) -> None:
    project.makepyfile(
        """
        import pytest

        @pytest.mark.requires_service("dead")
        def test_dead_suite():
            pass

        @pytest.mark.requires_service("other")
        def test_other_suite():
            pass

        def test_unmarked():
            pass
        """
    )
    result = project.runpytest_subprocess("--env", "dead", "-p", "no:cacheprovider")

    result.assert_outcomes(passed=2, deselected=1)


def test_values_from_dotenv_reach_config_interpolation(project: pytest.Pytester) -> None:
    (project.path / "config/environments/secret.yaml").write_text(
        'services:\n  svc:\n    base_url: "${SVC_URL}"\n', encoding="utf-8"
    )
    (project.path / ".env").write_text("SVC_URL=http://from-dotenv.test\n", encoding="utf-8")
    project.makepyfile(
        """
        def test_reads_dotenv(environment):
            assert environment.service("svc").base_url == "http://from-dotenv.test"
        """
    )
    result = project.runpytest_subprocess("--env", "secret", "-p", "no:cacheprovider")

    result.assert_outcomes(passed=1)
