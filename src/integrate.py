"""Stage 6 - Integration. Every merge states its key, cardinality, match counts and row counts before/after.
(Owner: API & integration lead)"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .text_features import normalize_place
from .utils import add_change, log, md_table


def integrate(monthly: pd.DataFrame, review: pd.DataFrame, gov: pd.DataFrame, macro: pd.DataFrame, cfg: dict, changes: list):
    recs = []

    # --- A) market -> governorate (many markets : one governorate) ------------------------
    mk = review.rename(columns={"governorate": "gov_name"}).copy()
    mk["gov_key"] = mk["gov_name"].map(lambda x: None if x is None or pd.isna(x) else normalize_place(x))
    mk_real = mk[mk["method"] != "national series"]
    main = mk.merge(gov[["governorate", "governorate_key", "population"]], left_on="gov_key", right_on="governorate_key",
                    how="outer", indicator=True, validate="m:1")
    main["status"] = np.select(
        [main["_merge"] == "both", (main["_merge"] == "left_only") & (main["method"] == "national series"),
         (main["_merge"] == "left_only"), main["_merge"] == "right_only"],
        ["matched", "national (no governorate)", "market with no governorate", "governorate with no market"], "other")
    counts = main["status"].value_counts().to_dict()
    recs.append(dict(merge="markets <-> governorates (main merge)", key="governorate key (normalized)", cardinality="many-to-one",
                     left_rows=len(mk), right_rows=len(gov), matched=counts.get("matched", 0),
                     left_only=counts.get("market with no governorate", 0) + counts.get("national (no governorate)", 0),
                     right_only=counts.get("governorate with no market", 0), rows_before=len(mk), rows_after=len(main)))

    # --- B) attach governorate to every monthly row (rows must NOT change) ----------------
    lookup = (main[main["market"].notna()][["market", "gov_name", "governorate", "population", "status"]]
              .rename(columns={"governorate": "gov_official"}))
    lookup["governorate"] = np.where(lookup["status"] == "national (no governorate)", "national", lookup["gov_official"])
    lookup = lookup[["market", "governorate", "population"]].rename(columns={"population": "governorate_population"})
    before = len(monthly)
    out = monthly.merge(lookup, on="market", how="left", validate="m:1")
    recs.append(dict(merge="monthly rows -> market lookup", key="market", cardinality="many-to-one", left_rows=before,
                     right_rows=len(lookup), matched=int(out["governorate"].notna().sum()), left_only=int(out["governorate"].isna().sum()),
                     right_only=int((~lookup["market"].isin(monthly["market"])).sum()), rows_before=before, rows_after=len(out)))
    add_change(changes, "integration", "governorate", "attach governorate by market (national series stay 'national')", out["governorate"].notna().sum())

    # --- C) yearly macro data by year ------------------------------------------------------
    out["year"] = out["month"].dt.year
    required_indicators = list(cfg["worldbank"]["indicators"].keys())
    if macro.empty:
        wide = pd.DataFrame({"year": sorted(out["year"].unique())})
    else:
        wide = macro.pivot_table(index="year", columns="indicator_name", values="value", aggfunc="first").reset_index()
        start_year = int(wide["year"].min()) if len(wide) else int(out["year"].min())
        end_year = int(max(wide["year"].max() if len(wide) else 0, out["month"].dt.year.max()))
        full_years = pd.DataFrame({"year": range(start_year, end_year + 1)})
        wide = full_years.merge(wide, on="year", how="left")
    for c in required_indicators:
        if c not in wide.columns:
            wide[c] = np.nan
    k = int(cfg["worldbank"]["ffill_max_years"])
    if k > 0:
        wide = wide.sort_values("year").ffill(limit=k)
    wide = wide[["year"] + required_indicators]
    before = len(out)
    out = out.merge(wide, on="year", how="left", validate="m:1")
    ind_cols = required_indicators
    matched = int(out[ind_cols].notna().all(axis=1).sum())
    recs.append(dict(merge="monthly rows -> World Bank yearly indicators", key="year", cardinality="many-to-one", left_rows=before,
                     right_rows=len(wide), matched=matched, left_only=before - matched,
                     right_only=int((~wide["year"].isin(out["year"])).sum()), rows_before=before, rows_after=len(out)))
    add_change(changes, "integration", ",".join(ind_cols), f"attach by year; recent empty years stay NaN (ffill limit={k})",
               int(out[ind_cols].isna().any(axis=1).sum()))
    for r in recs:
        log.info("merge | %s | %s | before=%d after=%d matched=%d left_only=%d right_only=%d", r["merge"], r["cardinality"],
                 r["rows_before"], r["rows_after"], r["matched"], r["left_only"], r["right_only"])
        assert r["rows_after"] >= r["rows_before"]
    assert len(out) == len(monthly), "a many-to-one merge changed the row count"
    return out, main, pd.DataFrame(recs)


def integration_report_md(recs: pd.DataFrame, main: pd.DataFrame) -> str:
    lines = ["# Integration report", "",
             "Each merge uses `validate=` so pandas stops with an error if the key relationship is not what we claim.", "",
             "| merge | key | cardinality | left rows | right rows | matched | left only | right only | rows before | rows after |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for r in recs.itertuples():
        lines.append(f"| {r.merge} | {r.key} | {r.cardinality} | {r.left_rows} | {r.right_rows} | {r.matched} | {r.left_only} | {r.right_only} | {r.rows_before} | {r.rows_after} |")
    counts = main["status"].value_counts()
    lines += ["", "## Main merge detail (markets vs governorates)", "",
              md_table(counts.rename_axis("status").reset_index(name="count")), "",
              "**Reading the main merge.** A `matched` row means a market name was resolved to a governorate. "
              "`national (no governorate)` is expected: the FAO export currently publishes only the National Average series, "
              "so there are no market-level observations to attach to individual governorates. "
              "`governorate with no market` means the governorate simply has no price series in this export; "
              "this is a source limitation, not a matching error.", "",
              "The yearly World Bank indicators are attached by `year` (many monthly rows : one annual value). "
              "Missing recent years stay missing; `ffill_max_years` is 0, so nothing is carried forward.", ""]
    return "\n".join(lines)
