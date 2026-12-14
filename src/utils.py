"""Shared helpers: config, UTC logging, hashing, manifest, polite HTTP.  (Owner: validation & publishing lead)"""
from __future__ import annotations

import hashlib
import logging
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests
import yaml
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

ROOT = Path(__file__).resolve().parents[1]
# Column names required by the PDF skeleton: file, source_url, retrieved_at_utc, sha256, rows, notes.
# Older manifests used "file"; read_manifest() migrates it transparently.
MANIFEST_COLS = ["file", "source_url", "retrieved_at_utc", "sha256", "rows", "notes"]


def load_config(path: str | Path = "config.yaml") -> dict:
    path = Path(path)
    if not path.is_absolute():
        path = ROOT / path
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    cfg["_root"] = path.parent
    return cfg


def p(cfg: dict, key: str) -> Path:
    """Resolve a path from cfg['paths'] and make sure its folder exists."""
    path = cfg["_root"] / cfg["paths"][key]
    (path.parent if path.suffix else path).mkdir(parents=True, exist_ok=True)
    return path


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def today_tag() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d")


class _UTCFormatter(logging.Formatter):
    converter = time.gmtime  # timestamps in UTC


def setup_logging(cfg: dict) -> logging.Logger:
    log_path = p(cfg, "logs")
    logger = logging.getLogger("pipeline")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    fmt = _UTCFormatter("%(asctime)sZ | %(levelname)-7s | %(message)s", "%Y-%m-%d %H:%M:%S")
    for h in (logging.FileHandler(log_path, encoding="utf-8"), logging.StreamHandler()):
        h.setFormatter(fmt)
        logger.addHandler(h)
    return logger


log = logging.getLogger("pipeline")


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- manifest
def read_manifest(cfg: dict) -> pd.DataFrame:
    mp = p(cfg, "manifest")
    if mp.exists():
        m = pd.read_csv(mp, dtype=str).fillna("")
        if "file" not in m.columns and "filename" in m.columns:   # migrate an old header
            m = m.rename(columns={"filename": "file"})
        for c in MANIFEST_COLS:
            if c not in m.columns:
                m[c] = ""
        return m[MANIFEST_COLS]
    return pd.DataFrame(columns=MANIFEST_COLS)


def register_raw(cfg: dict, path: Path, source_url: str, rows: int, notes: str = "") -> None:
    """Add (or replace) one manifest row for a raw file: hash, time, rows, source."""
    m = read_manifest(cfg)
    m = m[m["file"] != path.name]
    row = {"file": path.name, "source_url": source_url, "retrieved_at_utc": now_utc(),
           "sha256": sha256_of(path), "rows": str(rows), "notes": notes}
    m = pd.concat([m, pd.DataFrame([row])], ignore_index=True)
    m.sort_values("file").to_csv(p(cfg, "manifest"), index=False)
    log.info("manifest: registered %s (%s rows)", path.name, rows)


def verify_manifest(cfg: dict) -> pd.DataFrame:
    """Re-hash every registered raw file and compare with MANIFEST.csv (what the instructor does)."""
    m = read_manifest(cfg)
    raw = p(cfg, "raw")
    out = []
    for _, r in m.iterrows():
        f = raw / r["file"]
        ok = f.exists() and sha256_of(f) == r["sha256"]
        out.append({"file": r["file"], "exists": f.exists(), "hash_ok": ok})
    res = pd.DataFrame(out, columns=["file", "exists", "hash_ok"])
    log.info("manifest check: %d/%d files match their hash", int(res["hash_ok"].sum()), len(res))
    return res


def registered_files(cfg: dict, pattern: str | None = None) -> list[Path]:
    """Raw files that are listed in MANIFEST.csv (and therefore hash-verified).

    The pipeline must never process an unregistered file: an undated manual export or a
    metadata CSV sitting next to the registered snapshot must be ignored.
    """
    raw = p(cfg, "raw")
    out = []
    for name in read_manifest(cfg)["file"]:
        f = raw / name
        if f.is_file() and (pattern is None or f.match(pattern)):
            out.append(f)
    return sorted(out)


def latest_registered(cfg: dict, pattern: str) -> Path | None:
    files = registered_files(cfg, pattern)
    return files[-1] if files else None


def unregistered_raw_files(cfg: dict) -> list[Path]:
    """Top-level files in data/raw that are not in the manifest (incoming/ is an inbox)."""
    raw = p(cfg, "raw")
    known = set(read_manifest(cfg)["file"])
    return [f for f in sorted(raw.iterdir())
            if f.is_file() and f.name.upper() != "MANIFEST.CSV" and f.name != ".gitkeep"
            and f.name not in known]


def latest(cfg: dict, pattern: str) -> Path | None:
    """Newest matching file on disk (does NOT check the manifest; prefer latest_registered)."""
    files = sorted(p(cfg, "raw").glob(pattern))
    return files[-1] if files else None


# ---------------------------------------------------------------- HTTP
def make_session(cfg: dict) -> requests.Session:
    h = cfg["http"]
    s = requests.Session()
    retry = Retry(total=h["retries"], backoff_factor=h["backoff_factor"],
                  status_forcelist=[429, 500, 502, 503, 504], allowed_methods=["GET"],
                  respect_retry_after_header=True)
    s.mount("https://", HTTPAdapter(max_retries=retry))
    s.mount("http://", HTTPAdapter(max_retries=retry))
    email = cfg["project"].get("contact_email", "")
    if not email or "CHANGE_ME" in email:
        raise SystemExit("config.yaml: set project.contact_email first - the scraper must send a User-Agent "
                         "with a real contact email (course ethics rule).")
    s.headers["User-Agent"] = f"{h['user_agent_name']} (course project; contact: {email})"
    return s


def timeout(cfg: dict) -> tuple[int, int]:
    return cfg["http"]["timeout_connect_s"], cfg["http"]["timeout_read_s"]


def add_change(changes: list, step: str, column: str, rule: str, rows: int, before="", after="") -> None:
    """Append one line of the cleaning change log."""
    changes.append({"step": step, "column": column, "rule": rule, "rows_affected": int(rows),
                    "before_example": str(before), "after_example": str(after)})
    log.info("change | %s | %s | %s | %d rows", step, column, rule, rows)


def _md_cell(v) -> str:
    if v is None:
        return ""
    try:
        if pd.isna(v):
            return ""
    except (TypeError, ValueError):      # lists / arrays are not scalar NA
        pass
    return str(v).replace("|", "\\|")


def md_table(df: pd.DataFrame) -> str:
    """Tiny markdown table writer (no extra library needed)."""
    if df.empty:
        return "_(empty)_"
    cols = [str(c) for c in df.columns]
    lines = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    for row in df.itertuples(index=False):
        lines.append("| " + " | ".join(_md_cell(v) for v in row) + " |")
    return "\n".join(lines)
