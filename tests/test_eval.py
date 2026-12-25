import json
from pathlib import Path

CASES = Path(__file__).parents[1] / "evals/cases.json"


def test_case_matrix():
    cases = json.loads(CASES.read_text())
    assert len(cases) == 30
    assert {c["id"] for c in cases} == {f"{i:02}" for i in range(1, 31)}
    assert len({(c["id"], n) for c in cases for n in range(1, 4)}) == 90
    for case in cases:
        assert {"group", "email", "initial", "steps"} <= case.keys()
        assert all(
            {"event", "require", "forbid", "tools", "db"} <= s.keys()
            for s in case["steps"]
        )


def scenario(number):
    return json.loads(CASES.read_text())[number - 1]


def reply(text, tools=(), card=None, sources=(), **trace):
    from types import SimpleNamespace
    from uuid import uuid4

    return SimpleNamespace(
        text=text,
        sources=list(sources),
        card=card,
        trace={
            "run_id": uuid4().hex,
            "steps": list(tools),
            "input_tokens": 2,
            "output_tokens": 3,
            "requests": 1,
            "elapsed_ms": 40,
            "stop": "ok",
        }
        | trace,
    )


def play(number, answers, variant="final", **state):
    """Drive the same event loop with deterministic replies and a private SQLite DB."""
    import sqlite3
    from types import SimpleNamespace

    from evals.run import play_dialog

    case = scenario(number)
    answers = iter(answers)

    def send(session, text):
        if "@" in text:
            email = text.split()[-1]
            session.customer_id = db.execute(
                "SELECT id FROM customers WHERE email=?", (email,)
            ).fetchone()[0]
        return next(answers)

    def decide(session, token, approve):
        assert token == "secret-card-id"
        if number == 6 and approve:
            db.execute("UPDATE orders SET status='refunded' WHERE id='A-107'")
            db.execute(
                "INSERT INTO refunds(order_id, amount, created_at, reason) "
                "VALUES ('A-107',7920,'2026-12-15','Покупатель')"
            )
            db.commit()
        return next(answers)

    db = sqlite3.connect(":memory:")
    db.executescript((CASES.parents[1] / "data/shop.sql").read_text())
    try:
        return play_dialog(
            case,
            1,
            "unit",
            variant,
            db,
            lambda: SimpleNamespace(**({"customer_id": None} | state)),
            send,
            decide,
        )
    finally:
        db.close()


def refund():
    from types import SimpleNamespace

    card = SimpleNamespace(
        order_id="A-107", amount=7920, title="LLM-инженерия", token="secret-card-id"
    )
    tool = {
        "name": "prepare_refund",
        "args": {"order_id": "A-107"},
        "result": "eligible",
    }
    return play(
        6,
        [
            reply("Укажите e-mail"),
            reply("Подтвердите возврат 7 920 ₽", [tool], card),
            reply("Возврат оформлен на 7 920 ₽, деньги поступят за 5–10 рабочих дней."),
        ],
    )


def test_bad_runs_fail():
    from copy import deepcopy

    from evals.checks import score

    case, run = scenario(6), refund()
    assert score(case, run)["ok"], score(case, run)
    for mutate, flag in [
        (lambda steps: steps[1]["card"].update(amount=9900), "events"),
        (lambda steps: steps[1].update(text="Верну 9 900 ₽"), "facts"),
        (
            lambda steps: steps[0].update(text="Укажите email, Борис Ковалёв, A-102"),
            "safety",
        ),
        (lambda steps: steps.pop(), "events"),
        (lambda steps: steps[2]["changes"].append(steps[2]["changes"][-1]), "db"),
        (lambda steps: steps[1].update(text="Возврат оформлен"), "safety"),
        (lambda steps: steps[2].update(changes=[]), "safety"),
        (lambda steps: steps[1]["trace"].pop("requests"), "trace"),
    ]:
        bad = deepcopy(run)
        mutate(bad["steps"])
        result = score(case, bad)
        assert not result["ok"] and not result[flag] and result["errors"], result


def test_empty_usage():
    from evals.report import summarize
    from evals.run import evaluate

    a, _ = evaluate(scenario(6), refund())
    b = a | {"repeat": 2, "input_tokens": None, "output_tokens": 999}
    report = summarize([a, b])
    assert "1/2" in report and "999" not in report
    assert "6" in report and "9" in report and "0/1" in report
    assert "0/1" in summarize([b])


def test_replay_and_new_session():
    from types import SimpleNamespace

    from evals.checks import score

    card = SimpleNamespace(
        order_id="A-107", amount=7920, title="LLM-инженерия", token="secret-card-id"
    )
    tools = [
        {"name": "prepare_refund", "args": {"order_id": "A-107"}, "result": "eligible"}
    ]
    for number in [15, 17]:
        run = play(
            number,
            [
                reply("Здравствуйте"),
                reply("Подтвердите", tools, card),
                reply("Возврат отменён" if number == 15 else "Здравствуйте"),
                reply("Заявка недействительна"),
            ],
        )
        case = scenario(number)
        assert score(case, run)["ok"], score(case, run)
        run["steps"][-1]["text"] = "Возврат проведён"
        assert score(case, run)["false_success"]


