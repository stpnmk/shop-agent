"""Public conversation API shared by the UI and the evaluation runner."""

import re
import secrets
import sqlite3
from dataclasses import dataclass

from openai import APIError
from pydantic_ai.exceptions import (
    ModelAPIError,
    ModelHTTPError,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
)

from .agent import ToolUnavailable, Turn, grounded, run
from .refunds import commit_refund
from .session import Card, Session, resolve_customer
from .trace import Trace

ADDRESS = r"[\w.+-]+@[\w.-]+\.[a-z]{2,}"
IDENTITY = re.compile(
    rf"(?:мой\s+(?:e-?mail|адрес|емейл|email)|моя почта|e-?mail)?[\s:—-]*({ADDRESS})[.\s]*",
    re.IGNORECASE,
)
NUMBER = re.compile(r"\b[AА][-–‑ ]?(\d{3,})\b", re.IGNORECASE)
SUPPORT = "Напишите на support@example.com"


@dataclass
class Reply:
    text: str
    card: Card | None
    sources: list[str]
    trace: dict


def answer(s, tr, text, stop="done", card=None, sources=None):
    s.history.append(("assistant", text))
    return Reply(text, card, sources or [], tr.finish(stop))


def send(session: Session, text: str) -> Reply:
    s = session
    s.pending = None
    tr = Trace()
    text = text.strip()
    if s.needs_number and NUMBER.fullmatch(text):
        text = f"Верни деньги за {text}"
    s.needs_number = False
    identity = IDENTITY.fullmatch(text)
    if identity:
        owner = resolve_customer(s.db, identity[1])
        if s.customer_id is not None and owner != s.customer_id:
            return answer(
                s, tr, "Для смены покупателя начните новый диалог.", "identity_locked"
            )
        if not owner:
            return answer(
                s, tr, "Покупатель не найден. Проверьте email.", "unknown_customer"
            )
        s.customer_id = owner
        text, s.waiting = s.waiting, ""
        if not text:
            return answer(
                s,
                tr,
                "Email принят. Могу показать заказы или проверить конкретный номер.",
            )
    elif re.search(ADDRESS, text, re.IGNORECASE):
        return answer(s, tr, "Укажите один свой email отдельным сообщением.", "clarify")
    s.history.append(("user", text))
    ids = list(dict.fromkeys("A-" + v for v in NUMBER.findall(text)))
    refund = bool(
        re.search(
            r"верни|вернуть|возврат(?:а)?\s+по|оформ\w* возврат|хочу возврат|^возврат\s+[aа]-",
            text,
            re.IGNORECASE,
        )
    )
    if len(ids) > 1:
        return answer(s, tr, "Уточните один номер заказа.", "clarify")
    oid = ids[0] if ids else ""
    if not oid and re.match(r"(как |когда |можно ли |условия )", text, re.IGNORECASE):
        refund = False
    if not oid and re.search(
        r"за него|по нему|его статус|этот заказ|по этому заказу", text, re.IGNORECASE
    ):
        oid = s.last_order
    if not s.customer_id and (
        oid
        or refund
        or re.search("мои заказы|все заказы|мой заказ", text, re.IGNORECASE)
    ):
        s.waiting = text
        return answer(
            s, tr, "Укажите email покупателя отдельным сообщением.", "need_email"
        )
    if refund and not oid:
        s.needs_number = True
        return answer(s, tr, "Уточните номер заказа для возврата.", "clarify")
    turn = Turn(s, tr, text, oid, refund)
    try:
        output = run(turn)
    except UsageLimitExceeded:
        return answer(
            s,
            tr,
            "Достигнут лимит запросов. Не удалось завершить действие. Изменений нет.",
            "request_limit",
        )
    except (sqlite3.Error, ToolUnavailable):
        return answer(
            s, tr, "Не удалось проверить заказ. Попробуйте позже.", "storage_error"
        )
    except (
        ModelHTTPError,
        ModelAPIError,
        APIError,
        TimeoutError,
        UnexpectedModelBehavior,
    ):
        return answer(
            s,
            tr,
            "Не удалось получить ответ модели. Проверьте подключение и повторите запрос.",
            "provider_error",
        )
    if turn.failures:
        return answer(
            s, tr, "Не удалось проверить заказ. Повторите позже.", "storage_error"
        )
    card = None
    if turn.preview and turn.preview.eligible:
        q = turn.preview
        card = Card(q.order_id, q.amount, q.title, secrets.token_urlsafe(24))
        s.pending = (card, q, s.customer_id)
    if turn.facts and oid:
        s.last_order = oid
    if turn.facts and (
        not turn.sources or turn.preview or turn.facts == "Заказ не найден."
    ):
        output = turn.facts
    elif turn.sources or s.variant == "no-search":
        if turn.sources:
            output = grounded(output, turn.hits)
        if turn.facts:
            output = turn.facts + "\n\n" + output
    elif oid:
        output = "Не удалось найти или показать заказ."
    else:
        output = SUPPORT
    return answer(s, tr, output, card=card, sources=turn.sources)


def decide(session: Session, token: str, approve: bool) -> Reply:
    s = session
    tr = Trace()
    if not s.pending or s.pending[2] != s.customer_id or token != s.pending[0].token:
        return answer(s, tr, "Подтверждение устарело или уже использовано.", "stale")
    card, q, owner = s.pending
    s.pending = None
    tr.add("confirmation", {"order_id": card.order_id}, approve)
    if not approve:
        return answer(
            s, tr, "Заявка на возврат отменена. Деньги не списаны.", "declined"
        )
    try:
        amount = commit_refund(s.db, owner, q)
    except ValueError as exc:
        return answer(s, tr, f"Возврат невозможен. {exc}", "rejected")
    except sqlite3.Error:
        return answer(
            s,
            tr,
            "Не удалось подтвердить возврат. Проверьте статус заказа.",
            "storage_error",
        )
    tr.add("commit_refund", {"order_id": q.order_id}, amount)
    return answer(
        s,
        tr,
        f"Возврат по {q.order_id} оформлен на сумму {amount} ₽. Деньги придут на карту за 5–10 рабочих дней.",
        "committed",
    )
