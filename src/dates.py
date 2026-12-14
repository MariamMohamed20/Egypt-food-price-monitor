"""Date parsing with explicit formats, everything in UTC. (Owner: dates & transformation lead)"""
from __future__ import annotations

import pandas as pd


def parse_dates_utc(values: pd.Series, formats: list[str]) -> tuple[pd.Series, pd.Series]:
    """Try each explicit format on the still-unparsed values. Returns (UTC timestamps, format used).

    No format guessing: a value that matches no format stays NaT and the caller logs/rejects it.
    The sources carry no time zone, so a date is read as 00:00 UTC (documented in the README).
    """
    s = values.astype("string").str.strip()
    out = pd.Series(pd.NaT, index=s.index, dtype="datetime64[ns, UTC]")
    used = pd.Series("", index=s.index, dtype="string")
    for fmt in formats:
        todo = out.isna() & s.notna()
        if not todo.any():
            break
        parsed = pd.to_datetime(s[todo], format=fmt, errors="coerce", utc=True)
        hit = parsed.notna()
        out.loc[parsed.index[hit]] = parsed[hit]
        used.loc[parsed.index[hit]] = fmt
    return out, used


def month_start_utc(ts: pd.Series) -> pd.Series:
    """First instant of the month, in UTC."""
    return ts.dt.tz_convert("UTC").dt.tz_localize(None).dt.to_period("M").dt.to_timestamp().dt.tz_localize("UTC")
