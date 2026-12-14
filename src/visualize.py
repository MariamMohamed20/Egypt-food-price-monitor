"""Stage 8 - the 6 required figures, drawn with pandas plotting on pipeline data, saved automatically.
(Owner: dates & transformation lead)  No pie charts, titles + axis labels with units, sorted categories."""
from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter, NullFormatter
import numpy as np
import pandas as pd

from .profile import missing_share
from .utils import log, p


def _save(fig, cfg, name):
    path = p(cfg, "figures") / name
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)
    log.info("figure saved: %s", path.name)


def make_figures(cfg, wide, mc_table, clean, rejected, fao_std, final, main_merge) -> list[dict]:
    notes = []

    # ---- Fig 1: wheat flour and rice retail over time (line, from the SUMMARIZED table) ----
    # packaged / unpackaged rice are different products (packaged only starts in Jan 2017), so each gets its own line
    want = [("wheat flour", "retail"), ("rice unpackaged", "retail"), ("rice packaged", "retail"), ("rice", "retail")]
    cols = [c for c in want if c in wide.columns]
    fig, ax = plt.subplots(figsize=(9, 4.5))
    w = wide[cols].copy()
    w.index = w.index.tz_localize(None)
    w.columns = [f"{a} ({b})" for a, b in cols]
    w.plot.line(ax=ax, marker="." if len(w) < 60 else None)        # NaN months stay as gaps, never interpolated
    ax.set(title="Retail price of wheat flour and rice (two variants), Egypt", xlabel="Month (UTC)", ylabel="Price (EGP per kg)")
    ax.grid(alpha=.3)
    _save(fig, cfg, "fig1_wheat_rice_retail_prices.png")
    gaps = int(w.isna().sum().sum())
    parts = []
    for c in w.columns:
        v = w[c].dropna()
        parts.append(f"{c.split(' (')[0]} {v.iloc[0]:.2f} -> {v.iloc[-1]:.2f} ({(v.iloc[-1] / v.iloc[0] - 1) * 100:+.0f}%, {v.index[0]:%Y-%m} to {v.index[-1]:%Y-%m})")
    notes.append(("fig1_wheat_rice_retail_prices.png",
                  "First to last published month, EGP/kg: " + "; ".join(parts) + ". "
                  f"{gaps} month-values are missing and drawn as gaps, never interpolated."))

    # ---- Fig 2: prices by commodity before/after unit conversion (box plots) ----
    both = clean.copy()
    plain = FuncFormatter(lambda v, _: f"{v:g}")                    # 5, 10, 20, 40 instead of 5 x 10^0
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8))
    for ax_, col, ttl, yl in ((axes[0], "price_raw", "Before: price exactly as published", "Price (EGP per published unit, log scale)"),
                              (axes[1], "price_std", "After: one unit per commodity", "Price (EGP per kg; oil per litre, log scale)")):
        both.boxplot(column=col, by="commodity", ax=ax_, grid=False)
        ax_.set(title=ttl, xlabel="Commodity", ylabel=yl, yscale="log")
        ax_.yaxis.set_major_formatter(plain)
        ax_.yaxis.set_minor_formatter(NullFormatter())
        ax_.tick_params(axis="x", rotation=15)
    fig.suptitle("")
    _save(fig, cfg, "fig2_prices_before_after_unit_conversion.png")
    sp_b = both.groupby("commodity")["price_raw"].agg(lambda s: s.max() / s.min()).max()
    sp_a = both.groupby("commodity")["price_std"].agg(lambda s: s.max() / s.min()).max()
    n_conv = int((both["unit_factor"] != 1).sum())
    units = ", ".join(sorted(both["unit"].dropna().unique()))
    notes.append(("fig2_prices_before_after_unit_conversion.png",
                  f"Units present in the data: {units}; {n_conv} of {len(both)} prices needed a conversion factor other than 1.0"
                  + (" (every series is already quoted per kg, so the boxes are identical; the unit tests cover the 100 kg, tonne and litre cases). "
                     if n_conv == 0 else ". ")
                  + f"The largest max/min ratio inside one commodity is {sp_b:,.1f}x before and {sp_a:,.1f}x after conversion."))

    # ---- Fig 3: YoY change by commodity, latest month (horizontal bars, sorted) ----
    r = mc_table[(mc_table["price_type"] == "retail") & mc_table["yoy_pct"].notna()]
    latest_row = r.sort_values("month").groupby("commodity").tail(1)
    s = latest_row.set_index(latest_row["commodity"] + " (" + latest_row["month"].dt.strftime("%Y-%m") + ")")["yoy_pct"].sort_values()
    fig, ax = plt.subplots(figsize=(8, 4))
    s.plot.barh(ax=ax, color=["#c0392b" if v > 0 else "#2e86c1" for v in s])
    ax.set(title="Year-over-year retail price change, latest month with data", xlabel="Change vs same month a year earlier (%)", ylabel="Commodity (month)")
    ax.axvline(0, color="k", lw=.8)
    _save(fig, cfg, "fig3_yoy_change_latest_month.png")
    if len(s):
        notes.append(("fig3_yoy_change_latest_month.png", f"{s.index[-1]} rose most ({s.iloc[-1]:+.1f}% year over year) and {s.index[0]} least ({s.iloc[0]:+.1f}%)."))
    else:
        notes.append(("fig3_yoy_change_latest_month.png", "No commodity has 13+ months of data yet, so no year-over-year value exists."))

    # ---- Fig 4: share of missing values per column, before vs after cleaning ----
    # Same meaningful columns on both sides (raw long table vs final dataset). Columns that only exist after
    # integration/transformation have no "before" bar: they are not defects of the raw data.
    before_raw = missing_share(fao_std.dropna(axis=1, how="all")).rename(index={"date": "month"})
    after_all = final.drop(columns=[c for c in ("price_mean", "price_median") if c in final]).isna().mean().mul(100).round(2)
    shown = ["month", "market", "commodity", "price_type", "unit", "currency", "price",
             "yoy_pct", "inflation_pct", "fx_egp_per_usd", "governorate_population"]
    m = pd.DataFrame({"before cleaning (raw FAO table)": before_raw.reindex(shown),
                      "after cleaning (final dataset)": after_all.reindex(shown)})
    m = m.sort_values(by=["after cleaning (final dataset)", "before cleaning (raw FAO table)"], ascending=True, na_position="first")
    fig, ax = plt.subplots(figsize=(8.5, 5))
    m.plot.barh(ax=ax)
    ax.set(title="Share of missing values per column", xlabel="Missing values (% of rows)", ylabel="Column")
    ax.set_xlim(0, 105)
    ax.grid(axis="x", alpha=.3)
    _save(fig, cfg, "fig4_missing_before_after.png")
    worst = after_all.sort_values(ascending=False)
    pb = before_raw.get("price", np.nan)
    notes.append(("fig4_missing_before_after.png",
                  f"Cleaning removed every missing price (`price`: {pb:.1f}% missing before, {after_all.get('price', 0):.1f}% after), with each dropped row saved in data/rejected. "
                  f"The gaps that remain are in columns added later: '{worst.index[0]}' {worst.iloc[0]:.1f}% (national series have no governorate), "
                  f"and `yoy_pct` / World Bank columns where no earlier year or no published value exists."))

    # ---- Fig 5: main numeric column (price) before / after cleaning ----
    raw_all = pd.to_numeric(fao_std["price"].astype("string").str.replace(",", "", regex=False), errors="coerce")
    n_blank = int(raw_all.isna().sum())
    raw_price = raw_all.dropna()
    after_price = clean["price_std"]
    lo, hi = min(raw_price.min(), after_price.min()), max(raw_price.max(), after_price.max())
    bins = np.linspace(lo, hi, 31)
    fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.4), sharey=True, sharex=True)
    raw_price.plot.hist(bins=bins, ax=axes[0], color="#aab7b8", edgecolor="white")
    axes[0].set(title=f"Before cleaning: published prices (n={len(raw_price):,}; {n_blank:,} blank cells not drawn)",
                xlabel="Price (EGP per published unit, kg)", ylabel="Number of price observations")
    after_price.plot.hist(bins=bins, ax=axes[1], color="#27ae60", edgecolor="white")
    axes[1].set(title=f"After cleaning: prices per kg / litre (n={len(after_price):,})",
                xlabel="Price (EGP per kg; oil per litre)", ylabel="")
    for a_ in axes:
        a_.grid(axis="y", alpha=.3)
    _save(fig, cfg, "fig5_price_distribution_before_after.png")
    n_conv = int((clean["unit_factor"] != 1).sum())
    notes.append(("fig5_price_distribution_before_after.png",
                  f"Cleaning removed {n_blank:,} blank cells (nothing was filled) and changed the unit of {n_conv} values, so the median stays {raw_price.median():.2f} -> {after_price.median():.2f} EGP. "
                  f"Prices span {after_price.min():.2f} to {after_price.max():.2f} EGP per kg/litre, with {int(clean['is_extreme'].sum())} observations flagged as extreme."))

    # ---- Fig 6: main merge matched vs one-sided ----
    cnt = main_merge["status"].value_counts().sort_values()
    fig, ax = plt.subplots(figsize=(8, 4))
    cnt.plot.bar(ax=ax, color="#5d6d7e")
    ax.set(title="Main merge: markets vs governorate list", xlabel="Merge result", ylabel="Number of rows")
    ax.tick_params(axis="x", rotation=20)
    for i, v in enumerate(cnt):
        ax.text(i, v, str(v), ha="center", va="bottom")
    _save(fig, cfg, "fig6_merge_match_counts.png")
    notes.append(("fig6_merge_match_counts.png",
                  f"{cnt.get('matched', 0)} governorates matched a market; {cnt.get('governorate with no market', 0)} governorates have no market in the price data; "
                  f"{cnt.get('national (no governorate)', 0)} national series and {cnt.get('market with no governorate', 0)} unmatched markets."))
    return notes


def notes_md(notes: list) -> str:
    out = ["# Visualization notes", "", "Findings are generated from the pipeline numbers (never typed by hand).", ""]
    for fn, text in notes:
        out += [f"## {fn}", "", f"![{fn}](figures/{fn})", "", text, ""]
    return "\n".join(out)
