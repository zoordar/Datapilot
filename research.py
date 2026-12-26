"""Reproducible, closed-schema comparison. The model only emits plan IDs."""

import argparse
import csv
import io
import json
import tempfile
import time
import statistics
import random
from dataclasses import replace
from analysis import (
    METRICS,
    DIMS,
    Plan,
    Clarify,
    execute,
    intention,
    values,
    verify,
    narrative,
    answer,
)
from collections import defaultdict
from data import Ledger, sample, ROOT, REGIONS


def cases():
    questions = []
    for i, m in enumerate(METRICS):
        for j in range(12):
            r = REGIONS[(j + i) % 6]
            year = 2024 + (j % 2)
            q, group, region, change = [
                (f"What was total {m} in {year}?", "total", "", False),
                (f"Show {m} by region for {year}", "region", "", False),
                (f"How much {m} in {r} in {year}?", "total", r, False),
                (
                    f"Which regions are driving the {m} decline in 2025?",
                    "region",
                    "",
                    True,
                ),
                (f"{r} monthly {m} in {year}", "month", r, False),
                (f"Compare {m} in 2025 vs 2024", "total", "", True),
                (f"{m} by month for {year}", "month", "", False),
                (f"{m} change in {r} during 2025", "total", r, True),
                (f"List regional {m} in {year}", "region", "", False),
                (f"Year over year change in {m} by month in 2025", "month", "", True),
                (f"Calculate {year} {m} for {r}", "total", r, False),
                (f"Give me {m} for each region in {year}", "region", "", False),
            ][j]
            questions.append((q, m, group, region, year, change))
    random.Random(81).shuffle(questions)
    return questions


def oracle(raw, label):
    q, m, group, region, year, change = label
    result = defaultdict(int)
    for row in raw:
        day, r, u, p, c, a, f = row
        if region and r != region:
            continue
        if int(day[:4]) != year and not (change and int(day[:4]) == year - 1):
            continue
        key = {"total": "All", "region": r, "month": day[5:7]}[group]
        sign = 1 if int(day[:4]) == year else -1
        result[key] += (
            sign
            * {
                "revenue": p * u,
                "units": u,
                "gross profit": (p - c) * u,
                "net profit": (p - c) * u - a - f,
                "marketing": a,
            }[m]
        )
    return dict(result)


def raw_sample(text):
    return [
        (r[0], r[1], int(r[2]), *[round(float(x) * 100) for x in r[3:]])
        for r in list(csv.reader(io.StringIO(text)))[1:]
    ]


class LocalModel:
    def __init__(self, path):
        from llama_cpp import Llama, LlamaGrammar

        self.model = Llama(
            model_path=path,
            n_ctx=1024,
            n_threads=4,
            n_gpu_layers=0,
            verbose=False,
            seed=12,
        )
        self.grammar = LlamaGrammar.from_string(
            "root ::= [0-4] [0-2] [45] [0-6] [01]", verbose=False
        )
        self.metric = LlamaGrammar.from_string("root ::= [0-4]", verbose=False)

    def infer(self, q, metric_only=False):
        task = "Classify the requested measure. 0 revenue, 1 units, 2 gross profit, 3 net profit, 4 marketing. Output one digit."
        if not metric_only:
            task = """Translate retail questions to five digits only.
1. measure: 0 revenue, 1 units, 2 gross profit, 3 net profit, 4 marketing
2. grouping: 0 total, 1 region, 2 month
3. latest year: 4 for 2024, 5 for 2025
4. filter: 0 all, 1 Central, 2 East, 3 North, 4 South, 5 West, 6 Coastal
5. comparison: 0 level, 1 change or decline
Examples: 2024 units by region => 11400. North net profit change in 2025 => 30531."""
        prompt = (
            "<|im_start|>system\n"
            + task
            + "<|im_end|>\n<|im_start|>user\n"
            + q
            + "<|im_end|>\n<|im_start|>assistant\n"
        )
        s = self.model(
            prompt,
            grammar=self.metric if metric_only else self.grammar,
            max_tokens=7,
            temperature=0,
        )["choices"][0]["text"]
        if metric_only:
            return list(METRICS)[int(s)]
        m, g, y, r, c = map(int, s)
        return Plan(
            list(METRICS)[m],
            list(DIMS)[g],
            f"202{y}-01-01",
            f"202{y}-12-31",
            ([""] + REGIONS)[r],
            bool(c),
        )


def run(ledger, model, q, mode):
    if mode == "Single LLM":
        p = model.infer(q)
    else:
        plan = intention(q, ledger)
        p = replace(plan, metric=model.infer(q, True)) if model else plan
    with ledger.reader() as db:
        res = execute(db, p)
    proposed = values(res, p)
    repaired = False
    if mode == "Verified agents":
        checks = verify(ledger, q, p, res, narrative(proposed, p))
        if not all(checks.values()):
            repaired = True
            proposed = answer(ledger, q)["records"]
    return {r["label"]: r["value"] for r in proposed}, repaired


def benchmark(path):
    model = LocalModel(path) if path else None
    text = sample()
    raw = raw_sample(text)
    examples = [dict(question=c[0], expected=oracle(raw, c)) for c in cases()]
    (ROOT / "questions.json").write_text(json.dumps(examples, indent=2))
    report = []
    with tempfile.TemporaryDirectory() as d:
        ledger = Ledger(text, d + "/demo.db")
        for mode in (
            ["Single LLM", "Agents", "Verified agents"]
            if model
            else ["Verified agents"]
        ):
            results = []
            for case in examples:
                t = time.perf_counter()
                try:
                    predicted, repaired = run(ledger, model, case["question"], mode)
                except Clarify:
                    predicted, repaired = {}, False
                results.append(
                    dict(
                        question=case["question"],
                        ms=round((time.perf_counter() - t) * 1000, 2),
                        correct=predicted == case["expected"],
                        predicted=predicted,
                        repaired=repaired,
                    )
                )
            correct = sum(r["correct"] for r in results)
            summary = dict(
                name=mode,
                correct=correct,
                total=len(results),
                errors=len(results) - correct,
                repaired=sum(r["repaired"] for r in results),
                ms=round(statistics.mean(r["ms"] for r in results), 2),
            )
            print(summary, flush=True)
            report.append(dict(**summary, runs=results))
            name = "results.json" if path else "deterministic.json"
            (ROOT / name).write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model")
    benchmark(parser.parse_args().model)
