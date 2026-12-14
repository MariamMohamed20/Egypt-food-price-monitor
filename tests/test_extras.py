"""Tests for extras/ (forecast backtest, shock detector, dashboard). The pipeline does not use extras/."""
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from extras import build_dashboard as bd
from extras.forecast_backtest import MODELS, backtest, f_decision_tree, f_knn, f_naive, load_series
from extras.shocks import detect_shocks

ROOT = Path(__file__).resolve().parents[1]


def monthly(values, start="2018-01"):
    return pd.Series(values, index=pd.period_range(start, periods=len(values), freq="M"), dtype=float)


# ------------------------------------------------------------------ shocks
def test_planted_jump_is_flagged_and_flat_months_are_not():
    rng = np.random.default_rng(1)
    v = list(10 * np.exp(np.cumsum(rng.normal(0, .004, 60))))
    v[40:] = [x * 1.30 for x in v[40:]]                       # +30% in month index 40, then stays
    sh = detect_shocks(monthly(v), "x")
    assert str(monthly(v).index[40]) in set(sh["month"])
    row = sh[sh["month"] == str(monthly(v).index[40])].iloc[0]
    assert row["severity"] == "HIGH" and row["direction"] == "rise" and row["change_pct"] == pytest.approx(30, abs=3)
    assert len(sh) <= 3                                        # the other ~55 quiet months stay unflagged


def test_shock_flag_uses_only_the_past():
    """The verdict for month t must not change when later months are altered."""
    rng = np.random.default_rng(2)
    v = list(10 * np.exp(np.cumsum(rng.normal(0, .004, 60))))
    v[40:] = [x * 1.30 for x in v[40:]]
    a = detect_shocks(monthly(v), "x")
    w = v[:45] + [999.0] * 15                                  # rewrite the future after month 44
    b = detect_shocks(monthly(w), "x")
    early = lambda d: set(d[d["month"] <= str(monthly(v).index[44])]["month"])
    assert early(a) == early(b)


def test_a_gap_never_creates_a_fake_change():
    v = list(np.full(40, 10.0)); v[20] = np.nan; v[21] = 25.0  # price after a gap is NOT compared with before the gap
    sh = detect_shocks(monthly(v), "x")
    assert str(monthly(v).index[21]) not in set(sh["month"])


# ------------------------------------------------------------------ forecast models and backtest
def test_models_on_hand_made_history():
    h = monthly(np.arange(1, 25, dtype=float))                 # 1,2,...,24 : a perfect upward trend
    assert f_naive(h, 1) == 24
    assert np.isfinite(f_knn(h, 1))
    assert np.isfinite(f_decision_tree(h, 1))
    assert set(MODELS) == {"naive", "knn_regression", "decision_tree_regression"}


def test_naive_refuses_a_stale_value():
    h = monthly([5.0] * 20 + [np.nan] * 5)
    assert np.isnan(f_naive(h, 1))


def test_backtest_compares_the_three_selected_models():
    trend = monthly(np.arange(1, 90, dtype=float))
    res = backtest({"trend": trend}, horizons=(1,))
    assert set(res["model"]) == {"naive", "knn_regression", "decision_tree_regression"}
    assert res.groupby("model")["n_forecasts"].first().nunique() == 1


def test_backtest_scores_every_model_on_the_same_origins_and_ignores_the_future():
    rng = np.random.default_rng(3)
    s = monthly(20 + np.cumsum(rng.normal(0, .3, 80)))
    r1 = backtest({"a": s}, horizons=(1,))
    assert r1.groupby("model")["n_forecasts"].first().nunique() == 1
    s2 = s.copy(); s2.iloc[-10:] = 1000.0                                            # rewrite only the final 10 months
    r2 = backtest({"a": s2}, horizons=(1,))
    d1, d2 = r1.attrs["detail"], r2.attrs["detail"]
    cutoff = str(s.index[-12])
    key = lambda d: d[d["origin"] <= cutoff].sort_values(["model", "origin"])[["model", "origin", "forecast"]].reset_index(drop=True)
    pd.testing.assert_frame_equal(key(d1), key(d2))                                  # early forecasts unchanged


# ------------------------------------------------------------------ dashboard
def test_real_price_equals_nominal_in_the_base_year_and_usd_divides_by_fx():
    anchors = {"cpi": {2020: 1.0, 2021: 1.2, 2022: 1.5}, "fx": {2020: 10.0, 2021: 20.0, 2022: 20.0}}
    s = pd.Series([100.0, 100.0], index=pd.PeriodIndex(["2022-07", "2020-07"], freq="M"))
    real, usd, base = bd.real_and_usd(s, anchors)
    assert base == 2022 and real[0] == pytest.approx(100.0)          # mid-year of the base year: no change
    # 2020 pounds were worth about 1.5x 2022 pounds. Not exactly: the yearly index sits at mid-year and July's own
    # midpoint is a little later, so the value is interpolated a hair toward 2021.
    expected = 100 * bd._interp(pd.Period("2022-07", freq="M"), anchors["cpi"]) / bd._interp(pd.Period("2020-07", freq="M"), anchors["cpi"])
    assert real[1] == pytest.approx(expected, abs=0.01) and 145 < real[1] < 150
    fx_2020_07 = bd._interp(pd.Period("2020-07", freq="M"), anchors["fx"])
    assert usd[0] == pytest.approx(5.0, abs=1e-3)                    # 100 EGP / 20 EGP per USD
    assert usd[1] == pytest.approx(100 / fx_2020_07, abs=1e-3) and 9 < usd[1] < 10


def test_dashboard_payload_and_html_are_complete_and_offline():
    payload = bd.build_payload()
    n = len(payload["months"])
    assert len(payload["series"]) == len(load_series()) >= 5
    for s in payload["series"].values():
        assert len(s["nominal"]) == len(s["real"]) == len(s["usd"]) == n
    html = bd.build().read_text(encoding="utf-8")
    assert "__DATA__" not in html
    assert not re.search(r'(src|href)=["\']https?://', html)                      # no external files: opens offline
    blob = re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S).group(1)
    assert json.loads(blob.replace("<\\/", "</"))["meta"]["rows"] == len(pd.read_csv(ROOT / "data/final/egypt_food_prices_monthly.csv"))
