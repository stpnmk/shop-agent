"""Состояние диалога и одноразовое подтверждение возврата."""

import sqlite3
from dataclasses import dataclass
from typing import NamedTuple

from pydantic_ai.models import Model

from .refunds import Quote


@dataclass(frozen=True)
class Card:
    order_id: str
    amount: int
    title: str
    token: str


class Pending(NamedTuple):
    card: Card
    quote: Quote
    owner: int


@dataclass
class Session:
    db: sqlite3.Connection
    model: Model
    request_limit: int = 6
    variant: str = "final"
    outage: bool = False
    customer_id: int | None = None
    waiting: str = ""
    needs_number: bool = False
    last_order: str = ""
    last_course: str = ""
    pending: Pending | None = None


def resolve_customer(db: sqlite3.Connection, email: str) -> int | None:
    row = db.execute(
        "SELECT id FROM customers WHERE email=? COLLATE NOCASE", (email,)
    ).fetchone()
    return row[0] if row else None
