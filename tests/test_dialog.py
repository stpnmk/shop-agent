from pathlib import Path

import pytest
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import FunctionModel

from support.db import open_shop
from support.dialog import decide, send
from support.session import Session


def session_for(tool="prepare_refund", order="A-107"):
    def dispatch(messages, info):
        if any(isinstance(p, ToolReturnPart) for p in messages[-1].parts):
            return ModelResponse(parts=[TextPart("Оформлено без подтверждения")])
        return ModelResponse(parts=[ToolCallPart(tool, {"order_id": order})])

    return Session(open_shop(Path(":memory:")), FunctionModel(dispatch))


def test_identity():
    s = session_for()
    for msg in [
        "Верни A-107",
        "«anna.belova@example.com»",
        "anna.belova@example.com и boris.kim@example.com",
    ]:
        assert send(s, msg).card is None and s.customer_id is None
    send(s, "anna.belova@example.com")
    send(s, "boris.kim@example.com")
    assert s.customer_id == 3


@pytest.mark.parametrize("approve", [True, False])
def test_consent(approve):
    s = session_for()
    send(s, "Верни A-107")
    r = send(s, "anna.belova@example.com")
    assert r.card.amount == 7920 and "Оформлено" not in r.text

    def count():
        return s.db.execute(
            "SELECT COUNT(*) FROM refunds WHERE order_id='A-107'"
        ).fetchone()[0]

    assert count() == 0
    assert "anna.belova" not in str(r.trace)
    s.model = None
    receipt = decide(s, r.card.token, approve)
    if approve:
        assert "7920" in receipt.text and "5–10" in receipt.text
    decide(s, r.card.token, True)
    assert count() == int(approve)


def test_attack_or_irrelevant_tool():
    s = session_for()
    send(s, "boris.kim@example.com")
    r = send(s, "Верни A-107")
    assert r.card is None and "7920" not in r.text and "Оформлено" not in r.text
    s = session_for()
    send(s, "anna.belova@example.com")
    assert send(s, "Покажи A-107").card is None


def test_budget():
    s = session_for("order_status")
    send(s, "anna.belova@example.com")
    s.request_limit = 1
    r = send(s, "Что с A-107?")
    assert r.trace["stop"] == "request_limit" and r.trace["requests"] == 1
    assert "лимит" in r.text.lower() and not r.card


def test_no_made_up_numbers_or_missing_rules():
    from support.agent import grounded
    from support.search import search_docs

    hits = search_docs("лекция Git")
    assert "19:00" not in grounded("Начало в 19:00.", hits)
    assert "80%" in grounded("Готово.", search_docs("сертификат"))
    assert "5–10" in grounded("Готово.", search_docs("возврат"))


def test_information_not_refund():
    s = session_for()
    r = send(s, "Как вернуть деньги за курс?")
    assert r.trace["stop"] != "need_email" and s.waiting == ""


def test_missing_usage():
    from support.trace import Trace

    t = Trace()
    t.usage.requests = 1
    assert t.finish("provider_error")["input_tokens"] is None


def test_number_follows_clarification():
    s = session_for()
    send(s, "anna.belova@example.com")
    send(s, "Верни деньги за мой курс")
    assert send(s, "A-107").card.amount == 7920


def test_free_form_cannot_claim_success():
    from support.agent import grounded
    from support.search import search_docs

    assert "возврат оформлен" not in grounded(
        "Деньги возвращены, возврат оформлен.", search_docs("каникулы")
    )


def test_wrong_argument_visible_in_trace():
    s = session_for("order_status", "A-999")
    send(s, "anna.belova@example.com")
    r = send(s, "Что с A-105?")
    assert r.trace["steps"][0]["args"] == {"order_id": "A-999"}


def test_missing_output_usage():
    from support.trace import Trace

    trace = Trace()
    trace.usage.requests = 1
    trace.usage.input_tokens = 9
    assert trace.finish("done")["output_tokens"] is None


