# Egyptian Food Price Monitor — Data Wrangling Project 1

## 1. Question
Which staple foods (wheat flour, rice, bread, sugar, oil) became more expensive in Egypt, month by month, and how does that compare with inflation and the exchange rate?
The pipeline produces one clean monthly table; retail and wholesale are kept apart when both exist, and every market is mapped to its governorate (national series stay `national` instead of being given a fake governorate). **Personal twist (from the instructor):** **[FILL IN before submitting - also set `project.personal_twist` and, if it is a date window, `window` in `config.yaml`]**.

## 2. Sources
| Source | What it contains | Main defects | 
|---|---|---|
| FAO FPMA price export (file) | national-average retail prices per commodity and month (EGP/kg), wide layout | wide layout (one column per commodity, descriptive header; no description rows in this export, the reader still skips them if present), blank months, no bread/oil/wholesale/market series |
| World Bank indicators API | inflation (FP.CPI.TOTL.ZG) and exchange rate (PA.NUS.FCRF) | paged results (3 pages per indicator), values nested inside the JSON, no value yet for the latest year (the API returns no 2026 row) |
| Wikipedia "Subdivisions of Egypt" (scraped) | governorates, population and area | footnote markers, a "Total" row, different spelling from market names |

Details and scores: `reports/source_evaluation.md`.

## 3. How to run
```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
# edit config.yaml first: project.team, project.contact_email, project.personal_twist, window
python -m src.download                 # one-time: save the FAO export, call the World Bank API, scrape Wikipedia -> data/raw + MANIFEST.csv
python -m src.pipeline                 # THE one command: offline, from the saved raw data (checks the hashes first)
```
No API key is needed. `python -m src.download --sample 10` is the 10-record demo (it writes only to `demo_run/`, never to `data/raw`). `notebooks/food_price_monitor_walkthrough.ipynb` shows every stage with its output (exploration only: the pipeline does not use it). Tests: `python -m pytest tests`. More detail: `GUIDE.md`. Bonus work outside the pipeline (forecast backtest, shock detector, offline dashboard): `extras/README.md`.

## 4. Row counts (auto)
<!-- ROW_COUNTS_START -->
| Source | Raw rows | Rejected | Used in final | Notes |
|---|---|---|---|---|
| FAO FPMA export | 710 observations | 100 | 610 clean price rows (0 flagged-extreme left out of the aggregate) -> 610 monthly rows | 142 date rows x 5 commodity columns = 710 observations; raw = rejected + clean (710 = 100 + 610) |
| World Bank API | 52 | 0 | 52 (0 empty values kept as NaN) | 6 pages, no rows dropped |
| Wikipedia table | 28 | 1 | 27 governorates | footnotes/commas cleaned, not dropped |

Final dataset: **610 rows x 19 columns** (`data/final/egypt_food_prices_monthly.csv`).
Generated 2026-12-13T09:40:33Z UTC.
<!-- ROW_COUNTS_END -->

## 5. Key cleaning decisions
1. **Detect the real header and melt the wide export.** The FAO file has one row per month and one column per commodity (`Egypt, RETAIL, National Average, Wheat (flour), EGP/Kg`). The reader parses that header into market / commodity / price type / unit and melts it to tidy rows, so the header is never hard-coded.
2. **Missing-value policy:** a missing price is never filled or interpolated; the row is rejected with a reason and the month stays a gap (charts show gaps). Missing World Bank years stay empty (`ffill_max_years: 0`).
3. **One unit per commodity** (kg; oil per litre) using the reviewed `unit_conversion_table.csv`; unknown units (e.g. "bag") are rejected, not guessed. A mass↔volume density is applied **only to oil**, never silently to another commodity.
4. **Commodity mapping is explicit:** `Wheat (flour)` maps to `wheat flour` and `Wheat` maps to `wheat` because the longer keyword is checked first. `Rice (packaged)` and `Rice (unpackaged)` are different products (11.0 vs 7.55 EGP/kg in Jan 2017) and stay separate commodities: merging them made the rice price jump 53% in Jan 2017 only because packaged rice entered the median. Retail and wholesale are never mixed either.
5. **Median, not mean,** for the monthly price (a single wrong price must not move it); extreme prices are flagged against the series' own 13-month rolling median, and flagged rows are left out of the aggregate but kept in the cleaned file.
6. **Place names:** normalize (Al-/El-/"Governorate"/accents), then manual list → exact → fuzzy (accept ≥ 0.85, review < 0.93). Every decision is in `data/final/market_governorate_match_review.csv`; national series are labelled `national`, never given a fake governorate.
7. **Year-over-year** is computed on a complete monthly calendar so a missing month can never shift the comparison.
8. **Dates:** explicit formats only (no guessing), month-first `%m/%d/%Y` is listed before `%d/%m/%Y` so `10/01/2026` becomes **October 2026** (proved by the descending monthly sequence), invalid dates are rejected, and all timestamps are UTC (source dates have no time zone → read as 00:00 UTC).

