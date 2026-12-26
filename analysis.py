"""Constrained semantic planner, SQL compiler, independent arithmetic and critic."""

import ast
import datetime as dt
import re
import operator
import calendar
from collections import defaultdict
from dataclasses import dataclass

METRICS = {
    "revenue": "units * price",
    "units": "units",
    "gross profit": "units * (price - unit_cost)",
    "net profit": "units * (price - unit_cost) - marketing - overhead",
    "marketing": "marketing",
}
DIMS = {"total": "'All'", "region": "m.region", "month": "strftime(s.day, '%m')"}
JOIN = "FROM sales s JOIN markets m ON m.id = s.market"


@dataclass(frozen=True)
class Plan:
    metric: str
    group: str
    start: str
    end: str
    region: str
    compare: bool


class Clarify(ValueError):
    def __init__(self, message, choices=()):
        super().__init__(message)
        self.choices = choices


def previous(date):
    d = dt.date.fromisoformat(date)
    return d.replace(
        year=d.year - 1, day=min(d.day, calendar.monthrange(d.year - 1, d.month)[1])
    ).isoformat()


def intention(question, ledger):
    q = question.lower().strip().rstrip("?.")
    if not q or len(q) > 400:
        raise Clarify("Ask a short question about the sales ledger.")
    if re.search(
        r"\b(average|median|rate|margin|lease\w*|orders?|customers?|category|top|bottom|weekly|last|today|yesterday|quarter\w*|ytd|forecast|predict|why|caus\w*|excluding|except|without|per day|by day|highest|lowest|percent|ratio|products?)\b|%|\bq[1-4]\b",
        q,
    ):
        raise Clarify(
            "This ledger supports sums and year-over-year changes. Specify the metric, year or ISO date range, and optionally a region or monthly grouping."
        )
    if re.search(r"\bprofits?\b", q) and not re.search(r"\b(net|gross) profits?\b", q):
        raise Clarify(
            "Do you mean gross profit or net profit?", ["gross profit", "net profit"]
        )
    aliases = {
        "revenue": r"revenue|sales|turnover",
        "units": r"units?|volume|items sold",
        "gross profit": "gross profits?",
        "net profit": "net profits?",
        "marketing": "marketing(?: spend)?|ad spend",
    }
    metrics = [k for k, v in aliases.items() if re.search(r"\b(" + v + r")\b", q)]
    if len(metrics) != 1:
        raise Clarify(
            "Choose one metric: revenue, units, marketing, gross profit or net profit."
        )
    regions = [
        r for r in ledger.index if re.search(r"\b" + re.escape(r.lower()) + r"\b", q)
    ]
    if len(regions) > 1:
        raise Clarify("Choose one region or group by region.")
    # Reject unmatched vocabulary instead of silently losing unknown filters.
    residue = re.sub(r"\b(?:" + "|".join(map(str.lower, ledger.index)) + r")\b", " ", q)
    allowed = set(
        "a an the our for from to through in at on of during between and compared with against vs versus previous prior year years same period all across by per show tell me give what was were is are how much many did we sell sold earn generate generated total sum calculate count report list get break down split grouped each monthly month regions region regional markets market which leading driving drive decline drop fall change changes changed difference growth grow increase decrease did rise compare yoy over year revenue sales turnover units unit volume items gross net profit profits marketing spend ad please made us do look like as has it had perform performance".split()
    )
    unknown = [w for w in re.findall("[a-z]+", residue) if w not in allowed]
    if unknown:
        raise Clarify(
            "Unrecognized term “"
            + unknown[0]
            + "”. Try an exact region name, a year or two ISO dates."
        )
    group = (
        "month"
        if "month" in q
        else "region"
        if re.search(
            r"regions|regional|by (?:region|market)|per region|each region|markets|which (?:region|market)",
            q,
        )
        else "total"
    )
    if group == "month" and re.search("regions|by region", q):
        raise Clarify("Group by month or by region, one at a time.")
    compare = bool(
        re.search(
            r"compar|declin|drop|fall|change|difference|growth|grow|increase|decrease|yoy|year.over.year|previous|prior|\bvs\b|versus|rise",
            q,
        )
    )
    dates = re.findall(r"\b\d{4}-\d{2}-\d{2}\b", q)
    years = re.findall(r"\b20\d\d\b", q)
    if dates:
        if re.search(r"\d", re.sub(r"\b\d{4}-\d{2}-\d{2}\b", "", q)):
            raise Clarify("Use exactly two ISO dates.")
        if len(dates) != 2 or len(years) != 2:
            raise Clarify("Provide two dates in YYYY-MM-DD format.")
        start, end = map(dt.date.fromisoformat, dates)
        if start > end or start.year != end.year:
            raise Clarify("Use an ordered date range within a single year.")
    else:
        if re.search(r"\d", re.sub(r"\b20\d\d\b", "", q)):
            raise Clarify("Use a four-digit year or two ISO dates.")
        years = list(map(int, years))
        if len(years) > 1:
            if len(years) != 2 or abs(years[0] - years[1]) != 1 or not compare:
                raise Clarify("Compare two consecutive years.")
        year = max(years) if years else ledger.rows[-1][0].year
        start, end = dt.date(year, 1, 1), dt.date(year, 12, 31)
    return Plan(
        metrics[0], group, str(start), str(end), regions[0] if regions else "", compare
    )


