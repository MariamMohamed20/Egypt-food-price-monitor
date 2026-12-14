"""Traceability helper for the oral defense. (Owner: validation & publishing lead)

The instructor picks random rows of the final dataset; the team must trace each one back to its raw
records and to every cleaning step that touched it:

    from src.trace import trace_final_row
    trace_final_row(cfg, 123)                                   # final row by position
    trace_final_row(cfg, month="2026-10-01", commodity="sugar")  # or by month + commodity

Nothing here changes data: it only reads the final CSV, the interim clean file, the change log and the
hash-verified raw FAO snapshot.
"""
from __future__ import annotations

import csv

import pandas as pd

from .readers import find_header_row
from .utils import latest_registered, p


def _raw_line(lines: list[str], header_idx: int, source_row: int) -> tuple[int, str]:
    """1-based line number + text of the n-th NON-BLANK data line below the header (blank lines are skipped by the reader)."""
    data = [i for i in range(header_idx + 1, len(lines)) if lines[i].strip()]
    i = data[int(source_row) - 1]
    return i + 1, lines[i]


def trace_final_row(cfg: dict, row: int | None = None, *, month: str | None = None, commodity: str | None = None,
                    price_type: str = "retail", show: bool = True) -> dict:
    final = pd.read_csv(p(cfg, "final") / "egypt_food_prices_monthly.csv")
    if row is None:
        hit = final[(final["month"] == month) & (final["commodity"] == commodity) & (final["price_type"] == price_type)]
        if hit.empty:
            raise ValueError(f"no final row for month={month!r}, commodity={commodity!r}, price_type={price_type!r}")
        row = int(hit.index[0])
    fr = final.iloc[row]

    clean = pd.read_csv(p(cfg, "interim") / "fao_prices_clean.csv")
    recs = clean[(clean["month"] == fr["month"]) & (clean["market"] == fr["market"])
                 & (clean["commodity"] == fr["commodity"]) & (clean["price_type"] == fr["price_type"])].copy()

    raw_path = latest_registered(cfg, cfg["raw_files"]["fao"])
    lines = raw_path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    h = find_header_row(lines)
    header = next(csv.reader([lines[h]]))
    raw_rows = []
    for _, r in recs.iterrows():
        ln, text = _raw_line(lines, h, r["source_row"])
        cells = next(csv.reader([text]))
        col = header.index(r["source_column"]) if r["source_column"] in header else None
        raw_rows.append({"raw_file": raw_path.name, "file_line": ln, "raw_date_text": cells[header.index(next(c for c in header if c.lower() in ("date", "month")))]
                         if any(c.lower() in ("date", "month") for c in header) else "",
                         "raw_column": r["source_column"], "raw_value_text": cells[col] if col is not None and col < len(cells) else ""})
    raw_df = pd.DataFrame(raw_rows)

    steps = []
    for _, r in recs.iterrows():
        steps += [
            ("dedup", "kept: no exact duplicate of (series, date, unit, price)"),
            ("dates", f"'{r['date']}' read with format {r['date_format']} -> {r['month']} 00:00 UTC"),
            ("window", f"month {r['month'][:7]} is inside {cfg['window']['start']} .. {cfg['window']['end']}"),
            ("text", f"series '{r['source_commodity']}' -> market={r['market']}, commodity={r['commodity']}, price_type={r['price_type']}"),
            ("units", f"unit '{r['unit']}' x factor {r['unit_factor']} -> {r['target_unit']} ({r['price_raw']} -> {r['price_std']})"),
            ("missing", "price present and numeric, so the row was not rejected"),
            ("outliers", "flagged extreme (kept in clean file, left out of the aggregate)" if bool(r["is_extreme"]) else "not extreme vs 13-month rolling median"),
        ]
    steps += [
        ("transform", f"{int(fr['n_obs'])} price row(s) aggregated with the {cfg['transform']['aggregate']} -> price {fr['price']:.4g}"),
        ("integration", f"governorate = {fr['governorate']}; World Bank year {int(fr['year'])}: inflation_pct={fr['inflation_pct']}, fx_egp_per_usd={fr['fx_egp_per_usd']}"),
    ]
    steps_df = pd.DataFrame(steps, columns=["changelog_step", "what_happened_to_this_row"]).drop_duplicates().reset_index(drop=True)
    log_df = pd.read_csv(p(cfg, "reports") / "cleaning_changelog.csv")
    steps_df["changelog_rule"] = steps_df["changelog_step"].map(lambda k: " | ".join(log_df.loc[log_df["step"] == k, "rule"].astype(str).head(2)))

    out = {"final_row": fr, "clean_records": recs, "raw_records": raw_df, "steps": steps_df}
    if show:
        print(f"FINAL ROW #{row}\n{fr.to_string()}\n")
        print("RAW RECORDS (line numbers are in the hash-verified raw file):")
        print(raw_df.to_string(index=False), "\n")
        print("STEPS THAT TOUCHED THIS ROW:")
        print(steps_df.to_string(index=False, max_colwidth=90))
    return out
