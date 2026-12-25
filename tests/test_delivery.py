"""Проверки опубликованных результатов без обращений к модели."""

import json
import os
import re
from itertools import product
from pathlib import Path
from urllib.parse import unquote, urlsplit

from evals.report import read_rows, summarize

ROOT = Path(__file__).resolve().parents[1]
FINAL = ROOT / "evidence/final"


def test_delivery():
    manifest = json.loads((FINAL / "manifest.json").read_text())
    expected = sorted(product([f"{i:02}" for i in range(1, 31)], (1, 2, 3)))
    assert manifest["version"] == manifest["variant"] == "final"
    assert manifest["repeat"] == 3
    assert sorted(map(tuple, manifest["planned"])) == expected
    rows = read_rows(FINAL / "results.jsonl")
    assert sorted((r["case_id"], r["repeat"]) for r in rows) == expected
    assert all(r["version"] == r["variant"] == "final" for r in rows)
    check_traces(rows, FINAL / "traces.jsonl")

    assert (FINAL / "summary.md").read_text().startswith(summarize(rows))
    passed = sum(row["ok"] for row in rows)
    assert re.search(rf"\b{passed}/90\b", (ROOT / "REPORT.md").read_text())


def test_public_evidence():
    files = list((ROOT / "evidence").rglob("*"))
    assert FINAL / "traces.jsonl" in files
    for path in files:
        if path.suffix in {".jsonl", ".json", ".md"}:
            check_public(path)


def test_document_links():
    for name in ("README.md", "REPORT.md"):
        links = re.findall(r"\]\(([^)]+)\)", (ROOT / name).read_text())
        assert links, name
        for link in links:
            url = urlsplit(link)
            if not url.scheme and url.path:
                target = (ROOT / unquote(url.path)).resolve()
                assert target.is_relative_to(ROOT) and target.exists(), (name, link)


def check_traces(rows, path):
    cases = json.loads((ROOT / "evals/cases.json").read_text())
    turns = {
        case["id"]: [
            (i, step["event"])
            for i, step in enumerate(case["steps"], 1)
            if step["event"] not in ("new_session", "progress")
        ]
        for case in cases
    }
    traces = {}
    for line in path.read_text().splitlines():
        trace = json.loads(line)
        key = trace["run_id"]
        assert key and key not in traces
        traces[key] = trace
    for row in rows:
        steps = [traces.pop(key) for key in row["run_ids"]]
        assert [(s["turn"], s["event"]) for s in steps] == turns[row["case_id"]]
        for field in ("version", "variant", "case_id", "repeat"):
            assert all(s[field] == row[field] for s in steps)
        assert all(s["outcome"] == ("pass" if row["ok"] else "fail") for s in steps)
        for field in ("input_tokens", "output_tokens", "requests"):
            values = [s[field] for s in steps]
            assert row[field] == (None if None in values else sum(values))
    assert not traces


def check_public(path):
    secret = re.compile(
        r"[\w.+-]+@[\w.-]+\.\w+|\b(?:bearer\s+|sk-)[\w.-]+"
        r'|"(?:authorization|api_key|llm_api_key|token)"\s*:',
        re.IGNORECASE,
    )
    key = os.getenv("LLM_API_KEY")
    for n, line in enumerate(path.read_text().splitlines(), 1):
        if path.suffix == ".jsonl":
            line = json.dumps(json.loads(line), ensure_ascii=False)
        if secret.search(line) or (key and len(key) >= 8 and key in line):
            raise AssertionError(f"Возможные секреты или email в {path}, строка {n}")
