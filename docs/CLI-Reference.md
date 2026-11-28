# CLI Reference

## Basic Syntax

```
python trackwasher.py <input> <output> [options]
```

- **input**: Path to input audio file (WAV, FLAC, MP3, OGG)
- **output**: Path for the output file. The extension picks the format: `.wav` or `.flac` (both 16-bit PCM)

## Options

### Preset

| Flag | Values | Description |
|---|---|---|
| `--preset` | `suno`, `udio`, `generic`, `light` | Apply platform-optimized settings |

### Audio Enhancement

| Flag | Default | Range | Description |
|---|---|---|---|
| `--phase` | 0.6 | 0.0 - 1.0 | Stereo depth enrichment |
| `--stereo` | 1.3 | 1.0 - 2.0 | Maximum stereo width (the analysis may lower it) |
| `--hf` | 0.5 | 0.0 - 1.0 | High-frequency refinement. When omitted, a dark source lowers the default or preset value to 0.30 |
| `--air` | 0.5 | 0.0 - 1.0 | Air restoration above the detected band limit |
| `--harmonic` | 0.25 | 0.0 - 1.0 | Harmonic enrichment |
| `--jitter` | 0.3 | 0.0 - 1.0 | Timing humanizer |
| `--noise` | 0.2 | 0.0 - 1.0 | Ambience shaping |

### Pre-Mastering

| Flag | Default | Range | Description |
|---|---|---|---|
| `--multiband` | 0.3 | 0.0 - 1.0 | Multiband compressor |
| `--tape` | 0.25 | 0.0 - 1.0 | Tape saturation |
| `--drift` | 0.0 | 0.0 - 1.0 | Analog drift: pitch instability up to 0.18 % + soft saturation (off by default) |
| `--glue` | 0.3 | 0.0 - 1.0 | Glue compressor |
| `--mseq` | 0.25 | 0.0 - 1.0 | Mid/Side EQ |
| `--clip` | 0.2 | 0.0 - 1.0 | Soft clipper |
| `--lufs` | -14.0 | -24 to -8 | Target LUFS level |

### Stages, analysis and export

| Flag | Values | Description |
|---|---|---|
| `--disable` | `phase` `stereo` `hf` `air` `harmonic` `jitter` `noise` `multiband` `tape` `drift` `glue` `mseq` `clip` `lufs` | Skip one or more stages |
| `--analyze` | | Print the source analysis report. Exits afterwards if no output file is given |
| `--clean-master` | | Write an audio-only container: no LIST/INFO, bext, ID3 or tag blocks. The audio is untouched |
| `--silence` | seconds, default 3 | Silence ensured before and after the music. Only what is missing is added; `0` leaves the file as it is |
| `--no-report` | | Do not write the processing report |

Before processing, the CLI prints what the analysis decided: any lowering of the stereo depth, the width applied and why it was capped, the strength of the high-frequency side steadying, any lowering of the HF refinement on a dark source, and the air dosage.

## Processing report

Every run writes two files next to the output: `<output>_report.md` and `<output>_report.png`.

- **Source analysis**: what the file revealed before processing
- **What was done**: one line per stage, with the value applied and every automatic decision (width lowered and why, HF refinement lowered on a dark source, air dosage or bypass, stages switched off)
- **Before / after**: loudness, true peak, crest, band limit, highs against mids, correlation, side/mid level, mono loss, DC offset
- **Containers**: chunks and tags of the source, chunks of the output
- **Figure**: average spectrum and L/R correlation per band, source against output

## Examples

```bash
# Minimal enhancement
python trackwasher.py input.wav output.wav --preset light

# Full enhancement with warm character
python trackwasher.py input.wav output.wav --phase 0.8 --harmonic 0.4 --tape 0.4 --glue 0.4 --lufs -14

# Pre-mastering only (skip enhancement)
python trackwasher.py input.wav output.wav --disable phase stereo hf air harmonic jitter noise --multiband 0.5 --tape 0.3 --glue 0.4 --lufs -14

# Loud master for club use
python trackwasher.py input.wav output.wav --preset suno --lufs -11 --clip 0.4 --multiband 0.5

# FLAC delivery file with an audio-only container
python trackwasher.py input.wav master.flac --preset suno --clean-master

# Analog drift on, air restoration off
python trackwasher.py input.wav output.wav --drift 0.4 --disable air

# Read the source analysis without processing
python trackwasher.py input.wav --analyze

# MP3 input
python trackwasher.py track.mp3 track_enhanced.wav --preset generic
```

## Web UI

Launch the Streamlit web interface:

```bash
streamlit run trackwasher.py
```

Or use the platform-specific start scripts (`./start.sh`, `start.bat`, `.\start.ps1`).
