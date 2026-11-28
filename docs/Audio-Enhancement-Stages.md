# Audio Enhancement Stages (1-7)

These stages enhance the sonic quality of AI-generated music, adding depth, warmth, and natural character to make it sound more professional and polished.

Before the chain runs, TrackWasher analyses the source: where the spectrum stops, how correlated the two channels are in each band, and how much the high-frequency stereo image moves over time. Stages 2 and 4 use those measurements. Run `python trackwasher.py input.wav --analyze` to read the report.

---

## 1. Stereo Depth

**Parameter:** `--phase` (0.0 - 1.0, default: 0.6)

**What it does:** Opens a small phase offset between the left and right channels in the midrange, for a slightly deeper stereo field. Neither channel changes level at any frequency.

**Technical details:**
- Each channel goes through its own first-order all-pass filter, with corners placed either side of 1.5 kHz
- All-pass filters have unity gain everywhere: the tonal balance and the left/right balance are untouched
- Peak phase offset between channels: 30 degrees x intensity, centred on the midrange and fading towards the low and high ends
- Folding to mono costs under 0.2 dB
- Lowered by the analysis when the source is already wide in the presence band: the setting is kept whole at a 2-6 kHz correlation of 0.75 or more, and scaled down to 30 % of it at 0.35. The report shows the value applied

**Recommended range:** 0.4 - 0.8. The effect is subtle by design; the width itself comes from stage 2.

---

## 2. Adaptive Stereo

**Parameter:** `--stereo` (1.0 - 2.0, default: 1.3)

**What it does:** Shapes the stereo image with Mid/Side processing, guided by the source analysis. The low end is made mono, the high-frequency side is steadied, and the image is widened only as far as the source can take. The value you set is a maximum, not a fixed amount.

**Technical details:**
- Decodes to Mid (center) and Side (stereo difference); the Mid is left untouched
- Side removed below 120 Hz with a zero-phase crossover: the low end is mono
- Side steadied above 8 kHz: the side-to-mid level ratio is tracked over about 100 ms and the side is pulled back (up to 9 dB, never boosted) when it surges above its usual ratio. The strength follows the measured high-frequency instability and is zero on a stable source
- Width cap from the analysis: 1.0 when high-frequency correlation is at 0 or the image is very unstable, 1.1 when the highs are already wide or the overall correlation is under 0.3, no cap on a tight source
- Width cap from the presence band: when the 2-6 kHz correlation of the source is under 0.75 the cap comes down from 1.5, and reaches 1.0 (no widening) at 0.50. That band is the one widening loosens the most
- Width guard, moment by moment: the Side-to-Mid level between 200 Hz and 5 kHz (vocals, leads) is followed over about 150 ms. The full width is applied while the widened Side stays 3 dB under the Mid; as the source nears that ceiling the width falls back to 1.0. Passages that are already wider than that are left exactly as they were: the guard never narrows the source, it only stops adding to it. This keeps the mono fold-down from hollowing out the wide passages
- The CLI prints the width applied and the reason for the cap; the report says for how long the guard held the width back
- Auto-normalizes if clipping occurs

**Recommended range:** 1.1 - 1.6. On a source with decorrelated highs the stage will lower the value by itself. Always test mono playback if distributing widely.

---

## 3. HF Refinement

**Parameter:** `--hf` (0.0 - 1.0, default: 0.5)

**What it does:** Evens out harsh bursts above 12 kHz while keeping the average level of the highs, so the top end gets smoother without getting duller.

**Technical details:**
- Complementary split at 12 kHz; the low band passes through untouched
- The high band is levelled over time: when it jumps above its own recent average (about 250 ms), it is pulled back by 40 % x intensity of the overshoot, 6 dB at most
- A fixed make-up gain (2 dB at most) restores the overall energy of the band
- Both channels share one gain curve, so the stereo image does not move

**Dark sources:** the analysis compares the energy of the 6-12 kHz band with the midrange (500 Hz-2 kHz). When the highs sit more than 10 dB under the mids, the source is flagged as dark and the starting value drops to 0.30: on the CLI when `--hf` is not given, in the web UI once you have run **Source analysis**. A value you set yourself is always used as is.

**Recommended range:** 0.3 - 0.7. This is one of the most impactful stages for overall polish. Higher values give a smoother, less spiky top end.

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
