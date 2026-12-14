"""Extra 3 - build the offline price early-warning dashboard (one self-contained HTML file).

    python -m extras.build_dashboard      ->  extras/dashboard/food_price_dashboard.html

Reads only data/final/egypt_food_prices_monthly.csv (via extras.forecast_backtest / extras.shocks) and embeds
everything as JSON, so the page opens by double-click: no server, no internet, no libraries.

Real (inflation-adjusted) and USD prices are APPROXIMATE: the World Bank gives yearly values, which are placed
at mid-year and interpolated linearly between years (held flat after the last published year).
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from .forecast_backtest import FINAL, OUT, backtest, load_series, next_month_forecasts
from .shocks import all_shocks

HERE = Path(__file__).resolve().parent
HTML_OUT = HERE / "dashboard" / "food_price_dashboard.html"


def yearly_anchors(final: pd.DataFrame) -> dict:
    """CPI level (first year = 1.0) and FX per year, only for years where the World Bank published a value."""
    y = final.groupby("year").agg(inf=("inflation_pct", "first"), fx=("fx_egp_per_usd", "first")).sort_index()
    cpi, level = {}, 1.0
    for i, (yr, r) in enumerate(y.iterrows()):
        if i == 0:
            cpi[int(yr)] = 1.0
        elif pd.notna(r["inf"]):
            level *= 1 + r["inf"] / 100
            cpi[int(yr)] = level
    fx = {int(yr): float(r["fx"]) for yr, r in y.iterrows() if pd.notna(r["fx"])}
    return {"cpi": cpi, "fx": fx}


def _interp(period: pd.Period, anchors: dict[int, float]) -> float:
    xs = np.array(sorted(anchors)) + 0.5                      # a yearly value sits at mid-year
    t = period.year + (period.month - 1) / 12 + 1 / 24
    return float(np.interp(t, xs, [anchors[int(x - 0.5)] for x in xs]))


def real_and_usd(s: pd.Series, anchors: dict) -> tuple[list, list, int]:
    base_year = max(anchors["cpi"])
    base_level = _interp(pd.Period(f"{base_year}-07", freq="M"), anchors["cpi"])
    real, usd = [], []
    for per, v in s.items():
        if pd.isna(v):
            real.append(None); usd.append(None); continue
        real.append(round(float(v) * base_level / _interp(per, anchors["cpi"]), 3))
        usd.append(round(float(v) / _interp(per, anchors["fx"]), 4))
    return real, usd, base_year


def build_payload() -> dict:
    final = pd.read_csv(FINAL)
    series = load_series(FINAL)
    months = sorted({str(p) for s in series.values() for p in s.index})
    anchors = yearly_anchors(final)
    res = backtest(series)
    fc = next_month_forecasts(series, res)
    sh = all_shocks(series)
    out_series, base_year = {}, None
    for com, s in series.items():
        s = s.reindex(pd.period_range(months[0], months[-1], freq="M"))
        real, usd, base_year = real_and_usd(s, anchors)
        unit = final.loc[final["commodity"] == com, "unit"].iloc[0]
        out_series[com] = {"nominal": [None if pd.isna(v) else round(float(v), 3) for v in s.values],
                           "real": real, "usd": usd, "unit": str(unit)}
    return {
        "months": [str(p) for p in pd.period_range(months[0], months[-1], freq="M")],
        "series": out_series,
        "shocks": json.loads(sh.round(2).to_json(orient="records")),
        "backtest": json.loads(res.round(3).to_json(orient="records")),
        "forecast": json.loads(fc.to_json(orient="records")),
        "meta": {"base_year": int(base_year), "last_cpi_year": max(anchors["cpi"]), "last_fx_year": max(anchors["fx"]),
                 "source_file": "data/final/egypt_food_prices_monthly.csv", "rows": int(len(final))},
    }


def build() -> Path:
    payload = build_payload()
    data = json.dumps(payload, separators=(",", ":")).replace("</", "<\\/")
    html = (HERE / "dashboard" / "template.html").read_text(encoding="utf-8").replace("__DATA__", data)
    HTML_OUT.write_text(html, encoding="utf-8")
    OUT.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(payload["shocks"]).to_csv(OUT / "price_shocks.csv", index=False)
    return HTML_OUT


if __name__ == "__main__":
    print("written:", build())
