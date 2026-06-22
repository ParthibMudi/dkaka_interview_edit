import subprocess
from pathlib import Path


def extract_audio(video_path: str, output_dir: str = "temp/audio") -> str:
    """Extract audio from video as WAV using FFmpeg."""
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    output_path = str(Path(output_dir) / "audio.wav")

    cmd = [
        "ffmpeg", "-y",
        "-i", str(video_path),
        "-vn",                  # no video
        "-acodec", "pcm_s16le", # uncompressed WAV
        "-ar", "16000",         # 16kHz — Whisper prefers this
        "-ac", "1",             # mono
        output_path
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"FFmpeg audio extraction failed:\n{result.stderr}")

    return output_path
