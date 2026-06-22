from pathlib import Path
from PIL import Image


TARGET_WIDTH = 320
TARGET_HEIGHT = 180


def compress_frames(frames: list[dict]) -> list[dict]:
    """
    Resize each frame to 320×180 in-place and return updated frame list.
    The path stays the same; the file is overwritten with the smaller version.
    """
    compressed = []
    for frame in frames:
        path = Path(frame["path"])
        try:
            with Image.open(path) as img:
                img = img.convert("RGB")
                img = img.resize((TARGET_WIDTH, TARGET_HEIGHT), Image.LANCZOS)
                img.save(path, "JPEG", quality=75, optimize=True)
            compressed.append(frame)
        except Exception as e:
            print(f"[compressFrames] Skipping {path}: {e}")

    return compressed
