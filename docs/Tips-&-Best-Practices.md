# Tips & Best Practices

## General Guidelines

1. **Start with a preset, then adjust.** Don't try to dial in all 14 parameters from scratch. Pick the closest preset and tweak from there.

2. **Less is more.** The default values are designed to be transparent. If you can hear the processing as "processing" rather than "improvement," you've probably gone too far.

3. **Always A/B compare.** Use the spectrogram comparison in the Streamlit UI to verify changes. Listen critically on good headphones.

## Enhancement Priority

For the best sonic improvement, prioritize:

1. **Air Restoration** — gives back the top octave when the source stops at 15-16 kHz; it stays out of the way when the spectrum already reaches 18.5 kHz
2. **HF Refinement** — evens out harsh bursts in the top end without dulling it; keep it light (0.3 or below) on a dark source
3. **Adaptive Stereo** — mono low end, steadier highs, and width where the source allows it
4. **Timing Humanizer** — adds natural groove and feel
5. **Harmonic Enrichment** — brings analog warmth

## Pre-Mastering Priority

For release-ready loudness and dynamics:

1. **LUFS Normalization** — essential for streaming platforms
2. **Multiband Compressor** — tightens the overall balance
3. **Glue Compressor** — makes the mix cohesive
4. **Mid/Side EQ** — professional spatial balance

## Common Scenarios

### "I want the best possible quality for Spotify/YouTube release"

```bash
python trackwasher.py input.wav output.wav --preset suno --lufs -14
```

### "I want a warm, analog-sounding master"

```bash
python trackwasher.py input.wav output.wav --preset generic --tape 0.5 --harmonic 0.4 --glue 0.4
```

### "The mix feels stiff and too digital"

```bash
python trackwasher.py input.wav output.wav --preset generic --drift 0.4
```

### "I need a delivery file for a distributor"

```bash
python trackwasher.py input.wav master.flac --preset suno --clean-master
```

### "I want maximum loudness for club/radio"

```bash
python trackwasher.py input.wav output.wav --preset generic --multiband 0.6 --glue 0.5 --clip 0.4 --lufs -9
```

### "I want subtle polish without changing the character"

```bash
python trackwasher.py input.wav output.wav --preset light
```

### "I want to keep the original dynamics"

```bash
python trackwasher.py input.wav output.wav --preset generic --multiband 0 --glue 0 --clip 0 --lufs -16
```

## Mono Compatibility

Always check your output in mono if it will be played on:
- Phone speakers
- Some Bluetooth speakers
- PA systems in mono configuration

The Adaptive Stereo stage removes the side below 120 Hz and caps the width when the source highs are already decorrelated, stops widening in the passages where the Side already comes close to the Mid in the vocal band, and the Mid/Side EQ stage tightens bass in the center. Still test mono playback if stereo width is above 1.5.

## Read the Analysis First

Run `python trackwasher.py input.wav --analyze` (or open **Source analysis** in the web UI) before choosing settings. It reports the band limit, the correlation per band, the stability of the high-frequency image, and suggested settings.

You do not have to: the same analysis runs for every file when it is washed, and the processing report written next to each output shows what it found and what the chain did about it. In a batch, read the reports to see which tracks had their width or HF refinement lowered, and which ones got air restoration.

## Sample Rate

TrackWasher works at the input file's native sample rate. No resampling is performed. For best quality, use the highest quality source available (WAV or FLAC, 44.1kHz or higher).

## Output Format

Output is 16-bit PCM, as WAV or as FLAC when the output file ends in `.flac`. If you need 24-bit or 32-bit float output, you can modify the `subtype` parameter in the `sf.write()` call in the source code.

**Silence at both ends** is on by default: the exported file starts and ends with 3 seconds of silence. Silence already in the file counts, so only the missing part is added and nothing is ever trimmed. Change the duration or switch it off under Advanced settings, or with `--silence SECONDS` (`--silence 0` to disable). Check your distributor's delivery specification for the value it expects. The 15-second preview is not padded.

**Filename suffix** (web UI): `_washed` by default. Type your own (for example ` - Master`) or leave it empty to keep the original name. The report files follow the same name.

**Clean Master** (`--clean-master`, or the checkbox under Advanced settings) rewrites the exported file with its audio chunks only: `fmt`/`data` for WAV, STREAMINFO/SEEKTABLE for FLAC. The audio is copied byte for byte.

The washed file is a new render and does not carry the tags of the source file. If your distributor asks whether a release contains AI-generated content, declare it there: a clean container does not answer that question for you.
