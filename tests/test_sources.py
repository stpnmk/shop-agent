from pathlib import Path

import pytest
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import FunctionModel

from support.agent import grounded
from support.db import open_shop
from support.dialog import send
from support.search import search_docs
from support.session import Session


def test_grounding_is_not_a_keyword_blacklist():
    results = search_docs("SQL с нуля")
    for unsafe in ("Готово", "Деньги уже перечислены, поступят завтра."):
        text = grounded(unsafe, results, "Сколько стоит SQL с нуля?")
        assert "3900" in text and unsafe not in text


@pytest.fixture
def buyer():
    def model(messages, info):
        if any(isinstance(p, ToolReturnPart) for p in messages[-1].parts):
            return ModelResponse(parts=[TextPart("Готово")])
        return ModelResponse(parts=[ToolCallPart("search_docs", {"query": "курс"})])

    with open_shop(Path(":memory:")) as db:
        yield Session(db, FunctionModel(model))
    db.close()


def test_catalog_and_followup(buyer):
    listing = send(buyer, "Какие у вас курсы?")
    assert "Git для команды" in listing.text
    assert "2 часа" in send(buyer, "Какая нагрузка на курсе Git?").text
    assert "Тимур Ахмедов" in send(buyer, "Кто его ведёт?").text


def test_promotion_after_purchase(buyer):
    send(buyer, "anna.belova@example.com")
    reply = send(buyer, "Сделай скидку на оплаченный заказ A-105")
    assert "не даём скидку" in reply.text.lower() and reply.card is None


@pytest.mark.parametrize("question", ["Кто ведёт курс Java?", "Сколько стоит Rust?"])
def test_missing_course(buyer, question):
    reply = send(buyer, question)
    assert "нет сведений" in reply.text and not reply.sources
    assert not buyer.last_course


def test_unrelated_course_suffix(buyer):
    assert "нет сведений" in send(buyer, "Сколько стоит Java с нуля?").text


def test_ambiguous_price(buyer):
    text = send(buyer, "Сколько стоит курс Python?").text
    assert "Продвинутый Python" in text and "Python для анализа данных" in text
    assert "₽" not in text and not buyer.last_course


def test_refund_is_not_catalog_price(buyer):
    question = "Если оплачивал со скидкой, при возврате вернут полную цену курса?"
    assert "сколько заплатили" in send(buyer, question).text
