"""Stage 3/4 - Cleaning + text split. (Owner: cleaning lead; series split by the text lead)

Input : standardized FAO frame (long, strings).
Output: clean price rows + rejected rows (each with a reason), a change log, and the
project-specific series-name and unit-conversion tables.

Every raw observation ends in exactly one place: clean OR rejected (reconciliation).
"""
from __future__ import annotations

import difflib

import numpy as np
import pandas as pd

from .dates import month_start_utc, parse_dates_utc
from .text_features import commodity_of, normalize_place, parse_series, unit_factor
from .utils import add_change, log


def _ambiguous_mdy_dmy(values: pd.Series, formats: list[str]) -> int:
    """How many values match BOTH %m/%d/%Y and %d/%m/%Y but mean different dates."""
    if "%m/%d/%Y" not in formats or "%d/%m/%Y" not in formats:
        return 0
    s = values.astype("string").str.strip()
    a = pd.to_datetime(s, format="%m/%d/%Y", errors="coerce", utc=True)
    b = pd.to_datetime(s, format="%d/%m/%Y", errors="coerce", utc=True)
    return int((a.notna() & b.notna() & (a != b)).sum())


def clean_prices(std: pd.DataFrame, cfg: dict, changes: list) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Returns (clean, rejected, series_table, unit_table)."""
    df = std.copy().reset_index(drop=True)
    if "source_row" not in df.columns:
        df["source_row"] = np.arange(1, len(df) + 1)
    if "source_series" not in df.columns:
        df["source_series"] = df["series"]
    if "source_commodity" not in df.columns:
        df["source_commodity"] = df["commodity"]
    df["obs_row"] = np.arange(1, len(df) + 1)
    df["price_raw"] = pd.to_numeric(df["price"].astype("string").str.replace(",", "", regex=False), errors="coerce")
    df["rejected_reason"] = ""

    def reject(mask, reason):
        mask = mask & (df["rejected_reason"] == "")
        df.loc[mask, "rejected_reason"] = reason
        return int(mask.sum())

    # 1) exact duplicates (same series, date, unit, published price) ------------------------
    dup = df.duplicated(["series", "date", "unit", "price"], keep="first")
    n = reject(dup, "exact duplicate row")
    add_change(changes, "dedup", "all", "drop exact duplicates of (series, date, unit, price); keep first", n)

    # 2) dates -> UTC, explicit formats -----------------------------------------------------
    # config order matters: the FAO Egypt export writes MM/DD/YYYY (10/01/2026 = 1 Oct 2026),
    # verified against the strictly descending monthly sequence in the raw file.
    ts, used = parse_dates_utc(df["date"], cfg["fao"]["date_formats"])
    df["date_utc"], df["date_format"] = ts, used
    bad = ts.isna()
    n = reject(bad, "invalid or unrecognised date")
    ex = df.loc[bad, "date"].dropna().head(1)
    add_change(changes, "dates", "date", "explicit formats only, convert to UTC; no match -> rejected", n,
               ex.iloc[0] if len(ex) else "", "NaT")
    n_amb = _ambiguous_mdy_dmy(df["date"], cfg["fao"]["date_formats"])
    primary = next((f for f in cfg["fao"]["date_formats"] if f in ("%m/%d/%Y", "%d/%m/%Y")),
                   cfg["fao"]["date_formats"][0])
    example = df.loc[df["date"] == "10/01/2026", "date_utc"].head(1)
    add_change(changes, "dates", "date",
               "ambiguity check: values that read as a DIFFERENT valid date under MM/DD and DD/MM (so 01/01/YYYY is not counted) "
               f"are resolved by the configured order ({primary} comes first); the FAO export is month-first", n_amb,
               "10/01/2026", f"{example.iloc[0]}" if len(example) else "")
    if n_amb:
        log.info("dates: %d values read differently as MM/DD/YYYY and DD/MM/YYYY; resolved by the configured primary format %s "
                 "(month-first is proven by the descending monthly sequence and the FAO coverage 'Jan-15 - Oct-26')",
                 n_amb, primary)
    fmt_counts = df.loc[df["date_utc"].notna()].groupby("date_format").size().to_dict()
    log.info("dates: parsed with formats %s", {str(k): int(v) for k, v in fmt_counts.items()})

    df["month"] = pd.Series(pd.NaT, index=df.index, dtype="datetime64[ns, UTC]")
    has_ts = ts.notna()
    df.loc[has_ts, "month"] = month_start_utc(ts[has_ts])

    # 3) window ----------------------------------------------------------------------------
    start = pd.Timestamp(cfg["window"]["start"] + "-01", tz="UTC")
    end = pd.Timestamp(cfg["window"]["end"] + "-01", tz="UTC")
    n = reject(df["month"].notna() & ((df["month"] < start) | (df["month"] > end)),
               "outside configured window")
    add_change(changes, "window", "month", f"keep {cfg['window']['start']} .. {cfg['window']['end']}", n)

    # 4) text: split series name -> market / commodity / price type ------------------------
    kw = cfg["commodities"]
    nat = cfg["cleaning"]["national_names"]
    uniq = df["series"].dropna().unique()
    parsed = {s: parse_series(s, kw, nat) for s in uniq}
    for col in ("market", "commodity", "price_type"):
        df[col + "_parsed"] = df["series"].map(lambda s, c=col: parsed.get(s, {}).get(c))
    # when the series text cannot tell, fall back to the explicit column of the export (if any)
    for col in ("commodity", "price_type"):
        parsed_col = df[col + "_parsed"]
        explicit = df[col].astype("string").str.lower().str.strip()
        use_parsed = parsed_col.notna() & (parsed_col.astype("string") != "unknown")
        df[col + "_parsed"] = parsed_col.where(use_parsed, explicit)
    df["commodity"] = df["commodity_parsed"].map(lambda c: _canon(c, kw))
    df["price_type"] = df["price_type_parsed"].where(df["price_type_parsed"].isin(["retail", "wholesale"]))
    df["market"] = df["market_parsed"].where(df["market_parsed"].notna(), df["market"])

    n = reject(df["commodity"].isna(), "commodity not in scope (not wheat flour/wheat/rice/bread/sugar/oil)")
    n_mapped = int(df["commodity"].notna().sum())
    add_change(changes, "text", "commodity",
               "keyword match on the series name -> canonical commodity; Wheat and Wheat (flour) stay distinct; "
               "Rice (packaged) and Rice (unpackaged) stay two different products (rice packaged / rice unpackaged)",
               n_mapped, ", ".join(sorted(df["source_commodity"].dropna().astype(str).unique())),
               ", ".join(sorted(df["commodity"].dropna().unique())))
    n = reject(df["price_type"].isna(), "price type is neither retail nor wholesale")
    add_change(changes, "text", "price_type",
               "retail/wholesale taken from series name; retail and wholesale are never mixed",
               int(df["price_type"].notna().sum()),
               ", ".join(sorted(df.loc[df["price_type"].notna(), "series"].dropna().astype(str).unique()[:3])),
               ", ".join(sorted(df["price_type"].dropna().unique())))

    # 5) units -> one unit per commodity ---------------------------------------------------
    tgt = cfg["units"]["target"]
    dens = cfg["units"].get("oil_density_kg_per_litre")
    fac, why = [], []
    for c, u in zip(df["commodity"], df["unit"]):
        if c is None or (isinstance(c, float) and np.isnan(c)) or c not in tgt:
            fac.append(np.nan)
            why.append("n/a")
            continue
        # Density is ONLY supplied for oil. Other commodities cannot be silently
        # converted between mass and volume.
        f, r = unit_factor(u, tgt[c], dens if c == "oil" else None)
        fac.append(f)
        why.append(r)
    df["unit_factor"], df["unit_note"] = fac, why
    df["target_unit"] = df["commodity"].map(tgt)
    n = reject(df["unit_factor"].isna() & df["commodity"].notna(), "unit cannot be converted")
    add_change(changes, "units", "unit", "parse the published unit and compute one factor to the target unit", n,
               ", ".join(sorted(df["unit"].dropna().astype(str).unique())),
               ", ".join(sorted(df["target_unit"].dropna().unique())))

    # currency ------------------------------------------------------------------------------
    if df["currency"].notna().any():
        cur = df["currency"].astype("string").str.upper().str.strip()
        n2 = reject(cur.notna() & (cur != cfg["fao"]["target_currency"]),
                    f"currency is not {cfg['fao']['target_currency']}")
        add_change(changes, "currency", "currency", f"keep only {cfg['fao']['target_currency']}", n2)
    df["currency"] = df["currency"].astype("string").str.upper().str.strip()

    # 6) price validity ---------------------------------------------------------------------
    n = reject(df["price_raw"].isna(), "price missing or not a number")
    add_change(changes, "missing", "price",
               "POLICY: a missing price is never filled/interpolated; row rejected, month stays a gap", n)
    n = reject(df["price_raw"] <= 0, "price is zero or negative")
    add_change(changes, "validity", "price", "price must be > 0", n)

    # 7) convert to one unit per commodity (exactly once) ----------------------------------
    df["price_std"] = df["price_raw"] * df["unit_factor"]
    ok = df["rejected_reason"] == ""
    sample = df[ok].head(1)
    add_change(changes, "units", "price",
               "multiply by unit_factor exactly once so each commodity has ONE unit (kg; oil litre)",
               int(ok.sum()),
               f"{sample['price_raw'].iloc[0]} per {sample['unit'].iloc[0]}" if len(sample) else "",
               f"{sample['price_std'].iloc[0]:.3f} per {sample['target_unit'].iloc[0]}" if len(sample) else "")

    # 8) flag extreme prices (flag, do not delete) ------------------------------------------
    df["is_extreme"] = False
    cl = df[ok].copy()
    w = int(cfg["cleaning"]["extreme_window_months"])
    ratio = float(cfg["cleaning"]["extreme_ratio"])
    cl = cl.sort_values(["series", "unit", "date_utc"])
    roll = cl.groupby(["series", "unit"])["price_std"].transform(
        lambda s: s.rolling(w, center=True, min_periods=5).median())
    ext = (cl["price_std"] / roll > ratio) | (cl["price_std"] / roll < 1 / ratio)
    df.loc[cl.index[ext.fillna(False)], "is_extreme"] = True
    add_change(changes, "outliers", "price_std",
               f"FLAG (not delete) if >{ratio}x or <1/{ratio}x the {w}-month rolling median of its own series",
               int(df["is_extreme"].sum()))

    rejected = df[df["rejected_reason"] != ""].copy()
    clean = df[df["rejected_reason"] == ""].drop(columns=["rejected_reason"]).copy()

    # side tables (project-specific deliverables) ------------------------------------------
    tmp = df.copy()
    tmp["is_clean"] = tmp["rejected_reason"] == ""
    series_table = (tmp.groupby("series", as_index=False)
                    .agg(source_series=("source_series", "first"),
                         source_commodity=("source_commodity", "first"),
                         market=("market", "first"), commodity=("commodity", "first"),
                         price_type=("price_type", "first"), unit=("unit", "first"),
                         target_unit=("target_unit", "first"),
                         rows=("series", "size"), clean_rows=("is_clean", "sum"),
                         rejected_rows=("is_clean", lambda s: int((~s).sum())),
                         date_min=("date_utc", "min"), date_max=("date_utc", "max")))
    unit_table = (tmp.dropna(subset=["commodity"]).groupby(["commodity", "unit", "target_unit"],
                                                           dropna=False, as_index=False)
                  .agg(unit_factor=("unit_factor", "first"), note=("unit_note", "first"),
                       rows=("unit", "size"), clean_rows=("is_clean", "sum"),
                       example_raw=("price_raw", "first"), example_std=("price_std", "first")))
    unit_table["density_applied"] = unit_table["note"].astype(str).str.contains("density", case=False, regex=False)
    log.info("price cleaning: raw=%d clean=%d rejected=%d", len(df), len(clean), len(rejected))
    return clean, rejected, series_table, unit_table


def _canon(c, kw):
    if c is None or (isinstance(c, float) and np.isnan(c)) or c is pd.NA:
        return None
    c = str(c).lower().strip()
    if c in kw:
        return c
    return commodity_of(c, kw)


# ------------------------------------------------------------- fuzzy place matching
def match_markets(markets: pd.Series, gov: pd.DataFrame, cfg: dict, changes: list) -> pd.DataFrame:
    """Map every market name to a governorate. Order: national -> manual list -> exact key -> fuzzy.
    Returns a review table with score and method for EVERY market (doubtful ones flagged)."""
    c = cfg["cleaning"]
    manual = {normalize_place(k): v for k, v in c["manual_market_to_governorate"].items()}
    gov_keys = dict(zip(gov["governorate_key"], gov["governorate"]))
    national_keys = {normalize_place(n) for n in c["national_names"]}
    rows = []
    for m in sorted(markets.dropna().unique()):
        key = normalize_place(m)
        if normalize_place(m) in national_keys or m == "National":
            rows.append((m, key, "national", None, 1.0, "national series", False))
            continue
        if key in manual:
            g = manual[key]
            gk = normalize_place(g)
            ok = gk in gov_keys
            rows.append((m, key, gov_keys.get(gk, g) if ok else None, None, 1.0, "manual list", not ok))
            continue
        if key in gov_keys:
            rows.append((m, key, gov_keys[key], key, 1.0, "exact after normalization", False))
            continue
        best, score = None, 0.0
        for gk in gov_keys:
            s = difflib.SequenceMatcher(None, key, gk).ratio()
            if s > score:
                best, score = gk, s
        if score >= c["fuzzy_accept"]:
            rows.append((m, key, gov_keys[best], best, round(score, 3), "fuzzy", score < c["fuzzy_review_below"]))
        else:
            rows.append((m, key, None, best, round(score, 3), "no match", True))
    rev = pd.DataFrame(rows, columns=["market", "market_key", "governorate", "best_candidate_key",
                                      "score", "method", "needs_review"])
    # an explicit decision per row: what the pipeline did, and what a human still has to confirm
    def _decision(r):
        if r["method"] == "no match":
            return "unmatched: no governorate reached the fuzzy threshold; add it to cleaning.manual_market_to_governorate if it is a real market"
        if r["needs_review"]:
            return "REVIEW BY HAND: accepted only provisionally; confirm or override in cleaning.manual_market_to_governorate"
        return {"national series": "accepted: national series, kept as 'national' (no fake governorate)",
                "manual list": "accepted: reviewed by hand in config",
                "exact after normalization": "accepted: exact match after normalizing Al-/El-/Governorate/accents"
                }.get(r["method"], "accepted: fuzzy score above the review threshold")
    rev["decision"] = rev.apply(_decision, axis=1)
    add_change(changes, "fuzzy", "market->governorate",
               f"normalize names (Al-/El-/Governorate), accept fuzzy >= {c['fuzzy_accept']}, "
               f"review < {c['fuzzy_review_below']}",
               int((rev["method"] == "fuzzy").sum()), "", "")
    return rev
