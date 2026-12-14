# GUIDE — what this project is, how to run it, how to test every requirement

## The idea in plain words
You build a **machine** (a Python program) that takes three messy public sources and produces one clean monthly table of food prices in Egypt.

1. **Download** the three sources and save them untouched (`data/raw`) with a fingerprint (SHA-256 hash) of each file, so nobody can say you edited the raw data.
2. **Read** them: FAO file (skip the title lines above the table), World Bank API (page by page, values hidden inside nested JSON), Wikipedia table (remove `[1]` footnotes and commas).
3. **Clean**: split the series name ("Cairo - Rice - Retail") into market / commodity / price type; convert every price to one unit (kg or litre); reject bad rows **but save them with a reason**; flag extreme prices.
4. **Transform**: dates → months in UTC; one price per month × market × commodity × price type (the median); year-over-year change.
5. **Integrate**: attach the governorate to each market (fuzzy name matching) and the yearly inflation + exchange rate by year. Each merge prints how many rows matched.
6. **Validate**: 30+ automatic checks, split into errors, warnings and expected source limitations → `reports/validation_report.md`.
7. **Publish**: final CSV, data dictionary, 6 figures, reports, log file — all with **one command**.

## What was actually tested
- The whole pipeline was run end-to-end on the **real registered snapshots** in `data/raw`: 142 monthly FAO date rows (5 commodity columns), 2 World Bank indicators × 3 pages each, and the Wikipedia governorates table. The reports in `reports/` contain the real numbers from that run.
- The same pipeline was also run on a **synthetic demo dataset** built to look like the real sources (description rows, mixed units, bad dates, duplicates, missing prices, an extreme price, paged JSON, footnotes). The demo never touches `README.md`.
- The pytest suite covers the wide FAO export, month-first dates, commodity mapping, unit conversion, rejection/reconciliation, aggregation, year-over-year across a missing month, governorate matching, manifest hashes, World Bank paging/nesting, integration merges, validation severities and the six figures.
- **Real source facts, not assumptions:** the FAO Egypt snapshot is wide (`Date` + five `Egypt, RETAIL, National Average, <commodity>, EGP/Kg` columns) and is entirely **national-average retail**: no bread, no oil, no wholesale and no market-level prices. Those gaps are reported as expected source limitations and are never filled. **Its header is on line 1: there are 0 description rows to skip in this file** (the pack lists them as a possible defect; the reader handles N of them and a test proves it).
- The FPMA tool does not expose a documented public file URL. `config.yaml → fao.download_url` can be set; otherwise the download step registers the browser export placed in `data/raw/incoming/` (dated name + hash + manifest). World Bank and Wikipedia are fetched by code. **Ask your TA whether the browser export of the FAO file satisfies "fetched by code"; if he wants code, open the tool, press Export with the browser Network tab open, copy the file URL into `fao.download_url`, and run `python -m src.download`.**

## Setup (once)
```bash
cd team_XX_egypt_food_price_monitor
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt      # needs Python 3.11 or newer
```
Edit `config.yaml`: `project.team`, `project.contact_email` (required by the ethics rule; the download step refuses to run while it says CHANGE_ME), `project.personal_twist`, `window` (if your twist is a date window), and `fao.download_url` or use `data/raw/incoming/`. Changing `window` changes the row counts: re-run `python -m src.pipeline` so the README row counts match.

## A) Test everything first WITHOUT internet (demo data)
```bash
python tests/make_fixtures.py                     # builds demo_run/ + config.demo.yaml (synthetic)
python -m src.pipeline --config config.demo.yaml  # the one command
python -m pytest tests -q                         # 40+ tests
```
Then open `demo_run/reports/` and `demo_run/data/final/`. Delete `demo_run/` and `config.demo.yaml` before submitting. Demo runs never touch your README.

## B) The real run
```bash
python -m src.download          # fetches the 3 sources, writes data/raw/MANIFEST.csv
python -m src.pipeline          # offline; reads only data/raw
```
Look at `reports/validation_report.md` first (failing checks tell you what to look at), then `data/rejected/fao_rejected.csv` (is the reject reason sensible?), then `data/final/market_governorate_match_review.csv` (**you must review the fuzzy matches**; add wrong ones to `manual_market_to_governorate` in the config), then the figures.

## C) Requirement checklist → where to see it
| Requirement | Where |
|---|---|
| 3 sources fetched by code, retries/timeouts, ethical scraper with cache | `src/download.py`, `src/utils.py` (`make_session`), robots.txt check, 2 s delay, cache = skip if page file exists |
| Raw snapshot + manifest with hashes | `data/raw/`, `data/raw/MANIFEST.csv`; verify: pipeline step 0 prints "manifest check" |
| Quality report with real numbers | `reports/data_quality_report.md` |
| Written missing-value policy | README §5.2, `cleaning_changelog.csv` row "missing" |
| Reviewed fuzzy matches | `data/final/market_governorate_match_review.csv` |
| Change log + rejected rows reconcile | `reports/cleaning_changelog.csv`, `data/rejected/`, validation check "raw = clean + rejected" |
| Dates → UTC, invalid dates logged | `src/dates.py`, change-log row "dates", rejected reason "invalid or unrecognised date" |
| Tidy reshaping | `src/transform.py` (long table + wide month × commodity) |
| Tested text features | `src/text_features.py`, `tests/test_units_text_dates.py` |
| Merges check cardinality + counts | `src/integrate.py` (`validate="m:1"`), `reports/integration_report.md` |
| ≥ 8 validation checks | `reports/validation_report.md` (30+ checks, errors/warnings/limitations separated) |
| 6 pandas figures + notes | `reports/figures/`, `reports/visualization_notes.md` |
| One command, logging (UTC), config, README, data dictionary | `python -m src.pipeline`, `logs/pipeline.log`, `config.yaml`, `README.md`, `data/final/data_dictionary.csv` |
| Project-specific deliverables | `data/final/series_name_breakdown.csv`, `unit_conversion_table.csv`, `egypt_food_prices_monthly.csv` |
| Schedule plan | `schedule.md` |

