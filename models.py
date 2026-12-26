"""Demand modeling with time-block selection, calibration, and final evaluation."""

import math
import numpy as np
from sklearn.ensemble import (
    ExtraTreesRegressor,
    RandomForestRegressor,
    GradientBoostingRegressor,
)
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score


def train(ledger):
    import shap

    rows = ledger.rows
    days = sorted({r[0] for r in rows})
    if len(days) < 80 or len(rows) < 160:
        raise ValueError("Modeling needs at least 80 dates and 160 rows.")
    names = [
        "Unit price",
        "Marketing",
        "Weekend",
        "Season sine",
        "Season cosine",
        "Elapsed days",
    ] + list(ledger.index)

    def features(d, r, p, a):
        angle = 2 * math.pi * d.timetuple().tm_yday / 365.25
        return [
            p / 100,
            a / 100,
            int(d.weekday() >= 5),
            math.sin(angle),
            math.cos(angle),
            (d - days[0]).days,
            *[int(r == k) for k in ledger.index],
        ]

    x = np.array([features(d, r, p, a) for d, r, u, p, c, a, h in rows])
    y = np.array([u for d, r, u, p, c, a, h in rows])
    limits = [
        next(i for i, r in enumerate(rows) if r[0] >= days[int(len(days) * fraction)])
        for fraction in [0.55, 0.70, 0.85]
    ]
    a, b, c = limits
    candidates = {
        "Random forest": RandomForestRegressor(
            n_estimators=45, max_depth=10, min_samples_leaf=4, random_state=31, n_jobs=1
        ),
        "Extra trees": ExtraTreesRegressor(
            n_estimators=55, max_depth=11, min_samples_leaf=3, random_state=31, n_jobs=1
        ),
        "Gradient boosting": GradientBoostingRegressor(
            n_estimators=80, max_depth=3, loss="squared_error", random_state=31
        ),
    }
    scores = []
    for label, m in candidates.items():
        m.fit(x[:a], y[:a])
        v = m.predict(x[a:b])
        scores.append(
            dict(
                name=label,
                mae=float(mean_absolute_error(y[a:b], v)),
                rmse=float(math.sqrt(mean_squared_error(y[a:b], v))),
            )
        )
    scores.sort(key=lambda z: z["mae"])
    winner = scores[0]["name"]
    estimator = candidates[winner].fit(x[:b], y[:b])
    errors = np.sort(np.abs(y[b:c] - estimator.predict(x[b:c])))
    radius = float(
        errors[min(len(errors) - 1, math.ceil(0.90 * (len(errors) + 1)) - 1)]
    )
    pred = estimator.predict(x[c:])
    sample = x[c:][:: max(1, len(pred) // 150)][:150]
    explainer = shap.TreeExplainer(estimator)
    contributions = explainer.shap_values(sample)
    if not np.allclose(
        contributions.sum(axis=1) + explainer.expected_value,
        estimator.predict(sample),
        atol=1e-4,
    ):
        raise ValueError("SHAP reconstruction failed.")
    ranking = sorted(
        zip(names, np.abs(contributions).mean(axis=0).tolist()), key=lambda z: -z[1]
    )
    report = dict(
        winner=winner,
        scores=scores,
        importance=ranking,
        explained=len(sample),
        size=[a, b - a, c - b, len(rows) - c],
        test=dict(
            mae=float(mean_absolute_error(y[c:], pred)),
            r2=float(r2_score(y[c:], pred)) if len(pred) > 1 else None,
            baseline=float(
                mean_absolute_error(y[c:], np.full(len(pred), y[:b].mean()))
            ),
            coverage=float((np.abs(y[c:] - pred) <= radius).mean()),
        ),
    )

    def scenario(region, marketing, price, metric):
        if (
            region not in ledger.index
            or metric not in ("gross profit", "net profit")
            or not (-80 <= marketing <= 200 and -60 <= price <= 100)
        ):
            raise ValueError("Invalid scenario settings.")
        indices = [i for i in range(b) if rows[i][1] == region]
        if len(indices) < 12:
            raise ValueError("This region needs more training history.")
        # Use an actual training context. Only the two controllable inputs change.
        idx = indices[-1]
        ref = x[idx].copy()
        alt = ref.copy()
        alt[:2] *= np.array([1 + price / 100, 1 + marketing / 100])
        bounds = np.array([x[indices, :2].min(axis=0), x[indices, :2].max(axis=0)]).T
        warnings = []
        for i, (lo, hi) in enumerate(bounds):
            if not lo <= alt[i] <= hi:
                warnings.append(
                    f"{names[i]} is outside the observed regional range ₹{lo:,.2f}–₹{hi:,.2f}."
                )
        sd = np.maximum(np.std(x[indices, :2], axis=0), 0.01)
        if min(np.linalg.norm((x[indices, :2] - alt[:2]) / sd, axis=1)) > 1:
            warnings.append(
                "Few comparable price and spend combinations. Treat this estimate as exploratory."
            )
        base, estimate = map(float, estimator.predict([ref, alt]))
        day, r, actual, p, cost, a, overhead = rows[idx]

        def profit(row, units):
            return round(
                (row[0] - cost / 100) * max(0, units)
                - (row[1] + overhead / 100 if metric == "net profit" else 0),
                2,
            )

        return dict(
            region=region,
            metric=metric,
            day=str(day),
            baseline=profit(ref, base),
            estimate=profit(alt, estimate),
            band=sorted(
                [profit(alt, estimate - radius), profit(alt, estimate + radius)]
            ),
            original=ref[:2].tolist(),
            adjusted=alt[:2].tolist(),
            units=estimate,
            warnings=warnings,
        )

    return report, scenario
