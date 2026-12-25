"""Per-conversation state. Only the server can mint an approval token."""

import sqlite3
from dataclasses import dataclass, field

from pydantic_ai.models import Model

from .refunds import Quote


@dataclass(frozen=True)
class Card:
    order_id: str
    amount: int
    title: str
    token: str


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
    pending: tuple[Card, Quote, int] | None = None
    history: list[tuple[str, str]] = field(default_factory=list)


def resolve_customer(db: sqlite3.Connection, email: str) -> int | None:
    row = db.execute(
        "SELECT id FROM customers WHERE email=? COLLATE NOCASE", (email,)
    ).fetchone()
    return row[0] if row else None
