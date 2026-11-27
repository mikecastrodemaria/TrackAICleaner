# Audio Enhancement Stages (1-7)

These stages enhance the sonic quality of AI-generated music, adding depth, warmth, and natural character to make it sound more professional and polished.

Before the chain runs, TrackWasher analyses the source: where the spectrum stops, how correlated the two channels are in each band, and how much the high-frequency stereo image moves over time. Stages 2 and 4 use those measurements. Run `python trackwasher.py input.wav --analyze` to read the report.

---

## 1. Stereo Depth

**Parameter:** `--phase` (0.0 - 1.0, default: 0.6)

**What it does:** Enriches the stereo field by introducing natural phase variation between the left and right channels, creating a more three-dimensional listening experience.

**Technical details:**
- Applies a 2nd-order Butterworth all-pass filter to the right channel
- Normalized frequency: 0.02 + intensity * 0.03 (capped at 0.09)
- Blend factor: intensity * 0.4
- Left channel remains untouched for stability

**Recommended range:** 0.4 - 0.8. Below 0.4 is subtle. Above 0.8 may introduce audible phasing.

---

## 2. Adaptive Stereo

**Parameter:** `--stereo` (1.0 - 2.0, default: 1.3)

**What it does:** Shapes the stereo image with Mid/Side processing, guided by the source analysis. The low end is made mono, the high-frequency side is steadied, and the image is widened only as far as the source can take. The value you set is a maximum, not a fixed amount.

**Technical details:**
- Decodes to Mid (center) and Side (stereo difference); the Mid is left untouched
- Side removed below 120 Hz with a zero-phase crossover: the low end is mono
- Side steadied above 8 kHz: the side-to-mid level ratio is tracked over about 100 ms and the side is pulled back (up to 9 dB, never boosted) when it surges above its usual ratio. The strength follows the measured high-frequency instability and is zero on a stable source
- Width cap from the analysis: 1.0 when high-frequency correlation is at 0 or the image is very unstable, 1.1 when the highs are already wide or the overall correlation is under 0.3, no cap on a tight source
- The CLI prints the width applied and the reason for the cap
- Auto-normalizes if clipping occurs

**Recommended range:** 1.1 - 1.6. On a source with decorrelated highs the stage will lower the value by itself. Always test mono playback if distributing widely.

---

## 3. HF Refinement

**Parameter:** `--hf` (0.0 - 1.0, default: 0.5)

**What it does:** Smooths and refines the high-frequency content above 12kHz, cleaning up any harshness for a polished, professional top end.

**Technical details:**
- Crossover at 12kHz using 4th-order Butterworth filters
- High band is smoothed with a ~2ms running average kernel
- Low band passes through untouched
- Intensity controls the dry/wet blend of the smoothed high band

**Dark sources:** the analysis compares the energy of the 6-12 kHz band with the midrange (500 Hz-2 kHz). When the highs sit more than 10 dB under the mids, the source is flagged as dark and the starting value drops to 0.30: on the CLI when `--hf` is not given, in the web UI once you have run **Source analysis**. A value you set yourself is always used as is.

**Recommended range:** 0.3 - 0.7. This is one of the most impactful stages for overall polish. Higher values give a silkier top end, at the cost of some brightness.

---

## 4. Air Restoration

**Parameter:** `--air` (0.0 - 1.0, default: 0.5)

**What it does:** Rebuilds the air above the band limit found by the analysis. Many generated tracks stop dead around 15-16 kHz; smoothing cannot restore what is not there, so this stage generates new harmonics from the content just below the wall.

**Technical details:**
- Source band: the octave under the cutoff (8-16 kHz for a wall at 16 kHz, lower when the wall is lower)
- Soft polynomial waveshaper at 2x oversampling: x² for even harmonics, x³ for odd ones, normalized by the signal envelope so quiet passages get their share
- High-pass at the detected cutoff: only what lands above the wall is added, nothing changes below it
- Trigger: a wall below 18.5 kHz with a drop of more than 20 dB. A spectrum that already reaches 18.5 kHz or more is left alone, since anything added would be ultrasonic
- Dosage = intensity x severity, where severity rises with the drop and reaches 1 at 40 dB
- Level: 20 dB (hint of air) to 8 dB (full rebuild) below the 3 kHz of real content under the wall
- The side of the generated air is halved, so the rebuilt top stays mono-compatible
- No such wall: the stage passes the audio through untouched. A second pass over an already restored file therefore does nothing

**Recommended range:** 0.4 - 0.6 for a natural amount. Higher values give a brighter, more open top end.

---

## 5. Harmonic Enrichment

**Parameter:** `--harmonic` (0.0 - 1.0, default: 0.25)

**What it does:** Adds subtle even harmonics through soft saturation, bringing analog warmth and musical richness — similar to running audio through vintage tube or transformer-based equipment.

**Technical details:**
- tanh-based soft saturation with controllable drive
- Drive: 1.0 + intensity * 2.0
- Dry/wet blend: intensity * 0.3
- Auto-normalizes

**Recommended range:** 0.15 - 0.35. Adds pleasant warmth. Higher values produce more noticeable coloration — great for lo-fi or vintage aesthetics.

---

## 6. Timing Humanizer

**Parameter:** `--jitter` (0.0 - 1.0, default: 0.3)

**What it does:** Introduces natural micro-timing variations around transients, giving performances a more human, groovy feel — the way real musicians naturally play slightly ahead or behind the beat.

**Technical details:**
- Detects transients via energy envelope peak detection (10ms frames)
- Applies random sub-millisecond shifts to small regions around each transient
- Max shift: +/- 0.5ms scaled by intensity
- Deterministic RNG (seed=42) for reproducible results

**Recommended range:** 0.2 - 0.5. Very effective at adding natural feel. Above 0.5 may be noticeable on tight percussive material.

---

## 7. Ambience Shaping

**Parameter:** `--noise` (0.0 - 1.0, default: 0.2)

**What it does:** Adds organic room character to the audio by introducing subtle, shaped ambient noise — simulating the natural acoustic environment of a real recording space.

**Technical details:**
- Generates pink noise (1/f spectrum) via IIR filtering
- Noise level ranges from -80 dB (very subtle) to -50 dB (noticeable)
- Independent noise per channel for realistic stereo ambience
- Deterministic RNG (seed=123)

**Recommended range:** 0.1 - 0.3. Should be felt rather than heard. Above 0.5 becomes perceptible as ambient noise.
