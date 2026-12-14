# Extras (bonus) - outside the pipeline

Two additions built **only on the published dataset** `data/final/egypt_food_prices_monthly.csv`. Nothing in `src/`
imports them, and `python -m src.pipeline` does not run them, so the one-command run, the row counts and the hashes are unaffected.
They answer the project's own scenario: *"spot price shocks early"*.

## 1. Forecast with a backtest (`extras/forecast_backtest.py`)
```bash
python -m extras.forecast_backtest        # writes extras/output/*.csv and a figure
```
Three beginner-friendly models forecast each commodity 1 and 3 months ahead: **Naive** (uses the last observed price),
**KNN Regression** (compares the latest three-month price pattern with similar patterns in the past) and
**Decision Tree Regression** (learns simple prediction rules from the previous three monthly prices).
KNN uses up to five nearest historical patterns; the decision tree is limited to depth four to keep it understandable.
Both machine-learning models are trained only on historical windows available at each backtest origin and recursively predict multiple months ahead.
They are tested with a **rolling-origin backtest**: start with 36 months of history, forecast, move one month, repeat.
Every model is scored on the same months and may only use data up to the forecast date (a test proves the future is never used).

**Result:** In the current rolling-origin backtest, Naive has the lowest 1-month MAE for all five commodities. KNN Regression and Decision Tree Regression are included as alternative approaches, but the backtest does not show that a more complex method automatically performs better.
The honest conclusion is that useful forecasts here are short-term and modest. The forecast for the next month is in `forecast_next_month.csv`.

## 2. Price-shock detector (`extras/shocks.py`)
A month is flagged when its one-month change is at least **3.5 robust standard deviations** from the previous 24 monthly changes
(median and MAD, past months only) **and** at least 5% in size; HIGH = 15% or more. Gaps never create a fake change.
Result: **50 flagged months** (12 HIGH, 38 MEDIUM; 43 rises, 7 falls), clustered in 2016-17 (9) and 2022-23 (26). These coincide with the late-2016
currency float and the early-2022 price surge, but this data alone does not prove the cause. Output: `extras/output/price_shocks.csv`.

## 3. Offline dashboard (`extras/dashboard/food_price_dashboard.html`)
```bash
python -m extras.build_dashboard          # rebuilds the HTML from the dataset
```
One self-contained file: **double-click to open, no server, no internet.** Pick a commodity, switch between nominal EGP, inflation-adjusted EGP
and USD, see the shocks on the line, the shock tables, the tested forecast and the backtest table.

**Limits (also stated on the page):** the real and USD prices are *approximate*: the World Bank gives yearly values, placed at mid-year, interpolated
between years and held flat after the last published year (2025). Shocks are always detected on nominal prices. National retail averages only.

## Tests
`python -m pytest tests/test_extras.py` - planted shock found, no look-ahead (shocks and forecasts), gaps never invent changes, the backtest compares the selected models on identical forecast origins, real/USD conversion, the HTML is complete and loads no external file.

## Defense answers
- **Why median/MAD, not mean/standard deviation?** One earlier shock would inflate a standard deviation and hide the next one; median and MAD ignore it.
- **Why do you say the forecast is weak?** The backtest shows the Naive model wins for these data; reporting that is more honest than presenting a more complex model that does not beat it.
- **How do you know there is no data leakage?** Each forecast gets only `series[: origin + 1]`; `test_backtest_scores_every_model_on_the_same_origins_and_ignores_the_future` rewrites the last 10 months and checks earlier forecasts do not change.
