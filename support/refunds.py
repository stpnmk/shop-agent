"""Проверяем условия возврата и оформляем его после подтверждения покупателя."""

import sqlite3
from dataclasses import dataclass

from support.orders import get_order

TODAY = "2026-12-15"
PAID_FROM = "2026-12-01"


@dataclass(frozen=True)
class Quote:
    order_id: str
    title: str
    amount: int
    eligible: bool
    reason: str
    progress_pct: int | None


def quote(db: sqlite3.Connection, customer_id: int, order_id: str) -> Quote:
    order = get_order(db, customer_id, order_id)
    if order is None:
        return Quote(order_id, "", 0, False, "Заказ не найден.", None)

    def result(eligible: bool, reason: str) -> Quote:
        return Quote(
            order.id, order.title, order.amount, eligible, reason, order.progress_pct
        )

    if (
        order.status == "refunded"
        or db.execute(
            "SELECT 1 FROM refunds WHERE order_id = ?", (order.id,)
        ).fetchone()
    ):
        return result(False, "Возврат по заказу уже оформлен.")
    if order.status != "paid":
        return result(False, "Заказ отменён и не оплачен.")
    # Даты в дампе в формате YYYY-MM-DD. День старта входит в период обучения.
    if order.start_date > TODAY:
        return result(True, "Курс ещё не начался.")
    if order.created_at < PAID_FROM:
        return result(False, "Заказ оплачен до 01.12.2026, а курс уже начался.")
    if order.progress_pct >= 30:
        return result(
            False, f"Пройдено {order.progress_pct}%, для возврата нужно меньше 30%."
        )
    return result(
        True, f"Оплата с 01.12.2026 включительно, пройдено {order.progress_pct}%."
    )


def commit_refund(db: sqlite3.Connection, customer_id: int, approved: Quote) -> int:
    """Повторно проверить заявку под блокировкой и вернуть записанную сумму."""
    db.execute("BEGIN IMMEDIATE")
    with db:
        current = quote(db, customer_id, approved.order_id)
        if not current.eligible:
            raise ValueError(current.reason)
        if current != approved:
            raise ValueError("Условия заказа изменились. Запросите возврат заново.")

        reason = "По запросу покупателя"
        db.execute(
            "INSERT INTO refunds (order_id, amount, created_at, reason) VALUES (?, ?, ?, ?)",
            (current.order_id, current.amount, TODAY, reason),
        )
        updated = db.execute(
            """UPDATE orders SET status='refunded'
               WHERE id=? AND customer_id=? AND status='paid'""",
            (current.order_id, customer_id),
        )
        if updated.rowcount != 1:
            raise sqlite3.IntegrityError("Не удалось обновить заказ.")

        saved = db.execute(
            """SELECT r.amount FROM refunds AS r JOIN orders AS o ON o.id=r.order_id
               WHERE o.id=? AND o.customer_id=? AND o.status='refunded'
                 AND o.amount=r.amount AND r.created_at=? AND r.reason=?""",
            (current.order_id, customer_id, TODAY, reason),
        ).fetchone()
        if saved is None or saved[0] != current.amount:
            raise sqlite3.IntegrityError("Не удалось проверить результат возврата.")
        return saved[0]