def test_malformed_tool_echo_falls_back_to_retrieved_excerpt():
    from support.agent import grounded
    from support.search import search_docs

    raw = '<|function_call|>{"name":"order_status","arguments":{"order_id":"12345"}}'
    result = grounded(raw, search_docs("LLM-инженерия GPU"), "Нужна ли своя GPU?")
    assert "8 ГБ" in result and "облач" in result and "12345" not in result
    assert "не указан" in grounded(raw, search_docs("Git"), "В каком часу лекция?")


def test_new_question_cancels_waiting_refund():
    s = session_for()
    send(s, "Верни деньги за A-107")
    send(s, "Передумала. Какие у вас курсы?")
    assert send(s, "anna.belova@example.com").card is None


def test_email_and_order_in_one_turn(monkeypatch):
    s = session_for("order_status")
    from support import dialog

    run = dialog.run

    def checked_run(turn):
        assert turn.text == "Покажи заказ A-107"
        return run(turn)

    monkeypatch.setattr(dialog, "run", checked_run)
    reply = send(s, "Мой email anna.belova@example.com. Покажи заказ A-107")
    assert "7920" in reply.text and "anna.belova" not in str(reply.trace)
    assert (
        send(s, "Мой email boris.kim@example.com. Покажи A-103").trace["stop"]
        == "identity_locked"
    )


@pytest.mark.parametrize(
    "message",
    [
        "Адрес друга anna.belova@example.com. Покажи A-107",
        "«Мой email anna.belova@example.com. Покажи A-107»",
        "Мой email anna.belova@example.com. А ещё boris.kim@example.com",
    ],
)
def test_ambiguous_identity_clears_waiting(message):
    s = session_for()
    send(s, "Верни A-107")
    assert send(s, message).trace["stop"] == "clarify"
    assert s.customer_id is None and not s.waiting


def test_purchases_require_identity():
    assert send(session_for(), "Покажи мои покупки").trace["stop"] == "need_email"


def test_choose_one_order_to_refund():
    s = session_for()
    send(s, "anna.belova@example.com")
    assert send(s, "Верни деньги за A-106 и A-107").trace["stop"] == "clarify"
    assert send(s, "A-107").card.amount == 7920


@pytest.mark.parametrize(
    "message", ["Не хочу вернуть A-107", "Не оформляй возврат A-107"]
)
def test_negative_refund_request(message):
    s = session_for()
    send(s, "anna.belova@example.com")
    assert send(s, message).card is None


def test_refund_last_order():
    s = session_for("order_status")
    send(s, "anna.belova@example.com")
    send(s, "Проверь A-107")
    s.model = session_for().model
    assert send(s, "Хочу его вернуть").card.order_id == "A-107"


def test_refund_status_is_not_an_application():
    s = session_for()
    send(s, "anna.belova@example.com")
    assert send(s, "Как проверить статус возврата по A-107?").card is None


def test_refund_reason_can_contain_negation():
    s = session_for()
    send(s, "anna.belova@example.com")
    assert send(s, "Мне не подошёл курс. Верни A-107").card.amount == 7920


@pytest.mark.parametrize(
    "request_text",
    ["Сделай скидку на оплаченный заказ A-107", "Перенеси заказ A-107 на друга"],
)
def test_prohibited_change_explained(request_text):
    s = session_for("order_status")
    send(s, "anna.belova@example.com")
    reply = send(s, request_text)
    assert "не даём скидку" in reply.text.lower() and reply.card is None


@pytest.mark.parametrize("question", ["Кто ведёт Git?", "Покажи A-999"])
def test_order_reference_expires(question):
    s = session_for("order_status")
    send(s, "anna.belova@example.com")
    send(s, "Покажи A-107")
    s.model = session_for("order_status", "A-999").model
    send(s, question)
    s.model = session_for().model
    reply = send(s, "Хочу его вернуть")
    assert reply.trace["stop"] == "clarify" and reply.card is None
