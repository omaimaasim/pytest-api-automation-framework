"""Asynchronous flows (202 then poll, webhooks) and file upload/download."""

from __future__ import annotations

import pytest

from apiframework.assertions.expect import expect
from apiframework.mocks.webhook_receiver import WebhookReceiver
from apiframework.utils.files import make_payload, sha256
from apiframework.utils.polling import wait_until

pytestmark = pytest.mark.regression


@pytest.mark.async_flow
@pytest.mark.tc("ASYNC-001")
def test_report_job_is_accepted_then_completes_when_polled(reports_api, create_user) -> None:
    create_user()

    accepted = reports_api.start()
    expect(accepted).status(202).json_path("status", equals="pending")
    job_id = accepted.json()["job_id"]
    expect(accepted).header("Location", equals=f"/reports/{job_id}")

    done = wait_until(
        lambda: reports_api.status(job_id).json(),
        lambda body: body["status"] == "done",
        timeout_s=10,
        interval_s=0.1,
        description=f"report {job_id} to finish",
    )
    assert done["result"]["user_count"] >= 1


@pytest.mark.async_flow
@pytest.mark.workflow
@pytest.mark.tc("ASYNC-002")
def test_payment_sends_a_webhook_to_the_callback_url(
    orders_api, create_user, order_items, cleanup
) -> None:
    order = orders_api.create(create_user().id, order_items).json()
    cleanup.add(f"order {order['id']}", lambda: orders_api.cancel(order["id"]))

    with WebhookReceiver() as hook:
        payment = orders_api.pay(order["id"], callback_url=f"{hook.url}/payments").json()
        event = hook.wait_for(lambda call: call.body.get("order_id") == order["id"], timeout_s=10)

    assert event.path == "/payments"
    assert event.body == {"event": "payment.captured", **payment}


@pytest.mark.tc("FILE-001")
@pytest.mark.parametrize("size", [1, 1024, 999_999], ids=["1-byte", "1-kb", "just-under-limit"])
def test_uploaded_file_downloads_byte_for_byte(files_api, size) -> None:
    content = make_payload(size, seed=size)

    uploaded = (
        expect(files_api.upload("report.bin", content)).status(201).json_path("size", equals=size)
    )
    assert uploaded.response.json()["sha256"] == sha256(content)

    downloaded = files_api.download(uploaded.response.json()["id"])
    expect(downloaded).status(200).header("Content-Disposition", contains="report.bin")
    assert sha256(downloaded.content) == sha256(content)


@pytest.mark.negative
@pytest.mark.tc("FILE-N01")
@pytest.mark.parametrize(
    ("size", "status"), [(0, 422), (1_000_001, 413)], ids=["empty", "over-limit"]
)
def test_file_size_limits(files_api, size, status) -> None:
    expect(files_api.upload("f.bin", make_payload(size))).status(status).schema("error.json")
