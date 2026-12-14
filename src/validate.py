"""Stage 7 - Validation: named checks with pass/fail, failing rows and severity.

* error   -> a real problem; the pipeline should fail when fail_on_error is true
* warning -> suspicious but possible (e.g. a large year-over-year move)
* info    -> an expected source limitation (documented, not hidden)

Owner: validation & publishing lead.
"""
from __future__ import annotations

import pandas as pd

from .utils import log, md_table, unregistered_raw_files, verify_manifest


def run_checks(final: pd.DataFrame, cfg: dict, n_raw: int, n_rejected: int, n_clean: int,
               gov: pd.DataFrame, recs: pd.DataFrame, n_excluded_extreme: int = 0,
               clean: pd.DataFrame | None = None, review: pd.DataFrame | None = None,
               wb: pd.DataFrame | None = None, fao_source_rows: int | None = None) -> pd.DataFrame:
    start = pd.Timestamp(cfg["window"]["start"] + "-01", tz="UTC")
    end = pd.Timestamp(cfg["window"]["end"] + "-01", tz="UTC")
    allowed = set(cfg["commodities"])
    res = []

    def add(name, bad_mask=None, passed=None, severity="error", note=""):
        n_bad = int(bad_mask.sum()) if bad_mask is not None else 0
        ok = bool(passed if passed is not None else n_bad == 0)
        if severity == "info":
            status = "expected limitation"
        elif ok:
            status = "pass"
        elif severity == "warning":
            status = "warning"
        else:
            status = "fail"
        res.append({"check": name, "severity": severity, "status": status,
                    "passed": ok, "failing_rows": n_bad, "note": note})

    # ---- correctness of the published table ------------------------------------------------
    add("price is above zero", final["price"] <= 0, note="published price must be positive")
    add("month is present and inside the configured window",
        final["month"].isna() | (final["month"] < start) | (final["month"] > end),
        note=f"window {cfg['window']['start']}..{cfg['window']['end']}")
    add("every market is matched to a governorate or marked national",
        final["governorate"].isna(),
        note="national series must be labelled 'national', never silently dropped")
    add("no duplicate month x market x commodity x price_type",
        final.duplicated(["month", "market", "commodity", "price_type"]))
    add("commodity is in the configured scope", ~final["commodity"].isin(allowed),
        note="Wheat and Wheat (flour) are distinct canonical commodities")
    add("price type is retail or wholesale", ~final["price_type"].isin(["retail", "wholesale"]))
    add("one target unit per commodity", final.groupby("commodity")["unit"].transform("nunique") > 1)
    add("unit is kg or litre", ~final["unit"].isin(["kg", "litre"]))
    if "currency" in final.columns:
        cur = final["currency"].astype("string").str.upper().fillna("")
        add(f"currency is {cfg['fao']['target_currency']}", cur != cfg["fao"]["target_currency"])
    add("no missing price in the final dataset", final["price"].isna())
    add("n_obs >= 1 on every row", final["n_obs"] < 1)
    req = ["month", "market", "governorate", "commodity", "price_type", "unit", "price", "n_obs"]
    missing_cols = [c for c in req if c not in final.columns]
    add("final dataset has the required columns", passed=not missing_cols, note=", ".join(missing_cols))

    # ---- dates -----------------------------------------------------------------------------
    if clean is not None and "date_format" in clean.columns:
        fmts = sorted(str(x) for x in clean["date_format"].dropna().unique())
        add("all parsed dates use one configured format", passed=len(fmts) == 1,
            severity="warning", note=", ".join(fmts) if fmts else "none")

    # ---- year-over-year and extremes -------------------------------------------------------
    add("year-over-year change is plausible (abs <= configured max %)",
        (final["yoy_pct"].abs() > cfg["validation"]["max_abs_yoy_pct"]).fillna(False),
        severity="warning", note=f"max {cfg['validation']['max_abs_yoy_pct']}%")

    # ---- reconciliation --------------------------------------------------------------------
    add("row reconciliation: raw observations = clean + rejected",
        passed=(n_raw == n_clean + n_rejected), note=f"{n_raw} = {n_clean} + {n_rejected}")
    add("aggregation reconciles: sum(n_obs) + flagged-extreme rows left out = clean rows",
        passed=(int(final["n_obs"].sum()) + n_excluded_extreme == n_clean),
        note=f"{int(final['n_obs'].sum())} + {n_excluded_extreme} = {n_clean}")

    # ---- reference data and matching quality ----------------------------------------------
    lo, hi = cfg["wikipedia"]["min_governorates"], cfg["wikipedia"]["max_governorates"]
    add(f"governorate list has {lo}-{hi} governorates (Egypt has 27)",
        passed=lo <= len(gov) <= hi, note=f"{len(gov)} governorates")
    add("governorate names are unique", passed=gov["governorate"].is_unique)
    if review is not None and not review.empty:
        bad_match = review["governorate"].isna() & (review["method"] != "national series")
        add("no non-national market is left without a governorate", bad_match,
            note="market-level source data would be needed to exercise this path")
        add("no fuzzy match needs manual review",
            review["needs_review"] & (review["method"] == "fuzzy"), severity="warning")

    # ---- integration -----------------------------------------------------------------------
    add("many-to-one merges did not change the row count",
        passed=bool((recs["rows_before"] <= recs["rows_after"]).all())
        and bool(recs.iloc[1:]["rows_before"].eq(recs.iloc[1:]["rows_after"]).all()))
    if wb is not None and not wb.empty:
        both = set(wb["indicator_name"].unique()) >= set(cfg["worldbank"]["indicators"].keys())
        add("both World Bank indicators are present", passed=both,
            note=", ".join(sorted(wb["indicator_name"].unique())))
        dup = wb.duplicated(["indicator_id", "year"])
        add("World Bank values are unique per indicator x year", dup)
        lo_year, hi_year = (int(x) for x in cfg["worldbank"]["date_range"].split(":"))
        add("World Bank years are inside the configured date range",
            ~wb["year"].between(lo_year, hi_year))
        # Values must be annual: one value per indicator-year, and no value carried past the
        # last published year. Check the last year with data is <= max requested year.
        last = wb.dropna(subset=["value"]).groupby("indicator_name")["year"].max()
        add("World Bank data does not contain a fabricated future year",
            passed=bool((last <= hi_year).all()) if len(last) else False,
            note=", ".join(f"{k}: {v}" for k, v in last.items()))
    if fao_source_rows is not None:
        add("source rows are non-empty", passed=fao_source_rows > 0,
            note=f"{fao_source_rows} monthly source rows")

    # ---- raw integrity ---------------------------------------------------------------------
    m = verify_manifest(cfg)
    add("raw files match the hashes in MANIFEST.csv",
        passed=bool(len(m) > 0 and m["hash_ok"].all()), note=f"{len(m)} registered files")
    unreg = unregistered_raw_files(cfg)
    add("unregistered files are not processed (inbox files may stay unregistered)",
        passed=not unreg, severity="warning",
        note=", ".join(f.name for f in unreg) if unreg else "none")

    # ---- expected source limitations (documented, not hidden) ------------------------------
    present = set(final["commodity"].dropna().unique())
    families = cfg["validation"].get("assignment_commodities", list(cfg["commodities"]))
    absent = [f for f in families if not any(c == f or c.startswith(f + " ") for c in present)]
    expected_absent = set(cfg["validation"].get("expected_absent_commodities", []))
    unexpected = [c for c in absent if c not in expected_absent]
    add("commodities expected from the assignment are present",
        passed=not unexpected, severity="warning",
        note=f"absent: {', '.join(absent) if absent else 'none'}")
    for c in sorted(expected_absent & set(absent)):
        add(f"source limitation: {c} is not published in this FAO export", severity="info",
            note="documented in README limitations; no observations were invented")
    if (final["price_type"] == "retail").all():
        add("source limitation: no wholesale observations are available", severity="info",
            note="retail and wholesale are kept separate; the export contains retail only")
    if (final["market"].astype(str) == "National").all():
        add("source limitation: no market-level observations are available", severity="info",
            note="all prices are National Average; governorate merge therefore has 0 matched markets")
    n_months = int(final["month"].nunique())
    add("source limitation: FAOSTAT CPI (optional extra named in the assignment) was not added", severity="info",
        note=f"{n_months} monthly dates are available per series; a CPI is a national index and cannot add "
             "market, wholesale or bread/oil prices (see source_evaluation.md)")

    out = pd.DataFrame(res, columns=["check", "severity", "status", "passed", "failing_rows", "note"])
    n_err_fail = int(((out["severity"] == "error") & (~out["passed"])).sum())
    log.info("validation: %d checks, %d error failures, %d warnings, %d expected limitations",
             len(out), n_err_fail, int((out["status"] == "warning").sum()),
             int((out["status"] == "expected limitation").sum()))
    return out


def validation_md(v: pd.DataFrame) -> str:
    n_err = int(((v["severity"] == "error") & (~v["passed"])).sum())
    n_warn = int((v["status"] == "warning").sum())
    n_info = int((v["status"] == "expected limitation").sum())
    summary = (f"**{int(v['passed'].sum())} of {len(v)} checks passed.** "
               f"Error failures: **{n_err}**. Warnings: **{n_warn}**. "
               f"Expected source limitations: **{n_info}**.")
    return ("# Validation report\n\n"
            "Checks marked `error` must pass. `warning` items are reported but are not hidden. "
            "`expected limitation` items describe source gaps and are documented in the README.\n\n"
            + summary + "\n\n" + md_table(v) + "\n")
