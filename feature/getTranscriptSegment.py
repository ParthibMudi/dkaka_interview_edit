def get_transcript_segment(timestamp: float, transcript: list[dict], window: float = 5.0) -> str:
    """
    Return transcript text that overlaps with [timestamp, timestamp+window].

    If nothing matches exactly, fall back to the closest segment within 10s.
    """
    frame_start = timestamp
    frame_end = timestamp + window

    # Collect all overlapping segments
    overlapping = [
        seg["text"] for seg in transcript
        if seg["start"] < frame_end and seg["end"] > frame_start
    ]

    if overlapping:
        return " ".join(overlapping).strip()

    # Fallback: nearest segment by start time
    if not transcript:
        return ""

    nearest = min(transcript, key=lambda s: abs(s["start"] - timestamp))
    if abs(nearest["start"] - timestamp) <= 10:
        return nearest["text"]

    return ""
