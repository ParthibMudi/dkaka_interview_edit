# ✨ AutoSticker — AI GIF Video Editor

Upload a video. Get back an MP4 with relevant GIFs automatically placed at the right moments — no manual editing required.

---

## How It Works

AutoSticker combines **visual context** (what's on screen) with **speech context** (what's being said) to understand the emotion of each moment. It then finds a matching GIF from GIPHY and overlays it at the correct timestamp using FFmpeg.

```
Video Upload
    ↓
Video Metadata (duration, fps, resolution)
    ↓
Audio Extraction (FFmpeg → WAV)
    ↓
Speech-to-Text (Whisper, local)
    ↓
Frame Extraction (scene-change detection)
    ↓
Frame Compression (1920×1080 → 320×180)
    ↓
Frame ↔ Transcript Matching
    ↓
Groq Vision (frame + transcript → emotion + search query)
    ↓
GIPHY Search → GIF Download
    ↓
Timeline Generation (outputs/timeline.json)
    ↓
FFmpeg Rendering (GIF overlays)
    ↓
Cleanup → Download MP4
```

---

## Requirements

- Python 3.10+
- FFmpeg installed and on your `PATH`
- A [Groq API key](https://console.groq.com) (free tier works)
- A [GIPHY API key](https://developers.giphy.com)

---

## Setup

**1. Clone / unzip the project**

```bash
cd autosticker
```

**2. Install Python dependencies**

```bash
pip install -r requirements.txt
```

> Whisper will download its model weights (~140 MB for `base`) on first run.

**3. Set environment variables**

```bash
export GROQ_API_KEY=your_groq_api_key
export GIPHY_API_KEY=your_giphy_api_key
```

On Windows:

```cmd
set GROQ_API_KEY=your_groq_api_key
set GIPHY_API_KEY=your_giphy_api_key
```

**4. Start the server**

```bash
uvicorn main:app --reload

uvicorn main:app --reload --port 8080
```

**5. Open the app**

```
http://localhost:8000
```

---

## Usage

1. Open the app in your browser
2. Drop a `.mp4`, `.mov`, or `.webm` file onto the upload zone
3. Click **Generate Sticker Video**
4. Watch the progress bar as the pipeline runs
5. Click **Download Sticker Video** when it's done

The final video and timeline are saved to `outputs/`.

---

## Project Structure

```
autosticker/
│
├── .env                          # your real API keys (gitignored)
├── .env.example                  # template showing required env vars
├── .gitignore                    # excludes .env, __pycache__, uploads/outputs/temp content
├── README.md
├── requirements.txt
│
├── main.py                       # FastAPI app — all routes + 2-phase pipeline (analyze → edit → render)
│
├── landing.html                  # "/"           — marketing/intro page
├── interview.html                # "/interview"  — record an interview (camera + TTS questions)
├── app.html                      # "/edit"        — upload page + analysis progress + final result/download
├── editor.html                   # "/editor"      — manual sticker/caption editor (drag, resize, timeline)
├── editor.js                     # editor.html's logic (served via /static/editor.js)
│
├── feature/                      # backend pipeline modules
│   ├── __init__.py
│   ├── videoMetadata.py          # ffprobe → duration, fps, width, height
│   ├── getAudio.py               # FFmpeg → extract WAV from video
│   ├── getTranscript.py          # Whisper → word-level + segment-level transcription
│   ├── getTranscriptSegment.py   # matches a frame's timestamp to nearby transcript text
│   ├── frameExtraction.py        # FFmpeg → pull frames at fixed intervals (reliable timestamps)
│   ├── compressFrames.py         # resize frames to 320x180 before sending to AI
│   ├── analyzeScene.py           # Groq Vision → emotion/position/scale per frame (search term from curated pool)
│   ├── searchGiphy.py            # GIPHY API search
│   ├── searchKlipy.py            # KLIPY API search (transparent stickers)
│   ├── downloadGif.py            # download + locally cache a sticker/GIF by URL hash
│   ├── generateTimeline.py       # build the sticker timeline, resolve position overlaps
│   ├── generateCaptions.py       # chunk transcript into caption blocks, auto-place around stickers
│   ├── renderVideo.py            # FFmpeg — burn stickers + captions into the final MP4
│   ├── cleanupTempFiles.py       # wipe temp/audio, temp/frames, temp/gifs after render
│   └── utils.py                  # small shared helpers (duration formatting, etc.)
│
├── uploads/                      # incoming videos (created at runtime)
├── outputs/                      # final rendered MP4s + timeline.json/captions.json (created at runtime)
└── temp/                         # scratch space during processing (created at runtime)
    ├── audio/
    ├── frames/
    └── gifs/
```

---

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/` | Serves `app.html` |
| `POST` | `/upload` | Upload a video → returns `job_id` |
| `POST` | `/generate/{job_id}` | Start the pipeline for a job |
| `GET` | `/status/{job_id}` | Poll progress, step, and status |
| `GET` | `/download/{job_id}` | Download the finished MP4 |

### Status response shape

```json
{
  "status": "processing",
  "progress": 45,
  "step": "Analysing frame 3/8…",
  "report": null
}
```

Once `status` is `"done"`:

```json
{
  "status": "done",
  "progress": 100,
  "step": "Done",
  "report": {
    "gifs_added": 6,
    "duration": "3m 12s",
    "frames_analyzed": 18
  }
}
```

---

## Configuration

### Whisper model size

Edit `feature/getTranscript.py`:

```python
transcript = transcribe_audio(audio_path, model_name="base")
# Options: tiny, base, small, medium, large
# Larger = more accurate, slower
```

### Frame extraction method

Edit `feature/frameExtraction.py` call in `main.py`:

```python
frames = extract_frames(video_path, method="scene")   # scene-change detection
frames = extract_frames(video_path, method="interval", interval=10.0)  # every 10s
```

### Groq vision model

Edit `feature/analyzeScene.py`:

```python
model="llama-3.2-11b-vision-preview"
# Swap for any Groq-hosted vision model
```

---

## Output Files

| File | Description |
|------|-------------|
| `outputs/final_video.mp4` | The rendered video with GIF overlays |
| `outputs/timeline.json` | Timestamped record of every GIF placement |

### timeline.json example

```json
[
  {
    "start": 42,
    "end": 46,
    "gif": "temp/gifs/winner_abc123.gif",
    "position": "top-right",
    "scale": 0.35
  }
]
```

---

## Troubleshooting

**FFmpeg not found**
Install FFmpeg and ensure it's on your system `PATH`. [ffmpeg.org/download.html](https://ffmpeg.org/download.html)

**Whisper model download is slow**
This only happens once. The `base` model is ~140 MB. Use `tiny` if you need faster startup at the cost of accuracy.

**No GIFs appear in the output**
Check that `GIPHY_API_KEY` is set correctly. Also verify `GROQ_API_KEY` — if Groq Vision calls fail silently, no search terms are generated.

**Render fails with a filter_complex error**
Some GIFs have unusual color profiles. Try re-encoding the problematic GIF manually with `ffmpeg -i input.gif output.gif` and replacing it in `temp/gifs/`.

---

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Backend | FastAPI + Uvicorn |
| Frontend | Vanilla HTML / CSS / JS |
| Speech recognition | OpenAI Whisper (local) |
| AI scene analysis | Groq Vision (LLaMA 3.2) |
| GIF source | GIPHY API |
| Video processing | FFmpeg |
| Image handling | Pillow |

---

## License

MIT/




