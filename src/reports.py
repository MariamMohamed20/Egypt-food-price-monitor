"""Generated documents: data dictionary, source evaluation, README row-count block. (Owner: validation & publishing lead)"""
from __future__ import annotations

import re

import pandas as pd

from .utils import md_table

DICTIONARY = [
    ("month", "date (UTC, first day of month)", "Month of the observation, 00:00 UTC", "2024-05-01"),
    ("year", "int", "Calendar year of month (join key to World Bank)", "2024"),
    ("market", "text", "Market name parsed from the FAO series name; 'National' for country-level series", "Cairo"),
    ("governorate", "text", "Governorate matched from the Wikipedia list; 'national' for national series", "Cairo"),
    ("governorate_population", "int", "Population from Wikipedia (commas/footnotes removed); empty for national", "9539673"),
    ("commodity", "text", "canonical commodity: wheat flour / wheat / rice packaged / rice unpackaged / bread / sugar / oil (wheat vs wheat flour and packaged vs unpackaged rice are different products and stay distinct)", "rice packaged"),
    ("price_type", "text", "retail or wholesale (never mixed)", "retail"),
    ("unit", "text", "Unit after conversion: kg (oil: litre)", "kg"),
    ("currency", "text", "Currency of the published price; the pipeline keeps EGP only", "EGP"),
    ("price", "float", "Aggregated price per unit (median unless config transform.aggregate says mean), EGP", "39.1"),
    ("price_median", "float", "Median of cleaned prices in the cell, EGP per unit", "39.1"),
    ("price_mean", "float", "Mean of cleaned prices in the cell, EGP per unit", "39.1"),
    ("n_obs", "int", "Number of cleaned raw price rows used in this cell (extreme rows excluded from the price but counted in n_extreme)", "1"),
    ("n_extreme", "int", "How many cleaned rows in this cell were flagged extreme (kept in the cleaned file, left out of the aggregate)", "0"),
    ("n_series", "int", "Number of distinct source FAO series that feed this cell (1 for the national series of this export; more only when several markets share a commodity)", "1"),
    ("source_series", "text", "Original FAO series names behind this cell, separated by ';' (traceability)", "National - Rice (packaged) - Retail"),
    ("yoy_pct", "float", "Year-over-year % change vs the same month 12 calendar months earlier; empty if that month is missing", "18.4"),
    ("inflation_pct", "float", "Egypt inflation, consumer prices (annual %), World Bank FP.CPI.TOTL.ZG, by year; empty if not published yet", "33.9"),
    ("fx_egp_per_usd", "float", "Official exchange rate, EGP per US$, World Bank PA.NUS.FCRF, by year; empty if not published yet", "47.1"),
]


def data_dictionary(final: pd.DataFrame) -> pd.DataFrame:
    d = pd.DataFrame(DICTIONARY, columns=["column", "type", "description", "example"])
    return d[d["column"].isin(final.columns)].reset_index(drop=True)


