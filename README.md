# Video Dubber Studio

A desktop application for AI video dubbing built with **Electron**, **Vue 3**, **Vite**, **TypeScript**, **SCSS**, and a **Python sidecar backend** (Litestar, Google GenAI Gemini, edge-tts, ffmpeg).
![img.png](assets/img.png)
---

## 🌟 Key Features & Pipeline

1. **Video Loading & Project Organization**:
   - Selecting a video creates a clean project directory under `D:/movies-dubber/<VideoName>/` (created automatically if not present).
   - All extracted audio chunks, SRT subtitle files, individual TTS audio clips, dubbed chunk audios, and metadata (`project.json`) are neatly compartmentalized.
   - Simply deleting `D:/movies-dubber/<VideoName>` cleans up all project assets and frees disk space completely.

2. **Audio Extraction & Silence Chunking**:
   - Audio is extracted as high-fidelity PCM WAV using `ffmpeg`.
   - Chunks audio into ~7 minute segments (420 seconds) by detecting silence boundaries with `ffmpeg silencedetect` so dialogue is never cut abruptly in the middle of words.

3. **Gemini AI Transcription & Translation**:
   - Subtitle chunks can be transcribed and translated with Google's Gemini SDK (`google-genai`).
   - Group headers include a **"Regenerate Subtitle"** button to re-transcribe and translate any specific audio chunk on demand.

4. **Dubbed Audio Synthesis & Alignment Algorithm**:
   - Each SRT entry has a voice profile selector (**"Male"** / **"Female"**), synthesizing voices via `edge-tts`.
   - **Algorithm**:
     - Creates a blank canvas audio of the exact duration of the chunk.
     - For each SRT entry: calculates $\text{slot} = \text{end\_ms} - \text{start\_ms}$.
     - If $\text{slot} < \text{audio\_length}$: speeds up the audio (pitch-preserving with `atempo`) to fit the slot up to a maximum speed of **1.4x**. If even at 1.4x it doesn't fit, speed remains at 1.4x.
     - If $\text{slot} \ge \text{audio\_length}$: preserves original speed (1.0x, no slowdown).
     - Overlays audio at `start_ms` on top of the blank audio without cutting off overlaps.

5. **Simple, Uncluttered Desktop UI**:
   - **Video Player**:
     - HTML5 video playback with smooth HTTP 206 range seeking.
     - **Original Audio Mute/Unmute** toggle.
     - **Dubbed Audio Mute/Unmute** toggle to preview synthesized dialogue in real time.
     - Timeline with visual chunk indicators.
   - **SRT List Panel**:
     - Grouped by subtitle file number (e.g. *Subtitle 1*, *Subtitle 2*...).
     - Group header with:
       - **Play** button: seeks video directly to the start time of that chunk.
       - **Generate Chunk Audio** button: synthesizes missing TTS and renders the aligned dubbed audio chunk.
       - **Regenerate Subtitle** button: re-transcribes chunk with Gemini.
     - Entries table with Left Number column (`#`), editable `Start Time`, editable `End Time`, `Voice Profile` dropdown, editable `Subtitle Text`, and **Reload icon** on each row to regenerate individual entry audio.
   - **Open Existing Project**:
     - On startup or via the top bar, browse and load existing projects directly from `D:/movies-dubber/`.
   - **Export Dubbed Video**:
     - Export modal with folder selector and filename input.
     - Automatically renders any pending chunks and muxes dubbed audio with original video without re-encoding (`-c:v copy`), preserving pristine video quality and exporting in seconds.

---

## 📁 Directory Structure

```text
video-dubber/
├── backend/
│   ├── .venv/                      # Python virtual environment
│   ├── requirements.txt            # Python dependencies
│   ├── main.py                     # Litestar sidecar server
│   ├── config.py                   # App configuration & settings
│   └── pipeline/
│       ├── audio_extractor.py      # ffmpeg audio extraction & silence chunking
│       ├── gemini_transcriber.py   # Gemini transcription & SRT parser/serializer
│       ├── tts_engine.py           # edge-tts voice synthesis (Male / Female)
│       ├── audio_aligner.py        # Blank audio creation, 1.4x speedup & overlay
│       ├── video_exporter.py       # Chunk concat & video stream multiplexing
│       └── project_manager.py      # Project lifecycle & D:/movies-dubber storage
├── electron/
│   ├── main.ts                     # Electron main process & sidecar lifecycle
│   ├── preload.ts                  # Safe IPC bridge for dialogs and filesystem
│   └── tsconfig.json
├── frontend/
│   ├── src/
│   │   ├── api/client.ts           # REST API client for sidecar
│   │   ├── composables/            # useProject, useVideoPlayer
│   │   ├── components/
│   │   │   ├── HeaderBar.vue       # App navigation & active project badge
│   │   │   ├── VideoPlayer.vue     # Video player with original & dubbed mute toggles
│   │   │   ├── SubtitleList.vue    # Subtitle groups container & search
│   │   │   ├── SubtitleGroup.vue   # Group header (Play, Gen Audio, Regen Sub) & table
│   │   │   ├── SrtEntryRow.vue     # Row with #, start, end, voice, text, reload icon
│   │   │   ├── ProjectModal.vue    # Open existing projects from D:/movies-dubber
│   │   │   ├── ExportModal.vue     # Export folder selector dialog
│   │   │   └── SettingsModal.vue   # Gemini API key & voice settings
│   │   ├── types.ts
│   │   ├── style.scss
│   │   ├── App.vue
│   │   └── main.ts
│   └── index.html
├── package.json
├── vite.config.mts
└── tsconfig.json
```

---

## 🚀 Getting Started

### 1. Requirements
- Node.js (v18+)
- Python (3.10+)
- `ffmpeg` and `ffprobe` installed and on PATH

### 2. Running in Development
To run Vite dev server, Electron, and Python sidecar together:
```bash
npm run dev
```

### 3. Production Build
```bash
npm run build
npm start
```

### 4. Configuration
Open **Settings** (gear icon in the top right) to configure:
- **Gemini API Key**: Your Google Gemini API key for transcription & translation.
- **Gemini Model**: `gemini-2.5-flash`, `gemini-2.0-flash`, or `gemini-1.5-flash`.
- **Target Language**: Default `English` (or Spanish, French, etc.).
- **Voices**: `en-US-GuyNeural` (Male), `en-US-JennyNeural` (Female).
