"""Stage 5 - Transformation: months, median price table, year-over-year change. (Owner: dates & transformation lead)"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .utils import add_change, log

KEYS = ["market", "commodity", "price_type"]


def monthly_market_table(clean: pd.DataFrame, cfg: dict, changes: list) -> pd.DataFrame:
    """One row per month x market x commodity x price_type. Retail and wholesale stay in separate rows.

    Rows flagged extreme are kept in the cleaned file but, by default, left OUT of the monthly aggregate
    (config cleaning.exclude_extreme_from_aggregate) - one wrong price must not move the published price.
    """
    agg = cfg["transform"]["aggregate"]
    excl = cfg["cleaning"].get("exclude_extreme_from_aggregate", True)
    used = clean[~clean["is_extreme"]] if excl else clean
    out = (used.groupby(["month"] + KEYS, as_index=False)
           .agg(price=("price_std", agg), price_median=("price_std", "median"), price_mean=("price_std", "mean"),
                n_obs=("price_std", "size"), unit=("target_unit", "first"),
                currency=("currency", "first"), n_series=("series", "nunique"),
                source_series=("source_series", lambda s: "; ".join(sorted(set(s.dropna().astype(str)))))))
    flagged = clean.groupby(["month"] + KEYS, as_index=False).agg(n_extreme=("is_extreme", "sum"))
    out = out.merge(flagged, on=["month"] + KEYS, how="left", validate="1:1")
    out["n_extreme"] = out["n_extreme"].astype(int)
    add_change(changes, "transform", "price", f"aggregate to month x market x commodity x price_type with the {agg}"
               + ("; flagged extreme rows excluded from the aggregate" if excl else ""),
               len(used), f"{len(used)} price rows", f"{len(out)} monthly rows")
    return add_yoy(out, KEYS)


def add_yoy(df: pd.DataFrame, keys: list[str], price_col: str = "price") -> pd.DataFrame:
    """Year-over-year % change = price / price 12 calendar months earlier - 1.

    Each series is first re-indexed to a COMPLETE monthly calendar. Without this, shift(12) would shift by
    12 ROWS - and after a missing month that is the wrong month. Missing months stay NaN (never filled).
    """
    if df.empty:
        out = df.copy()
        out["yoy_pct"] = pd.Series(dtype="float64")
        return out
    parts = []
    for _, g in df.groupby(keys, sort=False):
        s = g.set_index("month")[price_col]
        s.index = pd.DatetimeIndex(s.index)
        if s.index.empty:
            continue
        full = s.reindex(pd.date_range(s.index.min(), s.index.max(), freq="MS", tz="UTC"))
        yoy = (full / full.shift(12) - 1) * 100
        g = g.copy()
        g["yoy_pct"] = yoy.reindex(pd.DatetimeIndex(g["month"])).to_numpy()
        parts.append(g)
    res = pd.concat(parts).sort_values(["month"] + keys).reset_index(drop=True) if parts else df.copy()
    if "yoy_pct" not in res.columns:
        res["yoy_pct"] = np.nan
    log.info("yoy computed: %d of %d rows have a value", res["yoy_pct"].notna().sum(), len(res))
    return res


def month_commodity_table(monthly: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """The classic table asked for in the project: month x commodity (median over markets), per price type."""
    agg = cfg["transform"]["aggregate"]
    t = monthly.groupby(["month", "commodity", "price_type"], as_index=False).agg(
        price=("price", agg), markets=("market", "nunique"),
        n_obs=("n_obs", "sum"), n_series=("n_series", "sum"))
    t = add_yoy(t, ["commodity", "price_type"])
    return t


def wide_month_commodity(t: pd.DataFrame) -> pd.DataFrame:
    """month x (commodity, price type) wide table; missing months are real gaps (NaN), not filled."""
    if t.empty:
        return pd.DataFrame()
    w = t.pivot_table(index="month", columns=["commodity", "price_type"], values="price", aggfunc="first")
    full = pd.date_range(w.index.min(), w.index.max(), freq="MS", tz="UTC")
    return w.reindex(full)
