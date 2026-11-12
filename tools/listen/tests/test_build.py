import json
import math

import numpy as np
import pyloudnorm as pyln
import pytest
import soundfile as sf

from listen.build import (
    PEAK_CEILING_DB,
    SR,
    ManifestError,
    build,
    load_audio,
    load_manifest,
    match_set,
    measure_loudness,
    true_peak_db,
)


def tone(freq, dur, amp, ch=1):
    t = np.arange(int(dur * SR)) * (1.0 / SR)
    y = amp * np.sin(2 * np.pi * freq * t) * np.exp(-t * 0.8)
    return np.tile(y[:, None], (1, ch))


def lufs(x):
    return pyln.Meter(SR).integrated_loudness(x)


def test_gain_matching_hits_target():
    clips = [tone(55, 3.0, 0.02), tone(82, 3.0, 0.3), tone(110, 3.0, 0.1, ch=2)]
    out, info, sinfo = match_set(clips, -20.0)
    for o in out:
        assert abs(lufs(o) - (-20.0)) < 0.2
    assert not sinfo["peak_limited"]
    assert all(i["method"] == "bs1770" for i in info)


def test_equal_lengths_and_channels_preserved():
    clips = [tone(55, 2.0, 0.1), tone(82, 3.5, 0.1, ch=2), tone(70, 1.0, 0.1)]
    out, _, sinfo = match_set(clips, -20.0)
    assert len({o.shape[0] for o in out}) == 1
    assert out[0].shape[0] == int(3.5 * SR) == sinfo["samples"]
    assert [o.shape[1] for o in out] == [1, 2, 1]


def test_never_clips_and_keeps_relative_levels():
    # a very peaky clip: quiet loudness but huge crest factor
    peaky = np.zeros((3 * SR, 1))
    peaky[SR, 0] = 0.9
    peaky += tone(60, 3.0, 0.001)
    loud = tone(80, 3.0, 0.2)
    out, info, sinfo = match_set([peaky, loud], -20.0)
    assert sinfo["peak_limited"]
    for o in out:
        assert true_peak_db(o) <= PEAK_CEILING_DB + 0.01
        assert np.max(np.abs(o)) < 1.0
    d_before = info[0]["measured_lufs"] - info[1]["measured_lufs"]
    d_after = lufs(out[0]) - lufs(out[1])
    assert abs(d_after - (d_before + (info[0]["gain_db"] - info[1]["gain_db"]))) < 0.2
    assert info[0]["gain_db"] == pytest.approx(info[0]["gain_db"])
    assert sinfo["effective_lufs"] < -20.0


def test_short_clip_falls_back_to_rms():
    short = tone(100, 0.2, 0.3)
    long = tone(100, 3.0, 0.3)
    l_short, method = measure_loudness(short)
    assert method == "k-rms" and l_short is not None
    out, info, _ = match_set([short, long], -20.0)
    assert info[0]["method"] == "k-rms"
    assert np.isfinite(out[0]).all()


def test_silent_clip_gets_unity_gain():
    out, info, _ = match_set([np.zeros((SR, 1)), tone(80, 1.0, 0.1)], -20.0)
    assert info[0]["gain_db"] == 0.0 and info[0]["method"] == "silent"
    assert not np.any(out[0])


def test_resample_to_48k(tmp_path):
    sr = 44100
    t = np.arange(sr) * (1.0 / sr)
    sf.write(tmp_path / "a.wav", 0.3 * np.sin(2 * np.pi * 100 * t), sr)
    x = load_audio(tmp_path / "a.wav")
    assert x.shape == (SR, 1)


def test_manifest_validation(tmp_path):
    p = tmp_path / "m.json"
    p.write_text(json.dumps({"sets": [{"id": "a", "clips": [{"path": "x.wav"}]}]}))
    with pytest.raises(ManifestError):
        load_manifest(p)


