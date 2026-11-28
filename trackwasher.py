# ============================================================
#  trackwasher.py  —  Pre-mastering & audio enhancement for AI-generated music
#  Version 3.10
#
#  INSTALL:
#    pip install numpy scipy soundfile streamlit pyloudnorm matplotlib pydub
#
#  CLI USAGE:
#    python trackwasher.py input.wav output.wav
#    python trackwasher.py input.wav output.wav --preset suno
#    python trackwasher.py input.wav output.wav --phase 0.8 --stereo 1.4 --hf 0.6
#    python trackwasher.py input.wav output.flac --air 0.6 --drift 0.4 --clean-master
#
#  STREAMLIT UI:
#    streamlit run trackwasher.py
#
#  PROCESSING CHAIN (14 stages, the source analysis steers stages 2 and 4):
#    ── Audio Enhancement ──
#    1.  Phase decorrelation    : opens a small L/R phase offset in the midrange, level-neutral
#    2.  Adaptive stereo        : mono below 120 Hz, steadier HF side, width capped by analysis
#    3.  HF smoothing           : evens out harsh bursts above 12kHz, average level kept
#    4.  Air restoration        : rebuilds harmonics above the detected band limit
#    5.  Harmonic enrichment    : adds subtle even harmonics for analog warmth
#    6.  Micro-timing humanizer : introduces natural micro-timing feel
#    7.  Ambience shaping       : adds organic room character to the noise floor
#    ── Pre-Mastering ──
#    8.  Multiband compressor   : tightens dynamics per frequency band
#    9.  Tape saturation        : emulates analog tape warmth and character
#    10. Analog drift           : optional, off by default (pitch drift up to 0.18 % + soft saturation)
#    11. Glue compressor        : gentle bus compression for mix cohesion
#    12. Mid/Side EQ            : surgical spatial frequency shaping
#    13. Soft clipper            : transparent loudness maximizer
#    14. LUFS normalization     : loudness normalization + true peak limiting
#    A 10 Hz DC blocker runs just before stage 14.
#
#  EXPORT:
#    Output format follows the extension (.wav or .flac). --clean-master rewrites
#    the container with audio chunks only. --silence sets the silence ensured
#    before and after the music (3 s by default, 0 to leave the file as it is).
#    Every run writes <output>_report.md and .png: source analysis, what each stage
#    did, before/after measurements and spectrum (--no-report to skip).
# ============================================================

import numpy as np
import soundfile as sf
import scipy.signal as signal
import argparse
import sys
import os
import tempfile

__version__ = "3.10"


# ────────────────────────────────────────────────────────────
#  PRESETS
# ────────────────────────────────────────────────────────────

PRESETS = {
    "Custom": None,
    "Suno": {
        "phase": 0.7, "stereo": 1.4, "hf": 0.7, "air": 0.6, "harmonic": 0.3,
        "jitter": 0.4, "noise": 0.3,
        "multiband": 0.5, "tape": 0.4, "drift": 0.0, "glue": 0.4, "mseq": 0.4, "clip": 0.3,
        "lufs": -14.0,
    },
    "Udio": {
        "phase": 0.6, "stereo": 1.3, "hf": 0.8, "air": 0.5, "harmonic": 0.2,
        "jitter": 0.3, "noise": 0.25,
        "multiband": 0.4, "tape": 0.35, "drift": 0.0, "glue": 0.35, "mseq": 0.3, "clip": 0.25,
        "lufs": -14.0,
    },
    "Generic AI": {
        "phase": 0.6, "stereo": 1.3, "hf": 0.5, "air": 0.5, "harmonic": 0.25,
        "jitter": 0.3, "noise": 0.2,
        "multiband": 0.3, "tape": 0.25, "drift": 0.0, "glue": 0.3, "mseq": 0.25, "clip": 0.2,
        "lufs": -14.0,
    },
    "Light Touch": {
        "phase": 0.3, "stereo": 1.1, "hf": 0.3, "air": 0.3, "harmonic": 0.1,
        "jitter": 0.2, "noise": 0.1,
        "multiband": 0.15, "tape": 0.1, "drift": 0.0, "glue": 0.15, "mseq": 0.1, "clip": 0.1,
        "lufs": -14.0,
    },
}

DEFAULTS = {
    "phase": 0.6, "stereo": 1.3, "hf": 0.5, "air": 0.5, "harmonic": 0.25,
    "jitter": 0.3, "noise": 0.2,
    "multiband": 0.3, "tape": 0.25, "drift": 0.0, "glue": 0.3, "mseq": 0.25, "clip": 0.2,
    "lufs": -14.0,
}

# Every stage key, in processing order. "drift" is opt-in: its intensity defaults to 0.
STAGE_KEYS = ["phase", "stereo", "hf", "air", "harmonic", "jitter", "noise",
              "multiband", "tape", "drift", "glue", "mseq", "clip", "lufs"]


def resolve_preset(values: dict | None) -> dict:
    """Fill a preset with defaults, so presets saved by older versions keep working."""
    return {**DEFAULTS, **(values or {})}

BUILTIN_PRESET_NAMES = set(PRESETS.keys())

USER_PRESETS_FILE = os.environ.get(
    "TW_PRESETS_FILE",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "user_presets.json"),
)


def load_user_presets() -> dict:
    """Load user presets from JSON file."""
    if os.path.exists(USER_PRESETS_FILE):
        try:
            import json
            with open(USER_PRESETS_FILE, "r") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def save_user_presets(presets: dict) -> bool:
    """Save user presets to JSON file. Returns False if the location is not writable."""
    import json
    try:
        os.makedirs(os.path.dirname(os.path.abspath(USER_PRESETS_FILE)), exist_ok=True)
        with open(USER_PRESETS_FILE, "w") as f:
            json.dump(presets, f, indent=2)
        return True
    except OSError:
        return False


# ────────────────────────────────────────────────────────────
#  INPUT FORMAT HELPERS
# ────────────────────────────────────────────────────────────

def load_audio(path: str) -> tuple[np.ndarray, int]:
    """Load audio from WAV, FLAC, OGG, or MP3. Returns (float32 ndarray, sample_rate)."""
    ext = os.path.splitext(path)[1].lower()

    if ext == ".mp3":
        # libsndfile >= 1.1 decodes MP3 natively, so no ffmpeg is required.
        try:
            audio, sr = sf.read(path, dtype='float32')
            return audio, sr
        except Exception:
            pass
        from pydub import AudioSegment  # fallback, needs ffmpeg on the host
        seg = AudioSegment.from_mp3(path)
        sr = seg.frame_rate
        samples = np.array(seg.get_array_of_samples(), dtype=np.float32)
        samples = samples / (2 ** (seg.sample_width * 8 - 1))
        if seg.channels == 2:
            samples = samples.reshape(-1, 2)
        return samples, sr

    audio, sr = sf.read(path, dtype='float32')
    return audio, sr


# ────────────────────────────────────────────────────────────
#  AUDIO ENHANCEMENT
# ────────────────────────────────────────────────────────────

def _allpass1(x: np.ndarray, sample_rate: int, corner_hz: float) -> np.ndarray:
    """First-order all-pass: unity gain at every frequency, -90 degrees at the corner."""
    k = np.tan(np.pi * corner_hz / sample_rate)
    c = (k - 1.0) / (k + 1.0)
    return signal.lfilter([c, 1.0], [1.0, c], x)


def phase_decorrelation(audio: np.ndarray, sample_rate: int, intensity: float = 0.6) -> np.ndarray:
    """Enrich stereo depth with a small L/R phase offset, level-neutral.

    Each channel goes through its own all-pass filter, with corners placed either
    side of 1.5 kHz. Neither channel changes level at any frequency; only their
    relative phase opens up, by at most 30 degrees at full intensity, around the
    midrange. Folding to mono costs under 0.2 dB.
    """
    if audio.ndim < 2 or audio.shape[1] < 2 or intensity <= 0:
        return audio

    max_offset = np.radians(30.0 * min(float(intensity), 1.0))
    spread = np.tan(np.pi / 4.0 + max_offset / 4.0)     # corner ratio giving that peak offset
    centre = min(1500.0, sample_rate * 0.2)

    result = audio.copy()
    result[:, 0] = _allpass1(audio[:, 0], sample_rate, centre / spread)
    result[:, 1] = _allpass1(audio[:, 1], sample_rate, centre * spread)
    return result


def stereo_widening(audio: np.ndarray, width: float = 1.3) -> np.ndarray:
    """Widen perceived stereo image for a spacious, immersive mix (Mid/Side)."""
    if audio.ndim < 2 or audio.shape[1] < 2:
        return audio

    left = audio[:, 0]
    right = audio[:, 1]

    mid = (left + right) * 0.5
    side = (left - right) * 0.5
    side_widened = side * width

    result = audio.copy()
    result[:, 0] = mid + side_widened
    result[:, 1] = mid - side_widened

    peak = np.max(np.abs(result))
    if peak > 0.99:
        result = result / peak * 0.99
    return result


def hf_artifact_smoothing(audio: np.ndarray, sample_rate: int, intensity: float = 0.5) -> np.ndarray:
    """Even out harsh bursts above 12 kHz without lowering the average level of the highs.

    The band above 12 kHz is levelled over time: when it jumps above its own
    recent average it is pulled back, by 40 % of the overshoot at full intensity.
    A fixed make-up gain then restores the band's overall energy, so the track
    keeps its brightness. Both channels share one gain curve.
    """
    cutoff_hz = 12000
    nyq = sample_rate / 2.0

    if cutoff_hz >= nyq * 0.95 or intensity <= 0 or audio.shape[0] < 4096:
        return audio

    x = np.asarray(audio, dtype=np.float64)
    chans = x if x.ndim > 1 else x[:, None]

    # Single lowpass, HF derived by subtraction (complementary, phase-coherent)
    b_low, a_low = signal.butter(2, cutoff_hz / nyq, btype='low')
    low = signal.lfilter(b_low, a_low, chans, axis=0)
    high = chans - low
    level = _rms(high)
    if level < 1e-7:
        return audio

    linked = np.sqrt(np.mean(np.square(high), axis=1))
    fast = _smooth_envelope(linked, sample_rate, 150.0)     # follows individual bursts
    slow = _smooth_envelope(linked, sample_rate, 4.0)       # the band's recent average
    gain = np.minimum(1.0, slow / (fast + 1e-9)) ** (0.4 * min(float(intensity), 1.0))
    gain = np.maximum(gain, 10.0 ** (-6.0 / 20.0))

    tamed = high * gain[:, None]
    makeup = min(level / max(_rms(tamed), 1e-12), 10.0 ** (2.0 / 20.0))
    out = low + tamed * makeup
    return _peak_guard(out if x.ndim > 1 else out[:, 0], audio.dtype)


def harmonic_enrichment(audio: np.ndarray, intensity: float = 0.25) -> np.ndarray:
    """Add subtle even harmonics for analog warmth and musical richness."""
    if intensity <= 0:
        return audio

    # Asymmetric soft clipping generates even harmonics (warm, tube-like)
    # instead of tanh which generates harsh odd harmonics
    drive = 1.0 + intensity * 1.5
    driven = audio * drive
    # Asymmetric waveshaper: positive side clips softer than negative
    pos = driven - (driven ** 3) / 3.0  # cubic soft clip (even+odd but gentler)
    neg = np.tanh(driven * 0.8)         # softer saturation on negative
    saturated = np.where(driven >= 0, pos, neg)
    saturated = np.clip(saturated, -1.0, 1.0)
    saturated = saturated / drive  # compensate gain

    blend = intensity * 0.2  # reduced from 0.3 — subtler
    result = audio * (1.0 - blend) + saturated * blend

    peak = np.max(np.abs(result))
    if peak > 0.99:
        result = result / peak * 0.99
    return result


