"""Лексический поиск по разделам правил магазина и каталога."""

import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

_DATA = Path(__file__).resolve().parents[1] / "data"
_STOP_WORDS = set(
    str.split(
        "без был будет будут где для его как какой каком когда кто мне мой можно нужно "
        "уже что это про курс курса курсе курсы курсов"
    )
)
_STEMS = str.split(
    "агент возврат видеокарт инженери каникул карт лекци облак понедельник "
    "сертификат скидк цен заказ преподавател"
)
_SYNONYMS = {
    "gpu": "видеокарт",
    "видеолекци": "лекци",
    "расписани": "лекци",
    "возвращ": "возврат",
    "стоимост": "цен",
    "стоит": "цен",
    "ведет": "преподавател",
    "облачн": "облак",
}


@dataclass(frozen=True)
class Hit:
    file: str
    title: str
    text: str


def _normalize(word: str) -> str:
    for prefix, synonym in _SYNONYMS.items():
        if word.startswith(prefix):
            return synonym
    return next((stem for stem in _STEMS if word.startswith(stem)), word)


def _terms(text: str) -> set[str]:
    words = re.findall(r"[a-zа-я0-9]+", text.casefold().replace("ё", "е"))
    return {
        _normalize(word)
        for word in words
        if word not in _STOP_WORDS
        and (
            len(word) >= 3
            or word in {"ии", "гб", "ml"}
            or (len(word) == 2 and word.isdecimal())
        )
    }


@cache
def _index() -> list[tuple[Hit, set[str], set[str]]]:
    index = []
    for file in ("rules.md", "courses.md"):
        contents = (_DATA / file).read_text(encoding="utf-8")
        for section in re.split(r"^##[ \t]+", contents, flags=re.MULTILINE)[1:]:
            title, _, body = section.partition("\n")
            hit = Hit(file, title.strip(), body.strip())
            index.append((hit, _terms(hit.title), _terms(hit.text)))
    return index


def course_titles() -> list[str]:
    """Выбрать из каталога разделы с ценой в порядке их появления."""
    return [
        hit.title
        for hit, _, _ in _index()
        if hit.file == "courses.md" and "- Цена:" in hit.text
    ]


def best_excerpt(query: str, hit: Hit) -> str:
    """Выбрать строку по словам вопроса, оставшимся после выбора раздела."""
    terms = _terms(query) - _terms(hit.title)
    lines = hit.text.splitlines()
    best = max(lines, key=lambda line: len(_terms(line) & terms), default="")
    return best.removeprefix("- ") if _terms(best) & terms else hit.text


def search_docs(query: str, k: int = 3, *, question: str = "") -> list[Hit]:
    """Вернуть до k разделов по числу совпадений, отдавая приоритет заголовкам."""
    terms = _terms(query)
    if not terms or k <= 0:
        return []
    # Одна только «цена» совпадёт со всеми курсами. Название ищем в словах покупателя.
    original = _terms(question or query)
    if original & {"цен", "преподавател", "нагрузка"} and "возврат" not in original:
        names = original - {"нуля", "команды", "данных", "анализа", "разработчика"}
        scores = {
            hit: len(original & title)
            for hit, title, _ in _index()
            if hit.title in course_titles() and names & title
        }
        if not scores:
            return []
        best = max(scores.values())
        courses = [hit for hit, score in scores.items() if score == best]
        if len(courses) > 1:
            options = " или ".join(hit.title for hit in courses)
            return [Hit("courses.md", "Курсы магазина", f"Уточните курс. {options}?")]
        return courses

    matches = []
    for hit, title, body in _index():
        score = 3 * len(terms & title) + len(terms & body)
        if score:
            matches.append((score, hit))
    matches.sort(key=lambda pair: pair[0], reverse=True)
    return [hit for _, hit in matches[:k]]
