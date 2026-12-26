"""Single retail ledger, at one row per day per region. Money stored in paise."""

import csv
import datetime as dt
import decimal
import io
import math
import random
from pathlib import Path
import duckdb

ROOT = Path(__file__).resolve().parent
HEADER = "date region units price unit_cost marketing overhead".split()
REGIONS = ["Central", "East", "North", "South", "West", "Coastal"]


def sample():
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(HEADER)
    rng = random.Random(142)
    for i in range(731):
        d = dt.date(2024, 1, 1) + dt.timedelta(days=i)
        for j, region in enumerate(REGIONS):
            price = round(250 + 35 * j + rng.uniform(-40, 40), 2)
            marketing = round(2600 + rng.uniform(-900, 1200) + j * 75, 2)
            year_effect = [-18, 4, -48, -21, 14, 6][j] if d.year == 2025 else 0
            units = round(
                100
                + 12 * j
                + year_effect
                + 0.013 * marketing
                - 0.52 * (price - 310)
                + 18 * (d.weekday() > 4)
                + 12 * math.cos(i / 58)
                + rng.gauss(0, 8)
            )
            writer.writerow(
                [d, region, max(1, units), price, 140 + 22 * j, marketing, 840 + 30 * j]
            )
    return out.getvalue()


def money(s):
    x = decimal.Decimal(s)
    if not x.is_finite() or not 0 <= x <= 1000000 or x * 100 != int(x * 100):
        raise ValueError
    return int(x * 100)


def parse(text):
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    if reader.fieldnames != HEADER:
        raise ValueError("Use these CSV headings in order: " + ", ".join(HEADER))
    rows = []
    invalid = duplicates = 0
    seen = set()
    for i, r in enumerate(reader, 1):
        if i > 30000:
            raise ValueError("Maximum 30,000 rows.")
        try:
            day = dt.date.fromisoformat(r["date"])
            region = r["region"].strip()
            units = int(r["units"])
            prices = [money(r[k]) for k in HEADER[3:]]
            if (
                not 2001 <= day.year <= 2099
                or not 0 <= units <= 100000
                or not prices[0]
                or not region.isascii()
                or not region.isalpha()
                or len(region) > 28
                or None in r
            ):
                raise ValueError
            region = region.title()
        except (TypeError, ValueError, AttributeError, decimal.DecimalException):
            invalid += 1
            continue
        if (day, region) in seen:
            duplicates += 1
            continue
        seen.add((day, region))
        rows.append((day, region, units, *prices))
    if not rows:
        raise ValueError("No usable rows. Check the sample for required formats.")
    rows.sort()
    regions = sorted(set(r[1] for r in rows))
    if len(regions) > 30:
        raise ValueError("Maximum 30 regions.")
    expected = ((rows[-1][0] - rows[0][0]).days + 1) * len(regions)
    quality = dict(
        score=(1000 * len(rows) ** 2 // ((len(rows) + invalid + duplicates) * expected))
        / 10,
        invalid=invalid,
        duplicates=duplicates,
        missing=expected - len(rows),
        used=len(rows),
        regions=regions,
        start=str(rows[0][0]),
        end=str(rows[-1][0]),
    )
    return rows, quality


class Ledger:
    def __init__(self, text, path):
        self.rows, self.info = parse(text)
        self.index = {r: i for i, r in enumerate(self.info["regions"])}
        self.path = str(path)
        with duckdb.connect(self.path) as db:
            db.execute(
                "CREATE TABLE markets(id INTEGER PRIMARY KEY, region VARCHAR UNIQUE)"
            )
            db.executemany(
                "INSERT INTO markets VALUES (?,?)",
                [(i, r) for r, i in self.index.items()],
            )
            db.execute(
                "CREATE TABLE sales(day DATE, market INTEGER REFERENCES markets(id), units BIGINT, price BIGINT, unit_cost BIGINT, marketing BIGINT, overhead BIGINT, PRIMARY KEY(day,market))"
            )
            import pandas as pd

            frame = pd.DataFrame([(d, self.index[r], *v) for d, r, *v in self.rows])
            db.register("source_rows", frame)
            db.execute("insert into sales select * from source_rows")

    def reader(self):
        return duckdb.connect(
            self.path,
            read_only=True,
            config={
                "enable_external_access": "false",
                "threads": "2",
                "memory_limit": "256MB",
            },
        )
