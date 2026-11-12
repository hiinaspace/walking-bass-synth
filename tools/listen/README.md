# listen

Turns a folder of audio clips into one self-contained A/B listening page. Clips in a set are
loudness-matched, playback switches between them instantly at the same position, a blind mode
hides the labels, and notes export as JSON.

```sh
# from the repo root: one command, folder of clips -> page
uv run --project tools/listen listen build path/to/clips            # -> cache/listen/<folder name>/
uv run --project tools/listen listen build manifest.json            # -> cache/listen/<manifest name>/
uv run --project tools/listen listen build manifest.json --out cache/listen/round2 [--format wav] [--no-embed]
uv run --project tools/listen listen serve cache/listen/round2 [--port 8000]   # binds 0.0.0.0, prints the LAN URL
uv run --project tools/listen listen demo                           # synthetic demo -> cache/listen/demo
```

Open `index.html` directly (file://) or via `listen serve` (use this for a phone on the LAN).

## Folder input (no manifest needed)

`listen build <folder>` infers the sets, labels and roles:

- audio files directly in the folder -> one set; label = file name, role `ref` when the name has
  the word ref/reference, otherwise `candidate`
- sub-folders that hold files with the same name (`ref/walk_a.wav`, `r1/walk_a.wav`) -> one set
  per file name, one clip per sub-folder (label = sub-folder name, `ref` if it says ref)
- otherwise each sub-folder is one set of its files

Add `--target-lufs N` to change the -20 default. Use a manifest (below) for set notes or exact labels.

## Manifest

```json
{
  "title": "Round 2",
  "target_lufs": -20,
  "sets": [
    {
      "id": "walk-a", "title": "Walking figure", "note": "Listen to the decay of the low E.",
      "clips": [
        {"label": "reference", "path": "ref/walk_a.wav", "role": "ref"},
        {"label": "synth r1",  "path": "r1/walk_a.wav",  "role": "candidate"}
      ]
    }
  ]
}
```

Relative clip paths resolve against the manifest's folder. Every set needs at least two clips.

## What the build does

- Resamples to 48 kHz, keeps mono/stereo, pads clips in a set with silence to the longest.
- Measures integrated loudness (BS.1770 via pyloudnorm; clips under 0.5 s use a K-weighted ungated mean-square estimate),
  and bakes the gain that brings each clip to `target_lufs` into the encoded audio.
- Never clips: if any clip's 4x-oversampled peak would exceed -1 dBTP, the whole set's gain is
  lowered by the same amount, so the clips stay matched to each other but sit below target.
  The reduction is recorded in `build.json` (`set_info`).
- Writes 24-bit FLAC (or WAV), a log-frequency spectrogram PNG per clip (30 Hz-8 kHz, one common
  dB scale per set), `index.html` and `build.json` (gains, measured loudness, build id).
- Audio/PNG names are neutral (`s0_c1.flac`) so blind mode does not leak through URLs.
- Gains are solved against the loudness measured on the gained audio (BS.1770 gating makes loudness
  non-linear in gain), so clips land on the target within ~0.01 LU even after a +30 dB boost.
- `index.html` holds no labels, roles, gains or source paths. They live in `key.js` (and
  `build.json`), which the page loads only while not blind or after Reveal.
- `data/*.js` hold base64 copies of the audio so the page also works from file://, where browsers
  block `fetch`. `--no-embed` drops them (needs `listen serve`).
- Writes `CACHEDIR.TAG` into the nearest `cache/` ancestor of the output (or the output itself).

## The page

Click a clip or press `1`-`9` to switch (10 ms crossfade, same position, no gap: every clip of the
set runs in sync and only the gains change). `Space` play/pause, `Left/Right` (or `Up/Down`) change
set, `L` loop, `B` blind. Click the spectrogram to seek. Blind mode shuffles each set, relabels
A/B/C, hides the spectrograms and clip names; `Reveal` shows the mapping. Pick the best clip or
"No difference" and type a note per set. `Export notes` downloads JSON (choices, notes, blind
mapping, build id; exported while blind and unrevealed it carries only neutral clip ids such as
`s0_c1`, which `build.json` of the same build id maps back to labels); the same state persists in localStorage per build.

## Tests

```sh
uv run --project tools/listen pytest                 # build step: target within 0.2 LU, equal length, no clipping
uv run --project tools/listen ruff check tools/listen && uv run --project tools/listen ruff format --check tools/listen
uv run --project tools/listen python tools/listen/tests/browser_check.py cache/listen/demo [shots-dir]
```

`browser_check.py` drives headless Chromium through Playwright (loads over file:// and http://,
no console errors, AudioContext running after a click, switching keeps position, seek, blind,
export, localStorage, 375 px width without overflow). It uses a cached Playwright Chromium; run
`uv run --project tools/listen playwright install chromium` if none exists.
