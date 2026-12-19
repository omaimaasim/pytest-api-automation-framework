from pathlib import Path

import httpx
import pytest

from apiframework.core.errors import PollingTimeoutError
from apiframework.data.cleanup import CleanupRegistry, OrphanLedger
from apiframework.data.factory import DataContext, load_data
from apiframework.mocks.webhook_receiver import WebhookReceiver
from apiframework.utils.files import make_payload, sha256
from apiframework.utils.polling import wait_until
from apiframework.workflows.context import ScenarioContext, Workflow


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def test_wait_until_returns_as_soon_as_condition_holds() -> None:
    clock, values = FakeClock(), iter(["pending", "pending", "done"])
    result = wait_until(
        lambda: next(values),
        lambda v: v == "done",
        clock=clock.time,
        sleep=clock.sleep,
        interval_s=1,
    )
    assert result == "done"
    assert clock.sleeps == [1, 1.5]


def test_wait_until_times_out_with_last_value() -> None:
    clock = FakeClock()
    with pytest.raises(PollingTimeoutError, match=r"report ready.*Last value: 'pending'"):
        wait_until(
            lambda: "pending",
            lambda v: v == "done",
            timeout_s=3,
            description="report ready",
            clock=clock.time,
            sleep=clock.sleep,
        )
    assert sum(clock.sleeps) == pytest.approx(3)


def test_data_context_unique_and_reproducible() -> None:
    a, b = DataContext("run1", seed=7, worker="gw0"), DataContext("run1", seed=7, worker="gw0")
    assert a.prefix == "autotest_run1_gw0"
    assert a.unique("x") != a.unique("x")
    assert a.unique_email().endswith("@example.test")
    assert a.faker.name() == b.faker.name()
    assert a.faker_for("ja_JP").name() == b.faker_for("ja_JP").name()


def test_load_data_supports_json_yaml_csv(tmp_path: Path) -> None:
    (tmp_path / "d.json").write_text('[{"a": 1}]', encoding="utf-8")
    (tmp_path / "d.yaml").write_text("- a: 1\n", encoding="utf-8")
    (tmp_path / "d.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    assert load_data(tmp_path / "d.json") == [{"a": 1}]
    assert load_data(tmp_path / "d.yaml") == [{"a": 1}]
    assert load_data(tmp_path / "d.csv") == [{"a": "1", "b": "2"}]
    with pytest.raises(ValueError, match="Unsupported"):
        load_data(tmp_path / "d.txt")


def test_cleanup_runs_in_reverse_and_records_orphans() -> None:
    ledger, order = OrphanLedger(), []
    registry = CleanupRegistry(ledger)
    registry.add("first", lambda: order.append(1))
    registry.add("broken", lambda: 1 / 0)
    registry.add("last", lambda: order.append(3))
    failed = registry.run()
    assert order == [3, 1]
    assert [r.description for r in failed] == ["broken"]
    assert "ZeroDivisionError" in failed[0].error
    assert ledger.items == failed
    assert registry.run() == []


def test_workflow_reports_failing_step_and_context_requires_values() -> None:
    ctx = ScenarioContext()
    ctx.set("user_id", 5)
    assert ctx.require("user_id") == 5
    assert "user_id" in ctx
    assert ctx.snapshot() == {"user_id": 5}
    with pytest.raises(AssertionError, match="never produced"):
        ctx.require("order_id")

    def fail(_: ScenarioContext) -> None:
        raise AssertionError("boom")

    flow = Workflow("checkout").step("create", lambda c: c.set("x", 1)).step("pay", fail)
    with pytest.raises(AssertionError, match="failed at step 2 \\('pay'\\): boom"):
        flow.run()
    assert Workflow("ok").step("set", lambda c: c.set("y", 2)).run().require("y") == 2


def test_webhook_receiver_captures_calls() -> None:
    with WebhookReceiver() as hook:
        httpx.post(f"{hook.url}/cb", json={"order_id": 9})
        call = hook.wait_for(lambda c: c.body["order_id"] == 9, timeout_s=5)
        assert call.method == "POST"
        assert call.path == "/cb"
        httpx.post(f"{hook.url}/raw", content=b"plain")
        assert hook.wait_for(lambda c: c.path == "/raw").body == "plain"


def test_file_helpers_are_deterministic() -> None:
    assert len(make_payload(1000)) == 1000
    assert make_payload(64, seed=1) == make_payload(64, seed=1) != make_payload(64, seed=2)
    assert sha256(b"abc").startswith("ba7816bf")
