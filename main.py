"""
AI Auto Sticker Video Editor — FastAPI Backend
"""
import asyncio
import json
import os
import uuid
from pathlib import Path

from dotenv import load_dotenv
load_dotenv()   # reads .env in the project root into os.environ — must run before any os.environ.get() below

from fastapi import FastAPI, File, HTTPException, UploadFile, Body
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from feature.videoMetadata import get_video_metadata
from feature.getAudio import extract_audio
from feature.getTranscript import transcribe_audio_with_words
from feature.getTranscriptSegment import get_transcript_segment
from feature.frameExtraction import extract_frames
from feature.compressFrames import compress_frames
from feature.analyzeScene import analyze_scene
from feature.searchGiphy import search_giphy, pick_unique_gif
from feature.searchKlipy import search_klipy_stickers, pick_unique_sticker
from feature.downloadGif import download_gif
from feature.generateTimeline import generate_timeline
from feature.generateCaptions import generate_captions
from feature.renderVideo import render_video
from feature.cleanupTempFiles import cleanup_temp_files
from feature.utils import format_duration

# Toggle caption burn-in default state (the editor can still override per-job).
CAPTIONS_ENABLED = os.environ.get("CAPTIONS_ENABLED", "1") == "1"

# Sticker source: "klipy" (transparent stickers, recommended) or "giphy" (GIFs)
STICKER_SOURCE = os.environ.get("STICKER_SOURCE", "klipy").lower()

# ─────────────────────────── directories ────────────────────────────────────

UPLOADS_DIR = Path("uploads")
OUTPUTS_DIR = Path("outputs")
TEMP_DIR = Path("temp")

for d in [UPLOADS_DIR, OUTPUTS_DIR, TEMP_DIR / "audio", TEMP_DIR / "frames", TEMP_DIR / "gifs"]:
    d.mkdir(parents=True, exist_ok=True)

# ─────────────────────────── app ────────────────────────────────────────────

app = FastAPI(title="AI Auto Sticker Video Editor")

# Serve the frontend
app.mount("/static", StaticFiles(directory="."), name="static")


# ─────────────────────────── helpers ────────────────────────────────────────

# In-memory job status store (replace with Redis/DB for production)
_jobs: dict[str, dict] = {}


def _update_job(job_id: str, **kwargs):
    _jobs.setdefault(job_id, {}).update(kwargs)


def _get_job_or_404(job_id: str) -> dict:
    job = _jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return job


def words_to_segments(words: list[dict], max_gap: float = 1.0) -> list[dict]:
    """
    Collapse word-level timestamps back into sentence-ish segments.
    A new segment starts whenever there's a gap > max_gap seconds between words.
    This lets us run Whisper only once (with word_timestamps=True) and still
    get the old segment-level shape that getTranscriptSegment expects.
    """
    if not words:
        return []

    segments = []
    current_words = [words[0]]

    for i in range(1, len(words)):
        gap = words[i]["start"] - words[i - 1]["end"]
        if gap > max_gap:
            segments.append({
                "start": current_words[0]["start"],
                "end": current_words[-1]["end"],
                "text": " ".join(w["word"] for w in current_words).strip(),
            })
            current_words = []
        current_words.append(words[i])

    if current_words:
        segments.append({
            "start": current_words[0]["start"],
            "end": current_words[-1]["end"],
            "text": " ".join(w["word"] for w in current_words).strip(),
        })

    return segments


def _next_local_id(prefix: str, existing: list[dict]) -> str:
    """Generate a short unique id for a new timeline/caption entry created in the editor."""
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


# ─────────────────────────── page routes ─────────────────────────────────────

@app.get("/")
async def serve_landing_page():
    return FileResponse("landing.html")


@app.get("/edit")
async def serve_frontend():
    return FileResponse("app.html")


@app.get("/interview")
async def serve_interview_studio():
    return FileResponse("interview.html")


@app.get("/editor")
async def serve_editor():
    return FileResponse("editor.html")


# ─────────────────────────── upload / analyze ────────────────────────────────