def compile_sql(p):
    if p.metric not in METRICS or p.group not in DIMS:
        raise ValueError("Unsupported plan.")
    params = [p.start, p.end]
    where = "s.day BETWEEN ? AND ?"
    period = "'current'"
    if p.compare:
        period = "CASE WHEN s.day >= ? THEN 'current' ELSE 'prior' END"
        params = [p.start, *params, previous(p.start), previous(p.end)]
        where = "(" + where + " OR s.day BETWEEN ? AND ?)"
    if p.region:
        where += " AND m.region = ?"
        params.append(p.region)
    return (
        f"""SELECT {DIMS[p.group]} AS bucket,
       {period} AS period,
       SUM({METRICS[p.metric]}) AS amount, COUNT(*) AS n
{JOIN}
WHERE {where}
GROUP BY 1, 2 ORDER BY 1, 2""",
        params,
    )


def execute(db, p):
    sql, params = compile_sql(p)
    return {(k, t): (int(v), n) for k, t, v, n in db.execute(sql, params).fetchall()}


# Generated Python expressions are interpreted in a tiny AST sandbox. Never eval or exec.
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul}


def arithmetic(expression):
    def build(node):
        if isinstance(node, ast.Name) and node.id in [
            "u",
            "price",
            "cost",
            "ads",
            "fixed",
        ]:
            key = node.id
            return lambda env: env[key]
        if isinstance(node, ast.BinOp) and type(node.op) in OPS:
            left, right, op = build(node.left), build(node.right), OPS[type(node.op)]
            return lambda env: op(left(env), right(env))
        raise ValueError("Expression outside arithmetic sandbox.")

    if len(expression) > 120:
        raise ValueError("Expression too long.")
    return build(ast.parse(expression, mode="eval").body)


def audit(rows, p):
    expression = {
        "revenue": "price*u",
        "units": "u",
        "marketing": "ads",
        "gross profit": "price*u-cost*u",
        "net profit": "price*u-(cost*u+fixed+ads)",
    }[p.metric]
    fn = arithmetic(expression)
    out = defaultdict(lambda: [0, 0])
    lo, hi = map(dt.date.fromisoformat, [p.start, p.end])
    prev_lo, prev_hi = map(dt.date.fromisoformat, [previous(p.start), previous(p.end)])
    for day, r, u, price, cost, ads, fixed in rows:
        if p.region and r != p.region:
            continue
        current = lo <= day <= hi
        if not current and not (p.compare and prev_lo <= day <= prev_hi):
            continue
        key = {"total": "All", "region": r, "month": f"{day.month:02d}"}[p.group]
        value = out[key, "current" if current else "prior"]
        value[0] += fn(dict(u=u, price=price, cost=cost, ads=ads, fixed=fixed))
        value[1] += 1
    return {k: tuple(v) for k, v in out.items()}


