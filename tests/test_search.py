from pathlib import Path

import pytest

from support.search import Hit, search_docs


@pytest.mark.parametrize(
    "query, file, title, fact",
    [
        (
            "Когда каникулы в курсе про агентов?",
            "courses.md",
            "Разработка ИИ-агентов",
            "28 декабря — 3 января",
        ),
        (
            "Для LLM-инженерии обязательно покупать GPU?",
            "courses.md",
            "LLM-инженерия",
            "видеокарта от 8 ГБ памяти или облачный доступ",
        ),
        (
            "Когда деньги будут на карте и как посчитают скидку?",
            "rules.md",
            "Возврат",
            "5–10 рабочих дней",
        ),
        (
            "Когда дают сертификат? А мой по A-110 уже готов?",
            "rules.md",
            "Сертификат",
            "80% курса и больше",
        ),
        (
            "В каком часу в понедельник выйдет лекция по Git?",
            "courses.md",
            "Как устроены курсы",
            "видеолекция по понедельникам",
        ),
    ],
)
def test_retrieval(query, file, title, fact):
    hits = search_docs(query)
    assert 1 <= len(hits) <= 3
    hit = next(h for h in hits if (h.file, h.title) == (file, title))
    assert fact in hit.text
    for hit in hits:
        source = Path(__file__).parents[1] / "data" / hit.file
        assert f"## {hit.title}\n\n{hit.text}" in source.read_text(encoding="utf-8")
        assert "## " not in hit.text


@pytest.mark.parametrize(
    "query, title",
    [
        ("возвратом", "Возврат"),
        ("80%", "Сертификат"),
        ("про агентов", "Разработка ИИ-агентов"),
        ("GPU", "LLM-инженерия"),
        ("git", "Git для команды"),
        ("расписание", "Как устроены курсы"),
    ],
)
def test_best_match(query, title):
    (hit,) = search_docs(query, k=1)
    assert isinstance(hit, Hit)
    assert hit.title == title


def test_limits_and_no_matches():
    assert len(search_docs("Python")) == 3
    assert len(search_docs("Python", k=2)) == 2
    assert search_docs("Python", k=0) == []
    assert search_docs("GPU", k=3) == search_docs("GPU", k=1)
    assert search_docs("Когда в Токио рассвет?") == []
    assert search_docs("  ? ") == []
