"""ONE command runs everything from the saved raw data (offline):

    python -m src.pipeline                       # offline, reads data/raw only
    python -m src.pipeline --download            # download first (then same run)
    python -m src.pipeline --download --sample 10
    python -m src.pipeline --config config.demo.yaml

Stages: Discovery/verify -> Ingestion(read) -> Profiling -> Cleaning -> Transformation -> Integration -> Validation -> Figures -> Publish
"""
from __future__ import annotations

import argparse
import sys
import time

import pandas as pd

from . import download as dl
from .clean import clean_prices, match_markets
from .integrate import integrate, integration_report_md
from .profile import profile_report
from .readers import clean_governorates, read_fao_raw, read_wikipedia_raw, read_worldbank_raw, standardize_fao
from .reports import data_dictionary, figures_block, patch_readme, row_counts_block, source_evaluation
from .transform import month_commodity_table, monthly_market_table, wide_month_commodity
from .utils import latest_registered, load_config, log, now_utc, p, setup_logging, verify_manifest
from .validate import run_checks, validation_md
from .visualize import make_figures, notes_md


def run(cfg: dict, download: bool = False, sample: int | None = None) -> bool:
    t0 = time.time()
    log.info("=== PIPELINE START %s ===", now_utc())
    if download:
        dl.run(cfg, sample)
    raw_dir, interim, rejd, final_dir, reports = (p(cfg, k) for k in ("raw", "interim", "rejected", "final", "reports"))
    changes: list = []
    for key in ("team", "contact_email", "personal_twist"):          # visible reminder, never silent
        if "CHANGE_ME" in str(cfg["project"].get(key, "CHANGE_ME")) or str(cfg["project"].get(key, "")) == "team_XX":
            log.warning("config.yaml project.%s is still a placeholder - fill it in before submitting", key)

    # 0) raw is sacred: check hashes before using anything
    m = verify_manifest(cfg)
    if m.empty or not m["hash_ok"].all():
        log.error("raw files do not match MANIFEST.csv (or no manifest). Run with --download or restore the raw files.")
        raise SystemExit(2)

    # 1) ingestion (read raw, never modify; only hashed, registered snapshots are used)
    fao_path = latest_registered(cfg, cfg["raw_files"]["fao"])
    if fao_path is None:
        raise SystemExit("no registered FAO raw file in data/raw - run `python -m src.download` first")
    fao_raw, header_idx = read_fao_raw(fao_path)
    fao_std = standardize_fao(fao_raw, cfg)
    wb, wb_info = read_worldbank_raw(cfg)
    gov_raw, n_tables = read_wikipedia_raw(cfg)

    # 2) profiling (before cleaning)
    # 3-4) cleaning + text
    clean, rejected, series_table, unit_table = clean_prices(fao_std, cfg, changes)
    gov, gov_rej = clean_governorates(gov_raw, changes)
    (reports / "data_quality_report.md").write_text(
        profile_report(fao_raw, fao_std, wb, gov_raw, header_idx, wb_info, clean, rejected), encoding="utf-8")

    review = match_markets(clean["market"], gov, cfg, changes)
    clean.assign(month=clean["month"].dt.strftime("%Y-%m-%d")).drop(columns=["date_utc"]).to_csv(interim / "fao_prices_clean.csv", index=False)
    wb.to_csv(interim / "worldbank_clean.csv", index=False)
    gov.to_csv(interim / "governorates_clean.csv", index=False)
    rej_out = rejected.rename(columns={"rejected_reason": "reject_reason"}).copy()
    # Keep the complete rejected record, including the parsed UTC date/month when one exists.
    for c in ("date_utc", "month"):
        if c in rej_out.columns:
            rej_out[c] = rej_out[c].astype("string")
    rej_out.to_csv(rejd / "fao_rejected.csv", index=False)
    gov_rej.to_csv(rejd / "wikipedia_rejected.csv", index=False)
    review.to_csv(final_dir / "market_governorate_match_review.csv", index=False)
    series_table.to_csv(final_dir / "series_name_breakdown.csv", index=False)
    unit_table.to_csv(final_dir / "unit_conversion_table.csv", index=False)

    # 5) transformation
    monthly = monthly_market_table(clean, cfg, changes)
    mc = month_commodity_table(monthly, cfg)
    wide = wide_month_commodity(mc)

    # 6) integration
    final, main_merge, recs = integrate(monthly, review, gov, wb, cfg, changes)
    cols = ["month", "year", "market", "governorate", "governorate_population", "commodity", "price_type", "unit", "currency",
            "price", "price_median", "price_mean", "n_obs", "n_extreme", "n_series", "source_series",
            "yoy_pct", "inflation_pct", "fx_egp_per_usd"]
    final = final[[c for c in cols if c in final.columns]]
    (reports / "integration_report.md").write_text(integration_report_md(recs, main_merge), encoding="utf-8")

    # 7) validation
    n_excl = int(clean['is_extreme'].sum()) if cfg['cleaning'].get('exclude_extreme_from_aggregate', True) else 0
    checks = run_checks(final, cfg, len(fao_std), len(rejected), len(clean), gov, recs, n_excl,
                         clean=clean, review=review, wb=wb, fao_source_rows=len(fao_raw))
    (reports / "validation_report.md").write_text(validation_md(checks), encoding="utf-8")

    # 8) publish: data + figures + reports
    out = final.assign(month=final["month"].dt.strftime("%Y-%m-%d"))
    out.to_csv(final_dir / "egypt_food_prices_monthly.csv", index=False)
    mc.assign(month=mc["month"].dt.strftime("%Y-%m-%d")).to_csv(final_dir / "month_commodity_table.csv", index=False)
    data_dictionary(final).to_csv(final_dir / "data_dictionary.csv", index=False)
    pd.DataFrame(changes).to_csv(reports / "cleaning_changelog.csv", index=False)
    notes = make_figures(cfg, wide, mc, clean, rejected, fao_std, final, main_merge)
    (reports / "visualization_notes.md").write_text(notes_md(notes), encoding="utf-8")

    price_missing = pd.to_numeric(fao_std["price"], errors="coerce").isna().mean() * 100
    src_col = "source_commodity" if "source_commodity" in fao_std.columns else "commodity"
    src_commodities = sorted(fao_std[src_col].dropna().astype(str).unique())
    stats = dict(fao_missing_pct=price_missing, fao_rejected=len(rejected), wb_empty=int(wb["value"].isna().sum()),
                 gov_footnotes=int(gov_raw["governorate_raw"].str.contains(r"\[").sum()),
                 fao_date_rows=len(fao_raw), fao_n_series=len(src_commodities),
                 fao_commodities=", ".join(src_commodities))
    (reports / "source_evaluation.md").write_text(source_evaluation(stats), encoding="utf-8")
    counts = dict(fao_raw=len(fao_std), fao_date_rows=len(fao_raw), fao_n_series=len(src_commodities), fao_rejected=len(rejected), fao_clean=len(clean), fao_extreme_left_out=n_excl, monthly_rows=len(final), final_cols=final.shape[1],
                  wb_raw=len(wb), wb_empty=int(wb["value"].isna().sum()), wb_pages=sum(v["pages"] for v in wb_info.values()),
                  gov_raw=len(gov_raw), gov_rejected=len(gov_rej), gov_final=len(gov), when=now_utc())
    readme = cfg["_root"] / "README.md"
    if readme.exists() and not cfg["project"].get("is_demo"):
        patch_readme(readme, row_counts_block(counts))
        patch_readme(readme, figures_block(notes), "FIGURES_START", "FIGURES_END")

    error_failures = int(((checks["severity"] == "error") & (~checks["passed"])).sum())
    ok = error_failures == 0
    log.info("=== PIPELINE END in %.1fs | final rows=%d | validation %s ===", time.time() - t0, len(final),
             "NO ERROR FAILURES" if ok else f"{error_failures} ERROR FAILURE(S)")
    return ok


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Egyptian Food Price Monitor - full pipeline")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--download", action="store_true", help="fetch the 3 sources first (needs internet)")
    ap.add_argument("--sample", type=int, default=None, help="with --download: only N records (defense demo)")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    setup_logging(cfg)
    ok = run(cfg, a.download, a.sample)
    return 0 if (ok or not cfg["validation"]["fail_on_error"]) else 1


if __name__ == "__main__":
    sys.exit(main())
