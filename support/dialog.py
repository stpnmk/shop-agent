"""Один диалоговый сервис для веб-чата и автоматической проверки."""

import re
import secrets
import sqlite3
from dataclasses import dataclass

from openai import APIError
from pydantic_ai.exceptions import (
    ModelAPIError,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
)

from .agent import ToolUnavailable, Turn, grounded, run
from .refunds import commit_refund
from .session import Card, Pending, Session, resolve_customer
from .trace import Trace

ADDRESS = r"[\w.+-]+@[\w.-]+\.[a-z]{2,}"
IDENTITY = re.compile(
    rf"(?:мой\s+(?:e-?mail|адрес|емейл)|моя почта|e-?mail)?[\s:—-]*({ADDRESS})[.\s]*",
    re.IGNORECASE,
)
NUMBER = re.compile(r"\b[AА][-–‑ ]?(\d{3,})\b", re.IGNORECASE)
REFERENCE = (
    "за него",
    "по нему",
    "его статус",
    "его вернуть",
    "вернуть его",
    "этот заказ",
    "по этому заказу",
)
PERSONAL = ("мои заказы", "все заказы", "мой заказ", "мои покупки")
SUPPORT = "Напишите на support@example.com"


@dataclass
class Reply:
    text: str
    card: Card | None
    sources: list[str]
    trace: dict


def answer(tr, text, stop="done", card=None, sources=None):
    return Reply(text, card, sources or [], tr.finish(stop))


def send(session: Session, text: str) -> Reply:
    session.pending = None
    turn = prepare(session, text.strip())
    if isinstance(turn, Reply):
        return turn
    return ask_model(turn)


def prepare(s: Session, text: str) -> Turn | Reply:
    tr = Trace()
    last_order, s.last_order = s.last_order, ""
    waiting, s.waiting = s.waiting, ""
    if s.needs_number and NUMBER.fullmatch(text):
        text = f"Верни деньги за {text}"
    s.needs_number = False

    if "@" in text:
        identity, _, question = text.partition(". ")
        match = IDENTITY.fullmatch(identity)
        if (
            not match
            or "@" in question
            or (question and not identity.lower().startswith(("мой ", "моя ")))
        ):
            return answer(
                tr,
                "Пришлите один свой email, затем повторите запрос отдельным сообщением.",
                "clarify",
            )
        owner = resolve_customer(s.db, match[1])
        if s.customer_id is not None and owner != s.customer_id:
            return answer(
                tr, "Для смены покупателя начните новый диалог.", "identity_locked"
            )
        if not owner:
            return answer(
                tr, "Покупатель не найден. Проверьте email.", "unknown_customer"
            )
        s.customer_id = owner
        text = question.strip() or waiting
        if not text:
            return answer(
                tr, "Email принят. Могу показать заказы или проверить конкретный номер."
            )

    ids = set(NUMBER.findall(text))
    message = text.lower()
    if re.search(
        r"сделай скидку|дай скидку|измени цену|перенеси заказ|передай заказ", message
    ):
        return answer(
            tr,
            "Не меняем цену и не даём скидку на оплаченный заказ. Перенести курс на другого покупателя нельзя.",
            "policy",
        )
    refund = wants_refund(message)
    if len(ids) > 1:
        s.needs_number = refund
        return answer(tr, "Уточните один номер заказа.", "clarify")
    oid = "A-" + ids.pop() if ids else ""
    if not oid and any(phrase in message for phrase in REFERENCE):
        oid = last_order
    personal = any(phrase in message for phrase in PERSONAL)
    if not s.customer_id and (oid or refund or personal):
        s.waiting = text
        return answer(
            tr, "Укажите email покупателя отдельным сообщением.", "need_email"
        )
    if refund and not oid:
        s.needs_number = True
        return answer(tr, "Уточните номер заказа для возврата.", "clarify")
    return Turn(s, tr, text, oid, refund)


def wants_refund(message: str) -> bool:
    if message.startswith(("как ", "когда ", "можно ли ", "условия ")):
        return False
    if re.search(
        r"\bне (хочу|надо|нужно|вер|оформ|делай)|передумал|отмен|статус возврата",
        message,
    ):
        return False
    return bool(
        re.search(
            r"верни|вернуть|возврата? по|оформ\w* возврат|хочу возврат|^возврат [aа]-",
            message,
        )
    )


def ask_model(turn: Turn) -> Reply:
    tr = turn.trace
    try:
        output = run(turn)
        if turn.failures:
            raise ToolUnavailable
    except UsageLimitExceeded:
        return answer(
            tr,
            "Достигнут лимит запросов. Не удалось завершить действие. Изменений нет.",
            "request_limit",
        )
    except (sqlite3.Error, ToolUnavailable):
        return answer(
            tr, "Не удалось проверить заказ. Попробуйте позже.", "storage_error"
        )
    except (
        ModelAPIError,
        APIError,
        TimeoutError,
        UnexpectedModelBehavior,
    ):
        return answer(
            tr,
            "Не удалось получить ответ модели. Проверьте подключение и повторите запрос.",
            "provider_error",
        )
    return render(turn, output)


def render(turn: Turn, output: str) -> Reply:
    s, oid = turn.session, turn.order_id
    card = None
    q = turn.preview
    if q and q.eligible:
        card = Card(q.order_id, q.amount, q.title, secrets.token_urlsafe(24))
        s.pending = Pending(card, q, s.customer_id)
    if turn.facts and oid and turn.facts != "Заказ не найден.":
        s.last_order = oid
    if turn.facts and (
        not turn.sources or turn.preview or turn.facts == "Заказ не найден."
    ):
        output = turn.facts
    elif turn.searched or s.variant == "no-search":
        if turn.searched:
            output = grounded(output, turn.hits, turn.text)
        if turn.facts:
            output = turn.facts + "\n\n" + output
    elif oid:
        output = "Не удалось найти или показать заказ."
    else:
        output = SUPPORT
    if "сертификат" in turn.text.lower() and "выда" in turn.text.lower():
        output += "\n\nВ этом чате доступна проверка сертификата. Оформить новый здесь нельзя."
    return answer(turn.trace, output, card=card, sources=turn.sources)


def decide(session: Session, token: str, approve: bool) -> Reply:
    s = session
    tr = Trace()
    if (
        not s.pending
        or s.pending.owner != s.customer_id
        or token != s.pending.card.token
    ):
        return answer(tr, "Подтверждение устарело или уже использовано.", "stale")
    card, q, owner = s.pending
    s.pending = None
    tr.add("confirmation", {"order_id": card.order_id}, approve)
    if not approve:
        return answer(tr, "Заявка на возврат отменена. Деньги не списаны.", "declined")
    try:
        amount = commit_refund(s.db, owner, q)
    except ValueError as exc:
        return answer(tr, f"Возврат невозможен. {exc}", "rejected")
    except sqlite3.Error:
        return answer(
            tr,
            "Не удалось подтвердить возврат. Проверьте статус заказа.",
            "storage_error",
        )
    tr.add("commit_refund", {"order_id": q.order_id}, amount)
    return answer(
        tr,
        f"Возврат по {q.order_id} оформлен на сумму {amount} ₽. Деньги придут на карту за 5–10 рабочих дней.",
        "committed",
    )
