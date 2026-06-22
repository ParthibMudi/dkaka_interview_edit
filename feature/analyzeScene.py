import base64
import json
import os
import re
import random
from pathlib import Path

from groq import Groq


_client: Groq | None = None


def _get_client() -> Groq:
    global _client
    if _client is None:
        api_key = os.environ.get("GROQ_API_KEY")
        if not api_key:
            raise EnvironmentError("GROQ_API_KEY environment variable not set")
        _client = Groq(api_key=api_key)
    return _client


# ── Curated GIF pool ─────────────────────────────────────────────────────────
# 60 distinct categories across reactions, characters, animals, effects, memes.
# The pipeline cycles through these by frame index so every sticker is different.
# Grouped by type so we can also pick by emotion when the AI tells us the mood.

GIF_POOL = {
    "celebration": [
        "confetti explosion",
        "fireworks celebration",
        "trophy winner",
        "party popper",
        "victory dance",
        "champagne pop",
    ],
    "reaction": [
        "mind blown",
        "shocked gasp",
        "facepalm",
        "eyes wide open",
        "jaw drop",
        "double take",
        "slow clap",
        "not bad meme",
    ],
    "character": [
        "spongebob dancing",
        "pikachu surprised",
        "kermit sipping tea",
        "shrek smirk",
        "minion excited",
        "mr bean thumbs up",
        "patrick star confused",
        "tom and jerry chase",
        "bugs bunny laughing",
        "gollum precious",
    ],
    "meme": [
        "drake approve",
        "doge wow",
        "this is fine",
        "john travolta confused",
        "distracted boyfriend",
        "surprised pikachu",
        "nyan cat",
        "trollface",
        "stonks",
        "galaxy brain",
    ],
    "animal": [
        "cat keyboard typing",
        "dog nodding yes",
        "surprised cat",
        "penguin waddling",
        "bear wave hello",
        "baby seal clapping",
        "sloth slow motion",
        "panda eating bamboo",
    ],
    "effect": [
        "fire flames effect",
        "laser eyes effect",
        "anime sparkles",
        "rainbow effect",
        "explosion effect",
        "glitter stars",
        "lightning bolt",
        "matrix falling code",
    ],
    "emotion": [
        "happy jumping",
        "crying laughing",
        "angry steaming",
        "nervous sweating",
        "blushing embarrassed",
        "thinking hard",
        "eye roll sassy",
        "wink flirty",
    ],
    "funny": [
        "banana slip fall",
        "fails compilation",
        "run away panic",
        "deal with it sunglasses",
        "table flip rage",
        "evil laugh",
        "air guitar",
        "moonwalk dance",
    ],
}

# Flat ordered list — frame 0 gets index 0, frame 1 gets index 1, etc.
# Shuffled once at import time so each run has a different order.
_ALL_TERMS = [term for terms in GIF_POOL.values() for term in terms]
random.shuffle(_ALL_TERMS)

POSITIONS = [
    "top-right", "top-left", "bottom-right", "bottom-left",
    "top-center", "bottom-center",
]

SYSTEM_PROMPT = """You are a video editor AI. Given a video frame and speech, return placement metadata for a GIF sticker.

Respond ONLY with raw JSON (no markdown):
{
  "emotion": "<celebration|reaction|character|meme|animal|effect|emotion|funny>",
  "position": "<top-left|top-center|top-right|bottom-left|bottom-center|bottom-right>",
  "scale": <0.20-0.38>,
  "duration": <2-5>
}

Pick the position that avoids covering the main subject.
Pick scale 0.20-0.28 for busy frames, 0.30-0.38 for simple frames.
emotion must be one of the 8 categories listed above."""


def analyze_scene(
    frame: dict,
    transcript_text: str,
    used_terms: list[str] | None = None,
    frame_index: int = 0,
) -> dict | None:
    """
    Returns a GIF suggestion for this frame.
    search_term comes from the curated pool (guaranteed variety).
    Groq only decides: emotion category, position, scale, duration.
    """
    if used_terms is None:
        used_terms = []

    timestamp = frame["timestamp"]
    frame_path = Path(frame["path"])

    # ── Pick search term from pool ───────────────────────────────────────────
    # Rotate through _ALL_TERMS by frame index; skip any already used
    search_term = _pick_term(frame_index, used_terms)

    # ── Ask Groq for placement metadata only ────────────────────────────────
    placement = _get_placement(frame_path, transcript_text, timestamp)

    if placement is None:
        # Full fallback — no API call needed
        pos = POSITIONS[frame_index % len(POSITIONS)]
        return {
            "emotion":     "fun",
            "search_term": search_term,
            "position":    pos,
            "duration":    3,
            "scale":       0.28,
            "start":       round(timestamp),
            "end":         round(timestamp) + 3,
        }

    # Override search term with emotion-matched one from pool if AI gave a category
    emotion_cat = placement.get("emotion", "")
    if emotion_cat in GIF_POOL:
        # Pick from that emotion's pool, avoiding used terms
        candidates = [t for t in GIF_POOL[emotion_cat] if t not in used_terms]
        if candidates:
            search_term = random.choice(candidates)

    result = {
        "emotion":     emotion_cat or "fun",
        "search_term": search_term,
        "position":    placement.get("position", POSITIONS[frame_index % len(POSITIONS)]),
        "duration":    int(placement.get("duration", 3)),
        "scale":       float(placement.get("scale", 0.28)),
        "start":       round(timestamp),
        "end":         round(timestamp) + int(placement.get("duration", 3)),
    }

    print(f"[analyzeScene] {timestamp:.1f}s → \"{result['search_term']}\" @ {result['position']} [{result['emotion']}]")
    return result


def _pick_term(frame_index: int, used_terms: list[str]) -> str:
    """Cycle through _ALL_TERMS by index, skipping already used ones."""
    start = frame_index % len(_ALL_TERMS)
    # Walk forward from start until we find an unused term
    for offset in range(len(_ALL_TERMS)):
        candidate = _ALL_TERMS[(start + offset) % len(_ALL_TERMS)]
        if candidate not in used_terms:
            return candidate
    # All used (very unlikely) — just return the indexed one
    return _ALL_TERMS[start]


def _get_placement(frame_path: Path, transcript_text: str, timestamp: float) -> dict | None:
    """Ask Groq for position/scale/duration/emotion only. No search term."""
    try:
        with open(frame_path, "rb") as f:
            import base64
            image_data = base64.b64encode(f.read()).decode("utf-8")

        speech_context = f'Speech: "{transcript_text}"' if transcript_text else "No speech."

        user_content = [
            {
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{image_data}"}
            },
            {
                "type": "text",
                "text": f"Timestamp: {timestamp:.1f}s\n{speech_context}\n\nWhere should the GIF go?"
            }
        ]

        client = _get_client()
        response = client.chat.completions.create(
            model="meta-llama/llama-4-scout-17b-16e-instruct",
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user",   "content": user_content}
            ],
            max_tokens=120,
            temperature=0.5,
        )

        raw = response.choices[0].message.content.strip()
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
        return json.loads(raw.strip())

    except Exception as e:
        print(f"[analyzeScene] Placement API error at {timestamp}s: {e}")
        return None