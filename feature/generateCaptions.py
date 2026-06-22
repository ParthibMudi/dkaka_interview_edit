"""
Generate timed caption chunks for the whole video, and pick the best
on-screen position for each chunk so captions never collide with an
active sticker.
"""
import json
from pathlib import Path


MAX_WORDS_PER_CHUNK = 6
MAX_CHUNK_DURATION = 3.0   # seconds — long pauses force a chunk break

# Caption placement zones — kept distinct from POSITION_MAP's sticker
# positions in renderVideo.py, but using the same names so overlap-checking
# is a simple set comparison.
CAPTION_ZONES = ["bottom-center", "top-center", "left-center", "right-center"]


def generate_captions(
    words: list[dict],
    sticker_timeline: list[dict],
    video_metadata: dict,
    output_dir: str = "outputs",
) -> list[dict]:
    """
    Build caption chunks from word-level transcript timing, then assign
    each chunk a screen position that avoids whatever sticker (if any)
    is on screen during that chunk's time window.

    Returns list of:
        {"start": float, "end": float, "text": str, "position": str}

    Also saves outputs/captions.json for inspection/debugging.
    """
    chunks = _chunk_words(words)

    captions = []
    for chunk in chunks:
        position = _pick_caption_position(chunk["start"], chunk["end"], sticker_timeline)
        captions.append({
            "start": chunk["start"],
            "end": chunk["end"],
            "text": chunk["text"],
            "position": position,
        })

    Path(output_dir).mkdir(parents=True, exist_ok=True)
    out_path = Path(output_dir) / "captions.json"
    with open(out_path, "w") as f:
        json.dump(captions, f, indent=2)

    print(f"[generateCaptions] {len(captions)} caption chunk(s) generated")
    for c in captions[:5]:
        print(f"  {c['start']}s–{c['end']}s [{c['position']}] \"{c['text']}\"")
    if len(captions) > 5:
        print(f"  … and {len(captions) - 5} more")

    return captions


def _chunk_words(words: list[dict]) -> list[dict]:
    """
    Group words into caption-sized chunks: up to MAX_WORDS_PER_CHUNK words,
    or until MAX_CHUNK_DURATION is exceeded, or a natural pause (>0.6s gap)
    suggests a sentence/breath break.

    Tiny trailing fragments (1-2 words) get merged into the previous chunk
    when there's no real pause forcing the split, so captions don't flash
    a lone word on screen for a fraction of a second.
    """
    if not words:
        return []

    raw_chunks = []
    current = []
    chunk_start = words[0]["start"]

    for i, w in enumerate(words):
        current.append(w)
        duration_so_far = w["end"] - chunk_start
        next_gap = (words[i + 1]["start"] - w["end"]) if i + 1 < len(words) else 0

        hit_word_limit = len(current) >= MAX_WORDS_PER_CHUNK
        hit_duration_limit = duration_so_far >= MAX_CHUNK_DURATION
        natural_pause = next_gap >= 0.6

        if hit_word_limit or hit_duration_limit or natural_pause or i == len(words) - 1:
            raw_chunks.append({
                "words": current,
                "is_pause_break": natural_pause or i == len(words) - 1,
            })
            current = []
            if i + 1 < len(words):
                chunk_start = words[i + 1]["start"]

    # Merge tiny non-pause-forced trailing fragments into the previous chunk
    merged = []
    for chunk in raw_chunks:
        if (
            merged
            and len(chunk["words"]) <= 2
            and not merged[-1]["is_pause_break"]
        ):
            merged[-1]["words"].extend(chunk["words"])
            merged[-1]["is_pause_break"] = chunk["is_pause_break"]
        else:
            merged.append(chunk)

    return [
        {
            "start": round(c["words"][0]["start"], 2),
            "end": round(c["words"][-1]["end"], 2),
            "text": " ".join(w["word"] for w in c["words"]).strip(),
        }
        for c in merged
        if c["words"]
    ]


def _pick_caption_position(start: float, end: float, sticker_timeline: list[dict]) -> str:
    """
    Default to bottom-center (standard caption position, most readable).
    If a sticker occupies the bottom area during this time window, shift
    the caption to whichever zone is free: top-center, then left/right.
    """
    occupied_zones = _occupied_zones_at(start, end, sticker_timeline)

    # Bottom-center is preferred unless a bottom-positioned sticker overlaps
    bottom_taken = any(z.startswith("bottom") for z in occupied_zones)
    top_taken = any(z.startswith("top") for z in occupied_zones)

    if not bottom_taken:
        return "bottom-center"
    if not top_taken:
        return "top-center"

    # Both top and bottom are busy — fall back to a side position.
    # Prefer left unless something is explicitly on the left.
    left_taken = any("left" in z for z in occupied_zones)
    return "right-center" if left_taken else "left-center"


def _occupied_zones_at(start: float, end: float, sticker_timeline: list[dict]) -> set:
    """Return the set of sticker positions active at any point during [start, end]."""
    zones = set()
    for entry in sticker_timeline:
        if entry["start"] < end and entry["end"] > start:
            zones.add(entry["position"])
    return zones
