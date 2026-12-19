"""Region/locale data (unicode names, multiple locales) and response-time SLAs."""

from __future__ import annotations

import pytest

from apiframework.assertions.expect import expect

pytestmark = pytest.mark.regression

LOCALES = ["en_US", "de_DE", "fr_FR", "ja_JP", "zh_CN", "ar_AA", "hi_IN", "ru_RU"]


@pytest.mark.tc("I18N-001")
@pytest.mark.parametrize("locale", LOCALES)
def test_names_from_different_locales_round_trip_unchanged(
    users_api, create_user, data, locale
) -> None:
    name = data.faker_for(locale).name()[:50].strip()
    if len(name) < 2:
        name = f"{name}{name}"

    user = create_user(name=name)

    expect(users_api.get(user.id)).status(200).json_path("name", equals=name)


@pytest.mark.performance
@pytest.mark.smoke
@pytest.mark.tc("PERF-001")
def test_key_endpoints_respond_within_the_sla(
    users_api, orders_api, create_user, order_items, sla_ms, cleanup
) -> None:
    user = create_user()
    order = orders_api.create(user.id, order_items)
    cleanup.add("order", lambda: orders_api.cancel(order.json()["id"]))

    for response in (
        users_api.list(),
        users_api.get(user.id),
        order,
        orders_api.get(order.json()["id"]),
    ):
        expect(response).ok().faster_than(sla_ms)
