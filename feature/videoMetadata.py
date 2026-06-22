import subprocess
import json


def get_video_metadata(video_path: str) -> dict:
    """Extract duration, FPS, width, height from video."""
    cmd = [
        "ffprobe", "-v", "quiet",
        "-print_format", "json",
        "-show_streams", "-show_format",
        str(video_path)
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    data = json.loads(result.stdout)

    video_stream = next(
        (s for s in data.get("streams", []) if s["codec_type"] == "video"),
        None
    )

    if not video_stream:
        raise ValueError("No video stream found")

    # Parse FPS (can be a fraction like "30000/1001")
    fps_raw = video_stream.get("r_frame_rate", "30/1")
    num, den = fps_raw.split("/")
    fps = float(num) / float(den)

    duration = float(data["format"].get("duration", 0))
    width = int(video_stream.get("width", 1920))
    height = int(video_stream.get("height", 1080))

    return {
        "duration": duration,
        "fps": fps,
        "width": width,
        "height": height
    }
