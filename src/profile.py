"""Stage 2 - Profiling -> reports/data_quality_report.md with REAL numbers. (Owner: files & profiling lead)"""
from __future__ import annotations

import pandas as pd

from .utils import md_table


def missing_share(df: pd.DataFrame) -> pd.Series:
    return (df.isna() | (df.astype(str).apply(lambda s: s.str.strip()) == "")).mean().mul(100).round(2)


def profile_report(fao_raw: pd.DataFrame, fao_std: pd.DataFrame, wb: pd.DataFrame, gov_raw: pd.DataFrame,
                   header_idx: int, info: dict, clean: pd.DataFrame, rejected: pd.DataFrame) -> str:
    price = pd.to_numeric(fao_std["price"].astype("string").str.replace(",", "", regex=False), errors="coerce")
    n_footnotes = int(gov_raw["governorate_raw"].str.contains(r"\[").sum())
    n_commas = int(gov_raw["population_raw"].str.contains(",").sum())
    L = ["# Data quality report", "", "All numbers are computed by the pipeline from the raw files.", "",
         "## 1. FAO FPMA export", "",
         f"- description rows skipped above the header: **{header_idx}**",
         f"- raw date rows: **{len(fao_raw)}** -> **{len(fao_std)}** commodity observations after the wide-to-long melt",
         f"- raw columns: **{len(fao_raw.columns)}** ({'; '.join(f'`{c}`' for c in fao_raw.columns)})",
         f"- exact duplicate rows: **{int(fao_std.duplicated().sum())}**",
         f"- price not numeric / missing: **{int(price.isna().sum())}** ({price.isna().mean()*100:.1f}% of observations)",
         f"- price range (as published, before any unit conversion): min **{price.min():.2f}**, median **{price.median():.2f}**, max **{price.max():.2f}**",
         f"- distinct source series: **{fao_std['series'].nunique()}**; distinct units: **{fao_std['unit'].nunique()}** ({', '.join(map(str, fao_std['unit'].dropna().unique()[:8]))})",
         "", "Share of missing values per raw column (%):", "", md_table(missing_share(fao_raw).rename("missing_%").reset_index().rename(columns={"index": "column"})), "",
         "## 2. World Bank API", ""]
    for k, v in info.items():
        L.append(f"- {k}: **{v['pages']} pages**, **{v['records']} records**, empty values: **{int(wb[wb.indicator_name == k]['value'].isna().sum())}**"
                 f" (latest year with a value: {int(wb[(wb.indicator_name == k) & wb.value.notna()]['year'].max())})")
    L += ["", "## 3. Wikipedia governorates table", "",
          f"- rows scraped: **{len(gov_raw)}**; rows with a footnote marker like [1]: **{n_footnotes}**",
          f"- population written with commas: **{n_commas}**", "",
          "## 4. After cleaning", "",
          f"- price rows kept: **{len(clean)}**, rejected: **{len(rejected)}** (reasons below)", "",
          md_table(rejected["rejected_reason"].value_counts().rename_axis("reason").reset_index(name="rows")), "",
          f"- rows flagged extreme (kept, flagged): **{int(clean['is_extreme'].sum())}**",
          "", "Figures: see `reports/figures/` (fig4 = missing values before/after, fig5 = price distribution before/after).", ""]
    L += _missing_policy(fao_std, clean, wb)
    return "\n".join(L)


def _missing_policy(fao_std: pd.DataFrame, clean: pd.DataFrame, wb: pd.DataFrame) -> list[str]:
    """Written missing-value policy + the numbers it produced (calendar gaps are counted, never filled)."""
    price = pd.to_numeric(fao_std["price"].astype("string").str.replace(",", "", regex=False), errors="coerce")
    rows = []
    for series, g in clean.groupby("series"):
        months = pd.PeriodIndex(g["month"].dt.tz_localize(None), freq="M").unique()
        span = pd.period_range(months.min(), months.max(), freq="M")
        rows.append({"series": series, "first_month": str(months.min()), "last_month": str(months.max()),
                     "months_with_price": len(months), "gap_months_inside_range": len(span.difference(months))})
    gaps = pd.DataFrame(rows).sort_values("series")
    wb_empty = int(wb["value"].isna().sum())
    return ["", "## 5. Missing-value policy (written rule + what it did)", "",
            "1. **A blank or non-numeric price is never filled, interpolated or carried forward.** The observation is rejected with the reason "
            f"`price missing or not a number` (**{int(price.isna().sum())}** rows, all saved in `data/rejected/fao_rejected.csv`).",
            "2. **The month stays a gap.** Months without a price are absent from the monthly table; the line chart leaves them blank and "
            "year-over-year is empty when the same month one year earlier has no price.",
            "3. **Blanks that sit before a series begins are not gaps.** A series such as packaged rice (starts Jan 2017) or wheat (starts Oct 2020) "
            "is only compared inside its own first-to-last range.",
            f"4. **World Bank empty values stay empty** (config `worldbank.ffill_max_years: 0`): **{wb_empty}** empty yearly values are kept as NaN, "
            "never copied from an earlier year.",
            "5. **Why:** filling a price series invents data that FAO never published and hides real collection gaps from the people who use "
            "the table to detect price shocks.", "",
            "Gap months inside each series' own range (after cleaning):", "", md_table(gaps), ""]
