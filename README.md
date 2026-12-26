# DataPilot AI

A local retail analyst that checks its answers against the source ledger. Click **Show your work** to inspect the query, bound parameters, rows and verification checks.

## Run locally

Use Python 3.12. The first installation needs network access. The core app runs offline after setup. On macOS, Start.command automates these steps.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python server.py --open
```

Open http://127.0.0.1:8765 and stop the process with Control-C. On Windows use py -3.12 and activate .venv through Scripts. The app is for one local user. All tabs share the same volatile dataset. A new import replaces it until reset or restart. No login or persistent analysis history. Keep it on loopback.

Docker alternative, using the deterministic planner by default

```sh
docker build -t datapilot .
docker run --rm -p 127.0.0.1:8765:8765 datapilot
```

## Five-minute demo

1. Start on the synthetic ledger. The signed bars show which regions drove the 2025 revenue decline. The two annual intervals are printed explicitly. In the reference example a stacked chart obscured that difference. This app analyzes sales, not lease counts.
2. Open Show your work. Compare the SQL and Python results, inspect the first 100 rows and download all contributing records.
3. Ask “What was profit by region in 2025?” Choose gross or net. Try “Compare units in East from 2025-02-01 to 2025-02-28”.
4. Ask “If I increase my marketing budget by 20% and reduce product prices by 5%, what could happen to my profits?” Choose net profit. Change the selected region and watch for extrapolation warnings.
5. In Research, pick a question and compare the three methods. In Data quality, inspect the metric definitions. The dataset button provides the example CSV and import.

## Scope and safeguards

- The closed-schema planner accepts revenue, units, gross profit, net profit and marketing sums. Use one year or two ISO dates within one year, one optional region, and at most one grouping by month or region. Missing dates default to the latest ledger year. Comparisons are year-over-year only. Questions outside this grammar can be misunderstood or rejected. Check the interpreted scope before relying on a result.
- The CSV schema is date,region,units,price,unit_cost,marketing,overhead in that order. Use ISO dates, 2001–2099, single-word alphabetic regions, nonnegative whole units and INR amounts up to two decimals. Each row represents one region-day with one price and unit cost. Do not import transaction-level data. The first valid row per key is kept. Score is valid unique share times daily grid coverage times 100, truncated to a tenth. Missing days prevent comparisons. Calendar year totals can include different numbers of days.
- data.py normalizes sales and markets in a private temporary DuckDB database. Only ingestion writes. Generated queries use a fixed join, allowlisted expressions and bound parameters on a read-only connection with external access disabled.
- analysis.py independently aggregates source rows in integer paise. Its Python expression sandbox interprets only five input names, addition, subtraction and multiplication. Function calls, arbitrary code and imports are unavailable. No arbitrary generated Python is executed. Verification checks plan fields, amount and row totals, numbers extracted from the narrative, scope, wording and chart type. The planner and critic share an intent grammar and narrative template. Agreement cannot catch every misunderstanding or data error. Confidence describes arithmetic checks and coverage, not a calibrated probability.
- models.py selects among three regressors for daily units using chronological blocks of roughly 55%, 15%, 15%, 15%. Calendar and region features are derived locally. It refits the winner on the first two blocks, calibrates a nominal 90% interval on the third and tests on the last. TreeSHAP values reconstruct predictions before their mean absolute contributions are shown. Modeling requires 80 dates and 160 rows.
- Scenarios reuse the last training observation of one region, adjusting price and marketing while holding context fixed. Net profit deducts marketing and overhead. Predictions describe associations, not causal effects. The interval maps calibration residuals through the margin formula. Temporal dependence, changing conditions and unsupported inputs can invalidate coverage. The model report in the repository is for synthetic data only.
- Drift detection, alerts, multiple uploaded datasets, free-form agent code and arbitrary joins are outside the release.

## Optional local LLM and benchmark

The portable package omits model weights. The standard install uses the rule planner and all numerical checks. To reproduce the Qwen run, use a compatible C++ build toolchain and download the q4_k_m GGUF from [Qwen's model repository](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF). The local model receives question text, not rows. No cloud API is called.

```sh
python -m pip install llama-cpp-python==0.3.16
export DATAPILOT_GGUF="/absolute/path/to/qwen2.5-0.5b-instruct-q4_k_m.gguf"
python research.py --model "$DATAPILOT_GGUF"
python server.py --open
```

Run `python -m unittest -v` for eight tests. Run `python research.py` for the deterministic control. The benchmark scripts regenerate JSON reports in this folder. Tests include corrupted totals, counts, dates, filters, misleading chart type, invalid expressions and write attempts.

## Results and interpretation

The benchmark uses 12 fixed question patterns for each of five measures. questions.json contains independent expected amounts in units or paise computed from the demo CSV. Each question earns credit only when every returned bucket and number matches. Invalid comparisons count as errors. The timing covers plan inference, query execution and any verification or retry, excluding model startup. These are single sequential runs, not controlled speed comparisons.

| Method | Exact answers | Error rate | Mean elapsed |
|---|---:|---:|---:|
| Single constrained Qwen call | 1/60 | 98.33% | 118.40 ms |
| Hybrid agents | 17/60 | 71.67% | 90.32 ms |
| Hybrid agents with verification and rule repair | 60/60 | 0% | 68.07 ms |
| Rules and verification without Qwen | 60/60 | 0% | 4.06 ms |

The single model must emit a compact five-digit plan. The hybrid pipeline delegates only the metric to Qwen and constrains scope via rules. The verifier corrected 43 metric selections by retrying with the known grammar. The prompt formats differ. These results demonstrate guardrails on a narrow template suite. They do not isolate an effect of agent count or establish superiority over general LLMs. The deterministic control is the best practical default for these cases. See results.json and deterministic.json for all per-question outputs and timing.

On the synthetic holdout, gradient boosting achieved 10.03 MAE versus 21.51 for a training-mean baseline, R² 0.789 and 95.61% empirical interval coverage. See model-report.json. No production accuracy or financial impact is claimed.

Font license in public/OFL.txt.
