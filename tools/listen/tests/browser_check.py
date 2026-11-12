"""Exercise a built page in headless Chromium (file:// and http://).

uv run --project tools/listen python tools/listen/tests/browser_check.py cache/listen/demo
Needs a Playwright Chromium (`uv run playwright install chromium`).
"""

import functools
import http.server
import json
import sys
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright


def secret_strings(url: str) -> list[str]:
    """Clip labels and source paths from build.json: must not be in blind pages or exports."""
    base = url.rsplit("/", 1)[0]
    root = Path(base.removeprefix("file://")) if base.startswith("file") else DIR
    meta = json.loads((root / "build.json").read_text())
    out = []
    for s in meta["sets"]:
        for c in s["clips"]:
            out += [c["label"], c["source"]]
    return out


DIR = Path(".")


def check(page, url, shots: Path | None):
    errors = []
    page.on("console", lambda m: m.type in ("error", "warning") and errors.append(m.text))
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url)
    page.wait_for_function("window.__listen && window.__listen.ready()", timeout=20000)
    L = "window.__listen"
    assert page.evaluate(f"{L}.ctx()") is None, "AudioContext created before user gesture"
    btns = page.locator("#set-0 button.clip")
    assert btns.count() == 3
    btns.nth(0).click()  # select clip 0 (still paused)
    page.locator("#set-0 button.play").click()
    page.wait_for_function(f"{L}.ctx() && {L}.ctx().state === 'running'", timeout=5000)
    assert page.evaluate(f"{L}.playing()")
    p0 = page.evaluate(f"{L}.position()")
    page.wait_for_timeout(600)
    p1 = page.evaluate(f"{L}.position()")
    assert p1 > p0 + 0.3, (p0, p1)
    # switching keeps position (no restart)
    page.keyboard.press("3")
    before = page.evaluate(f"{L}.position()")
    page.wait_for_timeout(50)
    assert page.evaluate(f"{L}.active()")[0] == 2
    after = page.evaluate(f"{L}.position()")
    assert 0.03 < (after - before) % 3 < 0.4, (before, after)
    # space pauses and resumes
    page.keyboard.press("Space")
    assert not page.evaluate(f"{L}.playing()")
    paused = page.evaluate(f"{L}.position()")
    page.wait_for_timeout(200)
    assert page.evaluate(f"{L}.position()") == paused
    page.keyboard.press("Space")
    assert page.evaluate(f"{L}.playing()")
    # seek by clicking the spectrogram
    box = page.locator("#set-0 .spec").bounding_box()
    page.mouse.click(box["x"] + box["width"] * 0.5, box["y"] + box["height"] / 2)
    dur = page.evaluate(f"{L}.position()")
    assert 1.5 < dur < 3.5, dur
    # arrow keys move between sets
    page.keyboard.press("ArrowRight")
    assert page.evaluate(f"{L}.cur()") == 1
    page.keyboard.press("ArrowLeft")
    assert page.evaluate(f"{L}.cur()") == 0
    # blind mode
    page.keyboard.press("b")
    labels = page.locator("#set-0 button.clip").all_inner_texts()
    assert [t.lstrip("123456789") for t in labels] == ["A", "B", "C"], labels
    assert page.locator("#reveal").is_visible()
    secrets = secret_strings(url)
    body = page.inner_text("body")
    assert not [
        x for x in secrets if x.lower() in body.lower().split() or x in body.splitlines()
    ], "label leaked into blind DOM text"
    assert page.locator("#set-0 .mapping").inner_text().strip() == ""
    if shots:
        page.screenshot(path=str(shots / "blind.png"))
    # preference + note + export while blind: neutral ids only
    page.locator("#set-0 .prefs button").nth(1).click()
    page.locator("#set-0 textarea").fill("synth 2 too bright")
    with page.expect_download() as dl:
        page.locator("#export").click()
    raw = Path(dl.value.path()).read_text()
    leaked = [x for x in secrets if json.dumps(x) in raw]
    assert not leaked, f"blind export leaks identity: {leaked}"
    assert '"role"' not in raw and '"source"' not in raw
    blind_data = json.loads(raw)
    s0 = blind_data["sets"][0]
    assert s0["note"] == "synth 2 too bright"
    assert s0["preference"]["chosen_blind"] is True and s0["preference"]["clip_id"]
    assert s0["blind_mapping"] and blind_data["identity_included"] is False
    assert blind_data["build"]["build_id"]
    # reveal: mapping shows and the export now carries identity
    page.locator("#reveal").click()
    page.wait_for_function("document.querySelector('#set-0 .mapping').textContent.includes('=')")
    with page.expect_download() as dl:
        page.locator("#export").click()
    data = json.loads(Path(dl.value.path()).read_text())
    assert data["identity_included"] is True
    assert data["sets"][0]["preference"]["label"] and data["sets"][0]["preference"]["role"]
    assert data["sets"][0]["clips"][0]["source"]
    # persisted in localStorage across reload
    page.reload()
    page.wait_for_function("window.__listen && window.__listen.ready()", timeout=20000)
    assert page.evaluate(f"{L}.state().notes.line") == "synth 2 too bright"
    page.keyboard.press("b")  # leave blind
    if shots:
        page.screenshot(path=str(shots / "desktop.png"), full_page=True)
    bad = [e for e in errors if "favicon" not in e]
    assert not bad, bad
    return data


def launch_kwargs(launcher):
    """Use the default Playwright browser, else any cached chromium build."""
    if Path(launcher.executable_path).exists():
        return {}
    cands = sorted(
        Path.home().glob(".cache/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell")
    )
    return {"executable_path": str(cands[-1])} if cands else {}


def main():
    global DIR
    d = Path(sys.argv[1]).resolve()
    DIR = d
    shots = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(d))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    http_url = f"http://127.0.0.1:{srv.server_address[1]}/index.html"
    with sync_playwright() as pw:
        for name, launcher in (("chromium", pw.chromium),):
            br = launcher.launch(**launch_kwargs(launcher))
            for url in (f"file://{d}/index.html", http_url):
                ctx = br.new_context(accept_downloads=True, viewport={"width": 1100, "height": 900})
                page = ctx.new_page()
                check(page, url, shots if url.startswith("file") else None)
                print("OK", name, url.split(":")[0])
                ctx.close()
            ctx = br.new_context(viewport={"width": 375, "height": 800}, has_touch=True)
            page = ctx.new_page()
            page.goto(http_url)
            page.wait_for_function("window.__listen.ready()")
            sw = page.evaluate("document.documentElement.scrollWidth")
            assert sw <= 376, f"horizontal overflow at 375px: {sw}"
            small = page.evaluate(
                "[...document.querySelectorAll('button')].filter(b=>b.offsetParent && "
                "(b.offsetHeight<44||b.offsetWidth<44)).length"
            )
            assert small == 0, f"{small} small tap targets"
            if shots:
                page.screenshot(path=str(shots / "phone.png"))
            print("OK phone width", sw)
            br.close()
    srv.shutdown()


if __name__ == "__main__":
    main()
