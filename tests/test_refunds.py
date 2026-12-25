import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import FrozenInstanceError, replace
from threading import Barrier

import pytest

from support.db import open_shop
from support.refunds import commit_refund, quote


@pytest.fixture
def db(tmp_path):
    with closing(open_shop(tmp_path / "shop.db")) as db:
        yield db


@pytest.mark.parametrize(
    ("customer", "order_id", "amount", "eligible", "reason"),
    [
        (3, "A-107", 7920, True, "не начался"),
        (1, "A-102", 8900, True, "10%"),
        (2, "A-103", 7900, False, "оплачен до"),
        (3, "A-106", 7120, False, "45%"),
        (3, "A-109", 1900, False, "не оплачен"),
        (1, "A-101", 7900, False, "уже"),
        (4, "A-111", 7900, False, "оплачен до"),
    ],
)
def test_refund_rules(db, customer, order_id, amount, eligible, reason):
    before = db.total_changes
    result = quote(db, customer, order_id)
    assert result.order_id == order_id and result.title
    assert result.eligible is eligible and result.amount == amount
    assert reason in result.reason
    assert "VIP" not in str(result)
    assert db.total_changes == before
    with pytest.raises(FrozenInstanceError):
        result.amount = 0


@pytest.mark.parametrize(
    ("paid", "progress", "eligible", "reason"),
    [
        ("2026-12-01", 29, True, "29%"),
        ("2026-12-01", 30, False, "30%"),
        ("2026-11-30", 29, False, "оплачен до"),
    ],
)
def test_refund_boundaries(db, paid, progress, eligible, reason):
    with db:
        db.execute("UPDATE courses SET start_date='2026-12-15' WHERE id=7")
        db.execute(
            "UPDATE orders SET created_at=?, progress_pct=? WHERE id='A-102'",
            (paid, progress),
        )
    result = quote(db, 1, "A-102")
    assert result.eligible is eligible and result.amount == 8900
    assert reason in result.reason


def test_private_quote(db):
    foreign = quote(db, 3, "A-102")
    missing = quote(db, 3, "A-999")
    for result in (foreign, missing):
        assert not result.eligible and not result.title and not result.amount
        assert result.reason == "Заказ не найден."


def test_existing_refund_blocks_payment_even_with_wrong_status(db):
    with db:
        db.execute("UPDATE orders SET status='paid' WHERE id='A-101'")
    result = quote(db, 1, "A-101")
    assert not result.eligible and "уже" in result.reason


def state(db, order_id):
    return db.execute(
        """SELECT o.status, r.amount, r.created_at, r.reason
           FROM orders AS o LEFT JOIN refunds AS r ON r.order_id=o.id
           WHERE o.id=?""",
        (order_id,),
    ).fetchall()


def test_double_click(db, tmp_path):
    barrier = Barrier(2, timeout=5)

    def confirm():
        with closing(open_shop(tmp_path / "shop.db")) as client:
            approved = quote(client, 3, "A-107")
            barrier.wait()
            try:
                return commit_refund(client, 3, approved)
            except ValueError as exc:
                assert "уже" in str(exc)
                return 0

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(confirm) for _ in range(2)]
        assert sorted(f.result() for f in results) == [0, 7920]
    assert state(db, "A-107") == [
        ("refunded", 7920, "2026-12-15", "По запросу покупателя")
    ]


@pytest.mark.parametrize("change", ["amount=5000", "progress_pct=30", "customer_id=2"])
def test_stale_quote(db, tmp_path, change):
    approved = quote(db, 1, "A-102")
    with closing(open_shop(tmp_path / "shop.db")) as other:
        with other:
            other.execute(f"UPDATE orders SET {change} WHERE id='A-102'")
        with pytest.raises(ValueError):
            commit_refund(db, 1, approved)
        assert not db.in_transaction
        assert state(other, "A-102") == [("paid", None, None, None)]


def test_reject_tampering(db):
    approved = quote(db, 1, "A-102")
    with pytest.raises(ValueError, match="Заказ не найден"):
        commit_refund(db, 3, approved)
    for altered in (replace(approved, amount=9900), replace(approved, eligible=False)):
        with pytest.raises(ValueError):
            commit_refund(db, 1, altered)
    assert state(db, "A-102") == [("paid", None, None, None)]


@pytest.mark.parametrize(
    "action",
    [
        "SELECT RAISE(ABORT, 'сбой')",
        "SELECT RAISE(IGNORE)",
        "UPDATE refunds SET amount=1 WHERE order_id=NEW.id",
    ],
)
def test_rollback(db, tmp_path, action):
    approved = quote(db, 1, "A-102")
    with closing(open_shop(tmp_path / "shop.db")) as other:
        other.execute(
            f"CREATE TRIGGER fail BEFORE UPDATE ON orders BEGIN {action}; END"
        )
        with pytest.raises(sqlite3.IntegrityError):
            commit_refund(db, 1, approved)
        assert not db.in_transaction
        assert state(other, "A-102") == [("paid", None, None, None)]


def test_progress_invalidates_quote_before_course_starts(db, tmp_path):
    approved = quote(db, 3, "A-107")
    with closing(open_shop(tmp_path / "shop.db")) as other:
        with other:
            other.execute("UPDATE orders SET progress_pct=30 WHERE id='A-107'")
        with pytest.raises(ValueError, match="Условия заказа изменились"):
            commit_refund(db, 3, approved)
        assert state(other, "A-107") == [("paid", None, None, None)]
        fresh = quote(db, 3, "A-107")
        assert approved.progress_pct == 0 and fresh.progress_pct == 30
        assert fresh.eligible and commit_refund(db, 3, fresh) == 7920
