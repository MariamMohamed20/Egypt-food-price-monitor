# Data quality report

All numbers are computed by the pipeline from the raw files.

## 1. FAO FPMA export

- description rows skipped above the header: **0**
- raw date rows: **142** -> **710** commodity observations after the wide-to-long melt
- raw columns: **7** (`iso3_country_code`; `Date`; `Egypt, RETAIL, National Average, Rice (packaged), EGP/Kg`; `Egypt, RETAIL, National Average, Rice (unpackaged), EGP/Kg`; `Egypt, RETAIL, National Average, Sugar, EGP/Kg`; `Egypt, RETAIL, National Average, Wheat, EGP/Kg`; `Egypt, RETAIL, National Average, Wheat (flour), EGP/Kg`)
- exact duplicate rows: **0**
- price not numeric / missing: **100** (14.1% of observations)
- price range (as published, before any unit conversion): min **3.90**, median **14.50**, max **46.10**
- distinct source series: **5**; distinct units: **1** (Kg)

Share of missing values per raw column (%):

| column | missing_% |
|---|---|
| iso3_country_code | 100.0 |
| Date | 0.0 |
| Egypt, RETAIL, National Average, Rice (packaged), EGP/Kg | 16.9 |
| Egypt, RETAIL, National Average, Rice (unpackaged), EGP/Kg | 0.7 |
| Egypt, RETAIL, National Average, Sugar, EGP/Kg | 0.7 |
| Egypt, RETAIL, National Average, Wheat, EGP/Kg | 51.41 |
| Egypt, RETAIL, National Average, Wheat (flour), EGP/Kg | 0.7 |

## 2. World Bank API

- inflation_pct: **3 pages**, **26 records**, empty values: **0** (latest year with a value: 2025)
- fx_egp_per_usd: **3 pages**, **26 records**, empty values: **0** (latest year with a value: 2025)

## 3. Wikipedia governorates table

- rows scraped: **28**; rows with a footnote marker like [1]: **1**
- population written with commas: **28**

## 4. After cleaning

- price rows kept: **610**, rejected: **100** (reasons below)

| reason | rows |
|---|---|
| price missing or not a number | 100 |

- rows flagged extreme (kept, flagged): **0**

Figures: see `reports/figures/` (fig4 = missing values before/after, fig5 = price distribution before/after).


## 5. Missing-value policy (written rule + what it did)

1. **A blank or non-numeric price is never filled, interpolated or carried forward.** The observation is rejected with the reason `price missing or not a number` (**100** rows, all saved in `data/rejected/fao_rejected.csv`).
2. **The month stays a gap.** Months without a price are absent from the monthly table; the line chart leaves them blank and year-over-year is empty when the same month one year earlier has no price.
3. **Blanks that sit before a series begins are not gaps.** A series such as packaged rice (starts Jan 2017) or wheat (starts Oct 2020) is only compared inside its own first-to-last range.
4. **World Bank empty values stay empty** (config `worldbank.ffill_max_years: 0`): **0** empty yearly values are kept as NaN, never copied from an earlier year.
5. **Why:** filling a price series invents data that FAO never published and hides real collection gaps from the people who use the table to detect price shocks.

Gap months inside each series' own range (after cleaning):

| series | first_month | last_month | months_with_price | gap_months_inside_range |
|---|---|---|---|---|
| National - Rice (packaged) - Retail | 2017-01 | 2026-10 | 118 | 0 |
| National - Rice (unpackaged) - Retail | 2015-01 | 2026-10 | 141 | 1 |
| National - Sugar - Retail | 2015-01 | 2026-10 | 141 | 1 |
| National - Wheat (flour) - Retail | 2015-01 | 2026-10 | 141 | 1 |
| National - Wheat - Retail | 2020-10 | 2026-10 | 69 | 4 |