@app.post("/upload")
async def upload_video(file: UploadFile = File(...)):
    """Accept a video upload and return a job ID."""
    allowed = {".mp4", ".mov", ".webm"}
    suffix = Path(file.filename).suffix.lower()
    if suffix not in allowed:
        raise HTTPException(400, f"Unsupported format: {suffix}. Use {allowed}")

    job_id = uuid.uuid4().hex
    video_path = UPLOADS_DIR / f"{job_id}{suffix}"

    with open(video_path, "wb") as f:
        content = await file.read()
        f.write(content)

    _update_job(job_id,
                status="uploaded",
                video_path=str(video_path),
                video_suffix=suffix,
                progress=0,
                step="Uploaded")

    return {"job_id": job_id}


@app.post("/generate/{job_id}")
async def generate(job_id: str):
    """
    Kick off AI analysis for a previously uploaded video.
    This now stops after producing an editable timeline + captions —
    it does NOT render the final video. Call /render/{job_id} after
    the user has reviewed/edited in the Editor.
    """
    job = _get_job_or_404(job_id)
    if job.get("status") == "processing":
        raise HTTPException(409, "Job already running")

    _update_job(job_id, status="processing")
    asyncio.create_task(_run_analysis(job_id))

    return {"job_id": job_id, "status": "processing"}


@app.get("/status/{job_id}")
async def get_status(job_id: str):
    """Poll job status and progress."""
    return _get_job_or_404(job_id)


# ─────────────────────────── editor support ──────────────────────────────────

@app.get("/preview-video/{job_id}")
async def preview_video(job_id: str):
    """Stream the originally uploaded video so the editor can show a live preview."""
    job = _get_job_or_404(job_id)
    video_path = Path(job["video_path"])
    if not video_path.exists():
        raise HTTPException(404, "Source video missing")

    media_type = "video/webm" if video_path.suffix.lower() == ".webm" else "video/mp4"
    return FileResponse(str(video_path), media_type=media_type)


@app.get("/preview-music/{job_id}")
async def preview_music(job_id: str):
    """Stream the currently-attached background music file for editor preview playback."""
    job = _get_job_or_404(job_id)
    music_path = job.get("music_path")
    if not music_path:
        raise HTTPException(404, "No music attached to this job")

    music_file = Path(music_path)
    if not music_file.exists():
        raise HTTPException(404, "Music file missing on disk")

    media_types = {
        ".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4",
        ".aac": "audio/aac", ".ogg": "audio/ogg",
    }
    media_type = media_types.get(music_file.suffix.lower(), "audio/mpeg")
    return FileResponse(str(music_file), media_type=media_type)


@app.get("/timeline/{job_id}")
async def get_timeline(job_id: str):
    """
    Return the current editable state for a job: sticker timeline, captions,
    and video metadata (width/height/duration) so the editor can lay things out.
    """
    job = _get_job_or_404(job_id)
    if job.get("status") not in ("analyzed", "rendering", "done", "render_error"):
        raise HTTPException(409, f"Analysis not finished yet (status: {job.get('status')})")

    return {
        "job_id": job_id,
        "metadata": job.get("metadata"),
        "timeline": job.get("timeline", []),
        "captions": job.get("captions", []),
        "captions_enabled": job.get("captions_enabled", CAPTIONS_ENABLED),
        "video_filter": job.get("video_filter", "none"),
        "music_path": job.get("music_path"),
        "music_name": job.get("music_name"),
        "music_volume": job.get("music_volume", 0.5),
        "original_audio_volume": job.get("original_audio_volume", 1.0),
        "video_segments": job.get("video_segments", []),
    }


@app.post("/timeline/{job_id}")
async def save_timeline(job_id: str, payload: dict = Body(...)):
    """
    Save edits made in the Editor: sticker timeline (position/size/timing/
    removal), captions (text/timing/position), color filter, and music
    selection. Called continuously as the user edits, and once more right
    before /render is triggered.
    """
    job = _get_job_or_404(job_id)

    update = {}
    if payload.get("timeline") is not None:
        update["timeline"] = payload["timeline"]
    if payload.get("captions") is not None:
        update["captions"] = payload["captions"]
    if payload.get("captions_enabled") is not None:
        update["captions_enabled"] = bool(payload["captions_enabled"])
    if payload.get("video_filter") is not None:
        update["video_filter"] = payload["video_filter"]
    if payload.get("music_path") is not None:
        update["music_path"] = payload["music_path"]
    if payload.get("music_name") is not None:
        update["music_name"] = payload["music_name"]
    if payload.get("music_volume") is not None:
        update["music_volume"] = float(payload["music_volume"])
    if payload.get("original_audio_volume") is not None:
        update["original_audio_volume"] = float(payload["original_audio_volume"])
    if payload.get("video_segments") is not None:
        update["video_segments"] = payload["video_segments"]

    _update_job(job_id, **update)
    return {"ok": True}


