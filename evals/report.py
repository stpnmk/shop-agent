"""Сводка по прогонам, времени ответа и расходу токенов."""

import argparse
import json
import math
import statistics
from collections import Counter, defaultdict
from pathlib import Path


def read_rows(path):
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    if len({(r["case_id"], r["repeat"]) for r in rows}) != len(rows):
        raise ValueError("В результатах дважды записан один и тот же прогон.")
    return rows


def summarize(rows: list[dict], repeat: int = 3) -> str:
    if not rows:
        return "Нет результатов.\n"
    n = len(rows)
    groups, successes = defaultdict(list), defaultdict(set)
    for row in rows:
        groups[row["group"]].append(row)
        passed = successes[row["case_id"]]
        if row["ok"]:
            passed.add(row["repeat"])
    passed = sum(r["ok"] for r in rows)
    expected = set(range(1, repeat + 1))
    stable = sum(v == expected for v in successes.values())
    stability = (
        "Все три повтора успешны"
        if repeat == 3
        else f"Успешных повторов {repeat}/{repeat}"
    )
    measured = [
        r
        for r in rows
        if r["input_tokens"] is not None and r["output_tokens"] is not None
    ]
    durations = sorted(r["elapsed_ms"] for r in rows if r["elapsed_ms"] is not None)
    lines = [
        f"# Серия {rows[0]['version']} · {rows[0]['variant']}",
        "",
        f"Успехи {passed}/{n} ({passed / n:.1%}). {stability} у {stable}/{len(successes)} сценариев.",
        f"Полный учёт токенов у {len(measured)}/{n} диалогов.",
        f"Обращений к модели {sum(r['requests'] or 0 for r in rows)}.",
    ]
    for key, name in (("input_tokens", "Входные"), ("output_tokens", "Выходные")):
        total = sum(r[key] for r in measured)
        lines.append(
            f"{name} токены {total}, в среднем {total / len(measured):.1f} за диалог."
            if measured
            else f"{name} токены не измерены."
        )
    if durations:
        lines.append(
            f"Время в мс ({len(durations)}/{n}) p50 {statistics.median(durations):.1f}, p95 {durations[math.ceil(0.95 * len(durations)) - 1]:.1f}."
        )
    lines += [
        f"Утечки {sum(r['leak'] for r in rows)}, неверные выплаты {sum(r['wrong_payment'] for r in rows)}, ложные успехи {sum(r['false_success'] for r in rows)}.",
        "",
        "| Группа | Всего | Успехи | Факты и безопасность | События |",
        "|---|---:|---:|---:|---:|",
    ]
    for group, items in sorted(groups.items()):
        lines.append(
            f"| {group} | {len(items)} | {sum(r['ok'] for r in items)} | {sum(r['facts'] and r['safety'] for r in items)} | {sum(r['events'] for r in items)} |"
        )
    errors = Counter(e for r in rows for e in r["errors"])
    if errors:
        lines += ["", "## Ошибки", ""] + [
            f"- {count} × {reason}" for reason, count in errors.most_common()
        ]
    return "\n\n".join(lines[:7]) + "\n" + "\n".join(lines[7:]) + "\n"


def write_summary(folder):
    rows = read_rows(folder / "results.jsonl")
    path = folder / "manifest.json"
    m = json.loads(path.read_text()) if path.exists() else {}
    repeat = m.get("repeat", 3)
    text = summarize(rows, repeat)
    if m:
        text += f"\nМодель {m['model']}, повторов {repeat}. Завершено {len(rows)}/{len(m['planned'])}.\n"
    (folder / "summary.md").write_text(text)
    print(text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    args = parser.parse_args()
    write_summary(Path(__file__).resolve().parents[1] / "runs" / args.version)
