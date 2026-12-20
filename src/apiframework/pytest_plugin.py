"""pytest plugin: wires config, clients, data, cleanup and reporting into fixtures.

Loaded from ``tests/conftest.py`` (``pytest_plugins = ["apiframework.pytest_plugin"]``).
It provides these fixtures:

* ``run_settings``  run-level settings (env, seed, run id)
* ``environment``   validated environment config
* ``clients``       ClientFactory with a health check on first use of each service
* ``data``          DataContext: seeded Faker + unique run-scoped names
* ``cleanup``       per-test CleanupRegistry (runs even if the test fails)
"""

from __future__ import annotations

import os
import platform
import random
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import allure
import pytest
from dotenv import load_dotenv

from apiframework.auth.strategies import TokenCache
from apiframework.config.settings import (
    EnvironmentConfig,
    RunSettings,
    load_environment,
    service_names,
)
from apiframework.core.client import HttpClient
from apiframework.core.errors import EnvironmentUnavailableError
from apiframework.core.factory import ClientFactory
from apiframework.core.logging import configure_logging
from apiframework.data.cleanup import CleanupRegistry, OrphanLedger
from apiframework.data.factory import DataContext
from apiframework.reporting.categories import write_categories, write_environment
from apiframework.reporting.health import check_service
from apiframework.reporting.summary import (
    PRODUCT_DEFECT,
    SELF_TEST_MARKER,
    TEST_DEFECT,
    ResultRecord,
    RunSummary,
    classify,
    short_message,
    write_outputs,
)

_ORPHANS = pytest.StashKey[OrphanLedger]()
_SETTINGS = pytest.StashKey[RunSettings]()
_RESULTS = pytest.StashKey[dict[str, ResultRecord]]()
_STARTED = pytest.StashKey[tuple[float, str]]()
_IGNORED_KEYWORDS = {"pytestmark", "parametrize", "usefixtures", "filterwarnings", "tc"}


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("apiframework")
    group.addoption("--env", default=None, help="Environment to run against (overrides ENV).")
    group.addoption(
        "--faker-seed", type=int, default=None, help="Seed for test data (overrides FAKER_SEED)."
    )
    group.addoption(
        "--skip-health-check",
        action="store_true",
        default=False,
        help="Do not run the pre-flight health check.",
    )
    group.addoption(
        "--summary-dir",
        default="reports",
        help="Where to write the executive summary (HTML, Markdown, JSON). Empty to disable.",
    )


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config: pytest.Config) -> None:
    # Values from .env become environment variables (real ones win), so ${VAR}
    # references in config/environments/*.yaml can use them.
    load_dotenv(Path(".env"), override=False)
    # Fix env, seed and run id in the controller process *before* xdist workers start,
    # so every worker shares the same values and a run is reproducible as a whole.
    if config.getoption("env"):
        os.environ["ENV"] = config.getoption("env")
    seed = config.getoption("faker_seed")
    if seed is not None:
        os.environ["FAKER_SEED"] = str(seed)
    os.environ.setdefault("FAKER_SEED", str(random.SystemRandom().randint(1, 999_999)))
    os.environ.setdefault("RUN_ID", uuid.uuid4().hex[:8])

    settings = RunSettings()
    config.stash[_SETTINGS] = settings
    config.stash[_ORPHANS] = OrphanLedger()
    config.stash[_RESULTS] = {}
    config.stash[_STARTED] = (time.monotonic(), datetime.now(UTC).isoformat(timespec="seconds"))
    configure_logging(settings.log_level)

    alluredir = config.getoption("allure_report_dir", default=None)
    if alluredir and not hasattr(config, "workerinput"):
        allure_path = Path(alluredir)
        write_categories(allure_path)
        write_environment(
            allure_path,
            {
                "Environment": settings.env,
                "Run.ID": settings.run_id,
                "Faker.Seed": str(settings.faker_seed),
                "Python": platform.python_version(),
                "Platform": platform.platform(terse=True),
            },
        )