def source_evaluation(stats: dict) -> str:
    return f"""# Source evaluation

Scores: 1 (weak) - 5 (strong). Every count in this table is computed by the pipeline from the registered raw files of this run.

| Criterion | FAO FPMA price export | World Bank indicators API | Wikipedia Subdivisions of Egypt |
|---|---|---|---|
| Reliability (who publishes, how) | 5 - UN agency (GIEWS), official national price collection | 5 - World Bank, documented versioned API | 3 - community edited, can change any day |
| Readability (machine friendliness) | 2 - wide export with descriptive column names that pack country/price type/market/commodity/unit; blank cells mean no observation | 4 - JSON, but paged and values nested | 2 - HTML table with footnotes and totals |
| Cleanliness | 3 - {stats['fao_missing_pct']:.1f}% of the melted commodity observations have no published price; {stats['fao_rejected']} rows rejected | 4 - {stats['wb_empty']} empty values among the published yearly records (2026 is not published, so no 2026 row exists) | 3 - {stats['gov_footnotes']} name(s) with footnote markers; one "Total" row |
| Longevity (will it exist next year) | 4 - the FPMA tool is maintained, but the export layout can change | 5 - stable API v2 | 3 - page layout may change; cached copy protects the run |

## What this export actually contains (measured, not assumed)
- The downloaded Egypt snapshot has **{stats['fao_date_rows']} monthly date rows** and **{stats['fao_n_series']} commodity columns**: {stats['fao_commodities']}.
- All five columns are the **National Average, RETAIL** series in **EGP/Kg**. The snapshot therefore has **no governorate-level market prices, no wholesale series, no bread and no cooking-oil series**.
- This is a source limitation, not a cleaning failure. Missing series are documented in the README and in `validation_report.md`; they are **never invented**.
- The export has **no description rows above its header** (the reader still detects and skips them when they exist; `tests/` proves it with a file that has 5 of them), so this file's header sits on line 1.
- Dates are written **month-first** (`10/01/2026` = 1 October 2026). Evidence: the rows run in a strictly descending monthly sequence, and the FPMA series-metadata file (`data/raw/incoming/fao_series_metadata_export.csv`) states the coverage "Jan-15 - Oct-26", which is exactly the {stats['fao_date_rows']} monthly rows found.
- **Rice (packaged) starts in Jan-17, Wheat in Oct-20** (same metadata file). That is why the two rice variants are kept as two products: merging them would create a fake 53% jump in January 2017.
- **How the file was obtained.** The FPMA tool is an interactive web page: the file is produced by its Export button, so it is saved once into `data/raw/incoming/` and the download step copies it to a dated snapshot, hashes it and registers it in `MANIFEST.csv`. If `fao.download_url` in `config.yaml` is filled, the step downloads that URL instead. The World Bank API and Wikipedia are fetched by code.
- **FAOSTAT CPI** is the optional extra the assignment allows when the Egypt series are too few. It was not added: {stats['fao_n_series']} national series x {stats['fao_date_rows']} months are enough for the month x commodity table, year-over-year change and the yearly joins, and a CPI is a national index (general / food) that adds no market, wholesale, bread or oil prices. It stays the documented dead-source fallback.

## Why each source was chosen
- **FAO FPMA**: authoritative monthly staple-food retail prices for Egypt; this snapshot provides {stats['fao_n_series']} national retail series (packaged and unpackaged rice stay two separate products).
- **World Bank API**: standard source for inflation and exchange rate, so the macro context is citable.
- **Wikipedia**: the free, structured list of governorates needed to place markets; fallback = CAPMAS governorate list.

## Known defects handled
FAO: wide layout (one column per commodity) melted to tidy rows; descriptive header detected; blank prices rejected with a reason; missing months left as gaps. World Bank: paging, nested values, and no row yet for 2026 (the yearly join leaves those months NaN, never filled).
Wikipedia: footnote markers, the "Total" row, name spelling differences from market names, and a cached/hashed snapshot for reproducibility.

## Dead-source plan
If a source stops working, switch to an equivalent source with the same kind of defects (FAOSTAT CPI bulk file for FAO; IMF/FRED for
indicators; another Wikipedia language edition for governorates) and document the switch here.
"""


def row_counts_block(c: dict) -> str:
    return f"""<!-- ROW_COUNTS_START -->
| Source | Raw rows | Rejected | Used in final | Notes |
|---|---|---|---|---|
| FAO FPMA export | {c['fao_raw']} observations | {c['fao_rejected']} | {c['fao_clean']} clean price rows ({c['fao_extreme_left_out']} flagged-extreme left out of the aggregate) -> {c['monthly_rows']} monthly rows | {c.get('fao_date_rows', '?')} date rows x {c.get('fao_n_series', '?')} commodity columns = {c['fao_raw']} observations; raw = rejected + clean ({c['fao_raw']} = {c['fao_rejected']} + {c['fao_clean']}) |
| World Bank API | {c['wb_raw']} | 0 | {c['wb_raw']} ({c['wb_empty']} empty values kept as NaN) | {c['wb_pages']} pages, no rows dropped |
| Wikipedia table | {c['gov_raw']} | {c['gov_rejected']} | {c['gov_final']} governorates | footnotes/commas cleaned, not dropped |

Final dataset: **{c['monthly_rows']} rows x {c['final_cols']} columns** (`data/final/egypt_food_prices_monthly.csv`).
Generated {c['when']} UTC.
<!-- ROW_COUNTS_END -->"""


def figures_block(notes: list[tuple[str, str]]) -> str:
    """Six figure findings, generated from the run that produced the figures."""
    lines = ["<!-- FIGURES_START -->"]
    for i, (fn, text) in enumerate(notes, 1):
        lines += [f"{i}. **`{fn}`** - {text}"]
    lines.append("<!-- FIGURES_END -->")
    return "\n".join(lines)


def patch_readme(readme_path, block: str, start: str = "ROW_COUNTS_START", end: str = "ROW_COUNTS_END") -> None:
    txt = readme_path.read_text(encoding="utf-8")
    pattern = rf"<!-- {re.escape(start)} -->.*?<!-- {re.escape(end)} -->"
    if not re.search(pattern, txt, flags=re.S):
        raise ValueError(f"README is missing the {start}/{end} markers")
    new = re.sub(pattern, lambda m: block, txt, flags=re.S)
    readme_path.write_text(new, encoding="utf-8")
