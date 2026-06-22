import uuid
from pathlib import Path


def unique_filename(original_name: str, directory: str) -> str:
    """Generate a unique filename within a directory."""
    stem = Path(original_name).stem
    suffix = Path(original_name).suffix
    uid = uuid.uuid4().hex[:8]
    return str(Path(directory) / f"{stem}_{uid}{suffix}")


def format_duration(seconds: float) -> str:
    """Format seconds as mm:ss string."""
    minutes = int(seconds // 60)
    secs = int(seconds % 60)
    return f"{minutes}m {secs:02d}s"


def clamp(value: float, min_val: float, max_val: float) -> float:
    return max(min_val, min(max_val, value))
