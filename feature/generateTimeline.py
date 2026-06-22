import json
from pathlib import Path


def generate_timeline(scene_results: list[dict], output_dir: str = "outputs") -> list[dict]:
    """
    Build a timeline from scene analysis results and save to timeline.json.

    Allows multiple simultaneous GIFs at DIFFERENT positions.
    Only removes true overlaps at the SAME position.
    """
    Path(output_dir).mkdir(parents=True, exist_ok=True)

    timeline = []
    for scene in scene_results:
        if not scene.get("local_gif"):
            continue

        entry = {
            "start": scene["start"],
            "end": scene["end"],
            "gif": scene["local_gif"],
            "position": scene.get("position", "top-right"),
            "scale": float(scene.get("scale", 0.3))
        }
        timeline.append(entry)

    # Sort by start time
    timeline.sort(key=lambda x: x["start"])

    # Remove overlaps per position slot — different positions can overlap in time
    timeline = _remove_per_position_overlaps(timeline)

    output_path = Path(output_dir) / "timeline.json"
    with open(output_path, "w") as f:
        json.dump(timeline, f, indent=2)

    print(f"[timeline] {len(timeline)} GIF(s) scheduled")
    for e in timeline:
        print(f"  {e['start']}s–{e['end']}s  {e['position']}  {Path(e['gif']).name}")

    return timeline


def _remove_per_position_overlaps(timeline: list[dict]) -> list[dict]:
    """
    For each screen position, keep only non-overlapping entries.
    Entries at different positions are always kept even if they overlap in time.
    """
    last_end_by_position: dict[str, float] = {}
    result = []

    for entry in timeline:
        pos = entry["position"]
        last_end = last_end_by_position.get(pos, -1)

        if entry["start"] >= last_end:
            result.append(entry)
            last_end_by_position[pos] = entry["end"]
        else:
            print(f"[timeline] Skipped overlap at {pos}: {entry['start']}s–{entry['end']}s")

    return result