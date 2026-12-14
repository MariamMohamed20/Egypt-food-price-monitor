"""Builds a SYNTHETIC demo dataset in the same shape as the real sources (FAO export with description rows,
paged World Bank JSON, Wikipedia HTML table) so you can test the whole pipeline without internet.

    python tests/make_fixtures.py
    python -m src.pipeline --config config.demo.yaml

The numbers are invented. Never submit demo output as results."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.utils import load_config, register_raw  # noqa: E402

rng = np.random.default_rng(42)
DEMO = ROOT / "demo_run"


def build():
    if DEMO.exists():
        shutil.rmtree(DEMO)
    cfg = yaml.safe_load(open(ROOT / "config.yaml", encoding="utf-8"))
    cfg["paths"] = {k: f"demo_run/{v}" for k, v in cfg["paths"].items()}
    cfg["window"]["start"] = "2018-01"
    cfg["window"]["end"] = "2026-09"
    cfg["project"]["twist"] = "DEMO - synthetic data"
    cfg["project"]["is_demo"] = True          # demo runs never touch README.md
    # The synthetic export deliberately mixes formats and writes one series day-first,
    # so the demo config puts %d/%m/%Y first. The real config is month-first (proved
    # from the real file); never copy this demo setting into config.yaml.
    cfg["fao"]["date_formats"] = ["%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%b-%y", "%b %Y", "%Y-%m", "%m/%Y", "%Y/%m/%d"]
    yaml.safe_dump(cfg, open(ROOT / "config.demo.yaml", "w", encoding="utf-8"), sort_keys=False, allow_unicode=True)
    c = load_config("config.demo.yaml")
    raw = DEMO / "data/raw"
    raw.mkdir(parents=True)
    for d in ("interim", "rejected", "final"):
        (DEMO / "data" / d).mkdir(parents=True)

    # ---------------- FAO export: description rows + 5 columns ----------------
    months = pd.date_range("2018-01-01", "2026-09-01", freq="MS")
    t = np.arange(len(months))
    specs = [  # series name, base EGP per kg (or litre), growth/yr, unit, qty-factor, date format
        ("Cairo - Wheat flour - Retail", 8, .17, "KG", 1, "%Y-%m-%d"),
        ("Alexandria - Rice - Retail", 12, .19, "KG", 1, "%Y-%m-%d"),
        ("Assiut - Sugar - Retail", 10, .21, "100 KG", 100, "%b-%y"),
        ("Egypt - Bread (baladi) - Retail", 4, .15, "KG", 1, "%d/%m/%Y"),
        ("Al-Minya, Oil, Wholesale", 25, .20, "Litre", 1, "%Y-%m-%d"),
        ("Bread (baladi), Retail, Cairo", 4.2, .15, "KG", 1, "%Y-%m-%d"),
        ("Mansoura - Wheat flour - Wholesale", 7, .17, "Tonne", 1000, "%Y-%m-%d"),
        ("Giza - Rice - Wholesale", 11, .18, "KG", 1, "%Y-%m"),
        ("Cairo - Lentils - Retail", 6, .1, "KG", 1, "%Y-%m-%d"),                # out of scope -> rejected
        ("Tanta - Rice - Retail", 12, .19, "Bag", 1, "%Y-%m-%d"),                 # unit cannot be converted
    ]
    rows = []
    for name, base, g, unit, q, fmt in specs:
        price = base * (1 + g) ** (t / 12) * rng.normal(1, .03, len(t)) * q
        for i, m in enumerate(months):
            if rng.random() < .07:            # missing month
                continue
            v = f"{price[i]:.2f}"
            if rng.random() < .01:
                v = ""                        # missing price
            rows.append([name, m.strftime(fmt), v, unit, "EGP"])
    rows.append(["Cairo - Rice - Retail", "n/a", "30.0", "KG", "EGP"])           # invalid date
    rows.append(["Cairo - Rice - Retail", "2020-05-01", "-5", "KG", "EGP"])       # negative price
    rows.append(["Cairo - Rice - Retail", "2020-06-01", "380.0", "KG", "EGP"])    # extreme spike (x10)
    rows.append(rows[3][:])                                                       # exact duplicate
    rows.append(["Cairo - Sugar - Retail", "2012-01-01", "9.0", "KG", "EGP"])     # outside window
    for m in months:
        rows.append(["Cairo - Rice - Retail", m.strftime("%Y-%m-%d"), f"{12.5*(1.19**(m.year-2018+m.month/12))*rng.normal(1,.03):.2f}", "KG", "EGP"])
    desc = ["FAO GIEWS - Food Price Monitoring and Analysis (FPMA) Tool", "Country: Egypt", "Export created: DEMO SYNTHETIC DATA",
            "Note: prices are in local currency; one series per market, commodity and price type", ""]
    f = raw / "fao_fpma_egypt_20261204.csv"
    f.write_text("\n".join(desc + ["Series,Date,Price,Unit,Currency"] + [",".join(f'"{x}"' if "," in x else x for x in r) for r in rows]), encoding="utf-8")
    register_raw(c, f, "DEMO synthetic", len(rows), "synthetic demo file")

    # ---------------- World Bank: 3 pages per indicator ----------------
    for code, name, vals in [("FP.CPI.TOTL.ZG", "Inflation, consumer prices (annual %)", lambda y: 5 + (y - 2000) * 1.1),
                             ("PA.NUS.FCRF", "Official exchange rate (LCU per US$, period average)", lambda y: 5.5 + (y - 2000) ** 1.6 * .35)]:
        years = list(range(2026, 1999, -1))
        for page in range(1, 4):
            chunk = years[(page - 1) * 10: page * 10]
            payload = [{"page": page, "pages": 3, "per_page": 10, "total": len(years), "sourceid": "2", "lastupdated": "2026-10-01"},
                       [{"indicator": {"id": code, "value": name}, "country": {"id": "EG", "value": "Egypt, Arab Rep."},
                         "countryiso3code": "EGY", "date": str(y), "value": None if y >= 2025 else round(vals(y), 3)} for y in chunk]]
            fp = raw / f"worldbank_{code}_page{page:02d}_20261204.json"
            fp.write_text(json.dumps(payload), encoding="utf-8")
            register_raw(c, fp, "DEMO synthetic", len(chunk), f"page {page} of 3")

    # ---------------- Wikipedia table ----------------
    govs = [("Cairo", 9539673), ("Giza", 9200000), ("Alexandria", 5200000), ("Dakahlia", 6500000), ("Sharqia", 7300000), ("Qalyubia", 5600000),
            ("Gharbia", 5100000), ("Monufia", 4300000), ("Beheira", 6200000), ("Kafr El Sheikh", 3500000), ("Damietta", 1500000),
            ("Port Said", 800000), ("Ismailia", 1300000), ("Suez", 750000), ("North Sinai", 450000), ("South Sinai", 105000),
            ("Fayoum", 3600000), ("Beni Suef", 3200000), ("Minya", 5600000), ("Asyut", 4400000), ("Sohag", 5000000), ("Qena", 3300000),
            ("Luxor", 1300000), ("Aswan", 1500000), ("Red Sea", 370000), ("New Valley", 240000), ("Matrouh", 500000)]
    body = ""
    for i, (g, pop) in enumerate(govs):
        body += f"<tr><td>{g} Governorate[{i+1}]</td><td>Capital {i}</td><td>{pop:,}[{i+2}]</td><td>{rng.integers(100, 90000):,}</td></tr>"
    html = ("<html><body><table><tr><th>Governorate</th><th>Capital</th><th>Population (2017)</th><th>Area (km2)</th></tr>" + body +
            "<tr><td>Total</td><td></td><td>94,798,827</td><td>1,010,408</td></tr></table></body></html>")
    hp = raw / "wikipedia_subdivisions_of_egypt_20261204.html"
    hp.write_text(html, encoding="utf-8")
    register_raw(c, hp, "DEMO synthetic", html.count("<tr"), "synthetic")
    print("demo data written to", DEMO, "and config.demo.yaml")


if __name__ == "__main__":
    build()
