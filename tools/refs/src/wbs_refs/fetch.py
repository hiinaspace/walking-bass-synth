"""`fetch`: download reference samples into cache/refs/<source>/ and write tools/refs/index.json."""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import sys
from pathlib import Path

from . import http, sources, split
from .audio import measure
from .names import note_name

REPO = Path(__file__).resolve().parents[4]
CACHE = REPO / "cache"
REFS = CACHE / "refs"
INDEX = REPO / "tools" / "refs" / "index.json"
TAG = "Signature: 8a477f597d28d172789f06886806bc55\n"
# An articulation set counts as pitched only if at least this share of its files measure at the
# source offset AND with both estimators agreeing; below it the f0 numbers are noise
# (Sneakybass mute/ghost/finger/noise).
MIN_PITCHED_AGREEMENT = 0.25
MEASURE_VERSION = 2  # bump when f0.py / audio.py change, to invalidate cached measurements


def ensure_cache() -> None:
    CACHE.mkdir(exist_ok=True)
    tag = CACHE / "CACHEDIR.TAG"
    if not tag.exists():
        tag.write_text(
            TAG
            + "# This file is a cache directory tag created by tools/refs (wbs-refs).\n"
            + "# For information about cache directory tags see https://bford.info/cachedir/\n"
        )
    REFS.mkdir(parents=True, exist_ok=True)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def load_index() -> dict:
    if INDEX.exists():
        return json.loads(INDEX.read_text())
    return {"schema": 1, "sources": {}, "files": []}


def save_index(idx: dict) -> None:
    idx["files"].sort(key=lambda e: (e["source"], e["path"]))
    # One file entry per line: readable diffs, smaller file.
    head = json.dumps({k: v for k, v in idx.items() if k != "files"}, indent=1)
    lines = ",\n".join("  " + json.dumps(e) for e in idx["files"])
    INDEX.write_text(head[:-2] + ',\n "files": [\n' + lines + "\n ]\n}\n")


def entry_for(meta: dict, rel: str, base: dict, prev: dict | None) -> dict:
    """Build one index entry; reuse the previous measurement if the file is unchanged."""
    path = REFS / rel
    size = path.stat().st_size
    lic = meta["licence"]
    e = {
        "source": meta["source"],
        "path": rel,
        # SPDX id + the URL that states it; free text only where there is no SPDX id (Iowa)
        "licence": {"spdx": lic["spdx"], "url": lic["url"]}
        | ({} if lic["spdx"] else {"text": lic["text"]}),
        "redistributable": meta["redistributable"],
        "upstream_revision": meta["revision"],
        **base,
        "bytes": size,
    }
    if prev and prev.get("bytes") == size and prev.get("measure_version") == MEASURE_VERSION:
        for k in (
            "sha256",
            "sample_rate",
            "channels",
            "duration_s",
            "peak_dbfs",
            "f0_hz",
            "f0_midi",
            "f0_cents",
            "f0_confidence",
            "f0_status",
            "f0_acf_hz",
            "f0_yin_hz",
            "f0_yin_agreement",
            "spectral_peak_hz",
        ):
            e[k] = prev[k]
    else:
        e["sha256"] = sha256(path)
        e.update(measure(path))
    e["measure_version"] = MEASURE_VERSION
    lab = e.get("label_midi")
    if lab is not None and e.get("f0_midi") is not None:
        e["label_delta_semitones"] = e["f0_midi"] - lab
        e["label_agrees"] = e["label_delta_semitones"] == 0
    else:
        e["label_delta_semitones"] = None
        e["label_agrees"] = None
    e["f0_midi_name"] = note_name(e["f0_midi"]) if e.get("f0_midi") is not None else None
    return e