## 6. Figures
The six figures are in `reports/figures/`; each finding below is generated from the same run and copied automatically. Full-size images and the same findings are in `reports/visualization_notes.md`.

<!-- FIGURES_START -->
1. **`fig1_wheat_rice_retail_prices.png`** - First to last published month, EGP/kg: wheat flour 4.20 -> 24.18 (+476%, 2015-01 to 2026-10); rice unpackaged 3.90 -> 29.71 (+662%, 2015-01 to 2026-10); rice packaged 11.00 -> 39.07 (+255%, 2017-01 to 2026-10). 26 month-values are missing and drawn as gaps, never interpolated.
2. **`fig2_prices_before_after_unit_conversion.png`** - Units present in the data: Kg; 0 of 610 prices needed a conversion factor other than 1.0 (every series is already quoted per kg, so the boxes are identical; the unit tests cover the 100 kg, tonne and litre cases). The largest max/min ratio inside one commodity is 9.2x before and 9.2x after conversion.
3. **`fig3_yoy_change_latest_month.png`** - wheat (2026-10) rose most (+7.8% year over year) and sugar (2026-10) least (-5.7%).
4. **`fig4_missing_before_after.png`** - Cleaning removed every missing price (`price`: 14.1% missing before, 0.0% after), with each dropped row saved in data/rejected. The gaps that remain are in columns added later: 'governorate_population' 100.0% (national series have no governorate), and `yoy_pct` / World Bank columns where no earlier year or no published value exists.
5. **`fig5_price_distribution_before_after.png`** - Cleaning removed 100 blank cells (nothing was filled) and changed the unit of 0 values, so the median stays 14.50 -> 14.50 EGP. Prices span 3.90 to 46.10 EGP per kg/litre, with 0 observations flagged as extreme.
6. **`fig6_merge_match_counts.png`** - 0 governorates matched a market; 27 governorates have no market in the price data; 1 national series and 0 unmatched markets.
<!-- FIGURES_END -->

## 7. Limitations
- **The real FAO export contains only National Average retail series in EGP/kg**: Rice (packaged), Rice (unpackaged), Sugar, Wheat, and Wheat (flour). It has **no bread, no cooking oil, no wholesale observations, and no governorate-level market prices**. These series are documented in `reports/validation_report.md` as expected source limitations; no observations were invented.
- Because every price is national, the market→governorate review has one row (`National → national`) and the merge chart shows 27 governorates with no market. The matching code (manual map, exact key, fuzzy threshold) is implemented and unit-tested, but the real snapshot cannot exercise it.
- Wheat grain is partially observed (about half the months are blank, series starts Oct 2020) and packaged rice starts Jan 2017; those months remain gaps rather than being filled. FAOSTAT CPI (the optional extra named in the assignment) was not added: it is a national index and adds no market, wholesale, bread or oil prices (see `reports/source_evaluation.md`).
- Yearly World Bank indicators are attached to every month of a year, so they cannot show within-year shocks; 2026 is not published yet, so it stays empty.
- The FAO FPMA tool is an interactive page: its file comes from the tool's Export button (saved in `data/raw/incoming/`) and the download step then copies it to a dated snapshot, hashes it and registers it. The World Bank API and Wikipedia are fetched by code.
- Dates carry no time zone in the source; month-level analysis is not affected. Month-first parsing is a documented data decision, not an automatic guess.
- Wikipedia can change; the scraped page is cached and hashed, so results are reproducible but may drift from the live page.

## 8. Team roles
| # | Role | Files |
|---|---|---|
| 1 | Files & profiling lead | `src/readers.py` (FAO part), `src/profile.py`, `data/raw/MANIFEST.csv`, `reports/data_quality_report.md`, `reports/source_evaluation.md` |
| 2 | API & integration lead | `src/download.py` (World Bank), `src/integrate.py`, `reports/integration_report.md` |
| 3 | Scraping & text lead | `src/download.py` (Wikipedia), `src/text_features.py`, `src/readers.py` (Wikipedia) |
| 4 | Cleaning lead | `src/clean.py`, `reports/cleaning_changelog.csv`, `data/rejected/` |
| 5 | Dates & transformation lead | `src/dates.py`, `src/transform.py`, `src/visualize.py`, `reports/figures/` |
| 6 | Validation & publishing lead | `src/validate.py`, `src/utils.py`, `src/pipeline.py`, `src/reports.py`, `config.yaml`, `schedule.md`, this README |