## D) Things only YOU/your team can do
- Get your **personal twist** from the instructor and put it in `config.yaml` + README.
- **Commit to Git from all 6 members across weeks** (one bulk commit is a red flag). Each member should commit their own files (README §8).
- Read `reports/source_evaluation.md` after the real run and correct the judgements to match what you saw.
- Re-hash two raw files by hand before the defense: `sha256sum data/raw/<file>` and compare with `MANIFEST.csv`.
- Every member must be able to explain the whole pipeline and **find the code live** — the defense is 5 of the 10 marks.

## E) Defense questions — short answers and where the code is
1. **Why skip the description rows?** Be honest: in OUR export the header is on line 1 (`profile` reports 0 skipped rows), so nothing is skipped. The reader still scans for the real header instead of hard-coding line 0, because FAO exports can start with title/filter lines; if they do and you read from line 0, pandas either stops with a `ParserError` ("Expected 1 fields in line 5, saw 4") or takes a sentence as the header and makes every column text, so dates and prices can't be parsed or sorted (the notebook shows the crash). Show the test `test_header_row_after_description_rows` (file with 5 description rows) in `tests/test_units_text_dates.py`. → `src/readers.py: find_header_row`, `read_fao_raw`.
2. **How did you split the series name?** Find retail/wholesale by keyword, the commodity by keyword list, and what is left is the market; split only on *spaced* dashes/commas so "Al-Minya" survives. Hard one: `Bread (baladi), Retail, Cairo` (order differs, brackets). → `src/text_features.py: parse_series`, tests in `tests/`.
3. **Last page of the World Bank API?** The first response's metadata says `pages`; the loop `while page <= pages` stops after the last. → `src/download.py: fetch_worldbank`.
4. **Median vs mean?** Median ignores one wrong price. Set `transform.aggregate: mean` in `config.yaml`, re-run `python -m src.pipeline`: only cells with 3+ observations (`n_obs >= 3`) can change (with 1 or 2 values the median and the mean are equal). **In our real data every month x commodity cell has exactly 1 observation (national series only), so NO row changes** - say that, and show `price_median` = `price_mean` in the final CSV; the notebook also proves the 3-observation case on a small example. Both are saved as `price_median` and `price_mean`.
5. **Why separate retail and wholesale?** Different price levels (wholesale is lower); mixing them creates fake jumps whenever the mix of series changes. Same reason packaged and unpackaged rice are two commodities: merged, rice jumped 53% in Jan 2017 when packaged rice started. → `KEYS` in `src/transform.py`, `commodities` in `config.yaml`.
6. **Why plot the summarized table, and months with no data?** Raw rows have different units, markets and duplicates; the table has one comparable value per month. Months with no data become NaN → the line has a **gap**, we never interpolate. → `wide_month_commodity` in `src/transform.py`, fig 1 in `src/visualize.py`.

Other things they may change live: the fuzzy threshold (`cleaning.fuzzy_accept`), the window, the extreme ratio → edit `config.yaml`, re-run (`python -m src.pipeline` takes ~2 seconds).

## F) Traceability (the instructor picks 3 random final rows)
```python
from src.utils import load_config
from src.trace import trace_final_row
cfg = load_config("config.yaml")
trace_final_row(cfg, 123)                                       # by position in the final CSV
trace_final_row(cfg, month="2026-10-01", commodity="sugar")     # or by month + commodity
```
It prints the final row, the raw file line(s) it came from (hash-verified snapshot), and each change-log step that touched it. The notebook has the same demo.

## G) The 10-record sample download (examiner may ask)
`python -m src.download --sample 10` writes only to `demo_run/sample/raw/` (its own manifest). It never changes `data/raw` or `MANIFEST.csv`, so `python -m src.pipeline` afterwards still gives the README row counts.

## H) Notebook
`notebooks/food_price_monitor_walkthrough.ipynb` runs every stage in order with an output under each cell. It is exploration only: `python -m src.pipeline` does not use it.

## I) Extras (bonus, outside the pipeline)
`extras/README.md` explains the forecast backtest, the shock detector and the offline dashboard (`extras/dashboard/food_price_dashboard.html`, double-click to open). They read only `data/final/egypt_food_prices_monthly.csv`; `python -m src.pipeline` never runs them. Rebuild with `python -m extras.forecast_backtest` and `python -m extras.build_dashboard`.
