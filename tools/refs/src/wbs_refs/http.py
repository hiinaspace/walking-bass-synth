"""Polite sequential HTTP: generic User-Agent, retries, skip-if-present, atomic writes."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from pathlib import Path

UA = "refs-fetch/0.1 (reference sample downloader)"
DELAY_S = 0.25  # pause between requests to the same server


def _open(url: str, tries: int = 4):
    last: Exception | None = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            return urllib.request.urlopen(req, timeout=60)
        except urllib.error.HTTPError as e:
            if e.code in (404, 403, 401):
                raise
            last = e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
        time.sleep(2 * (i + 1))
    raise RuntimeError(f"giving up on {url}: {last}")


def get_json(url: str):
    with _open(url) as r:
        return json.load(r)


def get_text(url: str) -> str:
    with _open(url) as r:
        return r.read().decode("utf-8", "replace")


def download(url: str, dest: Path, expected_size: int | None = None) -> str:
    """Download `url` to `dest`. Returns "skipped" or "fetched"."""
    if dest.exists() and (expected_size is None or dest.stat().st_size == expected_size):
        return "skipped"
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    with _open(url) as r, open(part, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    if expected_size is not None and part.stat().st_size != expected_size:
        got = part.stat().st_size
        part.unlink()
        raise RuntimeError(f"size mismatch for {url}: expected {expected_size}, got {got}")
    part.replace(dest)
    time.sleep(DELAY_S)
    return "fetched"
