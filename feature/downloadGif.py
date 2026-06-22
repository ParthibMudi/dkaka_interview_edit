import hashlib
from pathlib import Path

import requests


def download_gif(media_url: str, output_dir: str = "temp/gifs", filename: str | None = None) -> str:
    """
    Download a GIF or sticker (webp/png/gif) from a URL.
    Filename is derived from a hash of the URL so every unique asset gets its own file.
    Returns the local file path.
    """
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if not filename:
        url_hash = hashlib.md5(media_url.encode()).hexdigest()[:12]
        # Preserve real extension (gif/webp/png) so downstream tools know the format
        ext = _guess_extension(media_url)
        filename = f"gif_{url_hash}{ext}"

    output_path = out_dir / filename

    if output_path.exists():
        return str(output_path)

    response = requests.get(media_url, stream=True, timeout=30)
    response.raise_for_status()

    with open(output_path, "wb") as f:
        for chunk in response.iter_content(chunk_size=8192):
            f.write(chunk)

    print(f"[downloadGif] Saved → {output_path.name}")
    return str(output_path)


def _guess_extension(url: str) -> str:
    lower = url.split("?")[0].lower()
    if lower.endswith(".webp"):
        return ".webp"
    if lower.endswith(".png"):
        return ".png"
    return ".gif"