def test_full_build_outputs(tmp_path):
    for n, amp in (("a", 0.05), ("b", 0.4)):
        sf.write(tmp_path / f"{n}.wav", tone(60, 2.0, amp, ch=2 if n == "b" else 1), SR)
    man = {
        "title": "t",
        "target_lufs": -23,
        "sets": [
            {
                "id": "s",
                "title": "S",
                "note": "n",
                "clips": [
                    {"label": "reference", "path": "a.wav", "role": "ref"},
                    {"label": "synth r1", "path": "b.wav", "role": "candidate"},
                ],
            }
        ],
    }
    (tmp_path / "m.json").write_text(json.dumps(man))
    out = tmp_path / "cache" / "listen" / "x"
    meta = build(tmp_path / "m.json", out, log=lambda *_: None)
    assert (
        (tmp_path / "cache" / "CACHEDIR.TAG")
        .read_text()
        .startswith("Signature: 8a477f597d28d172789f06886806bc55\n")
    )
    html = (out / "index.html").read_text()
    for c in meta["sets"][0]["clips"]:
        assert (out / c["audio"]).exists() and (out / c["spec"]).exists()
        assert c["audio"] in html and c["spec"] in html
        assert (out / c["embed"]).exists()
    assert json.loads((out / "build.json").read_text())["build_id"] == meta["build_id"]
    a, sr = sf.read(out / meta["sets"][0]["clips"][1]["audio"])
    assert sr == SR and a.shape == (2 * SR, 2)
    assert abs(lufs(a) + 23) < 0.2
    assert not math.isnan(a.sum())


def _quiet_and_loud():
    # a clip around -52 LUFS (needs a ~+26 dB boost) next to a much louder stereo clip;
    # the quiet tail sits under the -70 LUFS gate before the boost and above it after
    t = np.arange(int(6 * SR)) * (1.0 / SR)
    quiet = np.zeros((len(t), 1))
    quiet[: 2 * SR, 0] = 0.01 * np.sin(2 * np.pi * 220 * t[: 2 * SR])
    quiet[2 * SR :, 0] = 0.0006 * np.sin(2 * np.pi * 220 * t[2 * SR :])
    loud = np.tile((0.1 * np.sin(2 * np.pi * 110 * t))[:, None], (1, 2))
    return quiet, loud


def test_large_boost_lands_on_target_when_remeasured():
    quiet, loud = _quiet_and_loud()
    out, info, _ = match_set([quiet, loud], -20.0)
    assert info[0]["gain_db"] > 20
    for o in out:
        assert abs(lufs(o) - (-20.0)) < 0.05


def test_peak_limited_set_stays_matched():
    quiet, loud = _quiet_and_loud()
    quiet[SR, 0] = 0.8
    out, _, sinfo = match_set([quiet, loud], -20.0)
    assert sinfo["peak_limited"]
    vals = [lufs(o) for o in out]
    assert max(vals) - min(vals) < 0.05
    assert all(true_peak_db(o) <= PEAK_CEILING_DB + 0.01 for o in out)


def _write(p, data, sr=SR):
    p.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(p), data, sr)


def test_folder_build_and_blind_page_does_not_leak(tmp_path):
    src = tmp_path / "clips"
    _write(src / "REF_x.wav", tone(55, 2.0, 0.2))
    _write(src / "synth_r1.wav", tone(55, 2.0, 0.02))
    out = tmp_path / "out"
    meta = build(src, out)
    assert [s["id"] for s in meta["sets"]] == ["clips"]
    roles = {c["label"]: c["role"] for c in meta["sets"][0]["clips"]}
    assert roles == {"REF x": "ref", "synth r1": "candidate"}
    html = (out / "index.html").read_text()
    for needle in ("REF", "synth", str(tmp_path), '"role"', '"gain_db"', '"source"'):
        assert needle not in html, needle
    key = (out / "key.js").read_text()
    assert "REF x" in key and "source" in key
    assert (out / "build.json").exists()


def test_folder_layouts_same_name_across_subfolders(tmp_path):
    for d in ("ref", "r1"):
        for n in ("walk_a", "walk_b"):
            _write(tmp_path / d / f"{n}.wav", tone(55, 1.0, 0.1))
    from listen.build import manifest_from_folder

    m = manifest_from_folder(tmp_path)
    assert sorted(s.id for s in m.sets) == ["walk_a", "walk_b"]
    assert {c.label: c.role for c in m.sets[0].clips} == {"ref": "ref", "r1": "candidate"}


def test_empty_folder_is_an_error(tmp_path):
    from listen.build import manifest_from_folder

    with pytest.raises(ManifestError):
        manifest_from_folder(tmp_path)


def test_short_clip_estimate_tracks_bs1770():
    steady = 0.1 * np.sin(2 * np.pi * 220 * np.arange(3 * SR) / SR)[:, None]
    l_long, _ = measure_loudness(steady)
    l_short, method = measure_loudness(steady[: int(0.3 * SR)])
    assert method == "k-rms" and abs(l_long - l_short) < 0.5
