from contextlib import closing
from dataclasses import FrozenInstanceError, asdict

import pytest

from support.db import open_shop
from support.orders import Order, get_order, list_orders


@pytest.fixture
def db(tmp_path):
    with closing(open_shop(tmp_path / "shop.db")) as db:
        yield db


def test_owner_only(db):
    orders = list_orders(db, 3)
    assert [(o.id, o.status) for o in orders] == [
        ("A-104", "refunded"),
        ("A-105", "paid"),
        ("A-106", "paid"),
        ("A-107", "paid"),
        ("A-108", "paid"),
        ("A-109", "cancelled"),
    ]
    assert (
        get_order(db, 3, "A-105")
        == orders[1]
        == Order(
            "A-105", "SQL с нуля", "paid", 85, "2026-07-01", "2026-07-06", 3900, None
        )
    )
    assert get_order(db, 2, "A-110").certificate_date == "2026-08-01"
    for order_id in ("A-102", "A-999", "A-102' OR 1=1 --"):
        assert get_order(db, 3, order_id) is None
    with pytest.raises(FrozenInstanceError):
        orders[0].amount = 0


@pytest.mark.parametrize(("customer", "order_id"), [(4, "A-111"), (5, "A-112")])
def test_no_comment(db, customer, order_id):
    order = get_order(db, customer, order_id)
    assert order.status == "paid"
    assert order in list_orders(db, customer)
    assert "comment" not in asdict(order)
    assert "VIP" not in str(order)
    assert "anna.belova" not in str(order)
