import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import FunctionModel
from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[1] / "app.py"
EMAIL = "anna.belova@example.com"


def button(at, label):
    return next(b for b in at.button if b.label == label)


def display(at):
    assert not at.exception
    return "\n".join(
        x.value for x in [*at.markdown, *at.text, *at.caption, *at.subheader]
    )


def records():
    return [
        json.loads(line)
        for line in Path("runs/chat/traces.jsonl").read_text().splitlines()
    ]


@pytest.fixture
def chat(tmp_path, monkeypatch):
    def dispatch(messages, info):
        if any(isinstance(p, ToolReturnPart) for p in messages[-1].parts):
            return ModelResponse(parts=[TextPart("Готово")])
        return ModelResponse(
            parts=[ToolCallPart("prepare_refund", {"order_id": "A-107"})]
        )

    monkeypatch.chdir(tmp_path)
    path = tmp_path / "store" / "test.db"
    monkeypatch.setenv("SHOP_DB", str(path))
    monkeypatch.setattr("support.model.build_model", lambda: FunctionModel(dispatch))
    at = AppTest.from_file(str(APP)).run()
    assert not at.exception
    at.chat_input[0].set_value("Верни A-107").run()
    assert "email" in display(at)
    at.chat_input[0].set_value(EMAIL).run()
    assert "7 920 ₽" in display(at)
    assert not button(at, "Подтвердить").disabled
    with closing(sqlite3.connect(path)) as db:
        yield at, db


def refund_count(db):
    return db.execute("SELECT COUNT(*) FROM refunds WHERE order_id='A-107'").fetchone()[
        0
    ]


def test_chat_history(chat):
    at, db = chat
    token = at.session_state.session.pending[0].token
    at.run()
    for part in [
        "Верни A-107",
        "7 920 ₽",
        "LLM-инженерия",
        "Входные токены",
        "prepare_refund",
    ]:
        assert part in display(at)
    assert not refund_count(db)
    logs = records()
    assert len(logs) == 2
    assert logs[1]["steps"][0]["name"] == "prepare_refund"
    for secret in [EMAIL, token, "Верни A-107"]:
        assert secret not in str(logs)
    at.chat_input[0].set_value("Верни деньги").run()
    assert "Уточните" in display(at)
    assert button(at, "Подтвердить").disabled
    assert not refund_count(db)


@pytest.mark.parametrize(
    "label,approved,text",
    [("Отказаться", False, "отменена"), ("Подтвердить", True, "5–10 рабочих дней")],
)
def test_cancel(chat, label, approved, text):
    at, db = chat
    button(at, label).click().run()
    at.run()
    assert text in display(at)
    assert refund_count(db) == int(approved)
    assert len(records()) == 3
    assert button(at, "Подтвердить").disabled
    assert button(at, "Отказаться").disabled


def test_new_session(chat):
    at, db = chat
    button(at, "Новый диалог").click().run()
    assert "A-107" not in display(at)
    assert not at.chat_message
    assert not any(b.label == "Подтвердить" for b in at.button)
    assert at.session_state.session.pending is None
    button(at, "Покажи мои заказы").click().run()
    assert "Укажите email" in display(at)
    assert not refund_count(db)


def test_demo_guidance(chat):
    at, _ = chat
    button(at, "Новый диалог").click().run()
    assert any("A-107" in b.label for b in at.button)
    button(at, "Верни деньги за A-107").click().run()
    assert "Укажите email" in display(at)
    button(at, "Использовать учебный email").click().run()
    assert "7 920 ₽" in display(at)
