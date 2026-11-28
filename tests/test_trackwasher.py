"""Smoke tests on synthetic audio: fast, no audio files needed."""
import os
import sys

import numpy as np
import pytest
import soundfile as sf

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import trackwasher as tw  # noqa: E402

SR = 48000


def stereo_tone(seconds=4.0, side_level=0.05, seed=1):
    """A few partials in the middle, a little uncorrelated noise on the sides."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(SR * seconds)) / SR
    mid = sum(0.12 * np.sin(2 * np.pi * f * t) for f in (110.0, 440.0, 1320.0, 3500.0))
    mid = mid + 0.02 * rng.standard_normal(t.size)
    side = side_level * rng.standard_normal(t.size)
    return np.stack([mid + side, mid - side], axis=1).astype(np.float32)


def mid_side(audio):
    return (audio[:, 0] + audio[:, 1]) * 0.5, (audio[:, 0] - audio[:, 1]) * 0.5


def test_presets_cover_every_stage():
    for name, values in tw.PRESETS.items():
        resolved = tw.resolve_preset(values)
        assert set(tw.STAGE_KEYS) - {"lufs"} <= set(resolved) | {"lufs"}, name


def test_adaptive_stereo_widens_and_keeps_bass_mono():
    audio = stereo_tone()
    out = tw.adaptive_stereo(audio, SR, width=1.4)
    assert out.shape == audio.shape
    _, side_in = mid_side(audio)
    _, side_out = mid_side(out)
    band_in = tw._band_filter(side_in, SR, 1000, 4000)
    band_out = tw._band_filter(side_out, SR, 1000, 4000)
    assert tw._rms(band_out) > tw._rms(band_in) * 1.3
    assert tw._rms(tw._band_filter(side_out, SR, 20, 60)) < tw._rms(tw._band_filter(side_in, SR, 20, 60)) * 0.2


def test_width_guard_holds_back_where_side_rivals_mid():
    audio = stereo_tone(side_level=0.05)
    half = len(audio) // 2
    mid, side = mid_side(audio)
    side = side.copy()
    side[half:] *= 8.0                      # second half: the side is as loud as the mid
    mid, side = mid * 0.3, side * 0.3       # headroom: keep the peak guard out of the picture
    audio = np.stack([mid + side, mid - side], axis=1).astype(np.float32)

    info = {}
    out = tw.adaptive_stereo(audio, SR, width=1.5, info=info)
    _, side_out = mid_side(out)
    edge = SR // 2

    def gain(sl):
        a = tw._band_filter(side, SR, 500, 4000)[sl]
        b = tw._band_filter(side_out, SR, 500, 4000)[sl]
        return tw._rms(b) / tw._rms(a)

    assert gain(slice(edge, half - edge)) == pytest.approx(1.5, abs=0.05)
    assert gain(slice(half + edge, len(audio) - edge)) == pytest.approx(1.0, abs=0.05)
    assert 1.0 < info["guard_seconds"] < 3.0


def test_width_guard_is_off_without_widening():
    audio = stereo_tone()
    mid, side = mid_side(audio)
    assert tw._width_guard(mid, side, SR, 1.0) is None


def test_ensure_silence_adds_only_what_is_missing():
    audio = stereo_tone(seconds=1.0)
    padded, head, tail = tw.ensure_silence(audio, SR, 3.0)
    assert head == pytest.approx(3.0, abs=0.05) and tail == pytest.approx(3.0, abs=0.05)
    again, head2, tail2 = tw.ensure_silence(padded, SR, 3.0)
    assert head2 == pytest.approx(0.0, abs=0.01) and tail2 == pytest.approx(0.0, abs=0.01)
    assert len(again) == len(padded)


def test_clean_suffix():
    assert tw.clean_suffix('_ma:st*er?') == "_master"
    assert tw.clean_suffix(" - Master ") == " - Master"


def test_strip_container_metadata_is_idempotent(tmp_path):
    path = tmp_path / "a.wav"
    sf.write(str(path), stereo_tone(seconds=0.2), SR, subtype="PCM_16")
    data = path.read_bytes()
    cleaned, _ = tw.strip_container_metadata(data)
    again, removed = tw.strip_container_metadata(cleaned)
    assert again == cleaned and removed == []


def test_wash_track_end_to_end(tmp_path):
    src = tmp_path / "in.wav"
    out = tmp_path / "out.wav"
    report = tmp_path / "out_report.md"
    sf.write(str(src), stereo_tone(seconds=6.0), SR, subtype="PCM_16")
    tw.wash_track(str(src), str(out), verbose=False, report_path=str(report), silence_seconds=1.0)
    audio, sr = sf.read(str(out))
    assert sr == SR and audio.shape[1] == 2
    assert len(audio) / sr == pytest.approx(8.0, abs=0.2)
    assert np.max(np.abs(audio)) <= 1.0
    text = report.read_text()
    assert "Adaptive stereo" in text and tw.__version__ in text
    assert (tmp_path / "out_report.png").exists()


def report_with_presence(corr):
    bands = [{"name": name, "corr": 0.9, "side_mid_db": -15.0} for name, _, _ in tw.ANALYSIS_BANDS]
    next(b for b in bands if b["name"] == "2-6 kHz")["corr"] = corr
    return {"correlation": 0.9, "bands": bands, "hf_phase_instability": 0.05, "band_limit": {"cutoff_hz": 20000.0}}


def test_stereo_depth_follows_presence_correlation():
    assert tw.plan_phase(None, 0.7)["intensity"] == pytest.approx(0.7)
    assert tw.plan_phase(report_with_presence(0.85), 0.7)["intensity"] == pytest.approx(0.7)
    assert tw.plan_phase(report_with_presence(0.55), 0.7)["intensity"] == pytest.approx(0.7 * 0.65)
    assert tw.plan_phase(report_with_presence(0.10), 0.7)["intensity"] == pytest.approx(0.7 * tw.DEPTH_FLOOR)


def test_width_capped_by_presence_correlation():
    assert tw.plan_stereo(report_with_presence(0.85), 1.4)["width"] == pytest.approx(1.4)
    assert tw.plan_stereo(report_with_presence(0.60), 1.4)["width"] == pytest.approx(1.2)
    plan = tw.plan_stereo(report_with_presence(0.40), 1.4)
    assert plan["width"] == pytest.approx(1.0) and "2-6 kHz" in plan["reason"]
