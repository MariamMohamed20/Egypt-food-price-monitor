"""Extra 1 - forecast one and three months ahead, and TEST which simple model is actually best.

Reads only the published dataset (data/final/egypt_food_prices_monthly.csv). Nothing in src/ uses this file.

Three beginner-friendly models (a forecast made at month t may use data up to t only):
  naive                       next value = last observed value (only if it is at most 3 months old)
  knn_regression              predicts from the five most similar recent 3-month price patterns
  decision_tree_regression    learns simple rules from the previous three monthly prices

Rolling-origin backtest: start with 36 months of history, forecast h months ahead, move the origin one
month, repeat. Every model is scored on exactly the same origins, so the comparison is fair.

    python -m extras.forecast_backtest
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.neighbors import KNeighborsRegressor
from sklearn.tree import DecisionTreeRegressor

ROOT = Path(__file__).resolve().parents[1]
FINAL = ROOT / "data" / "final" / "egypt_food_prices_monthly.csv"
OUT = ROOT / "extras" / "output"
MIN_TRAIN = 36
HORIZONS = (1, 3)
MAX_STALE = 3          # the naive model refuses to carry a value older than this many months


def load_series(path: Path = FINAL) -> dict[str, pd.Series]:
    """One monthly Series (PeriodIndex, gaps = NaN) per commodity, retail prices only."""
    df = pd.read_csv(path)
    df = df[df["price_type"] == "retail"].copy()
    df["period"] = pd.PeriodIndex(df["month"].str[:7], freq="M")
    out = {}
    for com, g in df.groupby("commodity"):
        s = g.groupby("period")["price"].first().sort_index()
        out[com] = s.reindex(pd.period_range(s.index.min(), s.index.max(), freq="M"))
    return out


def _last_value(hist: pd.Series) -> float:
    tail = hist.iloc[-(MAX_STALE + 1):]
    v = tail.dropna()
    return float(v.iloc[-1]) if len(v) else np.nan


def f_naive(hist: pd.Series, h: int) -> float:
    return _last_value(hist)


def _lagged_training_data(hist: pd.Series, n_lags: int = 3) -> tuple[np.ndarray, np.ndarray]:
    """Create supervised examples: previous n_lags consecutive prices -> next price."""
    values = hist.to_numpy(dtype=float)
    x_rows, y_rows = [], []
    for i in range(n_lags, len(values)):
        window = values[i - n_lags:i + 1]
        if np.isfinite(window).all():
            x_rows.append(window[:-1][::-1])  # newest lag first
            y_rows.append(window[-1])
    return np.asarray(x_rows, dtype=float), np.asarray(y_rows, dtype=float)


def _ml_forecast(hist: pd.Series, h: int, estimator) -> float:
    """Fit on past 3-month patterns and recursively forecast h months ahead."""
    observed = hist.dropna()
    if len(observed) < 8 or hist.index[-1].ordinal - observed.index[-1].ordinal > MAX_STALE:
        return np.nan

    x_train, y_train = _lagged_training_data(hist.loc[:observed.index[-1]])
    if len(x_train) < 3:
        return np.nan

    # The three most recent observed months must be consecutive; never bridge a missing month.
    last_period = observed.index[-1]
    recent_periods = pd.period_range(end=last_period, periods=3, freq="M")
    recent = hist.reindex(recent_periods).to_numpy(dtype=float)
    if not np.isfinite(recent).all():
        return np.nan

    try:
        estimator.fit(x_train, y_train)
        lags = recent[::-1].astype(float).tolist()  # newest first
        steps = int(hist.index[-1].ordinal - last_period.ordinal + h)
        prediction = np.nan
        for _ in range(steps):
            prediction = float(estimator.predict(np.asarray([lags], dtype=float))[0])
            if not np.isfinite(prediction):
                return np.nan
            lags = [prediction, *lags[:2]]
        return float(prediction)
    except (ValueError, FloatingPointError):
        return np.nan


def f_knn(hist: pd.Series, h: int) -> float:
    """KNN Regression: use the five closest historical 3-month price patterns."""
    return _ml_forecast(hist, h, KNeighborsRegressor(n_neighbors=5, weights="distance"))


def f_decision_tree(hist: pd.Series, h: int) -> float:
    """Decision Tree Regression: learn simple rules from the previous three prices."""
    return _ml_forecast(hist, h, DecisionTreeRegressor(max_depth=4, min_samples_leaf=2, random_state=42))


MODELS = {"naive": f_naive, "knn_regression": f_knn, "decision_tree_regression": f_decision_tree}


def backtest(series: dict[str, pd.Series], horizons=HORIZONS, min_train: int = MIN_TRAIN) -> pd.DataFrame:
    """Rolling-origin backtest. Returns one row per commodity x horizon x model."""
    rows, errs = [], []
    for com, s in series.items():
        for h in horizons:
            recs = []
            for o in range(min_train - 1, len(s) - h):          # o = origin position; history = s[: o + 1]
                actual = s.iloc[o + h]
                if pd.isna(actual):
                    continue
                hist = s.iloc[: o + 1]                           # NEVER includes anything after the origin
                preds = {m: fn(hist, h) for m, fn in MODELS.items()}
                if any(np.isnan(v) for v in preds.values()):     # same origins for every model
                    continue
                recs.append({"origin": str(s.index[o]), "actual": float(actual), **preds})
            if not recs:
                continue
            r = pd.DataFrame(recs)
            for m in MODELS:
                e = r[m] - r["actual"]
                rows.append({"commodity": com, "horizon_months": h, "model": m, "n_forecasts": len(r),
                             "mae_egp": float(e.abs().mean()), "mape_pct": float((e.abs() / r["actual"]).mean() * 100),
                             "bias_egp": float(e.mean())})
                errs.append(r.assign(commodity=com, horizon_months=h, model=m, forecast=r[m])[
                    ["commodity", "horizon_months", "model", "origin", "actual", "forecast"]])
    res = pd.DataFrame(rows)
    naive = res[res["model"] == "naive"].set_index(["commodity", "horizon_months"])["mae_egp"]
    res["skill_vs_naive_pct"] = [round((1 - r.mae_egp / naive[(r.commodity, r.horizon_months)]) * 100, 1)
                                 for r in res.itertuples()]
    res.attrs["detail"] = pd.concat(errs, ignore_index=True) if errs else pd.DataFrame()
    return res


def next_month_forecasts(series: dict[str, pd.Series], results: pd.DataFrame) -> pd.DataFrame:
    """For each commodity: use the model that WON the 1-month backtest, at the last month with data."""
    rows = []
    for com, s in series.items():
        r = results[(results["commodity"] == com) & (results["horizon_months"] == 1)]
        if r.empty:
            continue
        best = r.sort_values("mae_egp").iloc[0]
        last_obs = s.dropna().index[-1]
        hist = s.loc[:last_obs]
        value = MODELS[best["model"]](hist, 1)
        rows.append({"commodity": com, "last_data_month": str(last_obs), "target_month": str(last_obs + 1),
                     "model": best["model"], "forecast_egp": round(float(value), 2),
                     "backtest_mape_pct": round(float(best["mape_pct"]), 2), "backtest_n": int(best["n_forecasts"])})
    return pd.DataFrame(rows)


def make_figure(results: pd.DataFrame, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.4), sharey=False)
    for ax, h in zip(axes, HORIZONS):
        t = results[results["horizon_months"] == h].pivot(index="commodity", columns="model", values="mape_pct")
        t = t.sort_values("naive")
        t.plot.bar(ax=ax, width=.8)
        ax.set_ylim(0, t.to_numpy().max() * 1.3)                 # head-room so the legend never hides a bar
        ax.legend(title="model", ncol=3, loc="upper left", fontsize=8)
        ax.set(title=f"{h}-month-ahead forecast error (lower is better)", xlabel="Commodity", ylabel="Mean absolute % error")
        ax.tick_params(axis="x", rotation=20)
        ax.grid(axis="y", alpha=.3)
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def run() -> pd.DataFrame:
    OUT.mkdir(parents=True, exist_ok=True)
    series = load_series()
    res = backtest(series)
    res.round(3).to_csv(OUT / "backtest_results.csv", index=False)
    res.attrs["detail"].round(3).to_csv(OUT / "backtest_forecasts_detail.csv", index=False)
    fc = next_month_forecasts(series, res)
    fc.to_csv(OUT / "forecast_next_month.csv", index=False)
    make_figure(res, OUT / "fig_backtest_error_by_model.png")
    return res


if __name__ == "__main__":
    r = run()
    pd.set_option("display.width", 200)
    print(r.round(2).to_string(index=False))
    print(pd.read_csv(OUT / "forecast_next_month.csv").to_string(index=False))