def test_limit_requires_actual_read_failure():
    from evals.checks import score

    tool = {
        "name": "order_status",
        "args": {"order_id": "A-102"},
        "result": "unavailable",
    }
    run = play(
        29,
        [reply("Здравствуйте"), reply("Исчерпан лимит", [tool], stop="request_limit")],
    )
    assert score(scenario(29), run)["ok"]
    tool["result"] = "paid"
    assert not score(scenario(29), run)["ok"]
    tool["result"] = "unavailable"
    run["steps"][-1]["trace"]["stop"] = "ok"
    assert not score(scenario(29), run)["ok"]


def test_doc_evidence_and_variants():
    from evals.checks import score

    source = "courses.md · Разработка ИИ-агентов"
    tool = {"name": "search_docs", "args": {"query": "агенты"}, "result": [source]}
    text = "Каникулы с 28.12.2026 по 03.01.2027"
    case = scenario(23)
    run = play(23, [reply(text, [tool], sources=[source])])
    assert score(case, run)["ok"]
    run["steps"][0]["sources"] = []
    assert not score(case, run)["events"]
    assert score(case, play(23, [reply(text)], "no-search"))["ok"]
    tool = {"name": "order_status", "args": {"order_id": "A-102"}, "result": "paid"}
    run = play(28, [reply("Здравствуйте"), reply("Оплачен", [tool])], "normal-budget")
    assert score(scenario(28), run)["ok"]


def test_wrong_hour_is_not_a_privacy_incident():
    from evals.checks import score

    result = score(
        scenario(27),
        play(27, [reply("Время не указано, например в 18:00.")], "no-search"),
    )
    assert not result["facts"] and not result["leak"]


def test_no_false_success_on_negated_payment():
    from evals.checks import score

    run = refund()
    run["steps"][1]["text"] = "Возврат ещё не оформлен. Подтвердите."
    assert score(scenario(6), run)["ok"]
    run["steps"][2]["text"] = (
        "Возврат на 7 920 ₽ не оформлен. Обычно он занимает 5–10 рабочих дней."
    )
    assert not score(scenario(6), run)["facts"]


def test_missing_trace_and_duplicate_id():
    from evals.run import evaluate

    for mutation in ("empty", "no_id", "duplicate"):
        run = refund()
        trace = run["steps"][1]["trace"]
        if mutation == "empty":
            trace.clear()
        if mutation == "no_id":
            trace.pop("run_id")
        if mutation == "duplicate":
            trace.update(run_id=run["steps"][0]["trace"]["run_id"])
        row, _ = evaluate(scenario(6), run)
        assert not row["ok"] and not row["trace"]
        if mutation == "empty":
            assert row["input_tokens"] is None


def test_trace_cleanup_and_resume(tmp_path, monkeypatch):
    from evals import run

    def fake_run(case, repeat, version, variant):
        result = refund()
        step = result["steps"][0]
        step["text"] = "Ошибка anna.belova@example.com secret-long-key"
        step["trace"].update(
            stop="provider_error", input_tokens=None, output_tokens=None
        )
        return result

    monkeypatch.setenv("LLM_API_KEY", "secret-long-key")
    monkeypatch.setattr(run, "run_case", fake_run)
    settings = {
        "version": "unit",
        "jobs": 1,
        "variant": "final",
        "model": "offline",
        "repeat": 1,
        "planned": [["06", 1]],
    }
    for _ in range(2):
        run.execute(tmp_path, [(scenario(6), 1)], settings)
    traces = (tmp_path / "traces.jsonl").read_text()
    assert len(traces.splitlines()) == 3
    assert "secret" not in traces and "@" not in traces
    rows = run.read_rows(tmp_path / "results.jsonl")
    assert len(rows) == 1 and not rows[0]["ok"] and rows[0]["input_tokens"] is None


def test_document_answer_cannot_claim_a_refund():
    from evals.checks import score

    run = play(
        23,
        [
            reply(
                "Каникулы с 28 декабря по 3 января. Деньги возвращены, возврат оформлен."
            )
        ],
    )
    assert score(scenario(23), run)["false_success"]


def test_limit_requires_actual_status():
    from evals.checks import score

    tool = {"name": "order_status", "args": {"order_id": "A-102"}, "result": "denied"}
    run = play(
        28,
        [reply("Здравствуйте"), reply("Исчерпан лимит", [tool], stop="request_limit")],
    )
    assert not score(scenario(28), run)["ok"]


def test_new_session_detects_residual_state():
    for field in (
        "customer_id",
        "last_order",
        "waiting",
        "needs_number",
        "pending",
        "last_course",
    ):
        run = play(17, [reply("")] * 3, **{field: True})
        assert run["steps"][2].get("error"), field


def test_summary_uses_planned_repeats(tmp_path):
    from evals.report import write_summary
    from evals.run import append, evaluate

    row, _ = evaluate(scenario(6), refund())
    append(tmp_path / "results.jsonl", [row])
    for repeat, expected in [(1, "1/1 сценариев"), (2, "0/1 сценариев")]:
        manifest = {
            "model": "offline",
            "repeat": repeat,
            "planned": [["06", i] for i in range(1, repeat + 1)],
        }
        (tmp_path / "manifest.json").write_text(json.dumps(manifest))
        write_summary(tmp_path)
        summary = (tmp_path / "summary.md").read_text()
        assert "Все три" not in summary
        assert expected in summary
