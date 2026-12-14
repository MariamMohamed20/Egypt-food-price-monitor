"""End-to-end component tests for the real pipeline (synthetic inputs, real config rules).

These complement tests/test_units_text_dates.py and cover the requirements that are
easy to regress: the wide FAO export, month-first dates, commodity mapping, unit
conversion, rejected-row reconciliation, aggregation, pagination, matching, merges,
validation and the six figures.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.clean import clean_prices, match_markets
from src.integrate import integrate
from src.readers import clean_governorates, read_worldbank_raw, standardize_fao
from src.transform import month_commodity_table, monthly_market_table, wide_month_commodity
from src.utils import MANIFEST_COLS, load_config, read_manifest, register_raw, verify_manifest
from src.validate import run_checks, validation_md
from src.visualize import make_figures, notes_md

ROOT = Path(__file__).resolve().parents[1]


def base_cfg(tmp_path: Path) -> dict:
    cfg = copy.deepcopy(load_config("config.yaml"))
    cfg["_root"] = tmp_path
    cfg["paths"] = {
        "raw": "raw", "interim": "interim", "rejected": "rejected", "final": "final",
        "reports": "reports", "figures": "reports/figures", "logs": "logs/pipeline.log",
        "manifest": "raw/MANIFEST.csv",
    }
    return cfg


def std_frame(rows: list[dict]) -> pd.DataFrame:
    """Build the standard long frame that clean_prices() receives."""
    base = {
        "date": "2024-01-01", "price": "10", "series": "National - Rice - Retail",
        "market": "National", "commodity": "Rice", "price_type": "Retail",
        "unit": "Kg", "currency": "EGP", "source_series": "National - Rice - Retail",
        "source_commodity": "Rice", "source_row": 1, "source_column": "price",
    }
    out = []
    for i, row in enumerate(rows, 1):
        r = {**base, **row}
        r["source_row"] = i
        r["source_series"] = r.get("source_series", r["series"])
        r["source_commodity"] = r.get("source_commodity", r["commodity"])
        out.append(r)
    return pd.DataFrame(out)


# ------------------------------------------------------------------ wide FAO export
def test_read_fao_wide_header_and_melt(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    p = raw / "fao_fpma_egypt_test.csv"
    p.write_text(
        "FAO GIEWS FPMA (synthetic test file)\n"
        "Country: Egypt\n"
        "\n"
        '"Date","Egypt, RETAIL, National Average, Rice (packaged), EGP/Kg",'
        '"Egypt, RETAIL, National Average, Wheat (flour), EGP/Kg"\n'
        '"10/01/2026","39.07","24.18"\n'
        '"09/01/2026","38.88","24.00"\n',
        encoding="utf-8",
    )
    from src.readers import read_fao_raw
    raw_df, header_idx = read_fao_raw(p)
    assert header_idx == 3
    assert len(raw_df) == 2

    cfg = base_cfg(tmp_path)
    std = standardize_fao(raw_df, cfg)
    assert len(std) == 4                                   # 2 dates x 2 commodity columns
    assert set(std["market"]) == {"National"}
    assert set(std["price_type"]) == {"retail"}
    assert set(std["unit"]) == {"Kg"}
    assert set(std["currency"]) == {"EGP"}
    assert set(std["source_commodity"]) == {"Rice (packaged)", "Wheat (flour)"}
    # date format must be month-first, otherwise October becomes January
    dates = pd.to_datetime(std["date"], format="%m/%d/%Y", utc=True)
    assert max(dates).month == 10 and max(dates).year == 2026


def test_date_format_order_resolves_ambiguity_month_first():
    from src.dates import parse_dates_utc
    s = pd.Series(["10/01/2026", "01/02/2026", "12/01/2025"])
    month_first, _ = parse_dates_utc(s, ["%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y"])
    day_first, _ = parse_dates_utc(s, ["%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y"])
    assert month_first.iloc[0] == pd.Timestamp("2026-10-01", tz="UTC")
    assert month_first.iloc[1] == pd.Timestamp("2026-01-02", tz="UTC")
    assert month_first.iloc[2] == pd.Timestamp("2025-12-01", tz="UTC")
    assert day_first.iloc[0] == pd.Timestamp("2026-01-10", tz="UTC")      # the wrong interpretation
    assert month_first.iloc[0] != day_first.iloc[0]


def test_commodity_mapping_keeps_wheat_flour_and_rice_variants_distinct(tmp_path):
    """Different products are never merged: wheat vs wheat flour, packaged vs unpackaged rice.
    (Merging the rice variants made the rice line jump 53% in Jan 2017 when packaged rice started.)"""
    cfg = base_cfg(tmp_path)
    wide = pd.DataFrame({
        "Date": ["10/01/2026"],
        "Egypt, RETAIL, National Average, Rice (packaged), EGP/Kg": ["39.07"],
        "Egypt, RETAIL, National Average, Rice (unpackaged), EGP/Kg": ["29.71"],
        "Egypt, RETAIL, National Average, Sugar, EGP/Kg": ["39.97"],
        "Egypt, RETAIL, National Average, Wheat, EGP/Kg": ["29.64"],
        "Egypt, RETAIL, National Average, Wheat (flour), EGP/Kg": ["24.18"],
    })
    std = standardize_fao(wide, cfg)
    clean, rejected, series, units = clean_prices(std, cfg, [])
    assert len(rejected) == 0
    assert set(clean["commodity"]) == {"rice packaged", "rice unpackaged", "sugar", "wheat", "wheat flour"}
    for c in set(clean["commodity"]):
        assert int((clean["commodity"] == c).sum()) == 1          # one series per product
    by = clean.set_index("commodity")["price_std"]
    assert by["rice packaged"] == pytest.approx(39.07) and by["rice unpackaged"] == pytest.approx(29.71)
    # \b keeps "packaged" from matching inside "unpackaged"
    assert set(series["source_commodity"]) == {"Rice (packaged)", "Rice (unpackaged)", "Sugar", "Wheat", "Wheat (flour)"}
    assert (units["unit_factor"] == 1).all()


def test_monthly_price_has_no_artificial_step_when_a_second_rice_variant_starts(tmp_path):
    """Packaged rice starts in 2017: the unpackaged series must not be altered by it."""
    cfg = base_cfg(tmp_path)
    months = pd.date_range("2016-11-01", "2017-03-01", freq="MS")
    rows = []
    for m in months:
        rows.append({"date": m.strftime("%Y-%m-%d"), "price": "6", "series": "National - Rice (unpackaged) - Retail"})
        if m >= pd.Timestamp("2017-01-01"):
            rows.append({"date": m.strftime("%Y-%m-%d"), "price": "11", "series": "National - Rice (packaged) - Retail"})
    clean, _, _, _ = clean_prices(std_frame(rows), cfg, [])
    monthly = monthly_market_table(clean, cfg, [])
    un = monthly[monthly["commodity"] == "rice unpackaged"]
    assert (un["price"] == 6).all() and len(un) == len(months)         # no jump in Jan 2017
    assert (monthly[monthly["commodity"] == "rice packaged"]["price"] == 11).all()


# ------------------------------------------------------------------ cleaning / units
def test_clean_rejects_bad_rows_and_reconciles(tmp_path):
    cfg = base_cfg(tmp_path)
    rows = [
        {"date": "2024-01-01", "price": "10", "series": "National - Rice - Retail"},
        {"date": "n/a", "price": "10", "series": "National - Rice - Retail"},
        {"date": "2024-02-01", "price": "", "series": "National - Rice - Retail"},
        {"date": "2024-03-01", "price": "-5", "series": "National - Rice - Retail"},
        {"date": "2024-04-01", "price": "10", "series": "National - Rice - Retail", "unit": "Bag"},
        {"date": "2012-01-01", "price": "10", "series": "National - Rice - Retail"},
        {"date": "2024-05-01", "price": "10", "series": "National - Lentils - Retail",
         "commodity": "Lentils"},
    ]
    clean, rejected, series, units = clean_prices(std_frame(rows), cfg, [])
    assert len(clean) + len(rejected) == len(rows)
    assert len(clean) == 1
    reasons = set(rejected["rejected_reason"])
    assert "invalid or unrecognised date" in reasons
    assert "price missing or not a number" in reasons
    assert "price is zero or negative" in reasons
    assert "unit cannot be converted" in reasons
    assert "outside configured window" in reasons
    assert any("commodity not in scope" in r for r in reasons)


def test_unit_conversion_known_values_and_no_density_for_non_oil():
    from src.text_features import unit_factor
    assert unit_factor("KG", "kg")[0] == pytest.approx(1)
    assert unit_factor("100 KG", "kg")[0] == pytest.approx(.01)
    assert unit_factor("Tonne", "kg")[0] == pytest.approx(.001)
    assert unit_factor("Litre", "litre")[0] == pytest.approx(1)
    # mass <-> volume is refused unless the caller supplies a density (oil only)
    f, why = unit_factor("litre", "kg")
    assert np.isnan(f) and "density" in why
    assert unit_factor("litre", "kg", 0.92)[0] == pytest.approx(1 / .92)
    assert unit_factor("kg", "litre", 0.92)[0] == pytest.approx(.92)


def test_extreme_flag_kept_in_clean_but_left_out_of_monthly_price(tmp_path):
    cfg = base_cfg(tmp_path)
    months = pd.date_range("2020-01-01", periods=15, freq="MS")
    rows = [{"date": m.strftime("%Y-%m-%d"), "price": "100.0" if i == 7 else "10",
             "series": "National - Rice (unpackaged) - Retail"} for i, m in enumerate(months)]
    clean, rejected, _, _ = clean_prices(std_frame(rows), cfg, [])
    assert len(rejected) == 0
    assert int(clean["is_extreme"].sum()) == 1                      # flagged, but kept in the clean file
    monthly = monthly_market_table(clean, cfg, [])
    spike_month = pd.Timestamp("2020-08-01", tz="UTC")
    assert spike_month not in set(monthly["month"])                  # the wrong price does not become the month's price
    assert (monthly["price"] == 10).all()                            # neighbouring months are untouched
    assert int(monthly["n_obs"].sum()) + int(clean["is_extreme"].sum()) == len(clean)


def test_monthly_median_mean_and_nobs(tmp_path):
    cfg = base_cfg(tmp_path)
    rows = [{"date": "2024-01-01", "price": p} for p in ("10", "20", "100")]
    clean, rejected, _, _ = clean_prices(std_frame(rows), cfg, [])
    assert len(rejected) == 0
    monthly = monthly_market_table(clean, cfg, [])
    assert len(monthly) == 1
    assert monthly["price"].iloc[0] == pytest.approx(20)
    assert monthly["price_median"].iloc[0] == pytest.approx(20)
    assert monthly["price_mean"].iloc[0] == pytest.approx(130 / 3)
    assert int(monthly["n_obs"].iloc[0]) == 3


def test_month_commodity_table_and_wide_has_no_filled_months(tmp_path):
    cfg = base_cfg(tmp_path)
    months = ["2020-01-01", "2020-02-01", "2020-04-01"]       # March is missing
    rows = [{"date": d, "price": "10", "series": "National - Rice - Retail"} for d in months]
    clean, _, _, _ = clean_prices(std_frame(rows), cfg, [])
    monthly = monthly_market_table(clean, cfg, [])
    mc = month_commodity_table(monthly, cfg)
    wide = wide_month_commodity(mc)
    assert len(wide) == 4                                    # Jan..Apr, March kept as a real gap
    march = wide.loc[pd.Timestamp("2020-03-01", tz="UTC")]
    assert march.isna().all()
    # YoY compares calendar months, not row positions
    yoy = mc[(mc["month"] == pd.Timestamp("2021-01-01", tz="UTC"))]
    assert yoy.empty or yoy["yoy_pct"].isna().all()


# ------------------------------------------------------------------ governorates / matching
def test_governorate_cleaning_footnotes_commas_and_total(tmp_path):
    raw = pd.DataFrame({
        "governorate_raw": ["Cairo Governorate[1]", "Giza", "Total"],
        "population_raw": ["9,539,673[2]", "9,200,000", "94,798,827"],
        "area_raw": ["3,085", "13,184", "1,010,408"],
    })
    clean, rejected = clean_governorates(raw, [])
    assert list(clean["governorate"]) == ["Cairo", "Giza"]
    assert int(clean["population"].iloc[0]) == 9539673
    assert "Total" in set(rejected["governorate_raw"])
    assert len(rejected) == 1


def test_market_matching_national_manual_exact_fuzzy_and_no_match(tmp_path):
    cfg = base_cfg(tmp_path)
    from src.text_features import normalize_place
    names = ["Cairo", "Dakahlia", "Giza", "Minya"]
    gov = pd.DataFrame({"governorate": names,
                        "governorate_key": [normalize_place(n) for n in names],
                        "population": [1, 2, 3, 4]})
    markets = pd.Series(["National", "Mansoura", "Cairo", "Al-Minya", "Gizaa", "Atlantis"])
    review = match_markets(markets, gov, cfg, [])
    by_market = review.set_index("market")
    assert by_market.loc["National", "method"] == "national series"
    assert by_market.loc["Mansoura", "governorate"] == "Dakahlia"
    assert by_market.loc["Cairo", "method"] == "exact after normalization"
    assert by_market.loc["Al-Minya", "governorate"] == "Minya"
    assert by_market.loc["Gizaa", "method"] == "fuzzy"
    assert bool(by_market.loc["Gizaa", "needs_review"]) is True
    assert by_market.loc["Atlantis", "method"] == "no match"
    assert pd.isna(by_market.loc["Atlantis", "governorate"])


# ------------------------------------------------------------------ manifest / World Bank
def test_manifest_register_verify_tamper_and_old_header(tmp_path):
    cfg = base_cfg(tmp_path)
    raw = tmp_path / "raw"
    raw.mkdir()
    f = raw / "sample.csv"
    f.write_text("a,b\n1,2\n", encoding="utf-8")
    register_raw(cfg, f, "http://example.test/sample.csv", rows=1, notes="test")
    m = read_manifest(cfg)
    assert list(m.columns) == MANIFEST_COLS
    assert m["file"].tolist() == ["sample.csv"]
    assert verify_manifest(cfg)["hash_ok"].all()
    f.write_text("a,b\n1,3\n", encoding="utf-8")
    assert not verify_manifest(cfg)["hash_ok"].all()

    old = tmp_path / "old_manifest.csv"
    old.write_text("filename,source_url,retrieved_at_utc,sha256,rows,notes\nx.csv,u,t,h,1,n\n",
                   encoding="utf-8")
    cfg2 = copy.deepcopy(cfg)
    cfg2["paths"] = {**cfg["paths"], "manifest": str(old)}
    assert "file" in read_manifest(cfg2).columns        # an old `filename` header is migrated to `file`


def test_worldbank_reads_all_pages_and_nested_values(tmp_path):
    cfg = base_cfg(tmp_path)
    raw = tmp_path / "raw"
    raw.mkdir()
    cfg["worldbank"]["indicators"] = {"inflation_pct": "FP.CPI.TOTL.ZG"}
    cfg["worldbank"]["date_range"] = "2000:2026"
    code = "FP.CPI.TOTL.ZG"
    pages = {
        1: [(2021, 5.0), (2020, 4.0)],
        2: [(2020, 4.0), (2019, 3.0)],       # duplicate year must not duplicate rows
    }
    for page, vals in pages.items():
        payload = [{"page": page, "pages": 2, "per_page": 10, "total": 3},
                   [{"indicator": {"id": code, "value": "Inflation"},
                     "country": {"id": "EG", "value": "Egypt"},
                     "countryiso3code": "EGY", "date": str(y), "value": v} for y, v in vals]]
        fp = raw / f"worldbank_{code}_page{page:02d}_20261206.json"
        fp.write_text(json.dumps(payload), encoding="utf-8")
        register_raw(cfg, fp, "http://example.test/wb", rows=len(vals))
    wb, info = read_worldbank_raw(cfg)
    assert len(wb) == 3
    assert set(wb["year"]) == {2019, 2020, 2021}
    assert info["inflation_pct"]["pages"] == 2
    assert wb.loc[wb["year"] == 2021, "value"].iloc[0] == pytest.approx(5.0)


# ------------------------------------------------------------------ integration / validation
def test_integration_merges_keep_row_count_and_report_cardinality(tmp_path):
    cfg = base_cfg(tmp_path)
    month = pd.Timestamp("2020-01-01", tz="UTC")
    monthly = pd.DataFrame({
        "month": [month], "market": ["National"], "commodity": ["rice"],
        "price_type": ["retail"], "price": [10.0], "unit": ["kg"],
        "n_obs": [1], "n_extreme": [0], "yoy_pct": [np.nan],
    })
    review = pd.DataFrame({
        "market": ["National"], "market_key": ["national"], "governorate": ["national"],
        "best_candidate_key": [None], "score": [1.0], "method": ["national series"],
        "needs_review": [False],
    })
    gov = pd.DataFrame({"governorate": ["Cairo"], "governorate_key": ["cairo"], "population": [1]})
    macro = pd.DataFrame({
        "indicator_name": ["inflation_pct", "fx_egp_per_usd"],
        "indicator_id": ["FP.CPI.TOTL.ZG", "PA.NUS.FCRF"],
        "country_id": ["EG", "EG"], "year": [2020, 2020], "value": [10.0, 5.0],
    })
    final, main, recs = integrate(monthly, review, gov, macro, cfg, [])
    assert len(final) == 1
    assert final["governorate"].iloc[0] == "national"
    assert final["inflation_pct"].iloc[0] == 10.0
    assert final["fx_egp_per_usd"].iloc[0] == 5.0
    assert set(recs["cardinality"]) == {"many-to-one"}
    assert (recs.iloc[1:]["rows_after"] == recs.iloc[1:]["rows_before"]).all()
    assert (recs["rows_after"] >= recs["rows_before"]).all()


def _good_final(month, **overrides):
    row = {"month": month, "year": 2020, "market": "National", "governorate": "national",
           "governorate_population": np.nan, "commodity": "rice", "price_type": "retail",
           "unit": "kg", "price": 10.0, "price_median": 10.0, "price_mean": 10.0,
           "n_obs": 1, "n_extreme": 0, "yoy_pct": 5.0, "inflation_pct": 10.0,
           "fx_egp_per_usd": 5.0, "currency": "EGP"}
    row.update(overrides)
    return pd.DataFrame([row])


def test_validation_flags_errors_and_keeps_limitations_separate(monkeypatch):
    cfg = copy.deepcopy(load_config("config.yaml"))
    month = pd.Timestamp("2020-01-01", tz="UTC")
    gov = pd.DataFrame({"governorate": [f"G{i}" for i in range(27)],
                        "governorate_key": [f"g{i}" for i in range(27)]})
    recs = pd.DataFrame({"merge": ["a", "b"], "key": ["k", "k"], "cardinality": ["many-to-one"] * 2,
                         "left_rows": [1, 1], "right_rows": [1, 1], "matched": [1, 1],
                         "left_only": [0, 0], "right_only": [0, 0],
                         "rows_before": [1, 1], "rows_after": [1, 1]})
    monkeypatch.setattr("src.validate.verify_manifest", lambda c: pd.DataFrame(
        [{"filename": "x", "exists": True, "hash_ok": True}]))
    monkeypatch.setattr("src.validate.unregistered_raw_files", lambda c: [])

    bad = pd.concat([
        _good_final(month),
        _good_final(month, price=-1.0, governorate=None, unit="bag", commodity="unknown",
                    currency="USD", n_obs=0),
    ], ignore_index=True)
    review = pd.DataFrame({"market": ["Cairo"], "governorate": [None], "method": ["no match"],
                           "needs_review": [True]})
    v = run_checks(bad, cfg, 2, 0, 2, gov, recs, 0, clean=None, review=review)
    assert ((v["severity"] == "error") & (~v["passed"])).any()
    assert (v["status"] == "expected limitation").any()
    assert "expected limitation" in validation_md(v)

    good = _good_final(month)
    v2 = run_checks(good, cfg, 1, 0, 1, gov, recs.iloc[1:].reset_index(drop=True), 0)
    assert not ((v2["severity"] == "error") & (~v2["passed"])).any()


# ------------------------------------------------------------------ figures / real outputs
def test_make_figures_produces_exactly_six_pngs(tmp_path):
    cfg = base_cfg(tmp_path)
    rows = []
    for i, m in enumerate(pd.date_range("2022-01-01", periods=26, freq="MS")):
        rows.append({"date": m.strftime("%Y-%m-%d"), "price": f"{10 + i * .1:.2f}",
                     "series": "National - Rice - Retail"})
        rows.append({"date": m.strftime("%Y-%m-%d"), "price": f"{5 + i * .05:.2f}",
                     "series": "National - Wheat (flour) - Retail"})
    std = std_frame(rows)
    clean, rejected, _, _ = clean_prices(std, cfg, [])
    monthly = monthly_market_table(clean, cfg, [])
    mc = month_commodity_table(monthly, cfg)
    wide = wide_month_commodity(mc)
    final = monthly.assign(governorate="national", year=monthly["month"].dt.year,
                           inflation_pct=10.0, fx_egp_per_usd=5.0)
    main_merge = pd.DataFrame({"status": ["national (no governorate)", "governorate with no market"]})
    notes = make_figures(cfg, wide, mc, clean, rejected, std, final, main_merge)
    files = sorted((tmp_path / "reports/figures").glob("*.png"))
    assert len(files) == 6
    assert len(notes) == 6
    assert notes_md(notes).count("fig")


@pytest.mark.skipif(not (ROOT / "reports/figures").exists(), reason="real pipeline has not been run")
def test_real_outputs_exist_and_reconcile():
    cfg = load_config("config.yaml")
    m = read_manifest(cfg)
    assert list(m.columns) == MANIFEST_COLS
    assert verify_manifest(cfg)["hash_ok"].all()
    figs = sorted((ROOT / "reports/figures").glob("*.png"))
    assert len(figs) == 6

    final = pd.read_csv(ROOT / "data/final/egypt_food_prices_monthly.csv")
    rejected = pd.read_csv(ROOT / "data/rejected/fao_rejected.csv")
    series = pd.read_csv(ROOT / "data/final/series_name_breakdown.csv")
    assert final["price"].notna().all()
    assert rejected["reject_reason"].notna().all()
    assert int(series["rows"].sum()) == int(series["clean_rows"].sum()) + int(series["rejected_rows"].sum())
    assert int(final["n_obs"].sum()) == int(series["clean_rows"].sum()) - int(final["n_extreme"].sum())
    assert int(final["n_obs"].sum()) + int(final["n_extreme"].sum()) + int(rejected.shape[0]) == int(series["rows"].sum())


# ------------------------------------------------------------------ traceability (anti-copy rule)
def test_trace_final_row_points_to_the_exact_raw_line():
    """The instructor picks final rows; each must be traceable to its raw file line and cleaning steps."""
    from src.trace import trace_final_row
    cfg = load_config(ROOT / "config.yaml")
    t = trace_final_row(cfg, month="2017-01-01", commodity="rice packaged", show=False)
    assert float(t["final_row"]["price"]) == pytest.approx(11.0)
    raw = t["raw_records"].iloc[0]
    line = (ROOT / "data/raw" / raw["raw_file"]).read_text(encoding="utf-8-sig").splitlines()[int(raw["file_line"]) - 1]
    assert "01/01/2017" in line and float(raw["raw_value_text"]) == pytest.approx(11.0)
    assert {"dates", "text", "units", "transform", "integration"} <= set(t["steps"]["changelog_step"])
