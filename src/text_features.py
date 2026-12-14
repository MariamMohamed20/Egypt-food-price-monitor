"""Text and pattern features. (Owner: scraping & text lead)
Series-name splitting, place-name normalization, unit parsing. All pure functions -> easy to unit-test."""
from __future__ import annotations

import re
import unicodedata

import numpy as np

_SEP = re.compile(r"\s[-\u2013\u2014]\s|,|\||;|/|:")           # spaced dash, comma, pipe ... (NOT the dash inside "Al-Minya")
_PRICE_TYPE = re.compile(r"\b(retail|wholesale)\b", re.I)
_PLACE_STOP = {"governorate", "governorates", "province", "muhafazat", "muhafaza", "city", "al", "el", "ul", "of"}


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def normalize_place(name) -> str:
    """'Al-Minya Governorate' / 'El Minya' / 'Minya' -> 'minya'. Used for ALL place matching."""
    if name is None or (isinstance(name, float) and np.isnan(name)):
        return ""
    s = strip_accents(str(name)).lower()
    s = re.sub(r"\[[^\]]*\]", " ", s)                  # footnote markers [1]
    s = re.sub(r"\([^)]*\)", " ", s)                   # (capital) notes
    s = re.sub(r"[-_'`\u2019.]", " ", s)               # al-minya -> al minya
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    return " ".join(t for t in s.split() if t not in _PLACE_STOP)


def commodity_of(text: str, commodity_keywords: dict) -> str | None:
    t = text.lower()
    for canon, kws in commodity_keywords.items():
        for kw in kws:
            if re.search(rf"\b{re.escape(kw)}\b", t):
                return canon
    return None


def parse_series(name: str, commodity_keywords: dict, national_names=("national", "egypt")) -> dict:
    """Split 'Cairo - Rice (medium grain) - Retail' into market / commodity / price type.

    Hard cases handled: order of parts varies ('Bread (baladi), Retail, Cairo'), the price type may sit
    inside brackets ('Cairo (Retail)'), 'Al-Minya' contains a dash that must not split, and a missing
    market means a national series.
    """
    raw = "" if name is None or (isinstance(name, float) and np.isnan(name)) else str(name).strip()
    m = _PRICE_TYPE.search(raw)
    price_type = m.group(1).lower() if m else "unknown"
    commodity = commodity_of(raw, commodity_keywords)
    market_tokens = []
    for tok in _SEP.split(raw):
        tok_clean = _PRICE_TYPE.sub("", tok)
        tok_clean = re.sub(r"\(\s*\)", "", tok_clean).strip(" -()")
        if not tok_clean:
            continue
        if commodity_of(tok_clean, commodity_keywords):    # this token is the commodity part
            continue
        if tok_clean.lower() in ("egypt", "arab republic of egypt"):
            continue
        market_tokens.append(tok_clean)
    market = market_tokens[0] if market_tokens else "National"
    if normalize_place(market) in {normalize_place(n) for n in national_names}:
        market = "National"
    return {"market": market, "commodity": commodity, "price_type": price_type}


_UNIT = re.compile(r"^\s*(?P<q>\d+(?:[.,]\d+)?)?\s*(?:per\s+)?(?P<u>[a-z]+)")
_MASS = {"kg": 1.0, "kilogram": 1.0, "kilo": 1.0, "kgs": 1.0, "g": 0.001, "gram": 0.001, "gr": 0.001,
         "t": 1000.0, "tonne": 1000.0, "ton": 1000.0, "mt": 1000.0, "lb": 0.45359237, "pound": 0.45359237}
_VOL = {"l": 1.0, "lt": 1.0, "litre": 1.0, "liter": 1.0, "ltr": 1.0, "ml": 0.001}


def unit_factor(unit, target: str, oil_density: float | None = None) -> tuple[float, str]:
    """Multiplier that turns a price quoted per <unit> into a price per <target> ('kg' or 'litre').

    '100 KG' -> 0.01 (price per 100 kg / 100 = price per kg). Returns (nan, reason) when not
    convertible.  A mass<->volume conversion needs a density and is only permitted when the
    caller passes one (the cleaning step passes it for oil, and for no other commodity).
    """
    if unit is None or (isinstance(unit, float) and np.isnan(unit)) or str(unit).strip() == "":
        return np.nan, "missing unit"
    if target not in ("kg", "litre"):
        return np.nan, f"unsupported target unit '{target}'"
    m = _UNIT.match(str(unit).lower().replace("\u00a0", " "))
    if not m:
        return np.nan, f"unparseable unit '{unit}'"
    q = float(m.group("q").replace(",", ".")) if m.group("q") else 1.0
    u = m.group("u")
    if u in _MASS:
        kg, litres = q * _MASS[u], None
    elif u in _VOL:
        kg, litres = None, q * _VOL[u]
    else:
        return np.nan, f"unknown unit '{unit}'"
    if target == "kg":
        if kg is not None:
            amount = kg
        else:
            if oil_density is None:
                return np.nan, f"volume unit '{unit}' needs a density; only configured for oil"
            amount = litres * oil_density
    else:  # litre
        if litres is not None:
            amount = litres
        else:
            if oil_density is None:
                return np.nan, f"mass unit '{unit}' needs a density; only configured for oil"
            amount = kg / oil_density
    return 1.0 / amount, "ok"
