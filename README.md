# PT Audio Assistant — Music Mixing Edition

Cross-platform (**Windows & macOS**) local web assistant for **Avid Pro Tools 2026.11** mixing engineers, built on **`py-ptsl`** (no paid Avid Developer SDK license required), native NumPy/SciPy DSP, and modular 100%-offline local AI add-ons.

---

## Key Features

1. **Smart Ingest & Forensic Audit**
   - Scans raw client multitracks/stems before import: detects **Dual-Mono (false stereo)** with auto-mono conversion, **silence**, **clipping**, **sample-rate / length mismatches**, **DC offset**, and **multi-mic phase inversion** (Kick In/Out, Snare Top/Bot, Bass DI/Amp).
   - **Auto Gain-Staging Prep**: renders non-destructive 24-bit WAV copies targeting your RMS/peak headroom.
   - **Hybrid 3-Tier Auto-Classifier**: Tier 1 Western + Indonesian studio aliases (`Kendang`, `Suling`, `Vokal Utama`, plus editable custom rules) → Tier 2 local audio DSP feature classifier (for generic names like `Audio_01.wav`) → Tier 3 optional local Ollama LLM.
   - **Client `.ptx` De-Tox**: non-destructively hides & inactivates empty or muted scratch tracks.
   - **Auto Song-Section Markers**: estimates BPM and detects Intro/Verse/Chorus/Bridge/Outro sections directly into Pro Tools Memory Locations.

2. **Client Revision Bridge & A/B Deck**
   - Paste raw **WhatsApp, email, or Frame.io CSV** notes (Indonesian & English, including spoken timestamps like *"menit satu dua puluh"*).
   - Color-coded Pro Tools marker injection, **interactive click-to-jump checklist**, and **auto client reply generator**.
   - **iPad-ready A/B & Solo-Group Touch Deck** accessible over studio Wi-Fi LAN.
   - **Mix Snapshots & Visual Diff** comparing track states and markers across mix versions.

3. **Deliverables Matrix, Automated Stems Null Test & Mastering QC**
   - One-click batch `ExportMix` for Full Mix, Instrumental, TV Track, Acapella, and Stems per group (`START`–`END` marker range) with automatic mute/solo state restoration.
   - **Automated Stems Null Test**: sums all bounced stems, phase-inverts against the Full Mix, and pinpoints the exact timestamp of any missing track or FX return (`PASS` / `WARN` / `FAIL`).
   - **Pre-Mastering QC**: dynamic sample-rate ITU-R BS.1770-4 Integrated LUFS, 4× oversampled True Peak (`dBTP`), Crest Factor, head/tail silence, optional MP3 320k preview (via FFmpeg), and downloadable HTML report.

4. **Modular Local AI Lab & `⌘K` / `Ctrl+K` Co-Pilot**
   - 100% local & lazy-loaded (models stay out of RAM when idle so Pro Tools keeps full headroom).
   - **Lyric-to-Timeline Search & Explicit Finder** (LRC/SRT/JSON built-in + optional `faster-whisper`).
   - **6-Band Reference Track Comparison & STFT Frequency Masking Clash Detector**.
   - **Audio Artifact Scanner** (digital clicks/pops, clipping, 5–9 kHz sibilance, 20–120 Hz plosives → auto `FIX` markers).
   - **Emergency Stem Separator** (subprocess-isolated `demucs` so RAM/VRAM is immediately reclaimed).
   - **Natural-Language Co-Pilot (`Cmd/Ctrl+K`)** with mandatory **Dry-Run Preview** before mutating Pro Tools.

---

## Quick Start (Windows & macOS)

### Prerequisites
- **Python 3.11+**
- **Node.js 20+** (only needed the first time if `frontend/dist` isn't built yet)
- **Pro Tools 2026.11** (optional — includes a built-in Mock Simulator if Pro Tools isn't running)

### Clone & Launch
```bash
git clone https://github.com/threewaysaudio-app/PT-AUDIO-assistant.git
cd PT-AUDIO-assistant
```

- **Windows:** Double-click **`start.bat`** (or run `.\start.ps1` in PowerShell).
- **macOS:** Double-click **`start.command`** (or run `./start.sh` in Terminal).

Both launchers automatically create `.venv`, install dependencies (including `py-ptsl`), build the React UI if needed, print both your local and **iPad/LAN URL**, and start the server on port `8765`:
- Local browser: `http://127.0.0.1:8765`
- Studio iPad / phone (same Wi-Fi): `http://<YOUR-LAN-IP>:8765`

---

## Live-Testing with Pro Tools 2026.11

This project uses **`py-ptsl`** (which ships compiled Python PTSL protobuf stubs) to talk directly to Pro Tools on `127.0.0.1:31416` — **no Avid Developer SDK license is required**.

1. Open **Pro Tools 2026.11** with a **duplicate test session** (recommended for first live run).
2. Run the read-only **Live PTSL Probe** from the **PTSL Diagnostics** page in the web app, or via CLI:
   ```bash
   # Windows
   .venv\Scripts\python -m pt_audio_assistant probe --mode live

   # macOS / Linux
   .venv/bin/python -m pt_audio_assistant probe --mode live
   ```
3. All checks (`HostReadyCheck`, `GetPTSLVersion`, `GetSessionName`, `GetSessionSampleRate`, `GetTransportState`, `GetTrackList`, `GetMemoryLocations`, `GetTimelineSelection`) are read-only and print latency + actionable diagnosis.
4. Click **Copy JSON Log** in the Diagnostics tab if any 2026.11 response differs and needs tuning.

---

## Optional Local AI Add-Ons

The core app requires **no GPU** and installs zero heavy ML packages. Enable optional add-ons whenever you want them:

```bash
# Faster-Whisper lyric transcription & Demucs stem separation
pip install -e ".[ai]"

# Local LLM (Ollama) for messy WhatsApp revision notes & slang track classification
# Download from https://ollama.com then:
ollama pull qwen2.5:3b

# FFmpeg for MP3 320k client previews
# macOS: brew install ffmpeg
# Windows: winget install Gyan.FFmpeg
```

---

## CLI Utilities

```bash
python -m pt_audio_assistant serve --mode auto --port 8765
python -m pt_audio_assistant probe --mode live
python -m pt_audio_assistant demo-pack
python -m pt_audio_assistant audit .pt_assistant_data/demo_multitracks
python -m pt_audio_assistant nulltest path/to/FullMix.wav path/to/stems/
```

---

## License

MIT