def fetch_source(name: str, idx: dict) -> int:
    meta, items = sources.LISTERS[name]()
    if name == "iowa":
        meta["revision"] = f"retrieved {datetime.date.today().isoformat()}"
    print(f"[{name}] {len(items)} files listed", flush=True)
    prev = {e["path"]: e for e in idx["files"] if e["source"] == name}
    new: list[dict] = []
    failed = 0
    for n, it in enumerate(items, 1):
        dest = REFS / it.rel
        try:
            status = http.download(it.url, dest, it.size)
        except Exception as exc:  # noqa: BLE001 - report and continue
            print(f"[{name}] FAILED {it.rel}: {exc}", file=sys.stderr, flush=True)
            failed += 1
            continue
        if status == "fetched" and n % 20 == 0:
            print(f"[{name}] {n}/{len(items)}", flush=True)
        if name != "iowa":
            new.append(entry_for(meta, it.rel, it.meta, prev.get(it.rel)))
    if name == "iowa":
        new = index_iowa(meta, items, prev)
    # The offset is taken from the main articulation only: muted/noise samples are not reliably
    # pitched and would only dilute the vote.
    offset = label_offset([e for e in new if e["articulation"] in ("pluck", "pizz")])
    stats: dict[str, dict] = {}
    for art in sorted({e["articulation"] for e in new}):
        grp = [e for e in new if e["articulation"] == art]
        # only files where both estimators agree count as evidence of a string pitch
        hit = sum(
            1
            for e in grp
            if e["f0_status"] == "verified"
            and e["label_delta_semitones"] == offset
            and offset is not None
        )
        labelled = sum(1 for e in grp if e["label_midi"] is not None)
        rate = hit / labelled if labelled else 0.0
        stats[art] = {
            "files": len(grp),
            "verified_at_label_offset": hit,
            "agreement": round(rate, 3),
            "pitched": rate >= MIN_PITCHED_AGREEMENT,
        }
    for e in new:
        d = e["label_delta_semitones"]
        pitched = stats[e["articulation"]]["pitched"]
        e["pitched"] = pitched
        e["f0_outlier"] = None if d is None else d != offset
        # trusted = the set is pitched AND both estimators agree on this file
        e["f0_trusted"] = bool(pitched and e["f0_status"] == "verified")
        if not pitched:
            e["f0_note"] = (
                "not a pitched articulation: f0 estimates do not follow the label, "
                "see spectral_peak_hz (body resonance) instead"
            )
    idx["sources"][name] = {
        k: meta[k] for k in ("name", "repo_url", "licence", "redistributable", "revision")
    }
    idx["sources"][name]["label_offset_semitones"] = offset
    idx["sources"][name]["articulation_pitch_stats"] = stats
    if "note" in meta:
        idx["sources"][name]["note"] = meta["note"]
    idx["sources"][name]["files_listed"] = len(items)
    idx["sources"][name]["files_failed"] = failed
    idx["files"] = [e for e in idx["files"] if e["source"] != name] + new
    save_index(idx)
    print(f"[{name}] indexed {len(new)} entries ({failed} failed downloads)", flush=True)
    return failed


def label_offset(entries: list[dict]) -> int | None:
    """Modal (measured - labelled) semitone offset: octave-convention differences show up here
    (e.g. +12 when the source labels its octaves one low). Entries off the mode are outliers."""
    ds = [e["label_delta_semitones"] for e in entries if e["label_delta_semitones"] is not None]
    if not ds:
        return None
    return max(set(ds), key=ds.count)


def index_iowa(meta: dict, items: list[sources.Item], prev: dict[str, dict]) -> list[dict]:
    """Split each multi-note Iowa recording by onset and index the per-note files."""
    out: list[dict] = []
    split_dir = REFS / "iowa" / "split"
    for it in items:
        src = REFS / it.rel
        if not src.exists():
            continue
        stem = src.stem
        lo, hi = it.meta["range_lo_midi"], it.meta["range_hi_midi"]
        expected = hi - lo + 1
        pieces = split.split_file(src, split_dir, stem)
        labelled = len(pieces) == expected
        for k, (p, start, n_samples) in enumerate(pieces):
            rel = p.relative_to(REFS).as_posix()
            if labelled:
                lab = lo + k
                basis = "sequence (onset count equals the chromatic range in the filename)"
            else:
                lab = None
                basis = f"none: {len(pieces)} onsets found but the filename range has {expected}"
            base = {
                "articulation": "pizz",
                "label": note_name(lab) if lab is not None else None,
                "label_midi": lab,
                "label_basis": basis,
                "layer": it.meta["layer"],
                "rr": None,
                "string": it.meta["string"],
                "parent": it.rel,
                "parent_range_label": it.meta["range_label"],
                "start_s": round(start / 44100, 4),
                "upstream_url": it.url,
            }
            p_prev = prev.get(rel)
            # split files are rewritten each run, so always re-measure
            e = entry_for(meta, rel, base, None if p_prev is None else None)
            e["segment_samples"] = n_samples
            out.append(e)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="fetch", description="Download pizzicato double-bass reference samples and index them."
    )
    ap.add_argument("--only", choices=sorted(sources.LISTERS), help="fetch just one source")
    args = ap.parse_args(argv)
    ensure_cache()
    idx = load_index()
    failures = 0
    for name in [args.only] if args.only else ["iowa", "vsco", "sneakybass"]:
        try:
            failures += fetch_source(name, idx)
        except Exception as exc:  # noqa: BLE001
            print(f"[{name}] UNREACHABLE / FAILED: {exc}", file=sys.stderr)
            failures += 1
    print(f"done; index at {INDEX} ({len(idx['files'])} entries)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
