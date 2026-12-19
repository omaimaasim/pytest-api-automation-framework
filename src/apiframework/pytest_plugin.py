"""pytest plugin: wires config, clients, data, cleanup and reporting into fixtures.

Registered through the ``pytest11`` entry point, so any project that installs the
framework gets these fixtures:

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
import uuid
from collections.abc import Iterator
from pathlib import Path

import allure
import pytest

from apiframework.auth.strategies import TokenCache
from apiframework.config.settings import EnvironmentConfig, RunSettings, load_environment
from apiframework.core.client import HttpClient
from apiframework.core.errors import EnvironmentUnavailableError
from apiframework.core.factory import ClientFactory
from apiframework.core.logging import configure_logging
from apiframework.data.cleanup import CleanupRegistry, OrphanLedger
from apiframework.data.factory import DataContext
from apiframework.reporting.categories import write_categories, write_environment
from apiframework.reporting.health import check_service

_ORPHANS = pytest.StashKey[OrphanLedger]()
_SETTINGS = pytest.StashKey[RunSettings]()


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


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config: pytest.Config) -> None:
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


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    for item in items:
        marker = item.get_closest_marker("quarantine")
        if marker is not None and not (marker.args or marker.kwargs.get("ticket")):
            raise pytest.UsageError(
                f"{item.nodeid}: @pytest.mark.quarantine needs a ticket, e.g. "
                '@pytest.mark.quarantine("JIRA-123")'
            )


def pytest_runtest_setup(item: pytest.Item) -> None:
    tc = item.get_closest_marker("tc")
    if tc is not None and tc.args:
        allure.dynamic.id(str(tc.args[0]))  # type: ignore[no-untyped-call]
        allure.dynamic.label("tc_id", str(tc.args[0]))  # type: ignore[no-untyped-call]
    quarantine = item.get_closest_marker("quarantine")
    if quarantine is not None:
        ticket = quarantine.args[0] if quarantine.args else quarantine.kwargs["ticket"]
        allure.dynamic.tag(f"quarantine:{ticket}")  # type: ignore[no-untyped-call]


def pytest_terminal_summary(
    terminalreporter: pytest.TerminalReporter, config: pytest.Config
) -> None:
    orphans = config.stash[_ORPHANS].items
    if orphans:
        terminalreporter.section("orphaned test data (cleanup failed)", yellow=True)
        for record in orphans:
            terminalreporter.line(f"  - {record.description}: {record.error}")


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
