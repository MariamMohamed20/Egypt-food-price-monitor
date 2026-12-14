"""Readers for the three RAW sources. Raw files are only read, never modified.

Supports both FAO export shapes:
  * long  : one row per observation with Date / Price / Unit / Series columns
  * wide  : one row per month and one column per commodity, e.g.
            ``Egypt, RETAIL, National Average, Rice (packaged), EGP/Kg``

The real Egypt FPMA export is the wide shape.  Only files registered in
MANIFEST.csv are accepted, so an undated manual export or the small
series-metadata CSV can never be processed by mistake.
"""
from __future__ import annotations

import csv
import json
import re
from io import StringIO

import numpy as np
import pandas as pd

from .text_features import normalize_place, parse_series
from .utils import latest_registered, log, p, registered_files

_HEADER_WORDS = ("date", "month", "period", "price", "value", "unit", "commodity", "market", "series", "currency")
_UNIT_CURRENCY = re.compile(r"^(?P<currency>[A-Za-z]{3,4})\s*/\s*(?P<unit>.+)$")


# ------------------------------------------------------------------ FAO export
def _best_delim(line: str) -> str:
    return max([",", ";", "\t"], key=lambda d: len(next(csv.reader([line], delimiter=d))))


def find_header_row(lines: list[str]) -> int:
    """Find the actual column header in an FAO CSV export.

    Handles description rows above the header, a normal long header
    (Series, Date, Price, ...) and the wide export whose column names embed
    the series fields (``Egypt, RETAIL, National Average, Rice, EGP/Kg``).
    """
    for i, line in enumerate(lines[:100]):
        d = _best_delim(line)
        cells = [c.strip().lower() for c in next(csv.reader([line], delimiter=d))]
        non_empty = [c for c in cells if c]

        hits = sum(any(w == c or w in c.split() for w in _HEADER_WORDS) for c in non_empty)
        has_date_column = any(c in {"date", "month", "period"} for c in non_empty)
        has_price_series_columns = any(
            token in c for c in non_empty
            for token in ("price", "value", "egp", "usd", "/kg", "commodity")
        )
        if len(non_empty) >= 3 and (hits >= 3 or (has_date_column and has_price_series_columns)):
            return i

    log.warning("no header row detected - falling back to line 0")
    return 0


def read_fao_raw(path) -> tuple[pd.DataFrame, int]:
    """Read the FAO export as strings, skipping only the description rows."""
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    lines = text.splitlines()
    idx = find_header_row(lines)
    delim = _best_delim(lines[idx])
    df = pd.read_csv(StringIO("\n".join(lines[idx:])), sep=delim, dtype=str,
                     skip_blank_lines=True, keep_default_na=False)   # keep "n/a" text for reject reasons
    df.columns = [str(c).strip() for c in df.columns]
    empty_rows = df.apply(lambda r: all(str(v).strip() == "" for v in r), axis=1)
    if empty_rows.any():
        log.info("FAO file %s: dropped %d completely blank line(s)", path.name, int(empty_rows.sum()))
        df = df.loc[~empty_rows].reset_index(drop=True)
    log.info("FAO file %s: skipped %d description rows, %d data rows, columns=%s",
             path.name, idx, len(df), list(df.columns))
    return df, idx


def parse_wide_header(column: str, cfg: dict) -> dict | None:
    """Split a wide FAO column name into its series fields.

    ``Egypt, RETAIL, National Average, Rice (packaged), EGP/Kg`` ->
    market=National, commodity=Rice (packaged), price_type=retail,
    currency=EGP, unit=Kg.  Returns None when the column is not an
    observation column (metadata, ISO code, etc.).
    """
    parts = [x.strip() for x in str(column).split(",") if x.strip()]
    if len(parts) < 3:
        return None
    m = _UNIT_CURRENCY.match(parts[-1])
    if not m:
        return None
    currency, unit = m.group("currency").upper(), m.group("unit").strip()
    body_parts = parts[:-1]
    commodity = body_parts[-1]
    if commodity.lower() in ("retail", "wholesale"):       # no commodity field
        return None

    # The country is normally the first field; the parser keeps only market.
    body = ", ".join(body_parts[1:]) if len(body_parts) > 1 else body_parts[0]
    parsed = parse_series(body, cfg["commodities"], cfg["cleaning"]["national_names"])
    market = parsed["market"]
    price_type = parsed["price_type"]
    series = f"{market} - {commodity} - {price_type.title() if price_type != 'unknown' else 'Unknown'}"
    return {"market": market, "commodity": commodity, "price_type": price_type,
            "unit": unit, "currency": currency, "series": series, "source_series": str(column)}


