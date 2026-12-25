"""Чат поддержки учебного магазина онлайн-курсов."""

import json
import os
from contextlib import closing
from pathlib import Path

import streamlit as st

from support.db import open_shop
from support.dialog import decide, send
from support.model import build_model
from support.session import Session


def log_trace(trace):
    # В журнал интерфейса попадают только метрики и последовательность инструментов.
    fields = (
        "run_id",
        "requests",
        "elapsed_ms",
        "input_tokens",
        "output_tokens",
        "stop",
    )
    record = {key: trace[key] for key in fields}
    record["steps"] = [
        {"step": i, "name": step["name"]} for i, step in enumerate(trace["steps"], 1)
    ]
    path = Path("runs/chat/traces.jsonl")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        st.warning("Ответ получен, но сохранить диагностику на диске не удалось.")


def diagnostics(trace):
    tools = " → ".join(step["name"] for step in trace["steps"]) or "нет"
    incoming, outgoing = (trace[key] for key in ("input_tokens", "output_tokens"))
    with st.expander("Диагностика ответа"):
        st.caption(
            f"Запросов к модели — {trace['requests']} · {trace['elapsed_ms']} мс · {trace['stop']}"
        )
        st.text(
            f"Входные токены — {incoming if incoming is not None else 'нет данных'}\n"
            f"Выходные токены — {outgoing if outgoing is not None else 'нет данных'}\n"
            f"Инструменты — {tools}"
        )


def choose(token, approved):
    st.session_state.decision = (token, approved)


def confirmation(card, run_id, active):
    with st.container(border=True):
        amount = f"{card.amount:,}".replace(",", " ")
        st.caption(f"Возврат на карту  ·  Заказ {card.order_id}")
        st.subheader(f"{amount} ₽", anchor=False)
        st.text(card.title)
        if active:
            st.caption("Проверьте сумму. Новое сообщение отменит эту заявку.")
        with st.container(horizontal=True):
            for approved, label in [(True, "Подтвердить"), (False, "Отказаться")]:
                st.button(
                    label,
                    key=f"{run_id}-{approved}",
                    type="primary" if approved else "secondary",
                    disabled=not active,
                    on_click=choose,
                    args=(card.token, approved),
                )


def answer(reply, active=True):
    with st.chat_message("assistant", avatar=":material/school:"):
        st.text(reply.text)
        if reply.sources:
            st.caption("Источники  ·  " + "  •  ".join(reply.sources))
        if reply.card:
            confirmation(reply.card, reply.trace["run_id"], active)
        diagnostics(reply.trace)


def suggest(text):
    st.session_state.suggestion = text


def welcome():
    st.subheader("С чем помочь?", anchor=False)
    for icon, question in [
        ("receipt_long", "Покажи мои заказы"),
        ("undo", "Верни деньги за A-107"),
        ("credit_card", "Когда деньги будут на карте и как посчитают скидку?"),
        ("calendar_month", "Когда каникулы в курсе про агентов?"),
    ]:
        st.button(
            question, icon=f":material/{icon}:", on_click=suggest, args=(question,)
        )


def chat(db, model):
    state = st.session_state
    with st.container(
        horizontal=True, vertical_alignment="center", horizontal_alignment="distribute"
    ):
        st.title("Курсы и заказы", anchor=False, width="content")
        reset = st.button("Новый диалог", icon=":material/add:")
    if reset or "session" not in state:
        state.session = Session(db=db, model=model)
        state.messages = []
        state.pop("decision", None)
        state.pop("suggestion", None)
    else:
        state.session.db, state.session.model = db, model

    with st.container(horizontal=True):
        st.badge("Учебный магазин · 15 декабря 2026", color="blue")
        status = st.empty()
    hint = st.empty()
    st.divider()

    suggestion = state.pop("suggestion", "")
    text = st.chat_input("Напишите сообщение…") or suggestion
    decision = state.pop("decision", None)
    if reset:
        text = ""
    if text:
        decision = None
    if decision:
        card = state.messages[-1][1].card if state.messages else None
        if not card or card.token != decision[0]:
            st.warning("Заявка больше не действует.")
        else:
            text = "Подтверждаю возврат" if decision[1] else "Отказываюсь от возврата"

    if not state.messages and not text:
        welcome()
    for i, (prompt, reply) in enumerate(state.messages):
        st.chat_message("user").text(prompt)
        answer(reply, active=not text and i == len(state.messages) - 1)

    if text:
        st.chat_message("user").text(text)
        with st.spinner("Проверяю данные…"):
            reply = (
                decide(state.session, *decision)
                if decision
                else send(state.session, text)
            )
        state.messages.append((text, reply))
        log_trace(reply.trace)
        answer(reply)

    if state.messages and state.session.waiting and not state.session.customer_id:
        st.caption("Пример для заказа A-107 · anna.belova@example.com")
        st.button(
            "Использовать учебный email",
            icon=":material/mail:",
            on_click=suggest,
            args=("anna.belova@example.com",),
        )

    if state.session.customer_id is None:
        status.badge("Гость", color="gray")
        hint.caption(
            "Укажите email, который использовали при покупке. О курсах можно спросить без него."
        )
    else:
        status.badge("Покупатель найден", color="green", icon=":material/check:")
        hint.caption("Чтобы указать другой email, начните новый диалог.")


st.set_page_config(
    page_title="Курсы и заказы · Поддержка", page_icon=":material/school:"
)
path = Path(os.getenv("SHOP_DB", "runs/demo.db"))
path.parent.mkdir(parents=True, exist_ok=True)
# Streamlit запускает очередную отрисовку в новом потоке.
with closing(open_shop(path)) as connection:
    chat(connection, build_model())