def micro_timing_jitter(audio: np.ndarray, sample_rate: int, intensity: float = 0.3) -> np.ndarray:
    """Add natural micro-timing feel around transients for a more human, groovy performance."""
    if intensity <= 0:
        return audio

    result = audio.copy()

    if audio.ndim > 1:
        mono = np.mean(audio, axis=1)
    else:
        mono = audio.copy()

    frame_size = int(sample_rate * 0.01)
    hop = frame_size // 2
    energy = np.array([
        np.sum(mono[i:i + frame_size] ** 2)
        for i in range(0, len(mono) - frame_size, hop)
    ])

    if len(energy) < 3:
        return audio

    threshold = np.mean(energy) + np.std(energy) * 1.5
    peaks, _ = signal.find_peaks(energy, height=threshold, distance=int(0.05 * sample_rate / hop))

    max_shift_samples = int(sample_rate * 0.0005 * intensity)
    if max_shift_samples < 1:
        return audio

    rng = np.random.default_rng(42)
    fade_len = max(16, frame_size // 4)

    for peak_idx in peaks:
        sample_pos = peak_idx * hop
        shift = rng.integers(-max_shift_samples, max_shift_samples + 1)
        if shift == 0:
            continue

        region_start = max(0, sample_pos - frame_size)
        region_end = min(len(result), sample_pos + frame_size)
        region_len = region_end - region_start

        if region_len < abs(shift) * 2 + fade_len * 2:
            continue

        n_ch = audio.shape[1] if audio.ndim > 1 else 1
        for ch in range(n_ch):
            if audio.ndim > 1:
                region = result[region_start:region_end, ch].copy()
            else:
                region = result[region_start:region_end].copy()

            # Shift via linear interpolation (no wrapping)
            indices = np.arange(len(region), dtype=np.float64) - shift
            indices = np.clip(indices, 0, len(region) - 1)
            shifted = np.interp(np.arange(len(region)), indices, region)

            # Crossfade at region boundaries to avoid discontinuities
            fade_in = np.linspace(0.0, 1.0, fade_len, dtype=np.float32)
            fade_out = np.linspace(1.0, 0.0, fade_len, dtype=np.float32)
            shifted[:fade_len] = region[:fade_len] * (1.0 - fade_in) + shifted[:fade_len] * fade_in
            shifted[-fade_len:] = region[-fade_len:] * (1.0 - fade_out) + shifted[-fade_len:] * fade_out

            if audio.ndim > 1:
                result[region_start:region_end, ch] = shifted
            else:
                result[region_start:region_end] = shifted

    return result


def spectral_noise_shaping(audio: np.ndarray, sample_rate: int, intensity: float = 0.2) -> np.ndarray:
    """Add organic room ambience and character to the noise floor for a more natural sound."""
    if intensity <= 0:
        return audio

    n_samples = len(audio)
    n_channels = audio.shape[1] if audio.ndim > 1 else 1

    rng = np.random.default_rng(123)
    result = audio.copy()

    # Signal envelope for gating — only add noise where there's audio
    if audio.ndim > 1:
        mono_env = np.max(np.abs(audio), axis=1)
    else:
        mono_env = np.abs(audio)
    # Smooth the envelope (~50ms window)
    env_len = max(1, int(sample_rate * 0.05))
    kernel = np.ones(env_len) / env_len
    gate = np.convolve(mono_env, kernel, mode='same')
    gate = np.clip(gate / (np.max(gate) + 1e-10), 0.0, 1.0)

    for ch in range(n_channels):
        white = rng.standard_normal(n_samples).astype(np.float32)

        b_pink = np.array([0.049922035, -0.095993537, 0.050612699, -0.004709510])
        a_pink = np.array([1.0, -2.494956002, 2.017265875, -0.522189400])
        pink = signal.lfilter(b_pink, a_pink, white)

        pink_peak = np.max(np.abs(pink))
        if pink_peak > 0:
            pink = pink / pink_peak

        # Much lower noise floor: -96 to -78 dB (was -80 to -50)
        noise_db = -96.0 + intensity * 18.0
        noise_level = 10.0 ** (noise_db / 20.0)
        pink_scaled = pink * noise_level * gate  # gated: silent in silent parts

        if audio.ndim > 1:
            result[:, ch] = result[:, ch] + pink_scaled
        else:
            result = result + pink_scaled

    return result


# ────────────────────────────────────────────────────────────
#  PRE-MASTERING
# ────────────────────────────────────────────────────────────

def _compress_signal(x: np.ndarray, threshold_db: float, ratio: float,
                     attack_ms: float, release_ms: float, sample_rate: int) -> np.ndarray:
    """Apply dynamic range compression to a 1D signal."""
    threshold = 10.0 ** (threshold_db / 20.0)
    attack_coeff = np.exp(-1.0 / (sample_rate * attack_ms / 1000.0))
    release_coeff = np.exp(-1.0 / (sample_rate * release_ms / 1000.0))

    envelope = np.zeros_like(x)
    env = 0.0
    for i in range(len(x)):
        level = abs(x[i])
        if level > env:
            env = attack_coeff * env + (1.0 - attack_coeff) * level
        else:
            env = release_coeff * env + (1.0 - release_coeff) * level
        envelope[i] = env

    gain = np.ones_like(x)
    mask = envelope > threshold
    if np.any(mask):
        over_db = 20.0 * np.log10(np.clip(envelope[mask] / threshold, 1e-10, None))
        gain_reduction_db = over_db * (1.0 - 1.0 / ratio)
        gain[mask] = 10.0 ** (-gain_reduction_db / 20.0)

    return x * gain


def multiband_compressor(audio: np.ndarray, sample_rate: int, intensity: float = 0.3) -> np.ndarray:
    """3-band compressor: phase-coherent band splitting with independent compression."""
    if intensity <= 0:
        return audio

    nyq = sample_rate / 2.0
    low_cut = min(250.0 / nyq, 0.95)
    high_cut = min(4000.0 / nyq, 0.95)

    if low_cut >= high_cut:
        return audio

    # Phase-coherent splitting: use lowpass and derive other bands by subtraction
    b_lo, a_lo = signal.butter(2, low_cut, btype='low')
    b_lohi, a_lohi = signal.butter(2, high_cut, btype='low')

    # Compression settings per band, scaled by intensity
    threshold_base = -18.0 + (1.0 - intensity) * 10.0  # -18 to -8 dB
    ratio = 1.5 + intensity * 1.5  # 1.5:1 to 3:1 (gentler)

    result = audio.copy()
    n_channels = result.shape[1] if audio.ndim > 1 else 1

    for ch in range(n_channels):
        chan = result[:, ch] if audio.ndim > 1 else result

        # Phase-coherent band splitting
        low = signal.lfilter(b_lo, a_lo, chan)
        below_high = signal.lfilter(b_lohi, a_lohi, chan)
        mid = below_high - low        # mid = lowpass@4k - lowpass@250
        high = chan - below_high       # high = original - lowpass@4k

        # Different attack/release per band
        low_c = _compress_signal(low, threshold_base - 2, ratio, 30.0, 200.0, sample_rate)
        mid_c = _compress_signal(mid, threshold_base, ratio * 0.8, 15.0, 150.0, sample_rate)
        high_c = _compress_signal(high, threshold_base + 2, ratio * 0.6, 5.0, 80.0, sample_rate)

        out = low_c + mid_c + high_c

        if audio.ndim > 1:
            result[:, ch] = out
        else:
            result = out

    peak = np.max(np.abs(result))
    if peak > 0.99:
        result = result / peak * 0.99
    return result


def tape_saturation(audio: np.ndarray, intensity: float = 0.25, sample_rate: int = 48000) -> np.ndarray:
    """Emulate analog tape: asymmetric soft saturation + subtle HF rolloff + compression."""
    if intensity <= 0:
        return audio

    drive = 1.0 + intensity * 3.0

    # Asymmetric saturation (tape characteristic: positive peaks clip differently)
    driven = audio * drive
    pos = np.tanh(driven * 1.0)
    neg = np.tanh(driven * 0.85)  # slight asymmetry
    saturated = np.where(driven >= 0, pos, neg)
    saturated = saturated / drive  # compensate gain

    # Blend dry/wet
    blend = intensity * 0.5
    result = audio * (1.0 - blend) + saturated * blend

    # Subtle HF rolloff (tape naturally rolls off highs)
    nyq = sample_rate / 2.0
    rolloff_freq = min(0.9, 15000.0 / nyq)
    if rolloff_freq < 0.95:
        b_roll, a_roll = signal.butter(1, rolloff_freq, btype='low')
        rolloff_blend = intensity * 0.2
        if audio.ndim > 1:
            for ch in range(audio.shape[1]):
                filtered = signal.lfilter(b_roll, a_roll, result[:, ch])
                result[:, ch] = result[:, ch] * (1.0 - rolloff_blend) + filtered * rolloff_blend
        else:
            filtered = signal.lfilter(b_roll, a_roll, result)
            result = result * (1.0 - rolloff_blend) + filtered * rolloff_blend

    peak = np.max(np.abs(result))
    if peak > 0.99:
        result = result / peak * 0.99
    return result


def glue_compressor(audio: np.ndarray, sample_rate: int, intensity: float = 0.3) -> np.ndarray:
    """Gentle stereo bus compression for mix cohesion (VCA-style glue)."""
    if intensity <= 0:
        return audio

    threshold_db = -18.0 + (1.0 - intensity) * 10.0  # -18 to -8 dB
    ratio = 1.5 + intensity * 1.5  # 1.5:1 to 3:1
    attack_ms = 30.0 - intensity * 20.0  # 30ms to 10ms
    release_ms = 250.0 - intensity * 100.0  # 250ms to 150ms

    result = audio.copy()

    if audio.ndim > 1:
        # Linked stereo compression: use max envelope across channels
        mono_env = np.max(np.abs(audio), axis=1)
        gain = np.ones_like(mono_env)

        threshold = 10.0 ** (threshold_db / 20.0)
        attack_coeff = np.exp(-1.0 / (sample_rate * attack_ms / 1000.0))
        release_coeff = np.exp(-1.0 / (sample_rate * release_ms / 1000.0))

        env = 0.0
        envelope = np.zeros_like(mono_env)
        for i in range(len(mono_env)):
            level = mono_env[i]
            if level > env:
                env = attack_coeff * env + (1.0 - attack_coeff) * level
            else:
                env = release_coeff * env + (1.0 - release_coeff) * level
            envelope[i] = env

        mask = envelope > threshold
        if np.any(mask):
            over_db = 20.0 * np.log10(np.clip(envelope[mask] / threshold, 1e-10, None))
            gain_reduction_db = over_db * (1.0 - 1.0 / ratio)
            gain[mask] = 10.0 ** (-gain_reduction_db / 20.0)

        for ch in range(audio.shape[1]):
            result[:, ch] = audio[:, ch] * gain
    else:
        result = _compress_signal(audio, threshold_db, ratio, attack_ms, release_ms, sample_rate)

    peak = np.max(np.abs(result))
    if peak > 0.99:
        result = result / peak * 0.99
    return result


def midside_eq(audio: np.ndarray, sample_rate: int, intensity: float = 0.25) -> np.ndarray:
    """Mid/Side EQ: tighten bass in center, add air on sides."""
    if intensity <= 0 or audio.ndim < 2 or audio.shape[1] < 2:
        return audio

    left = audio[:, 0]
    right = audio[:, 1]
    mid = (left + right) * 0.5
    side = (left - right) * 0.5

    nyq = sample_rate / 2.0

    # Mid: gentle bass tightening at ~40Hz (sub-bass only, not bass fundamentals)
    hp_freq = min(40.0 / nyq, 0.4)
    b_hp, a_hp = signal.butter(1, hp_freq, btype='high')
    mid_filtered = signal.lfilter(b_hp, a_hp, mid)
    mid = mid * (1.0 - intensity * 0.15) + mid_filtered * (intensity * 0.15)

    # Mid: subtle presence boost 3-5kHz (narrower, less aggressive)
    lo_pres = min(3000.0 / nyq, 0.9)
    hi_pres = min(5000.0 / nyq, 0.95)
    if lo_pres < 0.9 and hi_pres < 0.95:
        b_pres, a_pres = signal.butter(2, [lo_pres, hi_pres], btype='band')
        presence = signal.lfilter(b_pres, a_pres, mid)
        mid = mid + presence * intensity * 0.08  # reduced from 0.15

    # Side: gentle air boost >12kHz (narrower, subtler)
    air_freq = min(12000.0 / nyq, 0.95)
    if air_freq < 0.95:
        b_air, a_air = signal.butter(2, air_freq, btype='high')
        air = signal.lfilter(b_air, a_air, side)
        side = side + air * intensity * 0.15  # reduced from 0.3

    # Side: reduce bass below 120Hz for mono compatibility (gentler)
    side_hp_freq = min(120.0 / nyq, 0.4)
    b_shp, a_shp = signal.butter(1, side_hp_freq, btype='high')
    side_filtered = signal.lfilter(b_shp, a_shp, side)
    side = side * (1.0 - intensity * 0.25) + side_filtered * (intensity * 0.25)

    result = audio.copy()
    result[:, 0] = mid + side
    result[:, 1] = mid - side

    peak = np.max(np.abs(result))
    if peak > 0.99:
        result = result / peak * 0.99
    return result


def soft_clipper(audio: np.ndarray, intensity: float = 0.2) -> np.ndarray:
    """Transparent soft clipping for final loudness maximization (+1-2 dB)."""
    if intensity <= 0:
        return audio

    # Drive into the clipper
    drive = 1.0 + intensity * 1.5  # 1.0 to 2.5
    driven = audio * drive

    # Soft clip using a cubic waveshaper (more transparent than tanh)
    threshold = 0.85
    result = np.where(
        np.abs(driven) <= threshold,
        driven,
        np.sign(driven) * (threshold + (1.0 - threshold) * np.tanh(
            (np.abs(driven) - threshold) / (1.0 - threshold)
        ))
    )

    # Compensate gain
    result = result / drive

    # Blend
    blend = intensity * 0.6
    result = audio * (1.0 - blend) + result * blend

    peak = np.max(np.abs(result))
    if peak > 0.99:
        result = result / peak * 0.99
    return result


def lufs_normalize(audio: np.ndarray, sample_rate: int, target_lufs: float = -14.0) -> np.ndarray:
    """Normalize to target LUFS with true peak limiting at -1 dBTP."""
    import pyloudnorm as pyln

    meter = pyln.Meter(sample_rate)
    current_lufs = meter.integrated_loudness(audio)

    if np.isinf(current_lufs) or np.isnan(current_lufs):
        return audio

    gain_db = target_lufs - current_lufs
    gain_linear = 10.0 ** (gain_db / 20.0)
    result = audio * gain_linear

    true_peak_limit = 10.0 ** (-1.0 / 20.0)  # -1 dBTP ~ 0.891
    peak = np.max(np.abs(result))
    if peak > true_peak_limit:
        # Soft-knee limiting for samples approaching the ceiling
        knee_start = true_peak_limit * 0.85
        above_knee = np.abs(result) > knee_start
        if np.any(above_knee):
            x = np.abs(result[above_knee])
            # Smooth compression curve from knee_start to true_peak_limit
            compressed = knee_start + (true_peak_limit - knee_start) * np.tanh(
                (x - knee_start) / (true_peak_limit - knee_start)
            )
            result[above_knee] = np.sign(result[above_knee]) * compressed

    # Hard safety clip — never exceed [-1.0, 1.0]
    result = np.clip(result, -1.0, 1.0)

    return result


# ────────────────────────────────────────────────────────────
#  SPECTROGRAM HELPER
# ────────────────────────────────────────────────────────────

def make_spectrogram_figure(audio_before: np.ndarray, audio_after: np.ndarray, sample_rate: int):
    """Create a side-by-side spectrogram comparison figure."""
    import matplotlib.pyplot as plt
    import matplotlib
    matplotlib.use("Agg")

    if audio_before.ndim > 1:
        mono_before = np.mean(audio_before, axis=1)
    else:
        mono_before = audio_before
    if audio_after.ndim > 1:
        mono_after = np.mean(audio_after, axis=1)
    else:
        mono_after = audio_after

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 4), dpi=100)
    fig.patch.set_facecolor("#0e1117")

    for ax, data, title in [(ax1, mono_before, "Before"), (ax2, mono_after, "After")]:
        ax.set_facecolor("#0e1117")
        ax.specgram(data, NFFT=2048, Fs=sample_rate, noverlap=1024, cmap="magma", vmin=-100, vmax=0)
        ax.set_title(title, color="white", fontsize=13, fontweight="bold")
        ax.set_xlabel("Time (s)", color="#aaa", fontsize=10)
        ax.set_ylabel("Frequency (Hz)", color="#aaa", fontsize=10)
        ax.tick_params(colors="#888")
        ax.set_ylim(0, min(sample_rate / 2, 20000))

    fig.tight_layout(pad=2.0)
    return fig


# ────────────────────────────────────────────────────────────
#  SOURCE ANALYSIS  (what an AI-generated file reveals)
# ────────────────────────────────────────────────────────────

ANALYSIS_BANDS = [
    ("20-120 Hz", 20.0, 120.0),
    ("120-500 Hz", 120.0, 500.0),
    ("500 Hz-2 kHz", 500.0, 2000.0),
    ("2-6 kHz", 2000.0, 6000.0),
    ("6-12 kHz", 6000.0, 12000.0),
    ("12 kHz+", 12000.0, None),
]


def _as_mono(audio: np.ndarray) -> np.ndarray:
    return audio if audio.ndim == 1 else np.mean(audio, axis=1)


def _rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(x, dtype=np.float64)))) if x.size else 0.0


def _db(x: float, floor: float = 1e-12) -> float:
    return 20.0 * np.log10(max(float(x), floor))


def _corr(a: np.ndarray, b: np.ndarray) -> float:
    if a.size < 2 or np.std(a) < 1e-12 or np.std(b) < 1e-12:
        return 0.0
    return float(np.clip(np.corrcoef(a, b)[0, 1], -1.0, 1.0))


def _band_filter(x: np.ndarray, sr: int, low, high) -> np.ndarray:
    nyq = sr / 2.0
    hi = min(high, nyq * 0.97) if high else nyq * 0.97
    lo = max(low, 10.0)
    if lo >= hi:
        return np.zeros_like(x)
    sos = signal.butter(4, [lo / nyq, hi / nyq], btype="bandpass", output="sos")
    return signal.sosfiltfilt(sos, x)


