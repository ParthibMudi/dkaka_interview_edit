import whisper
from pathlib import Path


def transcribe_audio(audio_path: str, model_name: str = "base") -> list[dict]:
    """
    Transcribe audio with Whisper and return timestamped segments.

    Returns list of:
        {"start": float, "end": float, "text": str}
    """
    model = whisper.load_model(model_name)
    result = model.transcribe(str(audio_path), verbose=False)

    segments = []
    for seg in result.get("segments", []):
        segments.append({
            "start": round(seg["start"], 2),
            "end": round(seg["end"], 2),
            "text": seg["text"].strip()
        })

    return segments


def transcribe_audio_with_words(audio_path: str, model_name: str = "base") -> list[dict]:
    """
    Transcribe audio with Whisper and return WORD-level timestamps.
    Needed for generating well-timed caption chunks (not just sentence-level).

    Returns list of:
        {"word": str, "start": float, "end": float}

    Falls back to splitting segment text evenly across its duration if
    Whisper's word_timestamps don't come through for some reason.
    """
    model = whisper.load_model(model_name)
    result = model.transcribe(str(audio_path), verbose=False, word_timestamps=True)

    words = []
    for seg in result.get("segments", []):
        seg_words = seg.get("words", [])
        if seg_words:
            for w in seg_words:
                words.append({
                    "word": w["word"].strip(),
                    "start": round(w["start"], 2),
                    "end": round(w["end"], 2),
                })
        else:
            # Fallback: evenly distribute the segment's words across its time span
            text_words = seg["text"].strip().split()
            if not text_words:
                continue
            seg_start, seg_end = seg["start"], seg["end"]
            duration = seg_end - seg_start
            per_word = duration / len(text_words)
            for i, w in enumerate(text_words):
                words.append({
                    "word": w,
                    "start": round(seg_start + i * per_word, 2),
                    "end": round(seg_start + (i + 1) * per_word, 2),
                })

    return words