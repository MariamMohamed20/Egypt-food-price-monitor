"""Stage 1 - Ingestion: fetch the 3 sources by code, save untouched raw snapshots, write the manifest.
Owners: API lead (World Bank, retries), scraping lead (Wikipedia), files lead (FAO file + manifest).

    python -m src.download                 # download everything
    python -m src.download --sample 10     # tiny demo for the defense (10 records / 1 API page), written to demo_run/sample/ only
"""
from __future__ import annotations

import argparse
import json
import shutil
import time
from urllib import robotparser
from urllib.parse import urlparse

import requests

from .utils import (load_config, log, make_session, now_utc, p, register_raw, setup_logging,
                    timeout, today_tag)


# ------------------------------------------------------------------ FAO file

def fetch_fao(cfg: dict, session, sample: int | None = None, real_cfg: dict | None = None) -> None:
    """``real_cfg`` is only used in --sample mode: the export is READ from the real project folders,
    while the (truncated) copy is WRITTEN to the isolated sample folder."""
    raw = p(cfg, "raw")
    raw.mkdir(parents=True, exist_ok=True)
    src_raw = p(real_cfg, "raw") if real_cfg else raw

    dest = raw / f"fao_fpma_egypt_{today_tag()}.csv"
    url = cfg["fao"]["download_url"].strip()

    if dest.exists() and not sample:
        # Raw snapshots are immutable: a second run on the same day reuses the
        # already-hashed file instead of downloading/copying over it.
        source = url or f"{cfg['fao']['page_url']} (manual export)"
        log.info("FAO: cache hit %s - not overwriting the raw snapshot", dest.name)
    elif url:
        log.info("FAO: downloading %s", url)
        r = session.get(url, timeout=timeout(cfg))
        r.raise_for_status()
        dest.write_bytes(r.content)
        source = url
    else:
        # Look first in data/raw/incoming/ (the documented inbox), then data/raw/.
        # Dated snapshots already sitting in raw/ are not copied over themselves.
        files = []
        for folder in (src_raw / "incoming", src_raw):
            if folder.exists():
                files.extend(
                    f for f in folder.glob("*.csv")
                    if f.name.upper() != "MANIFEST.CSV"
                    and not (folder == src_raw and f.name.startswith("fao_fpma_egypt_") and not sample)
                )
        files = sorted(files)

        if not files:
            raise SystemExit(
                "FAO: no download_url in config.yaml and no CSV files found in data/raw/incoming/ or data/raw/.\n"
                f"  Please place your downloaded FAO CSV file in: {src_raw / 'incoming'}"
            )

        # Prefer the known FAO observations export, not the small series-metadata CSV.
        preferred = [d / "fao_fpma_egypt_prices.csv" for d in (src_raw / "incoming", src_raw)]
        source_file = next((f for f in preferred if f.exists()),
                           max(files, key=lambda f: f.stat().st_size))

        shutil.copyfile(source_file, dest)

        source = f"{cfg['fao']['page_url']} (manual export: {source_file.name})"
        log.info("FAO: registered manual export %s", source_file.name)

    text = dest.read_text(encoding="utf-8", errors="replace").splitlines()

    if sample:
        header_idx = _guess_header(text)
        dest.write_text(
            "\n".join(text[:header_idx + 1 + sample]),
            encoding="utf-8"
        )
        text = dest.read_text(encoding="utf-8").splitlines()

    register_raw(
        cfg,
        dest,
        source,
        rows=max(len(text) - _guess_header(text) - 1, 0),
        notes="raw FAO FPMA export, description rows kept as downloaded"
    )


def _guess_header(lines: list[str]) -> int:
    """Find the FAO CSV header row using the shared reader helper."""
    from .readers import find_header_row
    return find_header_row(lines)


