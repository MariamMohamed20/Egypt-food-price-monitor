# Visualization notes

Findings are generated from the pipeline numbers (never typed by hand).

## fig1_wheat_rice_retail_prices.png

![fig1_wheat_rice_retail_prices.png](figures/fig1_wheat_rice_retail_prices.png)

First to last published month, EGP/kg: wheat flour 4.20 -> 24.18 (+476%, 2015-01 to 2026-10); rice unpackaged 3.90 -> 29.71 (+662%, 2015-01 to 2026-10); rice packaged 11.00 -> 39.07 (+255%, 2017-01 to 2026-10). 26 month-values are missing and drawn as gaps, never interpolated.

## fig2_prices_before_after_unit_conversion.png

![fig2_prices_before_after_unit_conversion.png](figures/fig2_prices_before_after_unit_conversion.png)

Units present in the data: Kg; 0 of 610 prices needed a conversion factor other than 1.0 (every series is already quoted per kg, so the boxes are identical; the unit tests cover the 100 kg, tonne and litre cases). The largest max/min ratio inside one commodity is 9.2x before and 9.2x after conversion.

## fig3_yoy_change_latest_month.png

![fig3_yoy_change_latest_month.png](figures/fig3_yoy_change_latest_month.png)

wheat (2026-10) rose most (+7.8% year over year) and sugar (2026-10) least (-5.7%).

## fig4_missing_before_after.png

![fig4_missing_before_after.png](figures/fig4_missing_before_after.png)

Cleaning removed every missing price (`price`: 14.1% missing before, 0.0% after), with each dropped row saved in data/rejected. The gaps that remain are in columns added later: 'governorate_population' 100.0% (national series have no governorate), and `yoy_pct` / World Bank columns where no earlier year or no published value exists.

## fig5_price_distribution_before_after.png

![fig5_price_distribution_before_after.png](figures/fig5_price_distribution_before_after.png)

Cleaning removed 100 blank cells (nothing was filled) and changed the unit of 0 values, so the median stays 14.50 -> 14.50 EGP. Prices span 3.90 to 46.10 EGP per kg/litre, with 0 observations flagged as extreme.

## fig6_merge_match_counts.png

![fig6_merge_match_counts.png](figures/fig6_merge_match_counts.png)

0 governorates matched a market; 27 governorates have no market in the price data; 1 national series and 0 unmatched markets.