def _standardize_long(df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Map a long-format export onto the standard column names."""
    lower = {c.lower().strip(): c for c in df.columns}
    out = pd.DataFrame(index=df.index)
    for std, aliases in cfg["fao"]["columns"].items():
        src = next((lower[a] for a in aliases if a in lower), None)
        out[std] = df[src] if src is not None else pd.NA
    out = out.replace(r"^\s*$", pd.NA, regex=True)

    built = (out["market"].fillna("").astype(str) + " - "
             + out["commodity"].fillna("").astype(str) + " - "
             + out["price_type"].fillna("").astype(str)).str.strip(" -")
    out["series"] = out["series"].where(out["series"].notna(), built)
    out["source_series"] = out["series"]
    out["source_commodity"] = out["commodity"]
    out["source_row"] = np.arange(1, len(out) + 1)
    out["source_column"] = "price"

    missing = [c for c in ("date", "price") if out[c].isna().all()]
    if missing:
        raise ValueError(f"FAO file has no column for {missing}. Headers found: {list(df.columns)}. "
                         "Add the real header names to config.yaml -> fao.columns")
    return out


def _standardize_wide(df: pd.DataFrame, cfg: dict, date_src: str) -> pd.DataFrame:
    """Melt a wide export (Date + one column per commodity) into tidy long rows."""
    parsed = {}
    for col in df.columns:
        if col == date_src:
            continue
        meta = parse_wide_header(col, cfg)
        if meta:
            parsed[col] = meta
    if not parsed:
        raise ValueError(
            "FAO file has neither a Price column nor wide commodity columns. "
            f"Headers found: {list(df.columns)}. If this is the series-metadata CSV, "
            "use the observation export instead (see config.yaml -> fao)."
        )

    records = []
    for pos, (_, row) in enumerate(df.iterrows()):
        for col, meta in parsed.items():
            records.append({
                "date": row[date_src], "price": row[col],
                "series": meta["series"], "market": meta["market"],
                "commodity": meta["commodity"], "price_type": meta["price_type"],
                "unit": meta["unit"], "currency": meta["currency"],
                "source_series": meta["source_series"],
                "source_commodity": meta["commodity"],
                "source_row": pos + 1, "source_column": col,
            })
    out = pd.DataFrame(records).replace(r"^\s*$", pd.NA, regex=True)
    log.info("FAO wide export: %d date rows x %d commodity columns -> %d long observations",
             len(df), len(parsed), len(out))
    return out


def standardize_fao(df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Return tidy long observations from either a long or a wide FAO export."""
    lower = {c.lower().strip(): c for c in df.columns}
    date_src = next((lower[a] for a in cfg["fao"]["columns"]["date"] if a in lower), None)
    price_src = next((lower[a] for a in cfg["fao"]["columns"]["price"] if a in lower), None)

    if date_src is None:
        raise ValueError(
            f"FAO file has no date column. Headers found: {list(df.columns)}. "
            "This usually means the series-metadata CSV was selected instead of the price observations."
        )
    if price_src is not None:
        return _standardize_long(df, cfg)
    return _standardize_wide(df, cfg, date_src)


# ------------------------------------------------------------------ World Bank
def read_worldbank_raw(cfg: dict) -> tuple[pd.DataFrame, dict]:
    """Read every registered page for every indicator; values are nested in payload[1]."""
    rows, info = [], {}
    for name, code in cfg["worldbank"]["indicators"].items():
        files = registered_files(cfg, cfg["raw_files"]["worldbank"].format(indicator=code))
        if not files:
            raise FileNotFoundError(f"no registered World Bank raw pages for {code}; run: python -m src.download")
        tag = max(f.stem.rsplit("_", 1)[-1] for f in files)       # newest download date only
        files = sorted(f for f in files if f.stem.endswith(tag))
        n_before = len(rows)
        seen, pages_expected = set(), None
        for f in files:
            payload = json.loads(f.read_text(encoding="utf-8"))
            if not isinstance(payload, list) or len(payload) < 2:
                raise RuntimeError(f"World Bank page is not a valid API response: {f.name}")
            meta = payload[0] or {}
            pages_expected = int(meta.get("pages", pages_expected or 1))
            for rec in payload[1] or []:
                indicator_id = (rec.get("indicator") or {}).get("id", code)
                country_id = (rec.get("country") or {}).get("id", "EG")
                if indicator_id != code:
                    log.warning("World Bank %s: skipping record for unexpected indicator %s", code, indicator_id)
                    continue
                if country_id not in ("EGY", "EG"):
                    log.warning("World Bank %s: skipping record for unexpected country %s", code, country_id)
                    continue
                year = int(rec["date"])
                if (indicator_id, year) in seen:                   # duplicate page/overlap
                    continue
                seen.add((indicator_id, year))
                value = rec.get("value")
                rows.append({"indicator_name": name, "indicator_id": indicator_id,
                             "country_id": country_id, "year": year,
                             "value": np.nan if value is None or value == "" else float(value)})
        if pages_expected is not None and len(files) < pages_expected:
            log.warning("World Bank %s: only %d of %d pages are registered", code, len(files), pages_expected)
        info[name] = {"pages": len(files), "pages_expected": pages_expected,
                      "records": len(rows) - n_before}
    df = pd.DataFrame(rows)
    log.info("World Bank: %s", info)
    return df, info


# ------------------------------------------------------------------ Wikipedia
def _flatten(cols) -> list[str]:
    out = []
    for c in cols:
        if isinstance(c, tuple):
            c = " ".join(dict.fromkeys(str(x) for x in c if "Unnamed" not in str(x)))
        out.append(str(c).strip())
    return out


def _num(s: pd.Series) -> pd.Series:
    t = s.astype(str).str.replace(r"\[[^\]]*\]", "", regex=True).str.replace("\u00a0", " ")
    t = t.str.replace(",", "", regex=False).str.extract(r"(\d+(?:\.\d+)?)", expand=False)
    return pd.to_numeric(t, errors="coerce")


def read_wikipedia_raw(cfg: dict) -> tuple[pd.DataFrame, int]:
    path = latest_registered(cfg, cfg["raw_files"]["wikipedia"])
    if path is None:
        raise FileNotFoundError("no registered Wikipedia raw page; run: python -m src.download")
    # thousands=None: keep "5,703,824" exactly as published. (pandas would silently strip the commas,
    # and the data-quality report could no longer count this defect.) clean_governorates removes them explicitly.
    tables = pd.read_html(StringIO(path.read_text(encoding="utf-8")), thousands=None)
    candidates = []
    for t in tables:
        t = t.copy()
        t.columns = _flatten(t.columns)
        cols = [c.lower() for c in t.columns]
        g = [c for c in cols if "governorate" in c or c.strip() == "name"]
        pop = [c for c in cols if "population" in c]
        if g and pop:
            candidates.append(t)
    if not candidates:
        raise ValueError("no governorates table found on the Wikipedia page - the layout changed; "
                         "inspect the HTML in data/raw and adapt src/readers.py (record it in source_evaluation.md)")
    best = max(candidates, key=len)
    cols = {c.lower(): c for c in best.columns}
    gcol = next(cols[c] for c in cols if "governorate" in c)
    pcol = next(cols[c] for c in cols if "population" in c)
    acol = next((cols[c] for c in cols if "area" in c and "km" in c),
                next((cols[c] for c in cols if "area" in c), None))
    out = pd.DataFrame({"governorate_raw": best[gcol].astype(str), "population_raw": best[pcol].astype(str)})
    if acol:
        out["area_raw"] = best[acol].astype(str)
    log.info("Wikipedia: governorates table with %d rows (columns used: %s, %s)", len(out), gcol, pcol)
    return out, len(tables)


def clean_governorates(raw: pd.DataFrame, changes: list) -> tuple[pd.DataFrame, pd.DataFrame]:
    from .utils import add_change
    g = raw.copy()
    name = (g["governorate_raw"].str.replace(r"\[[^\]]*\]", "", regex=True)
            .str.replace(r"\bGovernorate\b", "", regex=True).str.replace(r"\(.*?\)", "", regex=True)
            .str.strip(" \u00a0*"))
    n_clean = int((name != g["governorate_raw"]).sum())
    add_change(changes, "wikipedia", "governorate",
               "strip footnote markers [n], the word 'Governorate' and brackets",
               n_clean, g["governorate_raw"].iloc[0] if len(g) else "", name.iloc[0] if len(g) else "")
    g["governorate"] = name
    g["population"] = _num(g["population_raw"]).astype("Int64")
    add_change(changes, "wikipedia", "population", "remove commas/footnotes, convert text to integer",
               int(g["population"].notna().sum()),
               g["population_raw"].iloc[0] if len(g) else "", g["population"].iloc[0] if len(g) else "")
    if "area_raw" in g:
        g["area_km2"] = _num(g["area_raw"])

    keep = (g["governorate"].str.len().gt(0)
            & g["governorate"].str.contains(r"[A-Za-z]", regex=True)
            & ~g["governorate"].str.lower().str.contains(r"total|^egypt$", regex=True))
    dup = g.duplicated("governorate", keep="first")
    rejected = g[~keep | dup].copy()
    rejected["reject_reason"] = "empty/total row"
    rejected.loc[dup & keep, "reject_reason"] = "duplicate governorate"
    add_change(changes, "wikipedia", "governorate", "drop total/empty rows and duplicate governorate names",
               int((~keep | dup).sum()))
    g = g[keep & ~dup].reset_index(drop=True)
    g["governorate_key"] = g["governorate"].map(normalize_place)
    return g, rejected