@app.post("/search-stickers")
async def search_stickers_endpoint(payload: dict = Body(...)):
    """
    Live sticker search for the Editor's 'add a sticker' panel.
    Lets the user search beyond what the AI originally picked.
    Body: {"query": str, "source": "klipy"|"giphy" (optional, defaults to STICKER_SOURCE)}
    """
    query = (payload.get("query") or "").strip()
    if not query:
        raise HTTPException(400, "query is required")

    source = (payload.get("source") or STICKER_SOURCE).lower()

    try:
        if source == "klipy":
            results = await asyncio.to_thread(search_klipy_stickers, query, 12)
            normalized = [
                {"id": r["sticker_id"], "url": r["sticker_url"], "title": r["title"]}
                for r in results
            ]
        else:
            results = await asyncio.to_thread(search_giphy, query, 12)
            normalized = [
                {"id": r["gif_id"], "url": r["gif_url"], "title": r["title"]}
                for r in results
            ]
    except Exception as e:
        raise HTTPException(502, f"Sticker search failed: {e}")

    return {"source": source, "results": normalized}


@app.post("/download-sticker")
async def download_sticker_endpoint(payload: dict = Body(...)):
    """
    Download a sticker the user picked from /search-stickers results, so it
    has a local file path the renderer can use. Returns that local path.
    Body: {"url": str}
    """
    url = (payload.get("url") or "").strip()
    if not url:
        raise HTTPException(400, "url is required")

    try:
        local_path = await asyncio.to_thread(download_gif, url, str(TEMP_DIR / "gifs"))
    except Exception as e:
        raise HTTPException(502, f"Download failed: {e}")

    return {"local_path": local_path}


# ─────────────────────────── render / download ───────────────────────────────

@app.post("/render/{job_id}")
async def render(job_id: str, payload: dict = Body(default=None)):
    """
    Render the FINAL video using whatever timeline/captions/filter/music are
    currently saved for this job (or passed directly in the request body,
    which also saves them first). This is the step the Editor's "Export"
    button calls.
    """
    job = _get_job_or_404(job_id)
    if job.get("status") == "rendering":
        raise HTTPException(409, "Render already in progress")

    if payload:
        if payload.get("timeline") is not None:
            _update_job(job_id, timeline=payload["timeline"])
        if payload.get("captions") is not None:
            _update_job(job_id, captions=payload["captions"])
        if payload.get("captions_enabled") is not None:
            _update_job(job_id, captions_enabled=bool(payload["captions_enabled"]))
        if payload.get("video_filter") is not None:
            _update_job(job_id, video_filter=payload["video_filter"])
        if payload.get("music_path") is not None:
            _update_job(job_id, music_path=payload["music_path"])
        if payload.get("music_name") is not None:
            _update_job(job_id, music_name=payload["music_name"])
        if payload.get("music_volume") is not None:
            _update_job(job_id, music_volume=float(payload["music_volume"]))
        if payload.get("original_audio_volume") is not None:
            _update_job(job_id, original_audio_volume=float(payload["original_audio_volume"]))
        if payload.get("video_segments") is not None:
            _update_job(job_id, video_segments=payload["video_segments"])

    _update_job(job_id, status="rendering", progress=0, step="Starting render…")
    asyncio.create_task(_run_render(job_id))

    return {"job_id": job_id, "status": "rendering"}


