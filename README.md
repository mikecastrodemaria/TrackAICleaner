# TrackAICleaner

**Make your Suno and Udio tracks release-ready, free, right in your browser.**

Pre-mastering and audio enhancement for AI-generated music. The app inside this repo is called **TrackWasher**.

[![Try it online](https://img.shields.io/badge/Try%20it%20online-trackaicleaner.streamlit.app-FF4B4B?logo=streamlit&logoColor=white)](https://trackaicleaner.streamlit.app)
![Version](https://img.shields.io/badge/Version-3.10-purple)
![Python](https://img.shields.io/badge/Python-3.9%2B-blue)
![License](https://img.shields.io/badge/License-CC%20BY--NC%204.0-green)

![Spectrogram of the same Suno excerpt before and after TrackWasher: the raw render stops dead at 18 kHz, the washed one has its air back above it](docs/media/spectrogram-before-after.png)

<!-- VIDEO: drag docs/media/before-after.mp4 into the GitHub README editor and paste the generated link here to get an inline player with sound. -->

**Hear it:** [before](docs/media/bouncy-beat-before.mp3) / [after](docs/media/bouncy-beat-after.mp3) (12 s excerpt of a Suno track, `--preset suno`, loudness-matched so the louder file does not win by default) · [video with live spectrum](docs/media/before-after.mp4)

AI music platforms like Suno and Udio produce impressive results, but the raw output often needs polish before it's ready for release. TrackWasher bridges the gap between AI generation and professional-quality audio with a 14-stage processing chain: steadying the stereo image, rebuilding missing air, adding analog warmth, humanizing timing, and delivering broadcast-ready loudness. The source is analysed first, and the measurements steer the stereo and air stages.

---

## What it does

### Audio Enhancement (stages 1-7)

| Stage | What it does | Why it matters |
|---|---|---|
| **Stereo Depth** | Opens a small L/R phase offset in the midrange, level-neutral | Adds depth without touching the tonal or left/right balance |
| **Adaptive Stereo** | Mono below 120 Hz, steadier high-frequency side, width capped by the analysis and held back moment by moment where the Side already rivals the Mid | Widens only as far as the source can take, and keeps the mix mono-compatible |
| **HF Refinement** | Evens out harsh bursts above 12kHz, average level kept | Smoother top end without losing brightness |
| **Air Restoration** | Rebuilds harmonics above the detected band limit | Gives back the top octave that many generated tracks are missing |
| **Harmonic Enrichment** | Adds subtle even harmonics | Brings analog warmth and musical richness |
| **Timing Humanizer** | Introduces natural micro-timing variations | Gives performances a more human, groovy feel |
| **Ambience Shaping** | Adds organic room character | Makes the noise floor sound natural, like a real recording environment |

### Pre-Mastering (stages 8-14)

| Stage | What it does | Why it matters |
|---|---|---|
| **Multiband Compressor** | 3-band dynamics (low/mid/high) | Tightens the mix and balances frequency ranges |
| **Tape Saturation** | Analog tape warmth and character | Adds the musical nonlinearity of vintage equipment |
| **Analog Drift** | Optional pitch drift (up to 0.18 %) and soft saturation, off by default | Loosens a rigid render and helps the mix hold together |
| **Glue Compressor** | Stereo bus compression | Makes all elements feel cohesive, like a professional mix |
| **Mid/Side EQ** | Spatial frequency shaping | Tightens bass, adds air and presence for clarity |
| **Soft Clipper** | Transparent loudness maximization | Extra headroom without audible distortion |
| **LUFS Normalization** | Loudness + true peak limiting | Meets streaming platform standards (-14 LUFS) |

All stages have adjustable intensity (0.0 to 1.0). Defaults are tuned for transparent, musical processing. Air Restoration only runs when the analysis finds a wall below 18.5 kHz with a drop over 20 dB, so a file that already has its air passes through untouched. A 10 Hz DC blocker runs just before loudness normalization.

---

## Quick Start

### Try it online (no install)

Open **[trackaicleaner.streamlit.app](https://trackaicleaner.streamlit.app)**, drop a WAV, FLAC or MP3, pick your platform preset, click **Wash Track**. The free hosting is shared, so long tracks or big batches run faster on a local install.

![TrackWasher web UI: upload, source analysis, preset, and the processing chain](docs/media/streamlit-ui.png)

### One-Click Install with Pinokio

The easiest way to install and run TrackWasher. No terminal, no Python setup — just click.

1. Install [Pinokio](https://pinokio.computer/) if you don't have it
2. In Pinokio, go to **Download** and paste:

```
https://github.com/mikecastrodemaria/trackwasher.pinokio.git
```

3. Click **Install**, then **Start** — that's it!

### Manual Install

> **MP3 input** is decoded by libsndfile (1.1 or newer, bundled with the `soundfile` package), so no extra install is needed. Only if your system ships an older libsndfile does TrackWasher fall back to [ffmpeg](https://ffmpeg.org/) (`brew install ffmpeg` / `apt install ffmpeg` / `choco install ffmpeg`).
>
> **Windows note:** The install scripts automatically detect and use native Windows Python, even if MSYS2/Cygwin Python is also installed.

**macOS / Linux:**
```bash
git clone https://github.com/mikecastrodemaria/TrackAICleaner.git
cd TrackAICleaner
./install.sh
```

**Windows (CMD):**
```cmd
git clone https://github.com/mikecastrodemaria/TrackAICleaner.git
cd TrackAICleaner
install.bat
```

**Windows (PowerShell):**
```powershell
git clone https://github.com/mikecastrodemaria/TrackAICleaner.git
cd TrackAICleaner
.\install.ps1
```

### Run

**Web UI (Streamlit):**
```bash
# macOS / Linux
./start.sh

# Windows CMD
start.bat

# Windows PowerShell
.\start.ps1
```

Opens `http://localhost:8501` in your browser.

**CLI:**
```bash
# Default settings
python trackwasher.py input.wav output.wav

# With a platform preset
python trackwasher.py input.wav output.wav --preset suno

# Custom enhancement + mastering
python trackwasher.py input.wav output.wav --phase 0.8 --stereo 1.5 --hf 0.7 --multiband 0.5 --tape 0.4 --glue 0.4 --lufs -14

# Disable specific stages
python trackwasher.py input.wav output.wav --disable jitter tape glue

# MP3/FLAC input
python trackwasher.py input.mp3 output.wav --preset udio

# FLAC output with an audio-only container, analog drift switched on
python trackwasher.py input.wav output.flac --preset suno --drift 0.4 --clean-master

# Print the source analysis only
python trackwasher.py input.wav --analyze
```

---

## Presets

Optimized settings for music from specific AI platforms:

| Preset | Stereo Depth | Width | HF | Air | Harmonics | Humanizer | Ambience | Multiband | Tape | Glue | M/S EQ | Clip | LUFS |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **Suno** | 0.7 | 1.4 | 0.7 | 0.6 | 0.3 | 0.4 | 0.3 | 0.5 | 0.4 | 0.4 | 0.4 | 0.3 | -14 |
| **Udio** | 0.6 | 1.3 | 0.8 | 0.5 | 0.2 | 0.3 | 0.25 | 0.4 | 0.35 | 0.35 | 0.3 | 0.25 | -14 |
| **Generic AI** | 0.6 | 1.3 | 0.5 | 0.5 | 0.25 | 0.3 | 0.2 | 0.3 | 0.25 | 0.3 | 0.25 | 0.2 | -14 |
| **Light Touch** | 0.3 | 1.1 | 0.3 | 0.3 | 0.1 | 0.2 | 0.1 | 0.15 | 0.1 | 0.15 | 0.1 | 0.1 | -14 |

CLI: `--preset suno`, `--preset udio`, `--preset generic`, or `--preset light`. Individual parameters can still override preset values. Analog Drift is off in every preset.

---

## Parameters

### Audio Enhancement

| Parameter | CLI flag | Default | Range | Effect when increased |
|---|---|---|---|---|
| Stereo Depth | `--phase` | 0.6 | 0.0 – 1.0 | Richer stereo depth |
| Stereo Width | `--stereo` | 1.3 | 1.0 – 2.0 | Wider stereo image, up to the cap set by the analysis |
| HF Refinement | `--hf` | 0.5 | 0.0 – 1.0 | Steadier high frequencies. On a dark source the starting value drops to 0.30 |
| Air Restoration | `--air` | 0.5 | 0.0 – 1.0 | More rebuilt air above the band limit |
| Harmonic Enrichment | `--harmonic` | 0.25 | 0.0 – 1.0 | More analog warmth |
| Timing Humanizer | `--jitter` | 0.3 | 0.0 – 1.0 | More natural timing feel |
| Ambience Shaping | `--noise` | 0.2 | 0.0 – 1.0 | More room character |

### Pre-Mastering

| Parameter | CLI flag | Default | Range | Effect when increased |
|---|---|---|---|---|
| Multiband Compressor | `--multiband` | 0.3 | 0.0 – 1.0 | Tighter per-band dynamics |
| Tape Saturation | `--tape` | 0.25 | 0.0 – 1.0 | More analog character |
| Analog Drift | `--drift` | 0.0 (off) | 0.0 – 1.0 | More pitch drift and saturation |
| Glue Compressor | `--glue` | 0.3 | 0.0 – 1.0 | More mix cohesion |
| Mid/Side EQ | `--mseq` | 0.25 | 0.0 – 1.0 | More spatial shaping |
| Soft Clipper | `--clip` | 0.2 | 0.0 – 1.0 | More loudness headroom |
| Target LUFS | `--lufs` | -14.0 | -24 – -8 | Louder output |

### Export

| Option | CLI | Default | Effect |
|---|---|---|---|
| Output format | extension of the output file (`.wav` or `.flac`) | WAV | Both are written at 16-bit, at the source sample rate |
| Clean Master | `--clean-master` | off | Rewrites the file with its audio chunks only: no LIST/INFO, bext, ID3 or tag blocks |
| Silence at both ends | `--silence SECONDS` (0 to disable) | 3 s | Makes sure the file starts and ends with that much silence. Silence already there counts, nothing is trimmed |
| Filename suffix | web UI only (the CLI takes the output path) | `_washed` | Added to each exported name; leave empty to keep the original name |
| Processing report | `--no-report` to skip | on | Writes `<output>_report.md` and `<output>_report.png` next to the output |

> **Note:** The width you set is a maximum. When the source highs are already decorrelated or unstable, the stage lowers it and the CLI prints the reason.
>
> **Note:** The washed file is a new render and does not carry the tags of the source. Clean Master does not replace declaring AI-generated content to a distributor that asks for it.

---

## Features

- **14-stage processing chain** — 7 audio enhancement + 7 pre-mastering stages, each individually toggleable
- **Source analysis** — band limit, stereo correlation per band and high-frequency stability, measured before processing and used to steer the stereo and air stages
- **Platform presets** — optimized for Suno, Udio, and other AI music platforms
- **Before/after spectrogram** — visual comparison of the processing effect
- **Multi-format input** — WAV, FLAC, MP3, OGG; lossless WAV or FLAC output
- **Clean Master export** — optional audio-only container for delivery
- **Processing report** — every washed file comes with a Markdown report and a figure: source analysis, what each stage did and why, before/after measurements, spectrum and stereo correlation
- **Full pre-mastering chain** — multiband compression, tape saturation, glue compressor, Mid/Side EQ, soft clipper, LUFS normalization
- **A/B preview** — process a 15-second snippet to compare before/after instantly
- **LUFS metering** — see measured loudness before and after processing for every track
- **Custom presets** — save and load your own parameter presets
- **Batch processing** — upload and process multiple tracks at once; each one is analysed and adapted on its own, and the ZIP holds every track with its report
- **Streamlit web UI** — drag-and-drop interface with real-time progress
- **CLI** — scriptable processing with full parameter control

---

## Requirements

- Python 3.9+
- [ffmpeg](https://ffmpeg.org/) — optional, only as a fallback for MP3 input when libsndfile is older than 1.1
- Dependencies: `numpy`, `scipy`, `soundfile`, `streamlit`, `pyloudnorm`, `matplotlib`, `pydub`

All Python dependencies are handled automatically by the install scripts.

---

## Project Structure

```
TrackAICleaner/
├── trackwasher.py          # Processing engine + Streamlit UI + CLI
├── requirements.txt
├── install.sh / .bat / .ps1
├── start.sh / .bat / .ps1
├── docs/                   # Full documentation
├── LICENSE
└── .gitignore
```

---

## Documentation

See the [`docs/`](docs/) folder for detailed documentation:

- [Getting Started](docs/Getting-Started.md)
- [Audio Enhancement Stages](docs/Audio-Enhancement-Stages.md) — technical details for stages 1-7
- [Pre-Mastering Stages](docs/Pre-Mastering-Stages.md) — technical details for stages 8-14
- [Presets Guide](docs/Presets-Guide.md) — how to choose and customize presets
- [CLI Reference](docs/CLI-Reference.md) — all flags and examples
- [Tips & Best Practices](docs/Tips-&-Best-Practices.md) — recommended settings for common scenarios
- [2026 AI Audio Provenance Benchmark & CLI](https://github.com/VoxErase/ai-audio-provenance-benchmark-2026) — external read-only MIT Python 3.8+ container/spectral verifier (C2PA JUMBF UUIDs, ITU-R BS.1770-4 LUFS, 16 kHz Nyquist shelves) and 120-clip CC-BY-4.0 false-positive dataset

---

## License

**CC BY-NC 4.0** — Creative Commons Attribution-NonCommercial 4.0 International

- Free to use, modify, and share
- Commercial use prohibited (selling, SaaS, paid products)

See [LICENSE](LICENSE) for details.