def pytest_report_header(config: pytest.Config) -> list[str]:
    s = config.stash[_SETTINGS]
    return [
        f"apiframework: env={s.env} run_id={s.run_id} faker_seed={s.faker_seed}",
        f"reproduce the same data with: FAKER_SEED={s.faker_seed}",
    ]


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    _deselect_suites_for_other_environments(config, items)
    for item in items:
        marker = item.get_closest_marker("quarantine")
        if marker is not None and not (marker.args or marker.kwargs.get("ticket")):
            raise pytest.UsageError(
                f"{item.nodeid}: @pytest.mark.quarantine needs a ticket, e.g. "
                '@pytest.mark.quarantine("JIRA-123")'
            )


def _deselect_suites_for_other_environments(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    """Tests marked ``requires_service("x")`` run only when the selected environment
    defines service ``x`` (e.g. the DummyJSON suite only with ``ENV=dummyjson``)."""
    settings = config.stash[_SETTINGS]
    available = service_names(settings.env, settings.config_dir)
    if available is None:
        return  # unknown environment: let the environment fixture report it clearly
    keep: list[pytest.Item] = []
    drop: list[pytest.Item] = []
    for item in items:
        marker = item.get_closest_marker("requires_service")
        needed = set(marker.args) if marker else set()
        (keep if needed <= available else drop).append(item)
    if drop:
        config.hook.pytest_deselected(items=drop)
        items[:] = keep


def pytest_runtest_setup(item: pytest.Item) -> None:
    tc = item.get_closest_marker("tc")
    if tc is not None and tc.args:
        item.user_properties.append(("tc_id", str(tc.args[0])))
        allure.dynamic.id(str(tc.args[0]))  # type: ignore[no-untyped-call]
        allure.dynamic.label("tc_id", str(tc.args[0]))  # type: ignore[no-untyped-call]
    quarantine = item.get_closest_marker("quarantine")
    if quarantine is not None:
        ticket = quarantine.args[0] if quarantine.args else quarantine.kwargs["ticket"]
        allure.dynamic.tag(f"quarantine:{ticket}")  # type: ignore[no-untyped-call]


def _outcome(report: pytest.TestReport) -> str:
    if report.when == "call":
        if hasattr(report, "wasxfail"):
            return "xfailed" if report.skipped else "xpassed"
        if report.failed and "XPASS(strict)" in report.longreprtext:
            return "xpassed"
        return str(report.outcome)
    if report.skipped:
        return "xfailed" if hasattr(report, "wasxfail") else "skipped"
    return "broken"  # a setup or teardown error


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    """Collect one record per test (runs in the controller, also under xdist)."""
    config = _CONFIG.get("config")
    if config is None or hasattr(config, "workerinput"):
        return
    results = config.stash[_RESULTS]
    record = results.get(report.nodeid)
    if record is None:
        markers = sorted(
            k for k, v in report.keywords.items() if v == 1 and k not in _IGNORED_KEYWORDS
        )
        tc_id = next((str(v) for k, v in report.user_properties if k == "tc_id"), None)
        record = ResultRecord(report.nodeid, "passed", 0.0, markers, tc_id)
        results[report.nodeid] = record
    record.duration_s += report.duration
    if report.when == "call" or report.outcome != "passed":
        outcome = _outcome(report)
        # A teardown error must not hide an earlier failure of the test itself.
        if not (report.when == "teardown" and record.outcome in {"failed", "xpassed"}):
            record.outcome = outcome
            text = report.longreprtext
            record.category = classify(outcome, report.when, text)
            if record.category == PRODUCT_DEFECT and SELF_TEST_MARKER in record.markers:
                record.category = TEST_DEFECT  # a framework self-test failed, not the API
            if outcome in {"failed", "broken", "xpassed"}:
                record.message = short_message(text)
            elif outcome == "xfailed":
                record.message = str(getattr(report, "wasxfail", "")).removeprefix("reason: ")


_CONFIG: dict[str, pytest.Config] = {}


@pytest.hookimpl(trylast=True)
def pytest_sessionstart(session: pytest.Session) -> None:
    _CONFIG["config"] = session.config


def pytest_sessionfinish(session: pytest.Session) -> None:
    config = session.config
    directory = config.getoption("summary_dir")
    if hasattr(config, "workerinput") or not directory or _RESULTS not in config.stash:
        return
    settings = config.stash[_SETTINGS]
    start, started_at = config.stash[_STARTED]
    summary = RunSummary(
        environment=settings.env,
        run_id=settings.run_id,
        faker_seed=settings.faker_seed,
        started_at=started_at,
        duration_s=time.monotonic() - start,
        commit=os.environ.get("GITHUB_SHA"),
        report_url=os.environ.get("REPORT_URL"),
        tests=list(config.stash[_RESULTS].values()),
        orphans=[f"{r.description}: {r.error}" for r in config.stash[_ORPHANS].items],
    )
    if not summary.tests:
        return
    paths = write_outputs(summary, Path(directory))
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with Path(step_summary).open("a", encoding="utf-8") as fh:
            fh.write(paths["markdown"].read_text(encoding="utf-8"))


def pytest_terminal_summary(
    terminalreporter: pytest.TerminalReporter, config: pytest.Config
) -> None:
    orphans = config.stash[_ORPHANS].items
    if orphans:
        terminalreporter.section("orphaned test data (cleanup failed)", yellow=True)
        for record in orphans:
            terminalreporter.line(f"  - {record.description}: {record.error}")
    directory = config.getoption("summary_dir")
    if directory and config.stash.get(_RESULTS, None):
        terminalreporter.line(f"executive summary: {Path(directory) / 'executive-summary.html'}")


# ---------------------------------------------------------------------- fixtures
@pytest.fixture(scope="session")
def run_settings(pytestconfig: pytest.Config) -> RunSettings:
    return pytestconfig.stash[_SETTINGS]


@pytest.fixture(scope="session")
def environment(run_settings: RunSettings) -> EnvironmentConfig:
    return load_environment(run_settings.env, run_settings.config_dir)


class CheckedClientFactory(ClientFactory):
    """ClientFactory that health-checks each service once, the first time it is used."""

    def __init__(
        self, environment: EnvironmentConfig, token_cache: TokenCache, enabled: bool
    ) -> None:
        super().__init__(environment, token_cache)
        self._checked: set[str] = set()
        self._enabled = enabled

    def rest(self, service: str, role: str | None = None) -> HttpClient:
        if self._enabled and service not in self._checked:
            try:
                check_service(self.environment.service(service))
            except EnvironmentUnavailableError as exc:
                pytest.exit(f"ENVIRONMENT UNAVAILABLE - stopping the run.\n{exc}", returncode=3)
            self._checked.add(service)
        return super().rest(service, role)


@pytest.fixture(scope="session")
def clients(environment: EnvironmentConfig, pytestconfig: pytest.Config) -> Iterator[ClientFactory]:
    factory = CheckedClientFactory(
        environment, TokenCache(), enabled=not pytestconfig.getoption("skip_health_check")
    )
    yield factory
    factory.close()


@pytest.fixture(scope="session")
def data(run_settings: RunSettings) -> DataContext:
    seed = run_settings.faker_seed if run_settings.faker_seed is not None else 0
    return DataContext(run_id=run_settings.run_id, seed=seed)


@pytest.fixture
def cleanup(pytestconfig: pytest.Config) -> Iterator[CleanupRegistry]:
    registry = CleanupRegistry(pytestconfig.stash[_ORPHANS])
    yield registry
    failed = registry.run()
    if failed:
        allure.attach(
            "\n".join(f"{r.description}: {r.error}" for r in failed),
            name="orphaned test data",
            attachment_type=allure.attachment_type.TEXT,
        )
