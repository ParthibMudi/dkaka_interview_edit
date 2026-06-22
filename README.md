# AutoSticker

AI-assisted video editor for adding reaction stickers, captions, filters, music, and trims to short videos.

AutoSticker is a FastAPI web app with a browser-based workflow:

1. Record an interview or upload an existing video.
2. Analyze the video with Whisper, frame extraction, and Groq vision.
3. Generate an editable sticker timeline and caption track.
4. Review and adjust everything in the editor.
5. Render and download the final MP4 with FFmpeg.

## Features

- Video upload for `.mp4`, `.mov`, and `.webm`
- Optional in-browser interview recorder at `/interview`
- Local Whisper transcription with word-level timestamps
- Frame extraction and compression before AI analysis
- Groq vision placement suggestions for sticker timing, position, scale, and duration
- Sticker search through KLIPY or GIPHY
- Editable sticker timeline with add, delete, move, resize, and timing controls
- Auto-generated captions with editable text, timing, position, and style
- Video trim/split controls before export
- Color filter presets
- Background music upload with music/original-audio volume controls
- Final MP4 rendering through FFmpeg

## Tech Stack

| Layer | Technology |
| --- | --- |
| Backend | FastAPI, Uvicorn |
| Frontend | Vanilla HTML, CSS, JavaScript |
| Speech recognition | OpenAI Whisper, running locally |
| Scene analysis | Groq vision model |
| Stickers | KLIPY or GIPHY |
| Video/audio processing | FFmpeg |
| Image handling | Pillow |

## Requirements

- Python 3.10+
- FFmpeg and FFprobe installed and available on `PATH`
- A Groq API key
- A KLIPY API key or a GIPHY API key, depending on `STICKER_SOURCE`

## Setup

Install Python dependencies:

```bash
pip install -r requirements.txt
```

Create a local environment file:

```bash
copy .env.example .env
```

Fill in `.env`:

```env
GROQ_API_KEY=your_groq_api_key
GIPHY_API_KEY=your_giphy_api_key
KLIPY_API_KEY=your_klipy_api_key
KLIPY_CUSTOMER_ID=autosticker-app

STICKER_SOURCE=klipy
CAPTIONS_ENABLED=1
```

`STICKER_SOURCE` can be `klipy` or `giphy`. The backend default is `klipy`, while `.env.example` currently shows `giphy`; set it explicitly to match the sticker provider you want to use.

Start the app:

```bash
uvicorn main:app --reload
```

Open:

```text
http://localhost:8000
```

Whisper downloads its selected model the first time it runs.

## App Pages

| Route | Page |
| --- | --- |
| `/` | Landing page |
| `/interview` | Browser interview recorder |
| `/edit` | Video upload and analysis progress page |
| `/editor?job_id=...` | Timeline editor for analyzed videos |

## Workflow

### Upload and analyze

Use `/edit` to upload a video, or `/interview` to record one in the browser. The frontend uploads the file to `/upload`, then starts analysis with `/generate/{job_id}`.

The analysis stage:

1. Reads video metadata.
2. Extracts audio.
3. Transcribes speech with Whisper.
4. Extracts frames every 5 seconds.
5. Compresses frames for faster AI calls.
6. Asks Groq for placement metadata.
7. Searches KLIPY or GIPHY for matching stickers.
8. Downloads selected sticker files.
9. Builds an editable sticker timeline.
10. Generates caption blocks from word timestamps.

Analysis stops before rendering. When status becomes `analyzed`, the app opens the editor.

### Edit

The editor loads job state from `/timeline/{job_id}` and lets you adjust:

- Stickers
- Captions
- Video segments
- Filter preset
- Background music
- Music and original-audio volumes

Edits are saved to `/timeline/{job_id}`.

### Render and download

When you export, the editor calls `/render/{job_id}`. The backend renders the current timeline, captions, filter, music, and cuts into `outputs/{job_id}_final.mp4`.

After rendering finishes, download the result from `/download/{job_id}`.

