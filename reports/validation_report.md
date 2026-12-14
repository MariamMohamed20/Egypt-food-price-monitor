# Validation report

Checks marked `error` must pass. `warning` items are reported but are not hidden. `expected limitation` items describe source gaps and are documented in the README.

**34 of 34 checks passed.** Error failures: **0**. Warnings: **0**. Expected source limitations: **5**.

| check | severity | status | passed | failing_rows | note |
|---|---|---|---|---|---|
| price is above zero | error | pass | True | 0 | published price must be positive |
| month is present and inside the configured window | error | pass | True | 0 | window 2015-01..2026-12 |
| every market is matched to a governorate or marked national | error | pass | True | 0 | national series must be labelled 'national', never silently dropped |
| no duplicate month x market x commodity x price_type | error | pass | True | 0 |  |
| commodity is in the configured scope | error | pass | True | 0 | Wheat and Wheat (flour) are distinct canonical commodities |
| price type is retail or wholesale | error | pass | True | 0 |  |
| one target unit per commodity | error | pass | True | 0 |  |
| unit is kg or litre | error | pass | True | 0 |  |
| currency is EGP | error | pass | True | 0 |  |
| no missing price in the final dataset | error | pass | True | 0 |  |
| n_obs >= 1 on every row | error | pass | True | 0 |  |
| final dataset has the required columns | error | pass | True | 0 |  |
| all parsed dates use one configured format | warning | pass | True | 0 | %m/%d/%Y |
| year-over-year change is plausible (abs <= configured max %) | warning | pass | True | 0 | max 500% |
| row reconciliation: raw observations = clean + rejected | error | pass | True | 0 | 710 = 610 + 100 |
| aggregation reconciles: sum(n_obs) + flagged-extreme rows left out = clean rows | error | pass | True | 0 | 610 + 0 = 610 |
| governorate list has 25-30 governorates (Egypt has 27) | error | pass | True | 0 | 27 governorates |
| governorate names are unique | error | pass | True | 0 |  |
| no non-national market is left without a governorate | error | pass | True | 0 | market-level source data would be needed to exercise this path |
| no fuzzy match needs manual review | warning | pass | True | 0 |  |
| many-to-one merges did not change the row count | error | pass | True | 0 |  |
| both World Bank indicators are present | error | pass | True | 0 | fx_egp_per_usd, inflation_pct |
| World Bank values are unique per indicator x year | error | pass | True | 0 |  |
| World Bank years are inside the configured date range | error | pass | True | 0 |  |
| World Bank data does not contain a fabricated future year | error | pass | True | 0 | fx_egp_per_usd: 2025, inflation_pct: 2025 |
| source rows are non-empty | error | pass | True | 0 | 142 monthly source rows |
| raw files match the hashes in MANIFEST.csv | error | pass | True | 0 | 8 registered files |
| unregistered files are not processed (inbox files may stay unregistered) | warning | pass | True | 0 | none |
| commodities expected from the assignment are present | warning | pass | True | 0 | absent: bread, oil |
| source limitation: bread is not published in this FAO export | info | expected limitation | True | 0 | documented in README limitations; no observations were invented |
| source limitation: oil is not published in this FAO export | info | expected limitation | True | 0 | documented in README limitations; no observations were invented |
| source limitation: no wholesale observations are available | info | expected limitation | True | 0 | retail and wholesale are kept separate; the export contains retail only |
| source limitation: no market-level observations are available | info | expected limitation | True | 0 | all prices are National Average; governorate merge therefore has 0 matched markets |
| source limitation: FAOSTAT CPI (optional extra named in the assignment) was not added | info | expected limitation | True | 0 | 141 monthly dates are available per series; a CPI is a national index and cannot add market, wholesale or bread/oil prices (see source_evaluation.md) |