def detect_band_limit(mono: np.ndarray, sr: int) -> dict:
    """Locate the frequency where the spectrum collapses and measure how abrupt it is.

    Looks for the steepest discontinuity rather than a fixed threshold: a generated
    file often keeps a noise floor above the wall, which hides it from a simple
    level test.
    """
    out = {"cutoff_hz": None, "drop_db": 0.0, "brickwall": False, "freqs": None, "spectrum_db": None}
    nperseg = int(min(16384, len(mono)))
    if nperseg < 2048:
        return out
    f, pxx = signal.welch(mono, fs=sr, nperseg=nperseg, noverlap=nperseg // 2)
    db = 10.0 * np.log10(pxx + 1e-20)
    ref_mask = (f >= 1000) & (f <= 6000)
    if not np.any(ref_mask):
        return out
    ref = float(np.median(db[ref_mask]))
    nyq = sr / 2.0
    out["freqs"], out["spectrum_db"], out["reference_db"] = f, db, ref

    df = float(f[1] - f[0]) if len(f) > 1 else 0.0
    if df <= 0:
        return out

    span = 2000.0
    best_drop, best_f, best_above = 0.0, None, None
    for fi in np.arange(8000.0, max(8000.0, nyq - 1000.0), 100.0):
        i0, i1, i2 = int((fi - span) / df), int(fi / df), int((fi + span) / df)
        i0, i2 = max(i0, 1), min(i2, len(f))
        if i1 - i0 < 3 or i2 - i1 < 3:
            continue
        lvl_below = float(np.median(db[i0:i1]))
        lvl_above = float(np.median(db[i1:i2]))
        drop = lvl_below - lvl_above
        if drop > best_drop:
            best_drop, best_f, best_above = drop, float(fi), lvl_above

    if best_f is not None and best_drop >= 15.0 and best_above <= ref - 30.0 and best_f <= nyq * 0.95:
        out.update({"cutoff_hz": _wall_knee(f, db, best_f, span), "drop_db": float(best_drop), "brickwall": True})
        return out

    alive = f[(f >= 1000) & (db > ref - 60.0)]
    out["cutoff_hz"] = float(alive.max()) if alive.size else None
    out["drop_db"] = float(best_drop)
    return out


def _wall_knee(f: np.ndarray, db: np.ndarray, centre: float, span: float) -> float:
    """Where the content actually starts to fall, near a detected wall.

    The steepest-drop search answers to within its 2 kHz window, and tends to
    land above the real edge. This walks back to the last frequency still
    within 10 dB of the solid content below the wall.
    """
    df = float(f[1] - f[0])
    solid = db[(f >= centre - 2.0 * span) & (f < centre - span)]
    win = (f >= centre - span) & (f <= centre + span)
    if solid.size < 3 or np.count_nonzero(win) < 3:
        return float(centre)
    smooth = signal.medfilt(db[win], kernel_size=max(3, int(200.0 / df) | 1))
    alive = f[win][smooth >= float(np.median(solid)) - 10.0]
    return float(round(alive.max() / 100.0) * 100.0) if alive.size else float(centre)


def _hf_balance_db(f, spectrum_db) -> float | None:
    """Energy of the 6-12 kHz band relative to 500 Hz-2 kHz, from the average spectrum."""
    if f is None or spectrum_db is None or f[-1] < 12000.0:
        return None
    power = 10.0 ** (np.asarray(spectrum_db) / 10.0)
    highs = float(np.sum(power[(f >= 6000.0) & (f < 12000.0)]))
    mids = float(np.sum(power[(f >= 500.0) & (f < 2000.0)]))
    if mids <= 0 or highs <= 0:
        return None
    return 10.0 * np.log10(highs / mids)


def _true_peak_db(audio: np.ndarray, sr: int) -> float:
    """Inter-sample peak estimate via 4x oversampling."""
    try:
        up = signal.resample_poly(audio, 4, 1, axis=0)
        return _db(float(np.max(np.abs(up))))
    except Exception:
        return _db(float(np.max(np.abs(audio))) if audio.size else 0.0)


def _clipped_runs(audio: np.ndarray, threshold: float = 0.9995, min_run: int = 3) -> int:
    """Count runs of consecutive samples pinned at full scale."""
    flat = np.any(np.abs(audio) >= threshold, axis=1) if audio.ndim > 1 else np.abs(audio) >= threshold
    if not np.any(flat):
        return 0
    idx = np.flatnonzero(np.diff(np.concatenate(([0], flat.view(np.int8), [0]))))
    starts, ends = idx[0::2], idx[1::2]
    return int(np.sum((ends - starts) >= min_run))


def _hf_phase_instability(left: np.ndarray, right: np.ndarray, sr: int) -> float:
    """Spread of L/R correlation over time in the 10-18 kHz band.

    A steady stereo image gives a near-constant correlation. Phaser-like
    modulation in the highs makes it swing, which is what this measures.
    """
    nyq = sr / 2.0
    if nyq <= 11000:
        return 0.0
    lb = _band_filter(left, sr, 10000.0, min(18000.0, nyq * 0.95))
    rb = _band_filter(right, sr, 10000.0, min(18000.0, nyq * 0.95))
    win = int(0.1 * sr)
    if win < 256 or lb.size < win * 8:
        return 0.0
    n = (lb.size // win) * win
    lw = lb[:n].reshape(-1, win)
    rw = rb[:n].reshape(-1, win)
    energy = np.sqrt(np.mean(lw ** 2, axis=1) + np.mean(rw ** 2, axis=1))
    keep = energy > (np.median(energy) * 0.25)
    if np.count_nonzero(keep) < 8:
        return 0.0
    corrs = [_corr(a, b) for a, b in zip(lw[keep], rw[keep])]
    return float(np.std(corrs))


def read_container_metadata(data: bytes) -> dict:
    """Read tags without extra dependencies: WAV LIST/INFO chunks and MP3 ID3v2 text frames."""
    tags = {}
    try:
        if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
            pos, end = 12, min(len(data), 8 * 1024 * 1024)
            while pos + 8 <= end:
                cid = data[pos:pos + 4]
                size = int.from_bytes(data[pos + 4:pos + 8], "little")
                body = data[pos + 8:pos + 8 + size]
                if cid == b"LIST" and body[:4] == b"INFO":
                    p = 4
                    while p + 8 <= len(body):
                        k = body[p:p + 4].decode("latin-1", "ignore")
                        n = int.from_bytes(body[p + 4:p + 8], "little")
                        v = body[p + 8:p + 8 + n].split(b"\x00")[0].decode("utf-8", "ignore")
                        if v:
                            tags[k.strip()] = v
                        p += 8 + n + (n % 2)
                elif cid == b"id3 ":
                    tags.update(_read_id3(body))
                pos += 8 + size + (size % 2)
        elif data[:3] == b"ID3":
            tags.update(_read_id3(data))
    except Exception:
        pass
    return tags


def _read_id3(data: bytes) -> dict:
    tags = {}
    try:
        if data[:3] != b"ID3":
            return tags
        size = 0
        for b in data[6:10]:
            size = (size << 7) | (b & 0x7F)
        pos, end = 10, min(10 + size, len(data))
        while pos + 10 <= end:
            fid = data[pos:pos + 4].decode("latin-1", "ignore")
            if not fid.strip("\x00"):
                break
            fsize = int.from_bytes(data[pos + 4:pos + 8], "big")
            body = data[pos + 10:pos + 10 + fsize]
            if fid.startswith("T") and body:
                tags[fid] = body[1:].split(b"\x00")[0].decode("utf-8", "ignore")
            elif fid == "COMM" and len(body) > 4:
                tags["COMM"] = body[4:].split(b"\x00")[-1].decode("utf-8", "ignore")
            pos += 10 + fsize
    except Exception:
        pass
    return tags


def analyze_source(audio: np.ndarray, sr: int, max_seconds: float = 90.0) -> dict:
    """Measure the tell-tale traits of a generated track. Returns a report dict."""
    a = np.asarray(audio, dtype=np.float64)
    if a.ndim == 1:
        a = a[:, None]
    total = a.shape[0]
    max_n = int(max_seconds * sr)
    if total > max_n:
        start = (total - max_n) // 2
        a = a[start:start + max_n]
    mono = _as_mono(a)

    report = {
        "sample_rate": int(sr),
        "channels": int(a.shape[1]),
        "duration_s": float(total / sr),
        "analysed_s": float(a.shape[0] / sr),
    }

    bl = detect_band_limit(mono, sr)
    report["_freqs"] = bl.pop("freqs", None)
    report["_spectrum_db"] = bl.pop("spectrum_db", None)
    report["band_limit"] = bl
    report["hf_balance_db"] = _hf_balance_db(report["_freqs"], report["_spectrum_db"])

    peak = float(np.max(np.abs(a))) if a.size else 0.0
    report["peak_dbfs"] = _db(peak)
    report["true_peak_dbtp"] = _true_peak_db(a, sr)
    report["rms_dbfs"] = _db(_rms(mono))
    report["crest_db"] = report["peak_dbfs"] - report["rms_dbfs"]
    report["dc_offset"] = float(np.mean(mono))
    report["clipped_runs"] = _clipped_runs(a)

    try:
        import pyloudnorm as pyln
        meter = pyln.Meter(sr)
        report["lufs"] = float(meter.integrated_loudness(a if a.shape[1] > 1 else mono))
    except Exception:
        report["lufs"] = None

    bands = []
    if a.shape[1] >= 2:
        left, right = a[:, 0], a[:, 1]
        mid, side = (left + right) / 2.0, (left - right) / 2.0
        report["correlation"] = _corr(left, right)
        report["side_mid_db"] = _db(_rms(side)) - _db(_rms(mid))
        stereo_rms = float(np.sqrt((_rms(left) ** 2 + _rms(right) ** 2) / 2.0))
        report["mono_loss_db"] = _db(_rms(mid)) - _db(stereo_rms)
        report["hf_phase_instability"] = _hf_phase_instability(left, right, sr)
        for name, lo, hi in ANALYSIS_BANDS:
            lb, rb = _band_filter(left, sr, lo, hi), _band_filter(right, sr, lo, hi)
            mb, sb = (lb + rb) / 2.0, (lb - rb) / 2.0
            bands.append({
                "name": name,
                "corr": _corr(lb, rb),
                "side_mid_db": _db(_rms(sb)) - _db(_rms(mb)),
            })
    else:
        report["correlation"] = None
        report["side_mid_db"] = None
        report["mono_loss_db"] = 0.0
        report["hf_phase_instability"] = 0.0
    report["bands"] = bands

    report["findings"] = _build_findings(report)
    report["suggestions"] = _build_suggestions(report)
    return report


def _build_findings(r: dict) -> list:
    """Return [(level, text)] with level in 'ok' | 'check' | 'issue'. No drama."""
    out = []
    bl = r.get("band_limit", {})
    cut, nyq = bl.get("cutoff_hz"), r["sample_rate"] / 2.0
    if cut:
        khz = cut / 1000.0
        if bl.get("brickwall") and cut >= AIR_MAX_CUTOFF_HZ:
            out.append(("ok", f"Spectrum runs up to {khz:.1f} kHz before it drops. "
                              f"Nothing audible is missing, air restoration will stay out of the way."))
        elif bl.get("brickwall") and cut < 17000:
            out.append(("issue", f"Content stops dead at {khz:.1f} kHz ({bl['drop_db']:.0f} dB drop). "
                                 f"Typical of a model trained on compressed audio. Smoothing cannot "
                                 f"restore what is not there: only band extension will."))
        elif bl.get("brickwall"):
            out.append(("check", f"Band limit at {khz:.1f} kHz ({bl['drop_db']:.0f} dB drop). "
                                 f"Mild, but the air above it is missing."))
        else:
            out.append(("ok", f"Spectrum runs up to {khz:.1f} kHz, no artificial wall "
                              f"(Nyquist is {nyq/1000:.1f} kHz)."))

    balance = r.get("hf_balance_db")
    if dark_profile(r):
        out.append(("check", f"Dark profile: 6-12 kHz sits {abs(balance):.1f} dB under the midrange. "
                             f"Keep the HF refinement light."))

    corr = r.get("correlation")
    if corr is not None:
        if corr < 0.0:
            out.append(("issue", f"Overall L/R correlation is {corr:+.2f}. The channels fight each "
                                 f"other and the mix will partly cancel in mono."))
        elif corr < 0.3:
            out.append(("check", f"Overall L/R correlation is {corr:+.2f}. Very wide image, "
                                 f"widening it further is risky."))
        elif corr < 0.5:
            out.append(("check", f"Overall L/R correlation is {corr:+.2f}. Wide image, widen with care."))
        else:
            out.append(("ok", f"Overall L/R correlation is {corr:+.2f}, a solid stereo image."))

    highs = [b for b in r.get("bands", []) if b["name"] in ("6-12 kHz", "12 kHz+")]
    if highs:
        hf_corr = min(b["corr"] for b in highs)
        hf_sm = max(b["side_mid_db"] for b in highs)
        if hf_sm > -6.0 or hf_corr < 0.2:
            out.append(("check", f"Highs already sit off-centre (correlation {hf_corr:+.2f}, "
                                 f"side/mid {hf_sm:+.1f} dB above 6 kHz). Widening would pile side "
                                 f"onto side and make the top end hollow in mono."))

    loss = r.get("mono_loss_db", 0.0)
    if loss < -3.0:
        out.append(("issue", f"Folding to mono costs {abs(loss):.1f} dB. Club systems and phone "
                             f"speakers will hear a thinner track."))
    elif loss < -1.0:
        out.append(("check", f"Folding to mono costs {abs(loss):.1f} dB."))

    bass = next((b for b in r.get("bands", []) if b["name"] == "20-120 Hz"), None)
    if bass and bass["corr"] < 0.7:
        out.append(("check", f"Low end is not centred (correlation {bass['corr']:+.2f} below 120 Hz). "
                             f"Mono-ing the bass will tighten it."))

    inst = r.get("hf_phase_instability", 0.0)
    if inst > 0.30:
        out.append(("issue", f"Stereo image swings in the 10-18 kHz band (spread {inst:.2f}). "
                             f"That is the phaser-like signature of generated highs. "
                             f"Widening will amplify it."))
    elif inst > 0.18:
        out.append(("check", f"Some movement in the high-frequency stereo image (spread {inst:.2f})."))

    tp = r.get("true_peak_dbtp")
    if tp is not None and tp > -0.1:
        out.append(("check", f"True peak at {tp:+.2f} dBTP. Lossy encoders will clip it."))
    if r.get("clipped_runs", 0) > 0:
        out.append(("check", f"{r['clipped_runs']} clipped runs already in the source."))

    crest = r.get("crest_db")
    if crest is not None and crest < 6.0:
        out.append(("check", f"Crest factor is {crest:.1f} dB. The source is already squashed, "
                             f"so go easy on the compressor and clipper."))

    if abs(r.get("dc_offset", 0.0)) > 1e-3:
        out.append(("check", f"DC offset of {r['dc_offset']:+.4f} eats headroom."))

    lufs = r.get("lufs")
    if lufs is not None:
        out.append(("ok", f"Integrated loudness: {lufs:.1f} LUFS."))
    return out


def _build_suggestions(r: dict) -> list:
    """Settings worth trying, derived from the measurements."""
    s = []
    bl = r.get("band_limit", {})
    walled = air_dosage(bl, r["sample_rate"], 1.0) > 0
    if dark_profile(r):
        s.append(f"HF refinement: start at {HF_DARK_INTENSITY:.2f} or below, the source is already dark.")
    elif walled and bl["cutoff_hz"] < 13000.0:
        s.append("HF refinement: leave it low. It works above 12 kHz and the source has next to nothing there.")
    if walled:
        s.append(f"Air restoration: rebuilds harmonics above {bl['cutoff_hz']/1000:.1f} kHz, "
                 f"dosed on the {bl['drop_db']:.0f} dB drop. 0.4 to 0.6 is a natural amount.")
    inst = r.get("hf_phase_instability", 0.0)
    corr = r.get("correlation")
    highs = [b for b in r.get("bands", []) if b["name"] in ("6-12 kHz", "12 kHz+")]
    hf_wide = bool(highs) and (max(b["side_mid_db"] for b in highs) > -6.0
                               or min(b["corr"] for b in highs) < 0.2)
    if inst > 0.18 or (corr is not None and corr < 0.3) or hf_wide:
        s.append("Stereo width: stay at or under 1.1, the top end is already spread.")
    elif corr is not None and corr > 0.7:
        s.append("Stereo width: 1.3 to 1.4 is safe, the image is tight.")
    bass = next((b for b in r.get("bands", []) if b["name"] == "20-120 Hz"), None)
    if bass and bass["corr"] < 0.7:
        s.append("Mid/Side EQ: raise it to 0.5, it recentres the low end.")
    if (r.get("crest_db") or 99) < 6.0:
        s.append("Multiband and glue: 0.2 to 0.3, and soft clipper at 0.1. The source is already dense.")
    lufs = r.get("lufs")
    if lufs is not None and lufs > -13.0:
        s.append(f"Source already sits at {lufs:.1f} LUFS: normalising to -14 will turn it down.")
    return s


def make_analysis_figure(report: dict):
    """Average spectrum with the detected wall, plus per-band L/R correlation."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    f, db = report.get("_freqs"), report.get("_spectrum_db")
    bands = report.get("bands", [])
    fig, axes = plt.subplots(1, 2 if bands else 1, figsize=(14, 3.6), dpi=100)
    axes = np.atleast_1d(axes)
    fig.patch.set_facecolor("#0e1117")

    ax = axes[0]
    ax.set_facecolor("#0e1117")
    if f is not None and db is not None:
        ax.semilogx(f[1:], db[1:], color="#ff4b4b", linewidth=1.2)
        cut = report.get("band_limit", {}).get("cutoff_hz")
        if cut:
            ax.axvline(cut, color="#ffd166", linestyle="--", linewidth=1.2)
            ax.text(cut * 0.97, float(np.max(db)) - 5, f"{cut/1000:.1f} kHz",
                    color="#ffd166", fontsize=9, ha="right")
        ax.set_xlim(20, report["sample_rate"] / 2)
        ax.set_ylim(float(np.max(db)) - 110, float(np.max(db)) + 5)
    ax.set_title("Average spectrum", color="white", fontsize=12, fontweight="bold")
    ax.set_xlabel("Frequency (Hz)", color="#aaa", fontsize=9)
    ax.set_ylabel("Level (dB)", color="#aaa", fontsize=9)
    ax.tick_params(colors="#888", labelsize=8)
    ax.grid(True, which="both", color="#333", linewidth=0.4)

    if bands:
        ax2 = axes[1]
        ax2.set_facecolor("#0e1117")
        names = [b["name"] for b in bands]
        vals = [b["corr"] for b in bands]
        colors = ["#ff4b4b" if v < 0.3 else "#ffd166" if v < 0.7 else "#3ddc97" for v in vals]
        ax2.bar(range(len(vals)), vals, color=colors)
        ax2.axhline(0, color="#666", linewidth=0.8)
        ax2.set_xticks(range(len(names)))
        ax2.set_xticklabels(names, rotation=30, ha="right", color="#aaa", fontsize=8)
        ax2.set_ylim(-1, 1)
        ax2.set_title("L/R correlation per band", color="white", fontsize=12, fontweight="bold")
        ax2.tick_params(colors="#888", labelsize=8)
        ax2.grid(True, axis="y", color="#333", linewidth=0.4)

    fig.tight_layout(pad=1.5)
    return fig


def format_analysis_text(report: dict) -> str:
    """Plain-text report for the command line."""
    marks = {"ok": "  ok   ", "check": " check ", "issue": " issue "}
    lines = []
    lines.append("")
    lines.append("  SOURCE ANALYSIS")
    lines.append("  " + "-" * 58)
    lines.append(f"  {report['channels']} ch | {report['sample_rate']} Hz | "
                 f"{report['duration_s']:.1f}s (analysed {report['analysed_s']:.0f}s)")
    lufs = report.get("lufs")
    lines.append(f"  Peak {report['peak_dbfs']:+.1f} dBFS | True peak {report['true_peak_dbtp']:+.2f} dBTP | "
                 f"Crest {report['crest_db']:.1f} dB" + (f" | {lufs:.1f} LUFS" if lufs is not None else ""))
    lines.append("")
    for level, text in report.get("findings", []):
        lines.append(f"  [{marks.get(level, level)}] {text}")
    if report.get("suggestions"):
        lines.append("")
        lines.append("  SUGGESTED SETTINGS")
        lines.append("  " + "-" * 58)
        for s in report["suggestions"]:
            lines.append(f"  - {s}")
    lines.append("")
    return "\n".join(lines)

# ────────────────────────────────────────────────────────────
#  ANALYSIS-GUIDED STAGES  (steered by analyze_source)
# ────────────────────────────────────────────────────────────

AIR_TRIGGER_DROP_DB = 20.0 # the wall must drop by more than this to be rebuilt
AIR_MAX_CUTOFF_HZ = 18500.0  # a spectrum that reaches this far needs no rebuilt air
AIR_MIN_DROP_DB = 12.0     # dosage scale: 0 at this drop...
AIR_FULL_DROP_DB = 40.0    # ...and 1 at or above this one
BASS_MONO_HZ = 120.0
SIDE_HF_SPLIT_HZ = 8000.0
WIDTH_GUARD_BAND_HZ = (200.0, 5000.0)   # where vocals and leads live: the band the guard listens to
WIDTH_GUARD_CEILING_DB = -3.0   # widening stops once Side gets this close to Mid in that band
DRIFT_MAX_PITCH_DEV = 0.0018    # 0.18 % at full intensity, cassette-deck territory
DRIFT_CHANNEL_LAG_S = 0.0028    # right channel follows the same drift 2.8 ms later:
                                # the channels part by at most 5 microseconds
DC_BLOCK_HZ = 10.0
DEFAULT_SILENCE_S = 3.0         # silence ensured before and after the music at export
SILENCE_THRESHOLD_DB = -70.0    # anything under this counts as silence already there
DEFAULT_SUFFIX = "_washed"
PRESENCE_FREE_CORR = 0.75       # 2-6 kHz correlation at or above this: no width cap from that band
PRESENCE_TIGHT_CORR = 0.50      # ...at or below this one: no widening at all
DEPTH_FULL_CORR = 0.75          # 2-6 kHz correlation at or above this: stereo depth as set
DEPTH_LOW_CORR = 0.35           # ...at or below this one: stereo depth at its floor
DEPTH_FLOOR = 0.30              # share of the setting kept on a source already that wide
HF_DARK_BALANCE_DB = -10.0      # 6-12 kHz this far under 500 Hz-2 kHz reads as a dark source
HF_DARK_INTENSITY = 0.30        # HF refinement starting point for a dark source


def _zero_phase_split(x: np.ndarray, sr: int, fc: float, order: int = 4) -> tuple[np.ndarray, np.ndarray]:
    """Split into (low, high) with low + high == x and no phase shift."""
    nyq = sr / 2.0
    if fc >= nyq * 0.98 or x.size < 64:
        return x.copy(), np.zeros_like(x)
    sos = signal.butter(order, fc / nyq, btype="low", output="sos")
    low = signal.sosfiltfilt(sos, x)
    return low, x - low


def _smooth_envelope(x: np.ndarray, sr: int, hz: float) -> np.ndarray:
    """RMS-style envelope: zero-phase lowpass of the squared signal."""
    sos = signal.butter(2, min(hz / (sr / 2.0), 0.9), btype="low", output="sos")
    return np.sqrt(np.maximum(signal.sosfiltfilt(sos, np.square(x)), 0.0))


def _peak_guard(result: np.ndarray, dtype) -> np.ndarray:
    peak = float(np.max(np.abs(result))) if result.size else 0.0
    if peak > 0.99:
        result = result / peak * 0.99
    return result.astype(dtype, copy=False)


def air_dosage(band_limit: dict | None, sample_rate: int, intensity: float) -> float:
    """How much air to rebuild (0-1), indexed on how hard the spectrum drops at the wall."""
    if not band_limit or intensity <= 0 or not band_limit.get("brickwall"):
        return 0.0
    cutoff = band_limit.get("cutoff_hz")
    if not cutoff or cutoff >= min(AIR_MAX_CUTOFF_HZ, (sample_rate / 2.0) * 0.9):
        return 0.0      # the spectrum already reaches the top: new content would be ultrasonic
    drop = float(band_limit.get("drop_db", 0.0))
    if drop <= AIR_TRIGGER_DROP_DB:
        return 0.0
    severity = np.clip((drop - AIR_MIN_DROP_DB) / (AIR_FULL_DROP_DB - AIR_MIN_DROP_DB), 0.0, 1.0)
    return float(np.clip(intensity, 0.0, 1.0) * severity)


def air_restoration(audio: np.ndarray, sample_rate: int, intensity: float = 0.5,
                    band_limit: dict | None = None) -> np.ndarray:
    """Rebuild air above the detected band limit with a harmonic exciter.

    The top octave below the wall (8-16 kHz when the wall sits at 16 kHz) feeds a
    soft polynomial waveshaper: x^2 gives even harmonics, x^3 odd ones. Only what
    lands above the wall is kept (high-pass at the cutoff) and added to the dry
    signal. Runs only for a wall below 18.5 kHz with a drop over 20 dB: a file
    that already has its air passes through untouched.
    """
    amount = air_dosage(band_limit, sample_rate, intensity)
    if amount <= 0.01 or audio.shape[0] < 4096:
        return audio

    cutoff = float(band_limit["cutoff_hz"])
    src_lo = float(np.clip(cutoff / 2.0, 4000.0, 8000.0))
    src_hi = min(cutoff, 16000.0)
    if src_hi - src_lo < 500.0:
        return audio

    x = np.asarray(audio, dtype=np.float64)
    stereo = x.ndim > 1
    chans = x if stereo else x[:, None]

    # 2x oversampling: third-order products of 16 kHz reach 48 kHz and must not alias.
    sr2 = sample_rate * 2
    sos_src = signal.butter(4, [src_lo / sample_rate, src_hi / sample_rate], btype="bandpass", output="sos")
    sos_keep = signal.butter(6, cutoff / sample_rate, btype="high", output="sos")

    generated = np.zeros_like(chans)
    for ch in range(chans.shape[1]):
        up = signal.resample_poly(chans[:, ch], 2, 1)
        band = signal.sosfiltfilt(sos_src, up)
        env = _smooth_envelope(band, sr2, 80.0)
        floor = float(np.max(env)) * 10.0 ** (-50.0 / 20.0) + 1e-9
        # The |band| / 4 bound keeps the ratio finite where the smoothed envelope
        # lags the signal (file edges, hard onsets).
        norm = np.maximum(env + floor, np.abs(band) * 0.25)
        # Dividing by the envelope keeps the harmonics proportional to the source
        # level, instead of the x^2 / x^3 law that would only excite loud passages.
        shaped = (band ** 2) / norm + 0.5 * (band ** 3) / (norm ** 2)
        shaped = signal.sosfiltfilt(sos_keep, shaped)
        generated[:, ch] = signal.resample_poly(shaped, 1, 2)[:chans.shape[0]]

    fade = min(int(sample_rate * 0.01), chans.shape[0] // 2)
    ramp = np.linspace(0.0, 1.0, fade)[:, None]
    generated[:fade] *= ramp
    generated[-fade:] *= ramp[::-1]

    # Calibrate against the 3 kHz of real content sitting just under the wall.
    ref = _rms(np.concatenate([
        _band_filter(chans[:, ch], sample_rate, max(cutoff - 3000.0, src_lo), cutoff)
        for ch in range(chans.shape[1])
    ]))
    gen = _rms(generated)
    if ref <= 1e-9 or gen <= 1e-12:
        return audio
    target_db = -20.0 + 12.0 * amount       # -20 dB (hint of air) to -8 dB (full rebuild)
    generated *= ref * 10.0 ** (target_db / 20.0) / gen

    if stereo and chans.shape[1] >= 2:
        # Halve the side of the new air: the rebuilt top stays mono-compatible.
        g_mid = (generated[:, 0] + generated[:, 1]) * 0.5
        g_side = (generated[:, 0] - generated[:, 1]) * 0.25
        generated[:, 0], generated[:, 1] = g_mid + g_side, g_mid - g_side

    out = chans + generated
    return _peak_guard(out if stereo else out[:, 0], audio.dtype)


def plan_stereo(report: dict | None, width: float) -> dict:
    """Turn the source analysis into stereo decisions.

    Returns the width actually applied, the cap and why it was set, and how
    strongly the high-frequency side needs steadying (0-1).
    """
    plan = {"requested": float(width), "width": float(width), "cap": None, "reason": None, "side_smoothing": 0.0}
    if not report or report.get("correlation") is None:
        return plan

    cap, reason = 2.0, None

    def lower(value, why):
        nonlocal cap, reason
        if value < cap:
            cap, reason = float(value), why

    cutoff = (report.get("band_limit") or {}).get("cutoff_hz")
    highs = [b for b in report.get("bands", [])
             if b["name"] == "6-12 kHz" or (b["name"] == "12 kHz+" and (not cutoff or cutoff >= 14000.0))]
    if highs:
        hf_corr = min(b["corr"] for b in highs)
        lower(float(np.interp(hf_corr, [0.0, 0.2, 0.6], [1.0, 1.1, 2.0])),
              f"HF correlation {hf_corr:+.2f}")
        hf_sm = max(b["side_mid_db"] for b in highs)
        if hf_sm > -6.0:
            lower(1.1, f"HF side/mid {hf_sm:+.1f} dB")

    presence = next((b for b in report.get("bands", []) if b["name"] == "2-6 kHz"), None)
    if presence is not None and presence["corr"] < PRESENCE_FREE_CORR:
        lower(float(np.interp(presence["corr"], [PRESENCE_TIGHT_CORR, PRESENCE_FREE_CORR], [1.0, 1.5])),
              f"2-6 kHz correlation {presence['corr']:+.2f}")

    inst = float(report.get("hf_phase_instability") or 0.0)
    if inst > 0.30:
        lower(1.0, f"HF image instability {inst:.2f}")
    elif inst > 0.18:
        lower(1.1, f"HF image instability {inst:.2f}")
    if report["correlation"] < 0.3:
        lower(1.1, f"overall correlation {report['correlation']:+.2f}")

    if cap < 2.0:
        plan["cap"], plan["reason"] = cap, reason
        plan["width"] = float(min(width, max(cap, 1.0)))
    plan["side_smoothing"] = float(np.clip((inst - 0.10) / 0.25, 0.0, 1.0))
    return plan


def _steady_side_hf(mid: np.ndarray, side: np.ndarray, sr: int, strength: float) -> np.ndarray:
    """Calm side/mid swings above 8 kHz (phaser-like movement of generated highs).

    Tracks the side-to-mid level ratio over ~100 ms and pulls the side back
    whenever it surges above its usual ratio. Attenuation only, never a boost.
    """
    if strength <= 0 or sr / 2.0 <= SIDE_HF_SPLIT_HZ * 1.2:
        return side
    side_low, side_hf = _zero_phase_split(side, sr, SIDE_HF_SPLIT_HZ)
    _, mid_hf = _zero_phase_split(mid, sr, SIDE_HF_SPLIT_HZ)
    env_s = _smooth_envelope(side_hf, sr, 8.0)
    env_m = _smooth_envelope(mid_hf, sr, 8.0)
    level = env_s + env_m
    active = level > 0.1 * float(np.median(level)) + 1e-9
    if np.count_nonzero(active) < sr // 10:
        return side
    ratio = env_s / (env_m + 1e-9)
    usual = float(np.median(ratio[active]))
    if usual <= 0:
        return side
    gain = np.minimum(1.0, usual / np.maximum(ratio, 1e-9)) ** strength
    gain = np.maximum(gain, 10.0 ** (-9.0 / 20.0))
    return side_low + side_hf * gain


def _width_guard(mid: np.ndarray, side: np.ndarray, sr: int, width: float) -> np.ndarray | None:
    """Width to apply at each instant, between 1 and `width`.

    Follows the Side-to-Mid level in the vocal band over ~150 ms. The full
    width is applied while the widened Side stays under the ceiling; as the
    Side of the source nears it, the width falls back to 1. Where the source
    is already wider than the ceiling nothing is added, and nothing is taken
    away either: the guard never narrows what the mix had.
    Returns None when there is nothing to guard (no widening asked).
    """
    if width <= 1.0 or mid.size < sr // 10:
        return None
    low, high = WIDTH_GUARD_BAND_HZ
    env_m = _smooth_envelope(_band_filter(mid, sr, low, high), sr, 6.0)
    env_s = _smooth_envelope(_band_filter(side, sr, low, high), sr, 6.0)
    ceiling = 10.0 ** (WIDTH_GUARD_CEILING_DB / 20.0)
    gain = np.clip(ceiling * env_m / (env_s + 1e-9), 1.0, width)
    gain[env_m + env_s < 1e-5] = width      # silence: nothing to protect
    return gain


def adaptive_stereo(audio: np.ndarray, sample_rate: int, width: float = 1.3,
                    report: dict | None = None, info: dict | None = None) -> np.ndarray:
    """Analysis-guided Mid/Side stage (replaces the fixed widening).

    1. Side removed below 120 Hz: the low end is mono.
    2. Side steadied above 8 kHz, as much as the measured HF instability calls for.
    3. Width applied, capped when the source highs are already decorrelated,
       and held back moment by moment where the Side already rivals the Mid
       in the vocal band (mono fold-down would hollow those passages out).
    Without a report it does 1 and 3 with the width as given.
    `info`, when given, receives how long the width guard held the width back.
    """
    if audio.ndim < 2 or audio.shape[1] < 2:
        return audio

    plan = plan_stereo(report, width)
    left = audio[:, 0].astype(np.float64)
    right = audio[:, 1].astype(np.float64)
    mid = (left + right) * 0.5
    side = (left - right) * 0.5

    _, side = _zero_phase_split(side, sample_rate, BASS_MONO_HZ)
    side = _steady_side_hf(mid, side, sample_rate, plan["side_smoothing"])
    gain = _width_guard(mid, side, sample_rate, plan["width"])
    if gain is None:
        side = side * plan["width"]
    else:
        side = side * gain
        if info is not None:
            span = plan["width"] - 1.0
            info["guard_seconds"] = float(np.count_nonzero(gain < plan["width"] - 0.05 * span)) / sample_rate
            info["guard_full_seconds"] = float(np.count_nonzero(gain < 1.0 + 0.05 * span)) / sample_rate
            info["guard_mean_width"] = float(np.mean(gain))

    result = np.empty(audio.shape, dtype=np.float64)
    result[:, 0] = mid + side
    result[:, 1] = mid - side
    if audio.shape[1] > 2:
        result[:, 2:] = audio[:, 2:]
    return _peak_guard(result, audio.dtype)


def dark_profile(report: dict | None) -> bool:
    """True when the highs (6-12 kHz) sit well under the midrange (500 Hz-2 kHz)."""
    balance = (report or {}).get("hf_balance_db")
    return balance is not None and balance < HF_DARK_BALANCE_DB


def plan_hf(report: dict | None, intensity: float) -> float:
    """HF refinement starting point: no more than 0.30 on a source that is already dark."""
    return min(intensity, HF_DARK_INTENSITY) if dark_profile(report) else intensity


def plan_phase(report: dict | None, intensity: float) -> dict:
    """Stereo depth actually applied, lowered when the presence band is already wide.

    The stage decorrelates the midrange. A source whose 2-6 kHz band is
    already loosely correlated has that depth, and adding more only costs
    mono compatibility: the setting is scaled from 100 % at a correlation of
    0.75 down to 30 % at 0.35. Without a report the setting is used as given.
    """
    plan = {"requested": float(intensity), "intensity": float(intensity), "corr": None}
    band = next((b for b in (report or {}).get("bands", []) if b["name"] == "2-6 kHz"), None)
    if band is None or band.get("corr") is None:
        return plan
    plan["corr"] = float(band["corr"])
    scale = float(np.interp(plan["corr"], [DEPTH_LOW_CORR, DEPTH_FULL_CORR], [DEPTH_FLOOR, 1.0]))
    plan["intensity"] = float(intensity) * scale
    return plan


def ensure_silence(audio: np.ndarray, sample_rate: int, seconds: float) -> tuple[np.ndarray, float, float]:
    """Make sure the music is preceded and followed by `seconds` of silence.

    Silence already present at either end counts: only what is missing is
    added, so a file that already has its 3 s comes back unchanged. Nothing is
    ever trimmed. Returns (audio, seconds added before, seconds added after).
    """
    if seconds <= 0 or audio.shape[0] == 0:
        return audio, 0.0, 0.0
    level = np.max(np.abs(audio), axis=1) if audio.ndim > 1 else np.abs(audio)
    loud = np.flatnonzero(level > 10.0 ** (SILENCE_THRESHOLD_DB / 20.0))
    if loud.size == 0:
        return audio, 0.0, 0.0      # nothing but silence: leave it alone
    want = int(round(seconds * sample_rate))
    head = max(0, want - int(loud[0]))
    tail = max(0, want - (audio.shape[0] - 1 - int(loud[-1])))
    if head == 0 and tail == 0:
        return audio, 0.0, 0.0
    shape_head = (head,) + audio.shape[1:]
    shape_tail = (tail,) + audio.shape[1:]
    padded = np.concatenate([np.zeros(shape_head, audio.dtype), audio, np.zeros(shape_tail, audio.dtype)])
    return padded, head / sample_rate, tail / sample_rate


def clean_suffix(suffix: str | None) -> str:
    """Filename suffix as typed by the user, minus anything a filename cannot hold."""
    cleaned = "".join(c for c in (suffix or "") if c not in '\\/:*?"<>|' and c >= " ")
    return cleaned[:60].rstrip()      # a leading space is the user's choice ("Track - Master")


def remove_dc(audio: np.ndarray, sample_rate: int) -> np.ndarray:
    """Zero-phase 10 Hz high-pass. Clears the offset left by asymmetric saturation.

    About -0.7 dB at 20 Hz, nothing measurable from 40 Hz up.
    """
    if audio.shape[0] < 64:
        return audio
    sos = signal.butter(2, DC_BLOCK_HZ / (sample_rate / 2.0), btype="high", output="sos")
    return signal.sosfiltfilt(sos, audio, axis=0).astype(audio.dtype, copy=False)


def analog_drift(audio: np.ndarray, sample_rate: int, intensity: float = 0.0) -> np.ndarray:
    """Optional tape/clock instability: pitch drift plus a soft saturation.

    The pitch deviation is the slope of a slowly moving delay, the sum of two
    wow components and one flutter component. Their slopes add up to at most
    0.18 % at full intensity (0.054 % at 0.3). The right channel follows the
    same drift 2.8 ms later, like two tracks passing a slightly skewed head:
    the channels part by 5 microseconds at most. Fixed seed: same input and
    settings always give the same output. Off when intensity is 0 (the default).
    """
    if intensity <= 0 or audio.shape[0] < 64:
        return audio
    intensity = float(min(intensity, 1.0))

    x = np.asarray(audio, dtype=np.float64)
    stereo = x.ndim > 1
    chans = x if stereo else x[:, None]
    n = chans.shape[0]

    from scipy.ndimage import map_coordinates

    rng = np.random.default_rng(2718)
    dev = DRIFT_MAX_PITCH_DEV * intensity
    sr2 = sample_rate * 2
    t = np.arange(n * 2, dtype=np.float64) / sr2
    components = [(freq, share * dev / (2.0 * np.pi * freq), rng.uniform(0.0, 2.0 * np.pi))
                  for freq, share in ((0.55, 0.60), (1.30, 0.25), (6.30, 0.15))]   # wow, wow, flutter
    # amp * sin(2*pi*f*t) has a slope that peaks at share * dev: the shares sum to dev.

    # Small asymmetric tanh: unity gain for quiet signals, a touch of 2nd and 3rd harmonic.
    drive = 1.0 + 0.6 * intensity
    bias = 0.05
    blend = 0.3 * intensity
    out = np.empty_like(chans)
    for ch in range(chans.shape[1]):
        lag = DRIFT_CHANNEL_LAG_S * (ch % 2)
        delay = np.zeros_like(t)                   # seconds
        for freq, amp, phase in components:
            delay += amp * np.sin(2.0 * np.pi * freq * (t - lag) + phase)
        positions = (np.arange(n * 2, dtype=np.float64) - delay * sr2)[None, :]
        up = signal.resample_poly(chans[:, ch], 2, 1)        # interpolate at 2x to keep the top end flat
        moved = map_coordinates(up, positions, order=3, mode="nearest")
        y = signal.resample_poly(moved, 1, 2)[:n]
        sat = (np.tanh(drive * (y + bias)) - np.tanh(drive * bias)) / (drive * (1.0 - np.tanh(drive * bias) ** 2))
        out[:, ch] = y * (1.0 - blend) + sat * blend

    out -= np.mean(out, axis=0, keepdims=True) - np.mean(chans, axis=0, keepdims=True)
    return _peak_guard(out if stereo else out[:, 0], audio.dtype)


# ────────────────────────────────────────────────────────────
#  CLEAN MASTER EXPORT  (audio-only containers)
# ────────────────────────────────────────────────────────────

_WAV_AUDIO_CHUNKS = (b"fmt ", b"fact", b"data")
_FLAC_BLOCK_NAMES = {0: "STREAMINFO", 1: "PADDING", 2: "APPLICATION", 3: "SEEKTABLE",
                     4: "VORBIS_COMMENT", 5: "CUESHEET", 6: "PICTURE"}
_FLAC_AUDIO_BLOCKS = (0, 3)


def _strip_wav(data: bytes) -> tuple[bytes, list]:
    declared = int.from_bytes(data[4:8], "little") + 8
    end = declared if 12 < declared <= len(data) else len(data)
    removed = ["trailing data"] if len(data) > end else []
    kept, pos = {}, 12
    while pos + 8 <= end:
        cid = data[pos:pos + 4]
        size = int.from_bytes(data[pos + 4:pos + 8], "little")
        body = data[pos + 8:min(pos + 8 + size, end)]
        if cid in _WAV_AUDIO_CHUNKS and cid not in kept:
            kept[cid] = body
        else:
            tag = cid.decode("latin-1", "replace").strip() or "?"
            if cid == b"LIST":
                tag = f"LIST/{body[:4].decode('latin-1', 'replace').strip()}"
            removed.append(tag)
        pos += 8 + size + (size % 2)
    if b"fmt " not in kept or b"data" not in kept:
        return data, []
    payload = b"WAVE"
    for cid in _WAV_AUDIO_CHUNKS:
        if cid in kept:
            body = kept[cid]
            payload += cid + len(body).to_bytes(4, "little") + body + (b"\x00" if len(body) % 2 else b"")
    return b"RIFF" + len(payload).to_bytes(4, "little") + payload, removed


def _strip_flac(data: bytes) -> tuple[bytes, list]:
    removed, pos = [], 0
    if data[:3] == b"ID3" and len(data) > 10:
        size = 0
        for b in data[6:10]:
            size = (size << 7) | (b & 0x7F)
        pos = 10 + size + (10 if data[5] & 0x10 else 0)
        removed.append("ID3v2")
    if data[pos:pos + 4] != b"fLaC":
        return data, []
    pos += 4
    blocks, last = [], False
    while not last and pos + 4 <= len(data):
        header = data[pos]
        last, btype = bool(header & 0x80), header & 0x7F
        size = int.from_bytes(data[pos + 1:pos + 4], "big")
        body = data[pos + 4:pos + 4 + size]
        if btype in _FLAC_AUDIO_BLOCKS:
            blocks.append((btype, body))
        else:
            removed.append(_FLAC_BLOCK_NAMES.get(btype, f"block {btype}"))
        pos += 4 + size
    if not blocks or blocks[0][0] != 0:
        return data, []
    frames = data[pos:]
    if len(frames) >= 128 and frames[-128:-125] == b"TAG":
        frames = frames[:-128]
        removed.append("ID3v1")
    out = b"fLaC"
    for i, (btype, body) in enumerate(blocks):
        flag = 0x80 if i == len(blocks) - 1 else 0x00
        out += bytes([flag | btype]) + len(body).to_bytes(3, "big") + body
    return out + frames, removed


def strip_container_metadata(data: bytes) -> tuple[bytes, list]:
    """Rewrite a WAV or FLAC file with its audio chunks only.

    WAV keeps fmt, fact and data (LIST/INFO, bext, iXML, id3, cue, PEAK... go).
    FLAC keeps STREAMINFO and SEEKTABLE (tags, pictures, padding, ID3 go).
    The audio payload is copied byte for byte. Returns (bytes, removed names);
    a file that is already clean comes back identical with an empty list.
    Unknown containers (RF64, MP3, OGG) are returned unchanged.
    """
    try:
        if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
            return _strip_wav(data)
        if data[:4] == b"fLaC" or data[:3] == b"ID3":
            return _strip_flac(data)
    except Exception:
        pass
    return data, []


def clean_master_file(path: str) -> list:
    """Strip non-audio chunks from a WAV/FLAC file in place. Returns what was removed."""
    with open(path, "rb") as fh:
        data = fh.read()
    cleaned, removed = strip_container_metadata(data)
    if cleaned != data:
        with open(path, "wb") as fh:
            fh.write(cleaned)
    return removed


def _read_audio_bytes(raw: bytes, name: str = "") -> tuple[np.ndarray, int]:
    """Decode audio from memory, falling back to a temp file when needed."""
    import io
    try:
        return sf.read(io.BytesIO(raw), dtype="float32")
    except Exception:
        ext = os.path.splitext(name)[1].lower() or ".wav"
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
            tmp.write(raw)
            path = tmp.name
        try:
            return load_audio(path)
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass


# ────────────────────────────────────────────────────────────
#  PROCESSING REPORT
# ────────────────────────────────────────────────────────────

STAGE_NAMES = {
    "phase": "Stereo depth", "stereo": "Adaptive stereo", "hf": "HF refinement",
    "air": "Air restoration", "harmonic": "Harmonic enrichment", "jitter": "Timing humanizer",
    "noise": "Ambience shaping", "multiband": "Multiband compressor", "tape": "Tape saturation",
    "drift": "Analog drift", "glue": "Glue compressor", "mseq": "Mid/Side EQ",
    "clip": "Soft clipper", "lufs": "LUFS normalization",
}


def list_container_chunks(path: str) -> list:
    """Names of the chunks (WAV) or metadata blocks (FLAC) in a file, in order."""
    names = []
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as fh:
            head = fh.read(12)
            if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
                pos = 12
                while pos + 8 <= size:
                    fh.seek(pos)
                    hdr = fh.read(12)
                    if len(hdr) < 8:
                        break
                    name = hdr[:4].decode("latin-1", "replace").strip() or "?"
                    if hdr[:4] == b"LIST" and len(hdr) == 12:
                        name = f"LIST/{hdr[8:12].decode('latin-1', 'replace').strip()}"
                    names.append(name)
                    csize = int.from_bytes(hdr[4:8], "little")
                    pos += 8 + csize + (csize % 2)
            elif head[:4] == b"fLaC":
                pos, last = 4, False
                while not last and pos + 4 <= size:
                    fh.seek(pos)
                    hdr = fh.read(4)
                    last = bool(hdr[0] & 0x80)
                    names.append(_FLAC_BLOCK_NAMES.get(hdr[0] & 0x7F, f"block {hdr[0] & 0x7F}"))
                    pos += 4 + int.from_bytes(hdr[1:4], "big")
            elif head[:3] == b"ID3":
                names.append("ID3v2")
    except Exception:
        pass
    return names


def _fmt(value, pattern: str = "{:+.2f}", missing: str = "n/a") -> str:
    if value is None or (isinstance(value, float) and (np.isnan(value) or np.isinf(value))):
        return missing
    return pattern.format(value)


def make_report_figure(source: dict, output: dict):
    """Source against output: average spectrum on the left, L/R correlation per band on the right."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, (ax, ax2) = plt.subplots(1, 2, figsize=(14, 4.2), dpi=110, gridspec_kw={"width_ratios": [3, 2]})
    fig.patch.set_facecolor("#0e1117")
    top = -200.0
    for report, color, label in ((source, "#8a8fa3", "Source"), (output, "#ff4b4b", "Output")):
        f, db = report.get("_freqs"), report.get("_spectrum_db")
        if f is None or db is None:
            continue
        ax.semilogx(f[1:], db[1:], color=color, linewidth=1.2, label=label)
        top = max(top, float(np.max(db)))
    cut = (source.get("band_limit") or {}).get("cutoff_hz")
    if cut and (source.get("band_limit") or {}).get("brickwall"):
        ax.axvline(cut, color="#ffd166", linestyle="--", linewidth=1.0)
        ax.text(cut * 0.97, top - 6, f"source limit {cut / 1000:.1f} kHz", color="#ffd166", fontsize=8, ha="right")
    ax.set_xlim(20, source["sample_rate"] / 2)
    ax.set_ylim(top - 110, top + 5)
    ax.set_title("Average spectrum", color="white", fontsize=12, fontweight="bold")
    ax.set_xlabel("Frequency (Hz)", color="#aaa", fontsize=9)
    ax.set_ylabel("Level (dB)", color="#aaa", fontsize=9)

    names = [b["name"] for b in source.get("bands", [])]
    if names:
        x = np.arange(len(names))
        ax2.bar(x - 0.2, [b["corr"] for b in source["bands"]], 0.4, color="#8a8fa3", label="Source")
        ax2.bar(x + 0.2, [b["corr"] for b in output.get("bands", source["bands"])], 0.4, color="#ff4b4b", label="Output")
        ax2.axhline(0, color="#666", linewidth=0.8)
        ax2.set_xticks(x)
        ax2.set_xticklabels(names, rotation=30, ha="right", color="#aaa", fontsize=8)
        ax2.set_ylim(-1, 1.05)
    ax2.set_title("L/R correlation per band", color="white", fontsize=12, fontweight="bold")
    for axis in (ax, ax2):
        axis.set_facecolor("#0e1117")
        axis.tick_params(colors="#888", labelsize=8)
        axis.grid(True, which="both", color="#333", linewidth=0.4)
        axis.legend(facecolor="#0e1117", edgecolor="#333", labelcolor="#ccc", fontsize=8, loc="lower left")
    fig.tight_layout(pad=1.5)
    return fig


def format_wash_report(ctx: dict) -> str:
    """Markdown report of one run: what the source was, what was done, what came out."""
    from datetime import datetime

    src, out = ctx["source_analysis"], ctx.get("output_analysis")
    labels = {"ok": "ok", "check": "**check**", "issue": "**issue**"}
    md = [
        f"# TrackWasher {__version__} - processing report",
        "",
        f"- **Source:** {ctx['source_name']}",
        f"- **Output:** {ctx['output_name']} ({ctx['output_format']}, {ctx['sample_rate']} Hz, {ctx['duration_s']:.1f} s)",
        f"- **Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        "",
        "## Source analysis",
        "",
        f"{src['channels']} channels, {src['sample_rate']} Hz, {src['duration_s']:.1f} s "
        f"(analysed on {src['analysed_s']:.0f} s). Peak {src['peak_dbfs']:+.1f} dBFS, "
        f"true peak {src['true_peak_dbtp']:+.2f} dBTP, crest {src['crest_db']:.1f} dB.",
        "",
    ]
    md += [f"- {labels.get(level, level)}: {text}" for level, text in src.get("findings", [])]
    if ctx.get("figure_name"):
        # Angle brackets keep the link valid when the name has spaces or parentheses.
        md += ["", f"![Average spectrum and L/R correlation, source against output](<{ctx['figure_name']}>)"]

    md += ["", "## What was done", "", "| # | Stage | Setting and decisions |", "|---|---|---|"]
    for i, key in enumerate(STAGE_KEYS):
        if key == "lufs":
            md.append(f"| | DC blocker | {ctx['dc_note']} |")
        md.append(f"| {i + 1} | {STAGE_NAMES[key]} | {ctx['stage_notes'][key]} |")
    md.append(f"| | Silence at both ends | {ctx['silence_note']} |")

    if out:
        def band(report, name, field):
            hit = next((b for b in report.get("bands", []) if b["name"] == name), None)
            return hit[field] if hit else None

        def wall(report):
            bl = report.get("band_limit") or {}
            if not bl.get("cutoff_hz"):
                return "n/a"
            return f"{bl['cutoff_hz'] / 1000:.1f} kHz" + (f" ({bl['drop_db']:.0f} dB drop)" if bl.get("brickwall") else "")

        rows = [
            ("Integrated loudness, whole file", _fmt(ctx["lufs_before"], "{:.1f} LUFS"), _fmt(ctx["lufs_after"], "{:.1f} LUFS")),
            ("True peak", _fmt(src["true_peak_dbtp"], "{:+.2f} dBTP"), _fmt(out["true_peak_dbtp"], "{:+.2f} dBTP")),
            ("Crest factor", _fmt(src["crest_db"], "{:.1f} dB"), _fmt(out["crest_db"], "{:.1f} dB")),
            ("Spectrum reaches", wall(src), wall(out)),
            ("Highs against mids (6-12 kHz / 0.5-2 kHz)", _fmt(src.get("hf_balance_db"), "{:+.1f} dB"), _fmt(out.get("hf_balance_db"), "{:+.1f} dB")),
            ("L/R correlation", _fmt(src.get("correlation")), _fmt(out.get("correlation"))),
            ("Side/Mid level", _fmt(src.get("side_mid_db"), "{:+.1f} dB"), _fmt(out.get("side_mid_db"), "{:+.1f} dB")),
            ("Correlation below 120 Hz", _fmt(band(src, "20-120 Hz", "corr")), _fmt(band(out, "20-120 Hz", "corr"))),
            ("Correlation 6-12 kHz", _fmt(band(src, "6-12 kHz", "corr")), _fmt(band(out, "6-12 kHz", "corr"))),
            ("HF image instability", _fmt(src.get("hf_phase_instability"), "{:.2f}"), _fmt(out.get("hf_phase_instability"), "{:.2f}")),
            ("Mono fold-down loss", _fmt(src.get("mono_loss_db"), "{:.2f} dB"), _fmt(out.get("mono_loss_db"), "{:.2f} dB")),
            ("DC offset", _fmt(src.get("dc_offset"), "{:+.5f}"), _fmt(out.get("dc_offset"), "{:+.5f}")),
        ]
        md += ["", "## Before / after", "", "| Measurement | Source | Output |", "|---|---|---|"]
        md += [f"| {name} | {a} | {b} |" for name, a, b in rows]
        if src["duration_s"] > src["analysed_s"] + 0.5:
            md += ["", f"All rows but the first are measured on the middle {src['analysed_s']:.0f} s of the file."]

    md += ["", "## Containers", "", "| | Source | Output |", "|---|---|---|",
           f"| Chunks | {', '.join(ctx['source_chunks']) or 'not a WAV/FLAC container'} | {', '.join(ctx['output_chunks']) or 'n/a'} |"]
    tags = "; ".join(f"{k}: {v}" for k, v in list((ctx.get("source_tags") or {}).items())[:12]).replace("|", "/")
    md.append(f"| Tags | {tags or 'none'} | none |")
    if ctx["clean_removed"] is None:
        clean = "off"
    else:
        clean = "on, removed " + ", ".join(ctx["clean_removed"]) if ctx["clean_removed"] else "on, container was already audio-only"
    md += ["", f"Clean master: {clean}.", "",
           "The output is a new render: tags and provenance chunks of the source are not carried over. "
           "Declare AI-generated content to your distributor where it asks.", ""]
    return "\n".join(md)


# ────────────────────────────────────────────────────────────
#  MAIN PIPELINE
# ────────────────────────────────────────────────────────────

def wash_track(
    input_path: str,
    output_path: str,
    phase_intensity: float = 0.6,
    stereo_width: float = 1.3,
    hf_intensity: float = 0.5,
    air_intensity: float = 0.5,
    harmonic_intensity: float = 0.25,
    jitter_intensity: float = 0.3,
    noise_intensity: float = 0.2,
    multiband_intensity: float = 0.3,
    tape_intensity: float = 0.25,
    drift_intensity: float = 0.0,
    glue_intensity: float = 0.3,
    mseq_intensity: float = 0.25,
    clip_intensity: float = 0.2,
    target_lufs: float = -14.0,
    enabled_stages: dict[str, bool] | None = None,
    max_seconds: float | None = None,
    verbose: bool = True,
    progress_callback=None,
    return_before_after: bool = False,
    clean_master: bool = False,
    analysis: dict | None = None,
    hf_auto: bool = False,
    report_path: str | None = None,
    source_name: str | None = None,
    silence_seconds: float = 0.0,
) -> str | tuple[str, np.ndarray, np.ndarray, int, float, float]:
    """Run the chain and write output_path (.wav or .flac, 16-bit).

    The source is analysed first (or pass a report from analyze_source as
    `analysis`); the report steers the stereo and air stages. With hf_auto,
    hf_intensity is a starting point that drops to 0.30 on a dark source.
    With clean_master the written file keeps its audio chunks only.
    With report_path (a .md file), a Markdown report of the run is written there,
    with a .png figure of the same name next to it.
    With silence_seconds, the written file starts and ends with at least that
    much silence (not applied to a max_seconds preview).
    """

    if not os.path.exists(input_path):
        raise FileNotFoundError(f"Input file not found: {input_path}")

    if verbose:
        print(f"\n  Loading  : {input_path}")

    audio, sr = load_audio(input_path)

    if audio.ndim == 1:
        audio = np.stack([audio, audio], axis=1)
        if verbose:
            print("  Mono detected — duplicated to stereo")

    # Analyse the whole source before any trim, so a preview takes the same
    # decisions as the full run.
    if analysis is None:
        analysis = analyze_source(audio, sr)
    band_limit = analysis.get("band_limit")
    phase_plan = plan_phase(analysis, phase_intensity)
    phase_lowered = phase_plan["intensity"] < phase_plan["requested"] - 0.005
    stereo_plan = plan_stereo(analysis, stereo_width)
    stereo_info = {}
    hf_requested = hf_intensity

    def stage_on(key: str) -> bool:
        return enabled_stages is None or enabled_stages.get(key, True)

    if verbose and stage_on("phase") and phase_lowered:
        print(f"  Depth    : {phase_plan['requested']:.2f} lowered to {phase_plan['intensity']:.2f} "
              f"(2-6 kHz correlation already at {phase_plan['corr']:+.2f})")
    if verbose and stage_on("stereo"):
        if stereo_plan["cap"] is not None and stereo_plan["width"] < stereo_plan["requested"]:
            print(f"  Stereo   : width {stereo_plan['requested']:.2f} capped to "
                  f"{stereo_plan['width']:.2f} ({stereo_plan['reason']})")
        if stereo_plan["side_smoothing"] > 0:
            print(f"  Stereo   : HF side steadying at {stereo_plan['side_smoothing']:.0%}")
    if hf_auto and plan_hf(analysis, hf_intensity) < hf_intensity:
        if verbose and stage_on("hf"):
            print(f"  HF       : dark source ({analysis['hf_balance_db']:.1f} dB highs vs mids), "
                  f"refinement {hf_intensity:.2f} lowered to {HF_DARK_INTENSITY:.2f}")
        hf_intensity = plan_hf(analysis, hf_intensity)
    if verbose and stage_on("air"):
        dose = air_dosage(band_limit, sr, air_intensity)
        if dose > 0.01:
            print(f"  Air      : wall at {band_limit['cutoff_hz']/1000:.1f} kHz, "
                  f"{band_limit['drop_db']:.0f} dB drop, dosage {dose:.0%}")
        else:
            print("  Air      : no wall under 18.5 kHz to rebuild, stage will pass through")

    # Trim to max_seconds for preview mode
    if max_seconds is not None:
        max_samples = int(sr * max_seconds)
        if len(audio) > max_samples:
            audio = audio[:max_samples]
            if verbose:
                print(f"  Preview  : trimmed to {max_seconds}s")

    duration = len(audio) / sr
    if verbose:
        print(f"  Duration : {duration:.2f}s  |  Sample rate: {sr} Hz  |  Channels: {audio.shape[1]}")

    # Measure LUFS before processing
    import pyloudnorm as pyln
    meter = pyln.Meter(sr)
    lufs_before = meter.integrated_loudness(audio)

    audio_before = audio.copy() if return_before_after else None

    steps = [
        # (key, display_name, processing_function)
        # Audio enhancement
        ("phase",     "Stereo depth",         lambda a: phase_decorrelation(a, sr, intensity=phase_plan["intensity"])),
        ("stereo",    "Adaptive stereo",      lambda a: adaptive_stereo(a, sr, width=stereo_width, report=analysis,
                                                                info=stereo_info)),
        ("hf",        "HF refinement",        lambda a: hf_artifact_smoothing(a, sr, intensity=hf_intensity)),
        ("air",       "Air restoration",      lambda a: air_restoration(a, sr, intensity=air_intensity, band_limit=band_limit)),
        ("harmonic",  "Harmonic enrichment",  lambda a: harmonic_enrichment(a, intensity=harmonic_intensity)),
        ("jitter",    "Timing humanizer",     lambda a: micro_timing_jitter(a, sr, intensity=jitter_intensity)),
        ("noise",     "Ambience shaping",     lambda a: spectral_noise_shaping(a, sr, intensity=noise_intensity)),
        # Pre-mastering
        ("multiband", "Multiband compressor", lambda a: multiband_compressor(a, sr, intensity=multiband_intensity)),
        ("tape",      "Tape saturation",      lambda a: tape_saturation(a, intensity=tape_intensity, sample_rate=sr)),
        ("drift",     "Analog drift",         lambda a: analog_drift(a, sr, intensity=drift_intensity)),
        ("glue",      "Glue compressor",      lambda a: glue_compressor(a, sr, intensity=glue_intensity)),
        ("mseq",      "Mid/Side EQ",          lambda a: midside_eq(a, sr, intensity=mseq_intensity)),
        ("clip",      "Soft clipper",         lambda a: soft_clipper(a, intensity=clip_intensity)),
        ("lufs",      "LUFS normalization",   lambda a: lufs_normalize(a, sr, target_lufs=target_lufs)),
    ]

    processed = False
    for i, (key, name, fn) in enumerate(steps):
        skipped = not stage_on(key) or (key == "drift" and drift_intensity <= 0)
        if verbose:
            tag = " [OFF]" if skipped else ""
            print(f"  [{i+1:2d}/{len(steps)}] {name}{tag} ...")
        if key == "lufs" and processed:
            audio = remove_dc(audio, sr)    # saturation stages leave a small offset behind
        if not skipped:
            audio = fn(audio)
            processed = True
        if progress_callback:
            progress_callback((i + 1) / len(steps), name)

    # Measure LUFS after processing
    lufs_after = meter.integrated_loudness(audio)

    # Silence goes on last: measurements above and in the report describe the music itself.
    final, added_head, added_tail = audio, 0.0, 0.0
    if silence_seconds > 0 and max_seconds is None:
        final, added_head, added_tail = ensure_silence(audio, sr, silence_seconds)
    if silence_seconds <= 0 or max_seconds is not None:
        silence_note = "off"
    elif added_head or added_tail:
        silence_note = (f"{silence_seconds:.1f} s ensured: {added_head:.2f} s added before, "
                        f"{added_tail:.2f} s added after")
    else:
        silence_note = f"{silence_seconds:.1f} s ensured: already there, nothing added"

    sf.write(output_path, final, sr, subtype='PCM_16')
    removed = clean_master_file(output_path) if clean_master else None

    if report_path:
        def note(key: str, text: str) -> str:
            if not stage_on(key):
                return "off"
            return text

        width_note = f"width {stereo_plan['requested']:.2f}"
        if stereo_plan["width"] < stereo_plan["requested"]:
            width_note += f" lowered to {stereo_plan['width']:.2f} ({stereo_plan['reason']})"
        width_note += f"; mono below {BASS_MONO_HZ:.0f} Hz"
        if stereo_plan["side_smoothing"] > 0:
            width_note += f"; HF side steadying {stereo_plan['side_smoothing']:.0%}"
        if stereo_info.get("guard_seconds", 0.0) >= 0.05:
            width_note += (f"; width held back for {stereo_info['guard_seconds']:.1f} s where the Side "
                           f"already rivals the Mid (average width {stereo_info['guard_mean_width']:.2f})")
        hf_note = f"{hf_intensity:.2f}"
        if hf_intensity < hf_requested:
            hf_note = (f"{hf_requested:.2f} lowered to {hf_intensity:.2f} "
                       f"(dark source, highs {analysis['hf_balance_db']:.1f} dB under mids)")
        dose = air_dosage(band_limit, sr, air_intensity)
        if dose > 0.01:
            air_note = (f"{air_intensity:.2f}; wall at {band_limit['cutoff_hz'] / 1000:.1f} kHz, "
                        f"{band_limit['drop_db']:.0f} dB drop, dosage {dose:.0%}")
        else:
            air_note = f"{air_intensity:.2f}; bypassed, no wall under {AIR_MAX_CUTOFF_HZ / 1000:.1f} kHz to rebuild"
        drift_note = "off"
        if drift_intensity > 0:
            drift_note = f"{drift_intensity:.2f}; pitch drift up to {DRIFT_MAX_PITCH_DEV * min(drift_intensity, 1.0):.3%}"
        stage_notes = {
            "phase": note("phase", f"{phase_plan['requested']:.2f}" + (
                f" lowered to {phase_plan['intensity']:.2f} "
                f"(2-6 kHz correlation already at {phase_plan['corr']:+.2f})" if phase_lowered else "")),
            "stereo": note("stereo", width_note),
            "hf": note("hf", hf_note),
            "air": note("air", air_note),
            "harmonic": note("harmonic", f"{harmonic_intensity:.2f}"),
            "jitter": note("jitter", f"{jitter_intensity:.2f}"),
            "noise": note("noise", f"{noise_intensity:.2f}"),
            "multiband": note("multiband", f"{multiband_intensity:.2f}"),
            "tape": note("tape", f"{tape_intensity:.2f}"),
            "drift": note("drift", drift_note),
            "glue": note("glue", f"{glue_intensity:.2f}"),
            "mseq": note("mseq", f"{mseq_intensity:.2f}"),
            "clip": note("clip", f"{clip_intensity:.2f}"),
            "lufs": note("lufs", f"target {target_lufs:.1f} LUFS, true peak ceiling -1 dBTP"),
        }
        try:
            with open(input_path, "rb") as fh:
                source_tags = read_container_metadata(fh.read(8 * 1024 * 1024))
        except OSError:
            source_tags = {}
        info = sf.info(output_path)
        output_analysis = analyze_source(audio, sr)
        figure_path = os.path.splitext(report_path)[0] + ".png"
        try:
            import matplotlib.pyplot as plt
            fig = make_report_figure(analysis, output_analysis)
            fig.savefig(figure_path, facecolor=fig.get_facecolor())
            plt.close(fig)
        except Exception:
            figure_path = None      # the report stays useful without its picture
        report_text = format_wash_report({
            "figure_name": os.path.basename(figure_path) if figure_path else None,
            "source_name": source_name or os.path.basename(input_path),
            "output_name": os.path.basename(output_path),
            "output_format": f"{info.format} {info.subtype}",
            "sample_rate": sr,
            "duration_s": len(final) / sr,
            "silence_note": silence_note,
            "source_analysis": analysis,
            "output_analysis": output_analysis,
            "source_chunks": list_container_chunks(input_path),
            "source_tags": source_tags,
            "stage_notes": stage_notes,
            "dc_note": f"{DC_BLOCK_HZ:.0f} Hz high-pass" if processed else "not needed, no stage ran",
            "lufs_before": lufs_before,
            "lufs_after": lufs_after,
            "output_chunks": list_container_chunks(output_path),
            "clean_removed": removed,
        })
        with open(report_path, "w", encoding="utf-8") as fh:
            fh.write(report_text)

    if verbose:
        if removed is not None:
            print(f"  Clean    : {'removed ' + ', '.join(removed) if removed else 'container already audio-only'}")
        lufs_b = f"{lufs_before:.1f}" if not np.isinf(lufs_before) else "N/A"
        lufs_a = f"{lufs_after:.1f}" if not np.isinf(lufs_after) else "N/A"
        print(f"  LUFS     : {lufs_b} -> {lufs_a}")
        if silence_note != "off":
            print(f"  Silence  : {silence_note}")
        if report_path:
            print(f"  Report   : {report_path}")
        print(f"\n  Done -> {output_path}\n")

    if return_before_after:
        return output_path, audio_before, final, sr, lufs_before, lufs_after
    return output_path


def wash_track_bytes(
    input_bytes: bytes,
    filename: str,
    phase_intensity: float = 0.6,
    stereo_width: float = 1.3,
    hf_intensity: float = 0.5,
    air_intensity: float = 0.5,
    harmonic_intensity: float = 0.25,
    jitter_intensity: float = 0.3,
    noise_intensity: float = 0.2,
    multiband_intensity: float = 0.3,
    tape_intensity: float = 0.25,
    drift_intensity: float = 0.0,
    glue_intensity: float = 0.3,
    mseq_intensity: float = 0.25,
    clip_intensity: float = 0.2,
    target_lufs: float = -14.0,
    enabled_stages: dict[str, bool] | None = None,
    max_seconds: float | None = None,
    progress_callback=None,
    clean_master: bool = False,
    out_format: str = "wav",
    analysis: dict | None = None,
    hf_auto: bool = False,
    with_report: bool = False,
    silence_seconds: float = 0.0,
    suffix: str = DEFAULT_SUFFIX,
) -> tuple:
    """Process from bytes, return (output_bytes, sr, duration, audio_before, audio_after, lufs_before, lufs_after).

    With with_report, an eighth item is appended: {"markdown": str, "figure": PNG bytes or None,
    "name": base name for the report files}. The Markdown refers to the figure as <name>.png.
    """
    ext = os.path.splitext(filename)[1].lower() or ".wav"
    with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp_in:
        tmp_in.write(input_bytes)
        tmp_in_path = tmp_in.name

    tmp_out_path = tmp_in_path + ("_washed.flac" if out_format == "flac" else "_washed.wav")
    tmp_report_path = tmp_in_path + "_report.md"
    tmp_figure_path = tmp_in_path + "_report.png"

    try:
        result = wash_track(
            input_path=tmp_in_path,
            output_path=tmp_out_path,
            phase_intensity=phase_intensity,
            stereo_width=stereo_width,
            hf_intensity=hf_intensity,
            air_intensity=air_intensity,
            harmonic_intensity=harmonic_intensity,
            jitter_intensity=jitter_intensity,
            noise_intensity=noise_intensity,
            multiband_intensity=multiband_intensity,
            tape_intensity=tape_intensity,
            drift_intensity=drift_intensity,
            glue_intensity=glue_intensity,
            mseq_intensity=mseq_intensity,
            clip_intensity=clip_intensity,
            target_lufs=target_lufs,
            enabled_stages=enabled_stages,
            max_seconds=max_seconds,
            verbose=False,
            progress_callback=progress_callback,
            return_before_after=True,
            clean_master=clean_master,
            analysis=analysis,
            hf_auto=hf_auto,
            report_path=tmp_report_path if with_report else None,
            source_name=filename,
            silence_seconds=silence_seconds,
        )
        _, audio_before, audio_after, sr, lufs_before, lufs_after = result
        duration = len(audio_after) / sr

        with open(tmp_out_path, "rb") as f:
            out_bytes = f.read()

        if with_report:
            with open(tmp_report_path, "r", encoding="utf-8") as f:
                report_text = f.read()
            # The temp names mean nothing to the reader: show the names the files will carry.
            stem = os.path.splitext(filename)[0] + clean_suffix(suffix)
            report_text = report_text.replace(os.path.basename(tmp_out_path), stem + "." + ("flac" if out_format == "flac" else "wav"))
            report_text = report_text.replace(os.path.basename(tmp_figure_path), stem + "_report.png")
            figure = None
            if os.path.exists(tmp_figure_path):
                with open(tmp_figure_path, "rb") as f:
                    figure = f.read()
            report = {"markdown": report_text, "figure": figure, "name": stem + "_report"}
            return out_bytes, sr, duration, audio_before, audio_after, lufs_before, lufs_after, report
        return out_bytes, sr, duration, audio_before, audio_after, lufs_before, lufs_after
    finally:
        for p in (tmp_in_path, tmp_out_path, tmp_report_path, tmp_figure_path):
            if os.path.exists(p):
                os.unlink(p)


# ────────────────────────────────────────────────────────────
#  STREAMLIT UI
# ────────────────────────────────────────────────────────────

def launch_streamlit():
    import streamlit as st

    st.set_page_config(
        page_title="TrackWasher",
        page_icon="\U0001f39b\ufe0f",
        layout="wide",
    )

    st.markdown("""
    <style>
    .main-title { font-size: 2.4rem; font-weight: 700; margin-bottom: 0; }
    .subtitle   { font-size: 1.1rem; color: #888; margin-top: 0; margin-bottom: 1.5rem; }
    .step-card  { background: #1a1a2e; border-radius: 10px; padding: 1rem;
                  margin-bottom: 0.5rem; border-left: 4px solid #e94560; }
    .step-card h4 { margin: 0 0 0.3rem 0; color: #e94560; }
    .step-card p  { margin: 0; color: #ccc; font-size: 0.9rem; }
    .section-label { font-size: 0.85rem; color: #e94560; font-weight: 600;
                     text-transform: uppercase; letter-spacing: 0.05em; margin: 0.8rem 0 0.3rem 0; }
    </style>
    """, unsafe_allow_html=True)

    st.markdown('<p class="main-title">TrackWasher</p>', unsafe_allow_html=True)
    st.markdown(f'<p class="subtitle">Pre-mastering & audio enhancement for AI-generated music'
                f' &nbsp;·&nbsp; v{__version__}</p>', unsafe_allow_html=True)

    col_left, col_right = st.columns([1, 1], gap="large")

    with col_left:
        st.subheader("Upload")
        uploaded_files = st.file_uploader(
            "Drop audio file(s) here",
            type=["wav", "flac", "mp3", "ogg"],
            help="WAV, FLAC, MP3, or OGG (stereo or mono). Select multiple files for batch processing.",
            accept_multiple_files=True,
        )

        if uploaded_files:
            for uf in uploaded_files:
                file_size_mb = len(uf.getvalue()) / (1024 * 1024)
                st.caption(f"{uf.name}  —  {file_size_mb:.1f} MB")
        uploaded = uploaded_files[0] if len(uploaded_files) == 1 else None

        # ── Source analysis (read-only diagnostic) ──
        if uploaded_files:
            with st.expander("Source analysis", expanded=False):
                st.caption(
                    "A look at one file before processing. Read-only: the source is not modified. "
                    "You do not need to run it: every file is analysed on its own when it is washed, "
                    "the result steers its stereo, HF and air stages, and it is written in its report."
                )
                target = uploaded_files[0]
                if len(uploaded_files) > 1:
                    names = [f.name for f in uploaded_files]
                    picked = st.selectbox("File to analyse", names, key="analyse_target")
                    target = uploaded_files[names.index(picked)]
                if st.button("Analyse source", key="btn_analyse"):
                    with st.spinner(f"Analysing {target.name}..."):
                        raw = target.getvalue()
                        adata, asr = _read_audio_bytes(raw, target.name)
                        rep = analyze_source(adata, asr)
                        rep["_tags"] = read_container_metadata(raw)
                        rep["_name"] = target.name
                        st.session_state.analysis = rep

                rep = st.session_state.get("analysis")
                if rep:
                    st.markdown(f"**{rep['_name']}**")
                    am1, am2, am3 = st.columns(3)
                    am1.metric("True peak", f"{rep['true_peak_dbtp']:+.2f} dBTP")
                    am2.metric("Crest", f"{rep['crest_db']:.1f} dB")
                    am3.metric("Loudness", f"{rep['lufs']:.1f} LUFS" if rep.get("lufs") is not None else "n/a")
                    try:
                        st.pyplot(make_analysis_figure(rep), width="stretch")
                    except Exception:
                        pass
                    for level, text in rep.get("findings", []):
                        if level == "issue":
                            st.warning(text)
                        elif level == "check":
                            st.info(text)
                        else:
                            st.caption(text)
                    if rep.get("suggestions"):
                        st.markdown("**Suggested settings**")
                        for line in rep["suggestions"]:
                            st.caption(f"- {line}")
                    tags = rep.get("_tags") or {}
                    if tags:
                        st.markdown("**Embedded tags**")
                        st.caption(" | ".join(f"{k}: {v}" for k, v in list(tags.items())[:10]))
                    st.caption(
                        "Generated tracks carry provenance markings so platforms and listeners can "
                        "identify them. The analysis only reads them. The washed file is a new render "
                        "and does not carry the source tags, so declare AI-generated content to your "
                        "distributor where it asks for it."
                    )

        st.markdown("---")

        st.subheader("Preset")

        # Merge user presets into choices
        user_presets = load_user_presets()
        all_preset_names = list(PRESETS.keys())
        for name in user_presets:
            if name not in PRESETS:
                all_preset_names.append(name)

        preset_name = st.selectbox(
            "Generator preset",
            all_preset_names,
            index=0,
            help="Optimized settings for music from specific AI platforms, or use Custom.",
        )

        if preset_name in user_presets:
            preset_vals = resolve_preset(user_presets[preset_name])
        elif PRESETS.get(preset_name):
            preset_vals = resolve_preset(PRESETS[preset_name])
        else:
            preset_vals = resolve_preset(None)

        # Save / Delete preset controls (save executes after sliders are defined)
        sc1, sc2 = st.columns([0.7, 0.3])
        save_name = sc1.text_input("Preset name", value="", placeholder="My Preset",
                                   label_visibility="collapsed", key="save_preset_name")
        save_btn = sc2.button("Save Preset", width="stretch", key="save_preset_btn")

        del_preset_btn = False
        if preset_name in user_presets:
            del_preset_btn = st.button("Delete this preset", key="del_preset_btn")

        st.markdown("---")
        st.subheader("Parameters")

        # ── Audio Enhancement section ──
        st.markdown('<p class="section-label">Audio Enhancement</p>', unsafe_allow_html=True)

        c1, c2 = st.columns([0.07, 0.93])
        en_phase = c1.checkbox("On", value=True, label_visibility="collapsed", key="en_phase", help="Enable/disable this stage")
        phase_i = c2.slider("Stereo Depth", 0.0, 1.0, preset_vals["phase"], 0.05,
                            help="Opens a small L/R phase offset in the midrange. Neither channel changes level.", disabled=not en_phase)

        c1, c2 = st.columns([0.07, 0.93])
        en_stereo = c1.checkbox("On", value=True, label_visibility="collapsed", key="en_stereo", help="Enable/disable this stage")
        stereo_w = c2.slider("Stereo Width", 1.0, 2.0, preset_vals["stereo"], 0.05,
                             help="Maximum width. The stage also makes the low end mono below 120 Hz, steadies "
                                  "the high-frequency side, and lowers the width by itself when the source "
                                  "highs are already decorrelated.", disabled=not en_stereo)

        c1, c2 = st.columns([0.07, 0.93])
        en_hf = c1.checkbox("On", value=True, label_visibility="collapsed", key="en_hf", help="Enable/disable this stage")
        hf_i = c2.slider("HF Refinement", 0.0, 1.0, preset_vals["hf"], 0.05,
                          help="Evens out harsh bursts above 12kHz while keeping the average level of the highs. "
                               "On a dark source it is lowered to 0.30 per file, unless you switch that off "
                               "in Advanced settings.", disabled=not en_hf)

        c1, c2 = st.columns([0.07, 0.93])
        en_air = c1.checkbox("On", value=True, label_visibility="collapsed", key="en_air", help="Enable/disable this stage")
        air_i = c2.slider("Air Restoration", 0.0, 1.0, preset_vals["air"], 0.05,
                          help="Rebuilds harmonics above the band limit found by the analysis. The amount "
                               "follows how hard the spectrum drops. Does nothing if there is no wall.",
                          disabled=not en_air)

        c1, c2 = st.columns([0.07, 0.93])
        en_harmonic = c1.checkbox("On", value=True, label_visibility="collapsed", key="en_harmonic", help="Enable/disable this stage")
        harmonic_i = c2.slider("Harmonic Enrichment", 0.0, 1.0, preset_vals["harmonic"], 0.05,
                               help="Adds warm analog-style harmonics for musical richness.", disabled=not en_harmonic)

        c1, c2 = st.columns([0.07, 0.93])
        en_jitter = c1.checkbox("On", value=True, label_visibility="collapsed", key="en_jitter", help="Enable/disable this stage")
        jitter_i = c2.slider("Timing Humanizer", 0.0, 1.0, preset_vals["jitter"], 0.05,
                             help="Adds natural micro-timing feel for a more human groove.", disabled=not en_jitter)

        c1, c2 = st.columns([0.07, 0.93])
        en_noise = c1.checkbox("On", value=True, label_visibility="collapsed", key="en_noise", help="Enable/disable this stage")
        noise_i = c2.slider("Ambience Shaping", 0.0, 1.0, preset_vals["noise"], 0.05,
                            help="Adds organic room character and natural ambience.", disabled=not en_noise)

        # ── Pre-Mastering section ──
        st.markdown('<p class="section-label">Pre-Mastering</p>', unsafe_allow_html=True)

        c1, c2 = st.columns([0.07, 0.93])
        en_multiband = c1.checkbox("On", value=True, label_visibility="collapsed", key="en_multiband", help="Enable/disable this stage")
        multiband_i = c2.slider("Multiband Compressor", 0.0, 1.0, preset_vals["multiband"], 0.05,
                                help="3-band compression: tightens dynamics per frequency range.", disabled=not en_multiband)

        c1, c2 = st.columns([0.07, 0.93])
        en_tape = c1.checkbox("On", value=True, label_visibility="collapsed", key="en_tape", help="Enable/disable this stage")
        tape_i = c2.slider("Tape Saturation", 0.0, 1.0, preset_vals["tape"], 0.05,
                           help="Analog tape warmth and character.", disabled=not en_tape)

        c1, c2 = st.columns([0.07, 0.93])
        en_glue = c1.checkbox("On", value=True, label_visibility="collapsed", key="en_glue", help="Enable/disable this stage")
        glue_i = c2.slider("Glue Compressor", 0.0, 1.0, preset_vals["glue"], 0.05,
                           help="Gentle bus compression for mix cohesion.", disabled=not en_glue)

        c1, c2 = st.columns([0.07, 0.93])
        en_mseq = c1.checkbox("On", value=True, label_visibility="collapsed", key="en_mseq", help="Enable/disable this stage")
        mseq_i = c2.slider("Mid/Side EQ", 0.0, 1.0, preset_vals["mseq"], 0.05,
                           help="Tighten bass center, add air on sides, presence boost.", disabled=not en_mseq)

        c1, c2 = st.columns([0.07, 0.93])
        en_clip = c1.checkbox("On", value=True, label_visibility="collapsed", key="en_clip", help="Enable/disable this stage")
        clip_i = c2.slider("Soft Clipper", 0.0, 1.0, preset_vals["clip"], 0.05,
                           help="Transparent clipping for extra loudness headroom.", disabled=not en_clip)

        c1, c2 = st.columns([0.07, 0.93])
        en_lufs = c1.checkbox("On", value=True, label_visibility="collapsed", key="en_lufs", help="Enable/disable this stage")
        lufs_target = c2.slider("Target LUFS", -24.0, -8.0, preset_vals["lufs"], 0.5,
                                help="-14 = Spotify/YouTube. -11 = louder. -16 = more dynamic.", disabled=not en_lufs)

        # ── Advanced settings (opt-in) ──
        with st.expander("Advanced settings", expanded=False):
            c1, c2 = st.columns([0.07, 0.93])
            en_drift = c1.checkbox("On", value=preset_vals["drift"] > 0, label_visibility="collapsed",
                                   key="en_drift", help="Enable/disable this stage")
            drift_i = c2.slider("Analog Drift", 0.05, 1.0, preset_vals["drift"] if preset_vals["drift"] > 0 else 0.3, 0.05,
                                help="Tape/clock instability: pitch drift up to 0.18 % at 1.00 (0.05 % at 0.30), "
                                     "plus a soft saturation. Loosens a rigid render and helps the mix hold "
                                     "together. Off by default.", disabled=not en_drift)
            hf_auto = st.checkbox(
                "Lower HF refinement on dark sources", value=True, key="hf_auto",
                help="Each file is analysed when it is washed. When its highs sit more than 10 dB under "
                     "its mids, HF Refinement is limited to 0.30 for that file. Untick to apply the "
                     "slider value to every file as it is.")
            st.markdown('<p class="section-label">Export</p>', unsafe_allow_html=True)
            out_format = st.selectbox("Output format", ["WAV", "FLAC"], index=0, key="out_format",
                                      help="Both are written at 16-bit, at the source sample rate.").lower()
            sil1, sil2 = st.columns([0.62, 0.38], vertical_alignment="bottom")
            add_silence = sil1.checkbox(
                "Silence before and after the music", value=True, key="add_silence",
                help="Makes sure the exported file starts and ends with this much silence. Silence already "
                     "in the file counts: only what is missing is added, nothing is trimmed. "
                     "Not applied to the 15 s preview.")
            silence_s = sil2.number_input("Seconds", min_value=0.5, max_value=10.0, value=DEFAULT_SILENCE_S,
                                          step=0.5, key="silence_s", disabled=not add_silence)
            name_suffix = clean_suffix(st.text_input(
                "Filename suffix", value=DEFAULT_SUFFIX, key="name_suffix", max_chars=60,
                help="Added to the name of each exported file, before the extension. "
                     "Leave empty to keep the original name."))
            st.caption(f"Example: My Track.wav becomes My Track{name_suffix}.{out_format}")
            clean_master = st.checkbox(
                "Clean Master (audio-only container)", value=False, key="clean_master",
                help="Rewrites the exported file with its audio chunks only: no LIST/INFO, bext, ID3 or "
                     "tag blocks. The audio is untouched. It does not replace declaring AI-generated "
                     "content to a distributor that asks for it.")
        drift_value = drift_i if en_drift else 0.0

        enabled_stages = {
            "phase": en_phase, "stereo": en_stereo, "hf": en_hf, "air": en_air,
            "harmonic": en_harmonic, "jitter": en_jitter, "noise": en_noise,
            "multiband": en_multiband, "tape": en_tape, "drift": en_drift, "glue": en_glue,
            "mseq": en_mseq, "clip": en_clip, "lufs": en_lufs,
        }

        # ── Save preset (now we have slider values) ──
        if save_btn and save_name.strip():
            pname = save_name.strip()
            if pname in BUILTIN_PRESET_NAMES:
                st.warning("Cannot overwrite built-in presets.")
            else:
                up = load_user_presets()
                up[pname] = {
                    "phase": phase_i, "stereo": stereo_w, "hf": hf_i, "air": air_i,
                    "harmonic": harmonic_i, "jitter": jitter_i, "noise": noise_i,
                    "multiband": multiband_i, "tape": tape_i, "drift": drift_value, "glue": glue_i,
                    "mseq": mseq_i, "clip": clip_i, "lufs": lufs_target,
                }
                save_user_presets(up)
                st.success(f"Preset '{pname}' saved!")
                st.rerun()
        if del_preset_btn:
            up = load_user_presets()
            up.pop(preset_name, None)
            save_user_presets(up)
            st.success(f"Preset '{preset_name}' deleted.")
            st.rerun()

        # ── Action buttons ──
        has_files = len(uploaded_files) > 0
        is_batch = len(uploaded_files) > 1
        bc1, bc2 = st.columns(2)
        preview_btn = bc1.button("Preview 15s", width="stretch", disabled=not has_files)
        btn_label = f"Wash {len(uploaded_files)} Tracks" if is_batch else "Wash Track"
        process_btn = bc2.button(btn_label, type="primary", width="stretch", disabled=not has_files)

    # ── Shared processing kwargs ──
    _proc_kwargs = dict(
        phase_intensity=phase_i, stereo_width=stereo_w,
        hf_intensity=hf_i, air_intensity=air_i, harmonic_intensity=harmonic_i,
        jitter_intensity=jitter_i, noise_intensity=noise_i,
        multiband_intensity=multiband_i, tape_intensity=tape_i, drift_intensity=drift_value,
        glue_intensity=glue_i, mseq_intensity=mseq_i,
        clip_intensity=clip_i, target_lufs=lufs_target,
        enabled_stages=enabled_stages,
        clean_master=clean_master, out_format=out_format, hf_auto=hf_auto,
        silence_seconds=silence_s if add_silence else 0.0, suffix=name_suffix,
    )
    out_mime = "audio/flac" if out_format == "flac" else "audio/wav"

    with col_right:
        st.subheader("Output")

        # Session state init
        if "washed_meta" not in st.session_state:
            st.session_state.washed_meta = []
            st.session_state.washed_dl_path = None
            st.session_state.washed_dl_name = None
        if "preview_before" not in st.session_state:
            st.session_state.preview_before = None
            st.session_state.preview_after = None
            st.session_state.preview_lufs = None

        # ── A/B Preview ──
        if preview_btn and has_files:
            uf = uploaded_files[0]
            progress_bar = st.progress(0, text=f"Preview: {uf.name}...")

            def on_preview_progress(pct, step_name):
                progress_bar.progress(pct, text=f"Preview: {step_name}...")

            try:
                raw_bytes = uf.getvalue()
                out_bytes, sr, dur, ab, aa, lb, la = wash_track_bytes(
                    input_bytes=raw_bytes, filename=uf.name,
                    max_seconds=15.0, progress_callback=on_preview_progress,
                    **_proc_kwargs,
                )
                progress_bar.progress(1.0, text="Preview ready!")
                st.session_state.preview_before = raw_bytes
                st.session_state.preview_after = out_bytes
                st.session_state.preview_lufs = (lb, la)
                st.session_state.preview_mime = out_mime
            except Exception as e:
                progress_bar.empty()
                st.error(f"Preview failed: {e}")

        if st.session_state.preview_after:
            st.markdown('<p class="section-label">A/B Preview (15s)</p>', unsafe_allow_html=True)
            lufs_info = st.session_state.preview_lufs
            if lufs_info:
                lb, la = lufs_info
                lm1, lm2 = st.columns(2)
                lb_str = f"{lb:.1f}" if not np.isinf(lb) else "N/A"
                la_str = f"{la:.1f}" if not np.isinf(la) else "N/A"
                delta = f"{la - lb:+.1f}" if not (np.isinf(lb) or np.isinf(la)) else None
                lm1.metric("Before", f"{lb_str} LUFS")
                lm2.metric("After", f"{la_str} LUFS", delta=delta)

            pc1, pc2 = st.columns(2)
            pc1.caption("Before")
            pc1.audio(st.session_state.preview_before, format="audio/wav")
            pc2.caption("After")
            pc2.audio(st.session_state.preview_after, format=st.session_state.get("preview_mime", "audio/wav"))
            st.markdown("---")

        # ── Full processing ──
        if process_btn and has_files:
            import zipfile

            # Clean previous temp files
            for m in st.session_state.washed_meta:
                if os.path.exists(m["path"]):
                    try: os.unlink(m["path"])
                    except OSError: pass
            if st.session_state.washed_dl_path and os.path.exists(st.session_state.washed_dl_path):
                try: os.unlink(st.session_state.washed_dl_path)
                except OSError: pass

            meta_list = []
            total_files = len(uploaded_files)
            progress_bar = st.progress(0, text="Starting...")

            for file_idx, uf in enumerate(uploaded_files):
                file_base = file_idx / total_files
                file_span = 1.0 / total_files

                def on_progress(pct, step_name, _base=file_base, _span=file_span, _name=uf.name):
                    overall = _base + pct * _span
                    progress_bar.progress(overall, text=f"{_name}: {step_name}...")

                try:
                    raw_bytes = uf.getvalue()
                    out_bytes, sr, duration, _, _, lb, la, report = wash_track_bytes(
                        input_bytes=raw_bytes, filename=uf.name,
                        progress_callback=on_progress, with_report=True, **_proc_kwargs,
                    )

                    out_name = os.path.splitext(uf.name)[0] + name_suffix + "." + out_format
                    tmp = tempfile.NamedTemporaryFile(suffix="." + out_format, delete=False)
                    tmp.write(out_bytes)
                    tmp.close()
                    meta_list.append({
                        "name": out_name, "path": tmp.name, "sr": sr, "mime": out_mime,
                        "duration": duration, "lufs_before": lb, "lufs_after": la,
                        "report": report,
                    })

                except Exception as e:
                    st.error(f"Failed: {uf.name}: {e}")

            progress_bar.progress(1.0, text=f"Done! {len(meta_list)} track(s) washed.")

            # Build download file
            if len(meta_list) == 1:
                dl_path = meta_list[0]["path"]
                dl_name = meta_list[0]["name"]
            else:
                tmp_zip = tempfile.NamedTemporaryFile(suffix=".zip", delete=False)
                with zipfile.ZipFile(tmp_zip.name, "w", zipfile.ZIP_DEFLATED) as zf:
                    for m in meta_list:
                        zf.write(m["path"], m["name"])
                        zf.writestr(m["report"]["name"] + ".md", m["report"]["markdown"])
                        if m["report"]["figure"]:
                            zf.writestr(m["report"]["name"] + ".png", m["report"]["figure"])
                dl_path = tmp_zip.name
                dl_name = "trackwasher_batch.zip"

            st.session_state.washed_meta = meta_list
            st.session_state.washed_dl_path = dl_path
            st.session_state.washed_dl_name = dl_name

        # ── Display results ──
        meta = st.session_state.washed_meta
        dl_path = st.session_state.washed_dl_path
        if meta and dl_path and os.path.exists(dl_path):
            with open(dl_path, "rb") as f:
                dl_data = f.read()

            if len(meta) == 1:
                dl_label = f"Download {st.session_state.washed_dl_name}"
                dl_mime = meta[0].get("mime", "audio/wav")
            else:
                dl_label = f"Download all {len(meta)} tracks and reports (ZIP)"
                dl_mime = "application/zip"

            st.download_button(
                label=dl_label, data=dl_data,
                file_name=st.session_state.washed_dl_name,
                mime=dl_mime, width="stretch", key="dl_main",
            )

            st.markdown("---")

            for idx, m in enumerate(meta):
                st.markdown(f"**{m['name']}**")
                # LUFS meter per track
                lb = m.get("lufs_before", float("-inf"))
                la = m.get("lufs_after", float("-inf"))
                lm1, lm2 = st.columns(2)
                lb_str = f"{lb:.1f}" if not np.isinf(lb) else "N/A"
                la_str = f"{la:.1f}" if not np.isinf(la) else "N/A"
                delta = f"{la - lb:+.1f}" if not (np.isinf(lb) or np.isinf(la)) else None
                lm1.metric("Before", f"{lb_str} LUFS")
                lm2.metric("After", f"{la_str} LUFS", delta=delta)

                if os.path.exists(m["path"]):
                    with open(m["path"], "rb") as f:
                        st.audio(f.read(), format=m.get("mime", "audio/wav"))
                st.caption(f"{m['sr']} Hz  |  {m['duration']:.2f}s")
                report = m.get("report")
                if isinstance(report, dict):   # a session started on an older version may hold something else
                    with st.expander("Processing report"):
                        if report["figure"]:
                            st.image(report["figure"])
                        # The figure is shown above: drop the Markdown line that points to the file.
                        st.markdown("\n".join(line for line in report["markdown"].splitlines()
                                              if not line.startswith("![")))
                        rc1, rc2 = st.columns(2)
                        rc1.download_button(
                            "Download report (.md)", data=report["markdown"], file_name=report["name"] + ".md",
                            mime="text/markdown", key=f"dl_report_{idx}", width="stretch",
                        )
                        if report["figure"]:
                            rc2.download_button(
                                "Download figure (.png)", data=report["figure"], file_name=report["name"] + ".png",
                                mime="image/png", key=f"dl_figure_{idx}", width="stretch",
                            )
                if idx < len(meta) - 1:
                    st.markdown("---")

            st.success(f"{len(meta)} track(s) ready.")

        elif not process_btn and not preview_btn:
            st.info("Upload audio file(s) and click **Wash Track** to begin.")

        st.markdown("---")
        st.subheader("Processing Chain")

        steps_info = [
            ("Audio Enhancement", [
                ("1. Stereo Depth", "Small L/R phase offset in the midrange, level-neutral."),
                ("2. Adaptive Stereo", "Mono below 120 Hz, steadier HF side, width capped by the analysis."),
                ("3. HF Refinement", "Evens out harsh bursts above 12 kHz, brightness kept."),
                ("4. Air Restoration", "Rebuilds harmonics above the detected band limit."),
                ("5. Harmonic Enrichment", "Adds warm analog-style harmonics."),
                ("6. Timing Humanizer", "Introduces natural micro-timing feel."),
                ("7. Ambience Shaping", "Adds organic room character and depth."),
            ]),
            ("Pre-Mastering", [
                ("8. Multiband Compressor", "3-band dynamics control (low/mid/high)."),
                ("9. Tape Saturation", "Analog tape warmth and character."),
                ("10. Analog Drift", "Optional pitch drift + soft saturation (off by default)."),
                ("11. Glue Compressor", "Bus compression for mix cohesion."),
                ("12. Mid/Side EQ", "Bass tightening + air boost + presence."),
                ("13. Soft Clipper", "Transparent loudness maximization."),
                ("14. LUFS Normalization", "Loudness normalization + true peak limiting."),
            ]),
        ]
        for section, items in steps_info:
            st.markdown(f'<p class="section-label">{section}</p>', unsafe_allow_html=True)
            for title, desc in items:
                st.markdown(
                    f'<div class="step-card"><h4>{title}</h4><p>{desc}</p></div>',
                    unsafe_allow_html=True,
                )


# ────────────────────────────────────────────────────────────
#  ENTRY POINT
# ────────────────────────────────────────────────────────────

def _is_streamlit():
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        return get_script_run_ctx() is not None
    except Exception:
        return False


if _is_streamlit():
    launch_streamlit()
elif __name__ == "__main__":
    parser = argparse.ArgumentParser(description="TrackWasher — Pre-mastering & audio enhancement for AI-generated music")
    parser.add_argument("input", nargs="?", help="Input audio file (WAV, FLAC, MP3, OGG)")
    parser.add_argument("output", nargs="?", help="Output file (.wav or .flac)")
    parser.add_argument("--phase", type=float, default=None, help="Phase decorrelation (0-1)")
    parser.add_argument("--stereo", type=float, default=None, help="Stereo widening (1.0-2.0)")
    parser.add_argument("--hf", type=float, default=None,
                        help="HF smoothing (0-1). When omitted, a dark source lowers the preset value to 0.30")
    parser.add_argument("--air", type=float, default=None,
                        help="Air restoration above the detected band limit (0-1)")
    parser.add_argument("--harmonic", type=float, default=None, help="Harmonic enrichment (0-1)")
    parser.add_argument("--jitter", type=float, default=None, help="Micro-timing jitter (0-1)")
    parser.add_argument("--noise", type=float, default=None, help="Spectral noise shaping (0-1)")
    parser.add_argument("--multiband", type=float, default=None, help="Multiband compressor (0-1)")
    parser.add_argument("--tape", type=float, default=None, help="Tape saturation (0-1)")
    parser.add_argument("--drift", type=float, default=None,
                        help="Analog drift: pitch instability up to 0.18%% + soft saturation (0-1, off by default)")
    parser.add_argument("--glue", type=float, default=None, help="Glue compressor (0-1)")
    parser.add_argument("--mseq", type=float, default=None, help="Mid/Side EQ (0-1)")
    parser.add_argument("--clip", type=float, default=None, help="Soft clipper (0-1)")
    parser.add_argument("--lufs", type=float, default=None, help="Target LUFS (e.g. -14)")
    parser.add_argument("--preset", type=str, default=None, choices=["suno", "udio", "generic", "light"],
                        help="Apply a generator preset")
    parser.add_argument("--analyze", action="store_true",
                        help="Print a source analysis report and exit "
                             "(or analyse then process if an output file is given)")
    parser.add_argument("--disable", nargs="+", default=[], choices=STAGE_KEYS,
                        help="Disable specific processing stages")
    parser.add_argument("--silence", type=float, default=DEFAULT_SILENCE_S, metavar="SECONDS",
                        help=f"Silence ensured before and after the music (default {DEFAULT_SILENCE_S:g}, 0 to disable). "
                             "Silence already in the file counts")
    parser.add_argument("--no-report", action="store_true",
                        help="Do not write the <output>_report.md / .png processing report")
    parser.add_argument("--clean-master", action="store_true",
                        help="Write an audio-only container: no LIST/INFO, bext, ID3 or tag blocks")

    args = parser.parse_args()

    _rep = None
    if args.analyze and args.input:
        _audio, _sr = load_audio(args.input)
        _rep = analyze_source(_audio, _sr)
        try:
            with open(args.input, "rb") as _fh:
                _rep["_tags"] = read_container_metadata(_fh.read(4 * 1024 * 1024))
        except OSError:
            _rep["_tags"] = {}
        print(format_analysis_text(_rep))
        if _rep["_tags"]:
            print("  EMBEDDED TAGS")
            print("  " + "-" * 58)
            for _k, _v in list(_rep["_tags"].items())[:12]:
                print(f"  {_k}: {_v}")
            print("")
        if not args.output:
            sys.exit(0)


    if args.input and args.output:
        if args.preset:
            preset_map = {"suno": "Suno", "udio": "Udio", "generic": "Generic AI", "light": "Light Touch"}
            vals = PRESETS[preset_map[args.preset]].copy()
        else:
            vals = DEFAULTS.copy()

        for key in STAGE_KEYS:
            cli_val = getattr(args, key, None)
            if cli_val is not None:
                vals[key] = cli_val

        cli_enabled = None
        if args.disable:
            cli_enabled = {k: (k not in args.disable) for k in STAGE_KEYS}

        wash_track(
            input_path=args.input,
            output_path=args.output,
            phase_intensity=vals["phase"],
            stereo_width=vals["stereo"],
            hf_intensity=vals["hf"],
            air_intensity=vals["air"],
            harmonic_intensity=vals["harmonic"],
            jitter_intensity=vals["jitter"],
            noise_intensity=vals["noise"],
            multiband_intensity=vals["multiband"],
            tape_intensity=vals["tape"],
            drift_intensity=vals["drift"],
            glue_intensity=vals["glue"],
            mseq_intensity=vals["mseq"],
            clip_intensity=vals["clip"],
            target_lufs=vals["lufs"],
            enabled_stages=cli_enabled,
            clean_master=args.clean_master,
            hf_auto=args.hf is None,
            silence_seconds=max(0.0, args.silence),
            report_path=None if args.no_report else os.path.splitext(args.output)[0] + "_report.md",
            analysis=_rep if _rep is not None and _rep["channels"] >= 2 else None,
        )
    else:
        parser.print_help()
        print("\n  Or launch the web UI with:  streamlit run trackwasher.py\n")
        sys.exit(1)