## API Endpoints

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/` | Serve the landing page |
| `GET` | `/edit` | Serve upload/analyze UI |
| `GET` | `/interview` | Serve interview recorder |
| `GET` | `/editor` | Serve the manual editor |
| `POST` | `/upload` | Upload a video and create a job |
| `POST` | `/generate/{job_id}` | Start AI analysis for an uploaded video |
| `GET` | `/status/{job_id}` | Poll job status, progress, and report data |
| `GET` | `/preview-video/{job_id}` | Stream the source video into the editor |
| `GET` | `/preview-music/{job_id}` | Stream attached background music into the editor |
| `GET` | `/timeline/{job_id}` | Fetch editable timeline, captions, metadata, filter, music, and cuts |
| `POST` | `/timeline/{job_id}` | Save editor changes |
| `POST` | `/search-stickers` | Search KLIPY or GIPHY from the editor |
| `POST` | `/download-sticker` | Download a selected sticker to local temp storage |
| `POST` | `/upload-music` | Upload background music for a job |
| `POST` | `/render/{job_id}` | Render the final edited MP4 |
| `GET` | `/download/{job_id}` | Download the rendered MP4 |

## Job Statuses

Common job statuses:

| Status | Meaning |
| --- | --- |
| `uploaded` | Video was uploaded and is waiting for analysis |
| `processing` | AI analysis is running |
| `analyzed` | Timeline and captions are ready for the editor |
| `error` | Analysis failed |
| `rendering` | Final MP4 render is running |
| `render_error` | Render failed |
| `done` | Final MP4 is ready |

Example status response:

```json
{
  "status": "processing",
  "progress": 40,
  "step": "Analysing frame 1/8..."
}
```

Example completed render report:

```json
{
  "status": "done",
  "progress": 100,
  "step": "Done",
  "report": {
    "gifs_added": 6,
    "captions_added": 14,
    "filter_applied": "warm",
    "music_added": true,
    "duration": "1m 24s",
    "frames_analyzed": 18
  }
}
```

## Project Structure

```text
.
|-- main.py                    # FastAPI app, routes, job state, analysis/render tasks
|-- landing.html               # Landing page
|-- interview.html             # Browser-based interview recorder
|-- app.html                   # Upload and analysis progress UI
|-- editor.html                # Editor shell
|-- editor.js                  # Editor behavior and API calls
|-- requirements.txt           # Python dependencies
|-- .env.example               # Environment variable template
|-- feature/
|   |-- analyzeScene.py        # Groq placement analysis and sticker search-term selection
|   |-- cleanupTempFiles.py    # Cleanup helper for temp assets
|   |-- compressFrames.py      # Resize extracted frames before AI analysis
|   |-- downloadGif.py         # Download and cache sticker media
|   |-- frameExtraction.py     # FFmpeg frame extraction
|   |-- generateCaptions.py    # Caption block generation and placement
|   |-- generateTimeline.py    # Sticker timeline generation
|   |-- getAudio.py            # Audio extraction
|   |-- getTranscript.py       # Whisper transcription
|   |-- getTranscriptSegment.py # Transcript lookup near a timestamp
|   |-- renderVideo.py         # FFmpeg final render logic
|   |-- searchGiphy.py         # GIPHY sticker search
|   |-- searchKlipy.py         # KLIPY sticker search
|   |-- utils.py               # Shared helpers
|   `-- videoMetadata.py       # FFprobe metadata extraction
|-- uploads/                   # Uploaded videos, created at runtime
|-- outputs/                   # Rendered videos and generated JSON, created at runtime
`-- temp/                      # Scratch audio, frames, stickers, and music
```

## Output Files

Runtime output is written under `outputs/` and `temp/`.

Important generated files include:

| File | Description |
| --- | --- |
| `outputs/{job_id}_final.mp4` | Final rendered video |
| `outputs/timeline.json` | Generated sticker timeline |
| `outputs/captions.json` | Generated captions |
| `temp/audio/` | Extracted audio |
| `temp/frames/` | Extracted and compressed frames |
| `temp/gifs/` | Downloaded sticker media |
| `temp/music/` | Uploaded background music |

## Configuration

### Captions

Set captions on or off globally:

```env
CAPTIONS_ENABLED=1
```

Use `0` to disable automatic caption generation.

### Sticker source

Choose a provider:

```env
STICKER_SOURCE=klipy
```

or:

```env
STICKER_SOURCE=giphy
```

For `klipy`, set `KLIPY_API_KEY`. For `giphy`, set `GIPHY_API_KEY`.

### Whisper model

The transcription functions default to Whisper `base`. To change it, update calls in `feature/getTranscript.py` or pass another `model_name` where the transcription function is called.

Common model names:

```text
tiny, base, small, medium, large
```

Larger models are usually more accurate and slower.

### Groq model

The current vision model is configured in `feature/analyzeScene.py`:

```python
model="meta-llama/llama-4-scout-17b-16e-instruct"
```

## Troubleshooting

### FFmpeg or FFprobe not found

Install FFmpeg and ensure both `ffmpeg` and `ffprobe` are available on your `PATH`.

### Groq analysis fails

Check that `GROQ_API_KEY` is set in `.env`. The app loads `.env` automatically on startup through `python-dotenv`.

### No stickers appear

Check `STICKER_SOURCE` and the matching API key:

- `STICKER_SOURCE=klipy` requires `KLIPY_API_KEY`
- `STICKER_SOURCE=giphy` requires `GIPHY_API_KEY`

If a provider returns no usable results, the pipeline skips that frame and continues.

### Whisper is slow on first run

The model is downloaded on first use. After that, startup is faster. Use a smaller model such as `tiny` if you need quicker transcription.

### Render fails

The most common causes are invalid sticker media, missing FFmpeg, unavailable font paths, or a missing uploaded music file. Check the server logs for the FFmpeg command and error output.

## Notes

- Job state is stored in memory. Restarting the server clears active jobs.
- This project is structured for local development, not production deployment.
- Uploaded media and generated files can become large; clean `uploads/`, `outputs/`, and `temp/` as needed.