@app.post("/upload-music")
async def upload_music(file: UploadFile = File(...)):
    """
    Accept a background-music audio file upload for the Editor's Music tab.
    Returns a local path the editor can then attach to a job via /render.
    """
    allowed = {".mp3", ".wav", ".m4a", ".aac", ".ogg"}
    suffix = Path(file.filename).suffix.lower()
    if suffix not in allowed:
        raise HTTPException(400, f"Unsupported audio format: {suffix}. Use {allowed}")

    music_dir = TEMP_DIR / "music"
    music_dir.mkdir(parents=True, exist_ok=True)

    safe_name = f"{uuid.uuid4().hex}{suffix}"
    dest_path = music_dir / safe_name

    with open(dest_path, "wb") as f:
        content = await file.read()
        f.write(content)

    return {"music_path": str(dest_path), "filename": file.filename}


@app.get("/download/{job_id}")
async def download_video(job_id: str):
    """Download the final rendered video."""
    job = _get_job_or_404(job_id)
    if job.get("status") != "done":
        raise HTTPException(404, "Video not ready")

    output_path = Path(job["output_video"])
    if not output_path.exists():
        raise HTTPException(404, "Output file missing")

    return FileResponse(
        str(output_path),
        media_type="video/mp4",
        filename="sticker_video.mp4"
    )


# ─────────────────────────── phase A: analysis pipeline ──────────────────────

async def _run_analysis(job_id: str):
    """
    Run metadata/audio/transcript/frame/scene-analysis steps and produce an
    editable timeline + captions. Stops BEFORE rendering — the result is
    handed to the Editor for manual review.
    """
    job = _jobs[job_id]
    video_path = job["video_path"]

    def progress(pct: int, step: str):
        _update_job(job_id, progress=pct, step=step)

    try:
        # 1 · Metadata
        progress(5, "Reading video metadata…")
        metadata = await asyncio.to_thread(get_video_metadata, video_path)
        _update_job(job_id, metadata=metadata)

        # 2 · Audio
        progress(10, "Extracting audio…")
        audio_path = await asyncio.to_thread(
            extract_audio, video_path, str(TEMP_DIR / "audio")
        )

        # 3 · Transcript — word-level timestamps (needed for captions),
        # then collapsed into segments for scene/transcript matching.
        progress(20, "Transcribing speech (Whisper)…")
        words = await asyncio.to_thread(transcribe_audio_with_words, audio_path)
        transcript = words_to_segments(words)
        _update_job(job_id, words=words)  # kept so captions can be regenerated later if needed

        # 4 · Frames
        progress(30, "Extracting frames…")
        frames = await asyncio.to_thread(
            extract_frames, video_path, str(TEMP_DIR / "frames"), "interval", 5.0
        )

        # 5 · Compress
        progress(38, "Compressing frames…")
        frames = await asyncio.to_thread(compress_frames, frames)

        # 6-8 · Analyse each frame → sticker source
        total_frames = len(frames)
        scene_results = []
        used_search_terms: list[str] = []
        used_gif_ids: set[str] = set()
        term_use_count: dict[str, int] = {}

        for i, frame in enumerate(frames):
            pct = 40 + int(i / max(total_frames, 1) * 35)
            progress(pct, f"Analysing frame {i+1}/{total_frames}…")

            transcript_text = get_transcript_segment(frame["timestamp"], transcript)
            suggestion = await asyncio.to_thread(
                analyze_scene, frame, transcript_text, used_search_terms, i
            )

            if not suggestion:
                print(f"[pipeline] Frame {i} ({frame['timestamp']}s): no suggestion from analyze_scene — skipping")
                continue

            search_term = suggestion["search_term"]

            term_key = search_term.split()[0].lower()
            if term_use_count.get(term_key, 0) >= 2:
                used_search_terms.append(search_term)
                suggestion = await asyncio.to_thread(
                    analyze_scene, frame, transcript_text, used_search_terms, i
                )
                if not suggestion:
                    print(f"[pipeline] Frame {i}: retry suggestion failed — skipping")
                    continue
                search_term = suggestion["search_term"]
                term_key = search_term.split()[0].lower()

            try:
                if STICKER_SOURCE == "klipy":
                    results = await asyncio.to_thread(search_klipy_stickers, search_term, 10)
                    best = pick_unique_sticker(results, used_gif_ids)
                    media_url = best["sticker_url"] if best else None
                    media_id = best["sticker_id"] if best else None
                    media_title = best["title"] if best else None
                else:
                    results = await asyncio.to_thread(search_giphy, search_term, 10)
                    best = pick_unique_gif(results, used_gif_ids)
                    media_url = best["gif_url"] if best else None
                    media_id = best["gif_id"] if best else None
                    media_title = best["title"] if best else None
            except Exception as e:
                print(f"[pipeline] Frame {i}: sticker search ({STICKER_SOURCE}) raised: {e}")
                continue

            if not best:
                print(f"[pipeline] Frame {i}: no sticker found for '{search_term}' via {STICKER_SOURCE} — skipping")
                continue

            used_gif_ids.add(media_id)
            used_search_terms.append(search_term)
            term_use_count[term_key] = term_use_count.get(term_key, 0) + 1

            try:
                local_gif = await asyncio.to_thread(
                    download_gif, media_url, str(TEMP_DIR / "gifs")
                )
            except Exception as e:
                print(f"[pipeline] Frame {i}: download failed for {media_url}: {e}")
                continue

            suggestion["local_gif"] = local_gif
            suggestion["gif_title"] = media_title
            scene_results.append(suggestion)
            print(f"[pipeline] Frame {i} ({frame['timestamp']}s): ADDED sticker '{search_term}' ({media_title})")

        print(f"[pipeline] Scene analysis complete: {len(scene_results)}/{total_frames} frames got a sticker")

        # 9 · Timeline
        progress(80, "Generating timeline…")
        timeline = await asyncio.to_thread(
            generate_timeline, scene_results, str(OUTPUTS_DIR)
        )

        # Give every timeline entry a stable id so the editor can reference/edit/delete it
        for entry in timeline:
            entry.setdefault("id", _next_local_id("stk", timeline))

        # 9b · Captions
        captions = []
        if CAPTIONS_ENABLED:
            progress(88, "Placing captions…")
            captions = await asyncio.to_thread(
                generate_captions, words, timeline, metadata, str(OUTPUTS_DIR)
            )
            for entry in captions:
                entry.setdefault("id", _next_local_id("cap", captions))

        _update_job(job_id,
                    status="analyzed",
                    progress=100,
                    step="Ready for editing",
                    timeline=timeline,
                    captions=captions,
                    captions_enabled=CAPTIONS_ENABLED,
                    frames_analyzed=total_frames)

    except Exception as exc:
        import traceback
        _update_job(job_id,
                    status="error",
                    step=f"Error: {exc}",
                    error=traceback.format_exc())


