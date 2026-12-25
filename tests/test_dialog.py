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
