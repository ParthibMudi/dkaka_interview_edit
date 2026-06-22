import json
import subprocess
from pathlib import Path


def extract_frames(
    video_path: str,
    output_dir: str = "temp/frames",
    method: str = "interval",
    interval: float = 5.0
) -> list[dict]:
    """
    Extract frames with accurate timestamps baked into the output filenames.

    method="interval" → one frame every `interval` seconds (default 5s)
    method="scene"    → scene-change detection, falls back to interval

    Returns list of {"path": str, "timestamp": float}
    """
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Get video duration first
    duration = _get_duration(video_path)

    if method == "scene":
        frames = _extract_scene_frames(video_path, out_dir, duration)
        if not frames:
            frames = _extract_interval_frames(video_path, out_dir, interval, duration)
    else:
        frames = _extract_interval_frames(video_path, out_dir, interval, duration)

    return frames


def _get_duration(video_path: str) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json",
         "-show_format", str(video_path)],
        capture_output=True, text=True
    )
    try:
        data = json.loads(result.stdout)
        return float(data["format"].get("duration", 0))
    except Exception:
        return 0.0


def _extract_interval_frames(
    video_path: str, out_dir: Path, interval: float, duration: float
) -> list[dict]:
    """
    Extract one frame every `interval` seconds.
    Timestamps are computed from frame index — reliable and simple.
    """
    cmd = [
        "ffmpeg", "-y",
        "-i", str(video_path),
        "-vf", f"fps=1/{interval}",
        "-q:v", "2",
        str(out_dir / "frame_%04d.jpg")
    ]
    subprocess.run(cmd, capture_output=True, text=True, check=True)

    frame_files = sorted(out_dir.glob("frame_*.jpg"))
    frames = []
    for i, f in enumerate(frame_files):
        # frame_%04d is 1-indexed; frame 1 = t=0, frame 2 = t=interval, etc.
        timestamp = i * interval
        # Cap at video duration
        if duration > 0 and timestamp > duration:
            break
        frames.append({"path": str(f), "timestamp": round(timestamp, 2)})

    return frames


def _extract_scene_frames(
    video_path: str, out_dir: Path, duration: float
) -> list[dict]:
    """
    Extract frames at scene changes using FFmpeg showinfo to capture pts_time.
    Parses stderr output to get exact timestamps.
    """
    cmd = [
        "ffmpeg", "-y",
        "-i", str(video_path),
        "-vf", "select=gt(scene\\,0.25),showinfo",
        "-vsync", "vfr",
        "-q:v", "2",
        str(out_dir / "frame_%04d.jpg")
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)

    # Parse timestamps from showinfo stderr output
    # Lines look like: [Parsed_showinfo_1 @ ...] n:0 pts:1234 pts_time:5.14 ...
    import re
    timestamps = []
    for line in result.stderr.splitlines():
        m = re.search(r"pts_time:([\d.]+)", line)
        if m:
            timestamps.append(float(m.group(1)))

    frame_files = sorted(out_dir.glob("frame_*.jpg"))
    if not frame_files or not timestamps:
        return []

    frames = []
    for i, f in enumerate(frame_files):
        ts = timestamps[i] if i < len(timestamps) else i * 5.0
        frames.append({"path": str(f), "timestamp": round(ts, 2)})

    return frames