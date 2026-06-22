import json
import os
import random
import requests


KLIPY_BASE_URL = "https://api.klipy.com/api/v1"
MAX_QUERY_WORDS = 4


def search_klipy_stickers(search_term: str, limit: int = 10) -> list[dict]:
    """
    Search KLIPY for transparent-background stickers.
    Returns list of {"title": str, "sticker_url": str, "sticker_id": str}.
    Never raises — logs the problem and returns [] so the pipeline keeps going
    and falls back to the next frame instead of crashing the whole job.
    """
    api_key = os.environ.get("KLIPY_API_KEY")
    if not api_key:
        print("[searchKlipy] ERROR: KLIPY_API_KEY environment variable not set")
        return []

    short_term = " ".join(search_term.split()[:MAX_QUERY_WORDS])
    url = f"{KLIPY_BASE_URL}/{api_key}/stickers/search"

    params = {
        "q": short_term,
        "customer_id": os.environ.get("KLIPY_CUSTOMER_ID", "autosticker-app"),
        "per_page": limit,
        "page": random.randint(1, 3),
        "locale": "en",
    }

    try:
        print(f"[searchKlipy] Searching '{short_term}'…")
        response = requests.get(url, params=params, timeout=10)

        if response.status_code != 200:
            print(f"[searchKlipy] HTTP {response.status_code} for '{short_term}'")
            print(f"[searchKlipy] Response body: {response.text[:500]}")
            return []

        data = response.json()

    except requests.exceptions.RequestException as e:
        print(f"[searchKlipy] Network error for '{short_term}': {e}")
        return []
    except json.JSONDecodeError as e:
        print(f"[searchKlipy] Invalid JSON response for '{short_term}': {e}")
        return []

    items = _extract_items(data)

    if not items:
        print(f"[searchKlipy] No items found for '{short_term}'. Raw response shape:")
        print(json.dumps(data, indent=2)[:1000])
        return []

    results = []
    for item in items:
        file_info = _extract_best_file(item)
        if file_info:
            results.append({
                "title": item.get("title", search_term),
                "sticker_url": file_info,
                "sticker_id": str(item.get("id", file_info)),
            })
        else:
            print(f"[searchKlipy] Could not extract URL from item: {json.dumps(item)[:300]}")

    print(f"[searchKlipy] '{short_term}' → {len(results)} usable result(s) out of {len(items)} items")
    return results


def _extract_items(data: dict) -> list:
    """
    Try every reasonable shape KLIPY's response might take.
    Logs which shape matched so you can confirm/adjust quickly.
    """
    if not isinstance(data, dict):
        return []

    # Shape: {"data": {"data": [...]}}
    if isinstance(data.get("data"), dict) and isinstance(data["data"].get("data"), list):
        return data["data"]["data"]

    # Shape: {"data": [...]}
    if isinstance(data.get("data"), list):
        return data["data"]

    # Shape: {"result": [...]}  or {"results": [...]}
    for key in ("result", "results", "items", "stickers"):
        if isinstance(data.get(key), list):
            return data[key]

    # Shape: top-level is already a list (unlikely but cheap to check)
    return []


def _extract_best_file(item: dict) -> str | None:
    """
    Try every reasonable nesting KLIPY might use for the actual media URL.
    """
    if not isinstance(item, dict):
        return None

    # Flat fields some APIs use directly
    for key in ("url", "media_url", "sticker_url", "gif_url"):
        if isinstance(item.get(key), str):
            return item[key]

    # Nested under "file" → format → size → url
    file_block = item.get("file", {})
    if isinstance(file_block, dict):
        for fmt in ("webp", "gif", "png", "mp4"):
            fmt_block = file_block.get(fmt, {})
            if isinstance(fmt_block, dict):
                for size in ("md", "sm", "hd", "original", "300", "500"):
                    size_block = fmt_block.get(size)
                    if isinstance(size_block, dict) and size_block.get("url"):
                        return size_block["url"]
                    if isinstance(size_block, str):
                        return size_block

    # Nested under "images" (GIPHY-style, in case KLIPY mirrors that shape)
    images_block = item.get("images", {})
    if isinstance(images_block, dict):
        for key in ("original", "downsized", "fixed_width"):
            sub = images_block.get(key, {})
            if isinstance(sub, dict) and sub.get("url"):
                return sub["url"]

    return None


def pick_unique_sticker(results: list[dict], used_ids: set) -> dict | None:
    """Pick a sticker not already used this session."""
    if not results:
        return None

    unused = [r for r in results if r["sticker_id"] not in used_ids]
    if unused:
        return random.choice(unused[:5])

    return random.choice(results)