"""Extra 2 - price-shock detector (feeds the dashboard).

A month is a SHOCK when its month-on-month change is unusual compared with that commodity's own recent history:

    change_t   = log(price_t / price_{t-1})            (needs two consecutive months)
    robust z_t = (change_t - median(previous 24 changes)) / (1.4826 x MAD(previous 24 changes))
    shock if |z| >= 3.5 and |change| >= 5%             (the 5% floor stops tiny moves in very flat series)
    severity HIGH if |change| >= 15%, else MEDIUM

Median and MAD ignore earlier shocks, so one big jump does not hide the next one. Only PAST months are used.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

WINDOW, MIN_PERIODS, Z_MIN, PCT_MIN, HIGH_PCT = 24, 12, 3.5, 5.0, 15.0


def detect_shocks(s: pd.Series, commodity: str = "") -> pd.DataFrame:
    """s: monthly Series with PeriodIndex (gaps = NaN)."""
    ch = np.log(s / s.shift(1))                       # NaN when either month is missing: no change is invented
    past = ch.shift(1)                                # the window never contains the month being judged
    med = past.rolling(WINDOW, min_periods=MIN_PERIODS).median()
    mad = past.rolling(WINDOW, min_periods=MIN_PERIODS).apply(lambda x: np.median(np.abs(x[~np.isnan(x)] - np.median(x[~np.isnan(x)]))), raw=True)
    scale = (1.4826 * mad).clip(lower=0.005)          # floor: a perfectly flat past must not give infinite z
    z = (ch - med) / scale
    pct = (np.exp(ch) - 1) * 100
    hit = (z.abs() >= Z_MIN) & (pct.abs() >= PCT_MIN)
    out = pd.DataFrame({"commodity": commodity, "month": s.index.astype(str), "price": s.values,
                        "change_pct": pct.values, "robust_z": z.values})[hit.values]
    out["direction"] = np.where(out["change_pct"] > 0, "rise", "fall")
    out["severity"] = np.where(out["change_pct"].abs() >= HIGH_PCT, "HIGH", "MEDIUM")
    return out.reset_index(drop=True)


def all_shocks(series: dict[str, pd.Series]) -> pd.DataFrame:
    parts = [detect_shocks(s, c) for c, s in series.items()]
    parts = [p for p in parts if len(p)]
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(
        columns=["commodity", "month", "price", "change_pct", "robust_z", "direction", "severity"])