# ─────────────────────────── phase B: render pipeline ────────────────────────

async def _run_render(job_id: str):
    """
    Render the final video using the (possibly user-edited) timeline,
    captions, color filter, background music, and video cuts currently
    stored on the job. Runs after the Editor's Export.
    """
    job = _jobs[job_id]
    video_path = job["video_path"]
    metadata = job["metadata"]
    timeline = job.get("timeline", [])
    captions = job.get("captions", []) if job.get("captions_enabled", True) else []
    video_filter = job.get("video_filter")
    music_path = job.get("music_path")
    music_volume = job.get("music_volume", 0.5)
    original_audio_volume = job.get("original_audio_volume", 1.0)
    video_segments = job.get("video_segments", [])

    def progress(pct: int, step: str):
        _update_job(job_id, progress=pct, step=step)

    try:
        progress(10, "Preparing render…")

        output_video = str(OUTPUTS_DIR / f"{job_id}_final.mp4")
        progress(30, "Rendering video…")
        await asyncio.to_thread(
            render_video, video_path, timeline, metadata, output_video, captions,
            video_filter, music_path, music_volume, original_audio_volume, video_segments
        )

        progress(90, "Cleaning up…")
        await asyncio.to_thread(cleanup_temp_files)

        report = {
            "gifs_added": len(timeline),
            "captions_added": len(captions),
            "filter_applied": video_filter or "none",
            "music_added": bool(music_path),
            "duration": format_duration(metadata["duration"]),
            "frames_analyzed": job.get("frames_analyzed", 0),
        }

        _update_job(job_id,
                    status="done",
                    progress=100,
                    step="Done",
                    output_video=output_video,
                    report=report)

    except Exception as exc:
        import traceback
        _update_job(job_id,
                    status="render_error",
                    step=f"Render error: {exc}",
                    error=traceback.format_exc())