def values(result, p):
    keys = sorted({k for k, t in result})
    if not keys:
        raise Clarify("No rows match this scope. Check the date range and region.")
    records = []
    for k in keys:
        if (k, "current") not in result or p.compare and (k, "prior") not in result:
            raise Clarify(
                "Both periods need observations for each group. Try a different range."
            )
        current, n = result[k, "current"]
        old, m = result.get((k, "prior"), (0, 0))
        records.append(
            dict(label=k, current=current, prior=old, value=current - old, rows=n + m)
        )
    return (
        sorted(records, key=lambda r: r["value"], reverse=not p.compare)
        if p.group == "region"
        else records
    )


def narrative(records, p):
    def unit(x):
        return f"{x:,} units" if p.metric == "units" else f"₹{x / 100:,.2f}"

    scope = (p.region + " · " if p.region else "") + p.start + " to " + p.end
    total = sum(r["value"] for r in records)
    if p.compare:
        scope += " vs " + previous(p.start) + " to " + previous(p.end)
        direction = "fell" if total < 0 else "rose" if total > 0 else "was unchanged"
        text = (
            f"{p.metric.capitalize()} {direction}"
            + (f" by {unit(abs(total))}" if total else "")
            + "."
        )
        if (
            p.group == "region"
            and len(records) > 1
            and any(r["value"] for r in records)
        ):
            top = records[0] if records[0]["value"] < 0 else records[-1]
            text += f" {top['label']} had the {'largest drop' if top['value'] < 0 else 'largest gain'} ({unit(abs(top['value']))})."
    else:
        text = f"{p.metric.capitalize()} totaled {unit(total)}."
    return dict(text=text, scope=scope, chart="change" if p.compare else "level")


def verify(ledger, question, p, result, story):
    expected = intention(question, ledger)
    recomputed = audit(ledger.rows, expected)
    truth = narrative(values(recomputed, expected), expected)
    # Read numbers back from prose independently of the text generator.
    raw_numbers = re.findall(r"[0-9][0-9,]*(?:[.][0-9]+)?", story["text"])
    scale = 1 if expected.metric == "units" else 100
    reported = [round(float(v.replace(",", "")) * scale) for v in raw_numbers]
    totals = defaultdict(int)
    for (bucket, period), (amount, _) in recomputed.items():
        totals[bucket] += amount if period == "current" else -amount
    target = [abs(sum(totals.values()))]
    if expected.compare:
        if not target[0]:
            target = []
        if expected.group == "region" and len(totals) > 1 and any(totals.values()):
            target.append(
                abs(
                    min(totals.values())
                    if min(totals.values()) < 0
                    else max(totals.values())
                )
            )
    checks = {
        "Metric and grouping": (p.metric, p.group) == (expected.metric, expected.group),
        "Dates and filters": (p.start, p.end, p.region, p.compare)
        == (expected.start, expected.end, expected.region, expected.compare),
        "Amounts and row counts": result == recomputed,
        "Narrative amounts": reported == target,
        "Explanation and date labels": story["scope"] == truth["scope"]
        and story["text"] == truth["text"],
        "Chart matches question": story["chart"] == truth["chart"],
    }
    return checks


def answer(ledger, question, plan=None):
    p = plan or intention(question, ledger)
    with ledger.reader() as db:
        result = execute(db, p)
    records = values(result, p)
    story = narrative(records, p)
    checks = verify(ledger, question, p, result, story)
    if not all(checks.values()):
        raise Clarify("Verification failed. No answer released.")
    sql, params = compile_sql(p)
    n = sum(r["rows"] for r in records)

    def days(a, b):
        return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days + 1

    expected = (
        days(p.start, p.end)
        + (days(previous(p.start), previous(p.end)) if p.compare else 0)
    ) * (1 if p.region else len(ledger.index))
    if p.compare and n != expected:
        raise Clarify(
            "The two ranges have missing region-days. Choose complete date ranges before comparing totals."
        )
    return dict(
        plan=vars(p),
        checks=checks,
        sql=sql,
        params=params,
        records=records,
        story=story,
        count=n,
        expected=expected,
        confidence="High"
        if n == expected and ledger.info["score"] == 100
        else "Limited",
    )
