"""Unit tests for the text/pattern features, unit conversion, dates, header detection, YoY and pagination."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.dates import parse_dates_utc
from src.readers import find_header_row
from src.text_features import normalize_place, parse_series, unit_factor
from src.transform import add_yoy

KW = {"wheat flour": ["wheat flour", "flour"], "rice": ["rice"], "bread": ["bread", "baladi"], "sugar": ["sugar"], "oil": ["oil"]}


@pytest.mark.parametrize("name,market,commodity,ptype", [
    ("Cairo - Wheat flour - Retail", "Cairo", "wheat flour", "retail"),
    ("Bread (baladi), Retail, Cairo", "Cairo", "bread", "retail"),            # hard case: different order
    ("Al-Minya, Oil, Wholesale", "Al-Minya", "oil", "wholesale"),             # dash inside a name must not split
    ("Egypt - Rice (medium grain) - Retail", "National", "rice", "retail"),   # no market -> national
    ("Cairo (Retail) - Sugar", "Cairo", "sugar", "retail"),
    ("Cairo - Wheat (grain) - Retail", "Cairo", None, "retail"),              # out of scope commodity
    ("Cairo - Rice", "Cairo", "rice", "unknown"),
])
def test_parse_series(name, market, commodity, ptype):
    r = parse_series(name, KW)
    assert (r["market"], r["commodity"], r["price_type"]) == (market, commodity, ptype)


@pytest.mark.parametrize("a,b", [("Al-Minya Governorate", "Minya"), ("El Minya", "minya"), ("Kafr El-Sheikh", "Kafr El Sheikh"),
                                 ("Cairo Governorate[1]", "Cairo"), ("Ismaïlia", "Ismailia")])
def test_normalize_place(a, b):
    assert normalize_place(a) == normalize_place(b)


@pytest.mark.parametrize("unit,target,expected", [("KG", "kg", 1), ("100 KG", "kg", .01), ("Tonne", "kg", .001), ("50 kg", "kg", .02),
                                                  ("Litre", "litre", 1), ("g", "kg", 1000), ("kg", "litre", .92)])
def test_unit_factor(unit, target, expected):
    f, why = unit_factor(unit, target, 0.92)
    assert why == "ok" and f == pytest.approx(expected)


@pytest.mark.parametrize("unit", ["Bag", "", None, "loaf"])
def test_unit_not_convertible(unit):
    f, why = unit_factor(unit, "kg")
    assert np.isnan(f) and why != "ok"


def test_dates_explicit_formats_and_invalid():
    s = pd.Series(["2020-03-01", "15/03/2020", "Mar-20", "n/a", "2020-13-45"])
    ts, used = parse_dates_utc(s, ["%Y-%m-%d", "%d/%m/%Y", "%b-%y"])
    assert ts.iloc[0] == pd.Timestamp("2020-03-01", tz="UTC")
    assert ts.iloc[1] == pd.Timestamp("2020-03-15", tz="UTC")
    assert ts.iloc[2] == pd.Timestamp("2020-03-01", tz="UTC")
    assert ts.iloc[3:].isna().all()                       # never guessed
    assert str(ts.dt.tz) == "UTC"


def test_header_row_after_description_rows():
    lines = ["FAO GIEWS FPMA", "Country: Egypt", "Note: prices are in local currency", "", "Series,Date,Price,Unit,Currency", "a,2020-01-01,1,KG,EGP"]
    assert find_header_row(lines) == 4


def test_yoy_uses_calendar_months_not_rows():
    months = pd.date_range("2020-01-01", periods=15, freq="MS", tz="UTC").delete(5)     # June 2020 missing
    df = pd.DataFrame({"month": months, "k": "a", "price": np.arange(100, 100 + len(months), dtype=float)})
    out = add_yoy(df, ["k"])
    jan21 = out[out["month"] == pd.Timestamp("2021-01-01", tz="UTC")].iloc[0]
    assert jan21["yoy_pct"] == pytest.approx((jan21["price"] / 100 - 1) * 100)          # compared with Jan 2020, not 12 rows back
    mar21 = out[out["month"] == pd.Timestamp("2021-03-01", tz="UTC")].iloc[0]
    assert mar21["yoy_pct"] == pytest.approx((mar21["price"] / 102 - 1) * 100)
    assert out[out["month"] < pd.Timestamp("2021-01-01", tz="UTC")]["yoy_pct"].isna().all()


def test_worldbank_pagination_stops_at_last_page(tmp_path, monkeypatch):
    from src import download as dl
    from src.utils import load_config
    cfg = load_config("config.demo.yaml") if (Path(__file__).resolve().parents[1] / "config.demo.yaml").exists() else load_config("config.yaml")
    cfg["paths"] = {k: str(tmp_path / v.replace("/", "_")) for k, v in cfg["paths"].items()}
    cfg["_root"] = Path("/")
    cfg["worldbank"]["indicators"] = {"inflation_pct": "FP.CPI.TOTL.ZG"}
    calls = []

    class R:
        def __init__(self, page): self.page = page; self.url = f"u?page={page}"
        def raise_for_status(self): pass
        def json(self): return [{"page": self.page, "pages": 3, "per_page": 10, "total": 25}, [{"date": "2020", "value": 1.0}] * 10]

    class S:
        def get(self, url, params=None, timeout=None):
            calls.append(params["page"]); return R(params["page"])

    dl.fetch_worldbank(cfg, S())
    assert calls == [1, 2, 3]                     # stops after page == pages, not before, not after
