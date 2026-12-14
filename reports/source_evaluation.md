# Source evaluation

Scores: 1 (weak) - 5 (strong). Every count in this table is computed by the pipeline from the registered raw files of this run.

| Criterion | FAO FPMA price export | World Bank indicators API | Wikipedia Subdivisions of Egypt |
|---|---|---|---|
| Reliability (who publishes, how) | 5 - UN agency (GIEWS), official national price collection | 5 - World Bank, documented versioned API | 3 - community edited, can change any day |
| Readability (machine friendliness) | 2 - wide export with descriptive column names that pack country/price type/market/commodity/unit; blank cells mean no observation | 4 - JSON, but paged and values nested | 2 - HTML table with footnotes and totals |
| Cleanliness | 3 - 14.1% of the melted commodity observations have no published price; 100 rows rejected | 4 - 0 empty values among the published yearly records (2026 is not published, so no 2026 row exists) | 3 - 1 name(s) with footnote markers; one "Total" row |
| Longevity (will it exist next year) | 4 - the FPMA tool is maintained, but the export layout can change | 5 - stable API v2 | 3 - page layout may change; cached copy protects the run |

## What this export actually contains (measured, not assumed)
- The downloaded Egypt snapshot has **142 monthly date rows** and **5 commodity columns**: Rice (packaged), Rice (unpackaged), Sugar, Wheat, Wheat (flour).
- All five columns are the **National Average, RETAIL** series in **EGP/Kg**. The snapshot therefore has **no governorate-level market prices, no wholesale series, no bread and no cooking-oil series**.
- This is a source limitation, not a cleaning failure. Missing series are documented in the README and in `validation_report.md`; they are **never invented**.
- The export has **no description rows above its header** (the reader still detects and skips them when they exist; `tests/` proves it with a file that has 5 of them), so this file's header sits on line 1.
- Dates are written **month-first** (`10/01/2026` = 1 October 2026). Evidence: the rows run in a strictly descending monthly sequence, and the FPMA series-metadata file (`data/raw/incoming/fao_series_metadata_export.csv`) states the coverage "Jan-15 - Oct-26", which is exactly the 142 monthly rows found.
- **Rice (packaged) starts in Jan-17, Wheat in Oct-20** (same metadata file). That is why the two rice variants are kept as two products: merging them would create a fake 53% jump in January 2017.
- **How the file was obtained.** The FPMA tool is an interactive web page: the file is produced by its Export button, so it is saved once into `data/raw/incoming/` and the download step copies it to a dated snapshot, hashes it and registers it in `MANIFEST.csv`. If `fao.download_url` in `config.yaml` is filled, the step downloads that URL instead. The World Bank API and Wikipedia are fetched by code.
- **FAOSTAT CPI** is the optional extra the assignment allows when the Egypt series are too few. It was not added: 5 national series x 142 months are enough for the month x commodity table, year-over-year change and the yearly joins, and a CPI is a national index (general / food) that adds no market, wholesale, bread or oil prices. It stays the documented dead-source fallback.

## Why each source was chosen
- **FAO FPMA**: authoritative monthly staple-food retail prices for Egypt; this snapshot provides 5 national retail series (packaged and unpackaged rice stay two separate products).
- **World Bank API**: standard source for inflation and exchange rate, so the macro context is citable.
- **Wikipedia**: the free, structured list of governorates needed to place markets; fallback = CAPMAS governorate list.

## Known defects handled
FAO: wide layout (one column per commodity) melted to tidy rows; descriptive header detected; blank prices rejected with a reason; missing months left as gaps. World Bank: paging, nested values, and no row yet for 2026 (the yearly join leaves those months NaN, never filled).
Wikipedia: footnote markers, the "Total" row, name spelling differences from market names, and a cached/hashed snapshot for reproducibility.

## Dead-source plan
If a source stops working, switch to an equivalent source with the same kind of defects (FAOSTAT CPI bulk file for FAO; IMF/FRED for
indicators; another Wikipedia language edition for governorates) and document the switch here.