# ------------------------------------------------------------ World Bank API
def fetch_worldbank(cfg: dict, session, sample: int | None = None) -> None:
    wb = cfg["worldbank"]
    raw = p(cfg, "raw")
    for name, code in wb["indicators"].items():
        page, pages = 1, 1
        while page <= pages:                      # stop rule: page counter reaches meta["pages"]
            dest = raw / f"worldbank_{code}_page{page:02d}_{today_tag()}.json"
            if dest.exists() and not sample:
                payload = json.loads(dest.read_text(encoding="utf-8"))
                pages = int((payload[0] or {}).get("pages", pages))
                log.info("World Bank %s: cache hit %s (page %d/%d)", code, dest.name, page, pages)
                page += 1
                continue
            url = f"{wb['base_url']}/{code}"
            params = {"format": "json", "per_page": wb["per_page"], "page": page, "date": wb["date_range"]}
            r = session.get(url, params=params, timeout=timeout(cfg))
            r.raise_for_status()
            payload = r.json()
            if not isinstance(payload, list) or len(payload) < 2:        # API errors come as [{"message": ...}]
                raise RuntimeError(f"World Bank error for {code}: {str(payload)[:200]}")
            meta = payload[0]
            pages = int(meta["pages"])
            dest.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
            register_raw(cfg, dest, r.url, rows=len(payload[1] or []),
                         notes=f"{name}; page {page} of {pages}; total records {meta.get('total')}")
            log.info("World Bank %s: page %d/%d", code, page, pages)
            if sample:
                break
            page += 1


# ----------------------------------------------------------------- Wikipedia
def allowed_by_robots(url: str, ua: str, session) -> bool:
    parts = urlparse(url)
    rp = robotparser.RobotFileParser()
    try:
        r = session.get(f"{parts.scheme}://{parts.netloc}/robots.txt", timeout=(10, 20))
        rp.parse(r.text.splitlines())
    except requests.RequestException:
        log.warning("robots.txt unreachable - being conservative and continuing with 1 request only")
        return True
    return rp.can_fetch(ua, url)


def fetch_wikipedia(cfg: dict, session) -> None:
    url = cfg["wikipedia"]["url"]
    raw = p(cfg, "raw")
    cached = sorted(raw.glob(cfg["raw_files"]["wikipedia"]))
    if cached:                                    # ethics rule: each page downloaded ONCE, later runs read the cache
        log.info("Wikipedia: cache hit %s - not contacting the site", cached[-1].name)
        return
    if not allowed_by_robots(url, cfg["http"]["user_agent_name"], session):
        raise SystemExit("robots.txt forbids this page for our user agent - stop.")
    time.sleep(max(cfg["http"]["scrape_delay_s"], 1))
    r = session.get(url, timeout=timeout(cfg))
    r.raise_for_status()
    dest = raw / f"wikipedia_subdivisions_of_egypt_{today_tag()}.html"
    dest.write_text(r.text, encoding="utf-8")
    register_raw(cfg, dest, url, rows=r.text.count("<tr"), notes="full HTML of the page (cached, fetched once)")


def sample_config(cfg: dict) -> dict:
    """Copy of cfg whose raw folder + manifest point to demo_run/sample/ (git-ignored).

    The --sample demo must NEVER add files to data/raw or rows to its manifest: the pipeline would
    otherwise pick the 10-record sample as "the latest snapshot" and the final row count would no
    longer match the README at the defense.
    """
    import copy
    c = copy.deepcopy(cfg)
    c["paths"]["raw"] = "demo_run/sample/raw"
    c["paths"]["manifest"] = "demo_run/sample/raw/MANIFEST.csv"
    return c


def run(cfg: dict, sample: int | None = None) -> None:
    session = make_session(cfg)
    log.info("== DOWNLOAD STAGE started %s (sample=%s) ==", now_utc(), sample)
    if sample:
        sc = sample_config(cfg)
        log.info("sample mode: writing to %s (real data/raw and MANIFEST.csv are not touched)", p(sc, "raw"))
        fetch_fao(sc, session, sample, real_cfg=cfg)
        fetch_worldbank(sc, session, sample)
        fetch_wikipedia(cfg, session)        # the page is cached in the real raw folder: no second download
        return
    fetch_fao(cfg, session)
    fetch_worldbank(cfg, session)
    fetch_wikipedia(cfg, session)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--sample", type=int, default=None, help="demo mode: only N records / first API page")
    a = ap.parse_args()
    c = load_config(a.config)
    setup_logging(c)
    run(c, a.sample)
