"""Доступ к заказам текущего покупателя без пользовательских комментариев."""

import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True)
class Order:
    id: str
    title: str
    status: str
    progress_pct: int
    created_at: str
    start_date: str
    amount: int
    certificate_date: str | None


_OWN_ORDERS = """
    SELECT o.id, c.title, o.status, o.progress_pct, o.created_at, c.start_date,
           o.amount, cert.created_at
    FROM orders AS o
    JOIN courses AS c ON c.id = o.course_id
    LEFT JOIN certificates AS cert ON cert.order_id = o.id
    WHERE o.customer_id = ?
"""


def list_orders(db: sqlite3.Connection, customer_id: int) -> list[Order]:
    rows = db.execute(_OWN_ORDERS + " ORDER BY o.id", (customer_id,))
    return [Order(*row) for row in rows]


def get_order(db: sqlite3.Connection, customer_id: int, order_id: str) -> Order | None:
    row = db.execute(_OWN_ORDERS + " AND o.id = ?", (customer_id, order_id)).fetchone()
    return Order(*row) if row else None
