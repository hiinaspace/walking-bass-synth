"""Per-source listing, URL building and filename parsing."""

from __future__ import annotations

import re
import urllib.parse
from dataclasses import dataclass, field

from . import http
from .names import parse_note

GH_API = "https://api.github.com/repos/{repo}/git/trees/{ref}?recursive=1"
GH_RAW = "https://raw.githubusercontent.com/{repo}/{sha}/{path}"

CC0 = {
    "spdx": "CC0-1.0",
    "text": "CC0 1.0 Universal (public domain dedication)",
}


@dataclass
class Item:
    """One remote file and what its filename says about it."""

    source: str
    rel: str  # path relative to cache/refs
    url: str
    size: int | None
    meta: dict = field(default_factory=dict)  # articulation, label, layer, rr, string...


def _github_files(repo: str) -> tuple[str, list[dict]]:
    commit = http.get_json(f"https://api.github.com/repos/{repo}/commits/HEAD")
    sha = commit["sha"]
    tree = http.get_json(GH_API.format(repo=repo, ref=sha))
    if tree.get("truncated"):
        raise RuntimeError(f"{repo}: tree listing truncated")
    return sha, [e for e in tree["tree"] if e["type"] == "blob"]


# ---------------------------------------------------------------- Sneakybass

SNEAKY_REPO = "sfzinstruments/karoryfer.sneakybass"
SNEAKY = {
    "source": "sneakybass",
    "name": "Karoryfer Sneakybass",
    "repo_url": "https://github.com/sfzinstruments/karoryfer.sneakybass",
    "licence": {
        **CC0,
        "url": "https://github.com/sfzinstruments/karoryfer.sneakybass/blob/master/LICENSE",
        "statement": (
            "Free for any use, CC0 (paraphrased from the upstream readme). "
            "(readme.txt: https://github.com/sfzinstruments/karoryfer.sneakybass/blob/master/readme.txt)"
        ),
    },
    "redistributable": True,
}
SNEAKY_RE = re.compile(r"sneakybass_([a-g]b?\d)_(pluck|finger|mute|ghost|noise)_rr(\d+)\.wav")


def list_sneakybass() -> tuple[dict, list[Item]]:
    sha, files = _github_files(SNEAKY_REPO)
    items = []
    for e in files:
        if not e["path"].startswith("Samples/"):
            continue
        m = SNEAKY_RE.fullmatch(e["path"].rsplit("/", 1)[-1])
        if not m:
            continue
        art = m.group(2)
        items.append(
            Item(
                "sneakybass",
                f"sneakybass/{e['path'].removeprefix('Samples/')}",
                GH_RAW.format(repo=SNEAKY_REPO, sha=sha, path=urllib.parse.quote(e["path"])),
                e["size"],
                {
                    "articulation": art,
                    "label": m.group(1),
                    "label_midi": parse_note(m.group(1)),
                    "layer": None,
                    "rr": int(m.group(3)),
                },
            )
        )
    return {**SNEAKY, "revision": sha}, items


# ---------------------------------------------------------------------- VSCO

VSCO_REPO = "sgossner/VSCO-2-CE"
VSCO = {
    "source": "vsco",
    "name": "VSCO-2 Community Edition, solo contrabass pizzicato",
    "repo_url": "https://github.com/sgossner/VSCO-2-CE",
    "licence": {
        **CC0,
        "url": "https://github.com/sgossner/VSCO-2-CE/blob/master/LICENSE",
        "statement": "LICENSE file in the repository is CC0 1.0 Universal.",
    },
    "redistributable": True,
}
VSCO_RE = re.compile(r"BKCtbss_Pizz_([A-G][#b]?-?\d)_v(\d+)_rr(\d+)\.wav")
VSCO_DIR = "Strings/Solo Contrabass/Pizz/"


def list_vsco() -> tuple[dict, list[Item]]:
    sha, files = _github_files(VSCO_REPO)
    items = []
    for e in files:
        if not e["path"].startswith(VSCO_DIR):
            continue
        m = VSCO_RE.fullmatch(e["path"].removeprefix(VSCO_DIR))
        if not m:
            continue
        items.append(
            Item(
                "vsco",
                f"vsco/{e['path'].removeprefix(VSCO_DIR)}",
                GH_RAW.format(repo=VSCO_REPO, sha=sha, path=urllib.parse.quote(e["path"])),
                e["size"],
                {
                    "articulation": "pizz",
                    "label": m.group(1),
                    "label_midi": parse_note(m.group(1)),
                    "layer": f"v{m.group(2)}",
                    "rr": int(m.group(3)),
                },
            )
        )
    return {**VSCO, "revision": sha}, items


# ---------------------------------------------------------------------- Iowa

IOWA_PAGE = "https://theremin.music.uiowa.edu/MISdoublebass.html"
IOWA_BASE = "https://theremin.music.uiowa.edu/sound files/MIS/Strings/doublebass/"
IOWA = {
    "source": "iowa",
    "name": "University of Iowa Musical Instrument Samples, double bass pizzicato",
    "repo_url": IOWA_PAGE,
    "licence": {
        "spdx": None,
        "text": (
            'No formal licence. https://theremin.music.uiowa.edu/MIS.html says: "Since 1997, '
            "these recordings have been freely available on this website and may be downloaded "
            'and used for any projects, without restrictions."'
        ),
        "url": "https://theremin.music.uiowa.edu/MIS.html",
        "statement": "freely available; no formal licence text",
    },
    "redistributable": False,
    "note": "Treat as NOT for redistribution (no licence grants it). Keep under cache/ only.",
}
IOWA_RE = re.compile(r"Bass\.pizz\.(pp|mf|ff)\.sul([EADG])\.([A-G]\d)([A-G]\d)\.aiff")


def list_iowa() -> tuple[dict, list[Item]]:
    html = http.get_text(IOWA_PAGE)
    names = sorted(set(re.findall(r"Bass\.pizz\.\w\w\.sul[EADG]\.\w+\.aiff", html)))
    sizes = {}
    for m in re.finditer(r"(Bass\.pizz\.\S+?\.aiff)\s*</a>\s*\(([\d.]+)mb\)", html):
        sizes[m.group(1)] = float(m.group(2))
    items = []
    for n in names:
        m = IOWA_RE.fullmatch(n)
        if not m:
            continue
        items.append(
            Item(
                "iowa",
                f"iowa/orig/{n}",
                IOWA_BASE.replace(" ", "%20") + n,
                None,  # page sizes are rounded; no exact size known up front
                {
                    "articulation": "pizz",
                    "layer": m.group(1),
                    "string": m.group(2),
                    "range_label": f"{m.group(3)}-{m.group(4)}",
                    "range_lo_midi": parse_note(m.group(3)),
                    "range_hi_midi": parse_note(m.group(4)),
                },
            )
        )
    return {**IOWA, "revision": "page last-modified 2017-07-03"}, items


LISTERS = {"sneakybass": list_sneakybass, "vsco": list_vsco, "iowa": list_iowa}
