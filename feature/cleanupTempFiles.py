import shutil
from pathlib import Path


TEMP_DIRS = [
    "temp/audio",
    "temp/frames",
    "temp/gifs",
]


def cleanup_temp_files(base_dir: str = "."):
    """Remove all temporary processing directories."""
    for subdir in TEMP_DIRS:
        full_path = Path(base_dir) / subdir
        if full_path.exists():
            shutil.rmtree(full_path)
            print(f"[cleanup] Removed {full_path}")

    # Recreate empty dirs for next run
    for subdir in TEMP_DIRS:
        (Path(base_dir) / subdir).mkdir(parents=True, exist_ok=True)
