import os
import platform
import re
import subprocess
from pathlib import Path


POSITION_MAP = {
    "top-left":       ("10", "10"),
    "top-center":     ("(W-w)/2", "10"),
    "top-right":      ("W-w-10", "10"),
    "center":         ("(W-w)/2", "(H-h)/2"),
    "bottom-left":    ("10", "H-h-10"),
    "bottom-center":  ("(W-w)/2", "H-h-10"),
    "bottom-right":   ("W-w-10", "H-h-10"),
}

# Named color/grading filter presets. Each is a ready-to-use FFmpeg video
# filter expression (no leading/trailing comma) applied to the BASE video
# before stickers/captions are composited on top, so filters affect the
# footage but never wash out or recolor the overlays themselves.
VIDEO_FILTER_PRESETS = {
    "none":       "",
    "warm":       "eq=saturation=1.15:gamma=1.05,colorbalance=rs=0.08:gs=0.02:bs=-0.06",
    "cool":       "eq=saturation=1.05,colorbalance=rs=-0.05:bs=0.10",
    "vintage":    "eq=saturation=0.75:contrast=1.05:brightness=0.02,colorbalance=rs=0.06:gs=0.02:bs=-0.08,vignette=PI/5",
    "bw":         "hue=s=0:b=0,eq=contrast=1.1",
    "vivid":      "eq=saturation=1.4:contrast=1.12:gamma=1.02",
    "moody":      "eq=saturation=0.85:contrast=1.15:brightness=-0.04,colorbalance=bs=0.08:rs=-0.04",
    "soft":       "eq=saturation=0.95:contrast=0.92:brightness=0.03,gblur=sigma=0.4",
}

# Caption-specific anchor expressions for drawtext (text box, not image overlay,
# so the centering math is different from POSITION_MAP above).
CAPTION_POSITION_MAP = {
    "bottom-center": {"x": "(w-text_w)/2",      "y": "h-text_h-60"},
    "top-center":    {"x": "(w-text_w)/2",      "y": "60"},
    "left-center":   {"x": "40",                "y": "(h-text_h)/2"},
    "right-center":  {"x": "w-text_w-40",       "y": "(h-text_h)/2"},
}


def _apply_video_segments(
    input_video: str,
    video_metadata: dict,
    timeline: list[dict],
    captions: list[dict],
    video_segments: list[dict] | None,
    work_dir: Path,
) -> tuple[str, dict, list[dict], list[dict]]:
    """
    If video_segments describes anything other than "keep the whole video
    untouched", trim+concatenate the kept segments into a new video file
    and remap every sticker/caption timestamp onto the new, shorter
    timeline. Returns (working_video_path, updated_metadata, updated_timeline,
    updated_captions) — all four may be unchanged if no real cutting is
    needed.
    """
    original_duration = float(video_metadata.get("duration") or 0)

    if not video_segments:
        return input_video, video_metadata, timeline, captions

    segments = sorted(
        [s for s in video_segments if float(s.get("end", 0)) > float(s.get("start", 0))],
        key=lambda s: float(s["start"])
    )
    if not segments:
        print("[renderVideo] video_segments was empty/invalid after filtering -- skipping cut")
        return input_video, video_metadata, timeline, captions

    is_noop = (
        len(segments) == 1
        and abs(float(segments[0]["start"])) < 0.05
        and abs(float(segments[0]["end"]) - original_duration) < 0.05
    )
    if is_noop:
        return input_video, video_metadata, timeline, captions

    print(f"[renderVideo] Applying {len(segments)} video segment(s) -- cutting/trimming source video")

    remap_ranges = []
    cursor = 0.0
    for seg in segments:
        s, e = float(seg["start"]), float(seg["end"])
        remap_ranges.append((s, e, cursor))
        cursor += (e - s)
    new_duration = cursor

    def remap_time(t: float):
        for s, e, offset in remap_ranges:
            if s <= t <= e:
                return offset + (t - s)
        return None

    trimmed_paths = []
    for idx, (s, e, _) in enumerate(remap_ranges):
        seg_path = str(work_dir / f"_segment_{idx}.mp4")
        cmd = [
            "ffmpeg", "-y",
            "-i", str(input_video),
            "-ss", str(s), "-to", str(e),
            "-c:v", "libx264", "-preset", "fast", "-crf", "20",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            seg_path,
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=300)
        if result.returncode != 0:
            print(f"[renderVideo] Failed to trim segment {idx} ({s}-{e}): {result.stderr[-500:]}")
            continue
        trimmed_paths.append(seg_path)

    if not trimmed_paths:
        print("[renderVideo] All segment trims failed -- falling back to the untouched original video")
        return input_video, video_metadata, timeline, captions

    concat_list_path = str(work_dir / "_concat_list.txt")
    with open(concat_list_path, "w") as f:
        for p in trimmed_paths:
            f.write(f"file \'{Path(p).resolve()}\'\n")

    concatenated_path = str(work_dir / "_cut_video.mp4")
    concat_cmd = [
        "ffmpeg", "-y",
        "-f", "concat", "-safe", "0",
        "-i", concat_list_path,
        "-c", "copy",
        concatenated_path,
    ]
    result = subprocess.run(concat_cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=300)

    for p in trimmed_paths:
        try:
            Path(p).unlink()
        except Exception:
            pass

    if result.returncode != 0:
        print(f"[renderVideo] Concat failed: {result.stderr[-800:]} -- falling back to the untouched original video")
        return input_video, video_metadata, timeline, captions

    new_timeline = []
    for entry in timeline:
        new_start = remap_time(float(entry["start"]))
        new_end = remap_time(float(entry["end"]))
        if new_start is None and new_end is None:
            continue
        if new_start is None:
            new_start = 0.0
        if new_end is None:
            new_end = new_duration
        if new_end <= new_start:
            continue
        remapped = dict(entry)
        remapped["start"] = round(new_start, 2)
        remapped["end"] = round(new_end, 2)
        new_timeline.append(remapped)

    new_captions = []
    for entry in captions:
        new_start = remap_time(float(entry["start"]))
        new_end = remap_time(float(entry["end"]))
        if new_start is None and new_end is None:
            continue
        if new_start is None:
            new_start = 0.0
        if new_end is None:
            new_end = new_duration
        if new_end <= new_start:
            continue
        remapped = dict(entry)
        remapped["start"] = round(new_start, 2)
        remapped["end"] = round(new_end, 2)
        new_captions.append(remapped)

    new_metadata = dict(video_metadata)
    new_metadata["duration"] = new_duration

    print(f"[renderVideo] Cut complete: {original_duration:.1f}s -> {new_duration:.1f}s "
          f"({len(timeline)} -> {len(new_timeline)} stickers, {len(captions)} -> {len(new_captions)} captions)")

    return concatenated_path, new_metadata, new_timeline, new_captions


def _has_audio_stream(video_path: str) -> bool:
    """
    Check whether a video file actually has an audio stream, by probing it
    directly — referencing a nonexistent [0:a] in an FFmpeg filtergraph
    hard-fails the whole render ("Stream specifier matches no streams"),
    so this must be checked before building any audio-mixing filter.
    """
    try:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-select_streams", "a",
                "-show_entries", "stream=index",
                "-of", "csv=p=0",
                str(video_path),
            ],
            capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL,
        )
        return bool(result.stdout.strip())
    except Exception as e:
        print(f"[renderVideo] Could not probe audio streams for {video_path}: {e} — assuming none")
        return False


def _resolve_sticker_position(entry: dict) -> tuple[str, str]:
    """
    Determine the FFmpeg overlay x/y expressions for a sticker.

    If the editor recorded an absolute drag position (x/y as percentages of
    the frame, set when the user dragged the sticker on the preview), use
    that directly. Otherwise fall back to the named position bucket
    (top-right, bottom-center, etc.) that the AI originally assigned.
    """
    if entry.get("x") is not None and entry.get("y") is not None:
        x_pct = float(entry["x"]) / 100.0
        y_pct = float(entry["y"]) / 100.0
        # W/H here are the full frame; the overlay filter already accounts
        # for the overlaid image's own width/height via w/h in the expression
        # is unnecessary here since x/y from the editor already represent the
        # top-left corner of the sticker box, not centered.
        return (f"W*{x_pct:.4f}", f"H*{y_pct:.4f}")

    return POSITION_MAP.get(entry.get("position"), ("W-w-10", "10"))


def render_video(
    input_video: str,
    timeline: list[dict],
    video_metadata: dict,
    output_path: str = "outputs/final_video.mp4",
    captions: list[dict] | None = None,
    video_filter: str | None = None,
    music_path: str | None = None,
    music_volume: float = 0.5,
    original_audio_volume: float = 1.0,
    video_segments: list[dict] | None = None,
) -> str:
    """
    video_filter:          key into VIDEO_FILTER_PRESETS (e.g. "warm", "bw"),
                            or a raw FFmpeg video filter expression. None/"none"
                            means no color grading is applied.
    music_path:             path to an audio file to mix in as background music.
    music_volume:           0.0-1.0 gain applied to the music track.
    original_audio_volume:  0.0-1.0 gain applied to the video's own audio —
                             lower this when adding music so dialogue/ambient
                             sound doesn't fight with the music for attention.
    video_segments:         [{start, end}, ...] — the pieces of the ORIGINAL
                             video to keep, in order. If omitted or it's a
                             single segment spanning the whole video, no
                             cutting happens. Otherwise the kept segments are
                             trimmed and concatenated into a new base video
                             BEFORE stickers/captions/filter/music are
                             applied, and every sticker/caption timestamp is
                             remapped onto the new, shorter timeline so they
                             still land on the same visual moment.
    """
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    captions = list(captions or [])
    timeline = list(timeline or [])

    # ── Step 0 — apply video_segments (cut/trim) BEFORE anything else ──
    # This may replace input_video with a new trimmed+concatenated file and
    # remap every sticker/caption timestamp onto the shortened timeline.
    working_video, video_metadata, timeline, captions = _apply_video_segments(
        input_video, video_metadata, timeline, captions, video_segments,
        Path(output_path).parent
    )
    input_video = working_video

    has_filter = bool(video_filter and video_filter != "none" and VIDEO_FILTER_PRESETS.get(video_filter, video_filter))

    if music_path and not Path(music_path).exists():
        print(f"[renderVideo] WARNING: music_path was set to '{music_path}' but that file "
              f"does not exist on disk — rendering WITHOUT music. If this keeps happening, "
              f"check that temp/music isn't being cleaned up before render runs.")
    has_music = bool(music_path and Path(music_path).exists())
    if has_music:
        print(f"[renderVideo] Music attached: {music_path} (volume={music_volume}, "
              f"original_audio_volume={original_audio_volume})")

    if not timeline and not captions and not has_filter and not has_music:
        print("[renderVideo] WARNING: no stickers, captions, filter, or music — output will be "
              "an unmodified copy of the input video.")
        cmd = ["ffmpeg", "-y", "-i", str(input_video), "-c", "copy", str(output_path)]
        subprocess.run(cmd, check=True, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=300)
        return output_path

    width  = video_metadata["width"]
    height = video_metadata["height"]
    # Base caption size as a fraction of the frame's SMALLER dimension, not
    # just height. Using height alone breaks for portrait video: a 1080x1920
    # portrait clip and a 1920x1080 landscape clip have the same height
    # value swapped, so "4.5% of height" is proportionally tiny on portrait
    # and proportionally huge on landscape. The smaller dimension is what
    # actually constrains how much text fits comfortably either way.
    base_font_size = max(18, int(min(width, height) * 0.055))

    # ── Step 1 — convert every sticker/GIF to a clip, preserving transparency ──
    clip_paths = []
    has_alpha_flags = []
    for idx, entry in enumerate(timeline):
        src_path  = Path(entry["gif"])

        if not src_path.exists():
            print(f"[renderVideo] Sticker {idx} source file missing: {src_path} — skipping")
            clip_paths.append(None)
            has_alpha_flags.append(False)
            continue

        try:
            duration = max(0.1, float(entry["end"]) - float(entry["start"]))
            scale = float(entry.get("scale") or 0.3)
        except (TypeError, ValueError) as e:
            print(f"[renderVideo] Sticker {idx} has invalid timing/scale ({e}) — skipping")
            clip_paths.append(None)
            has_alpha_flags.append(False)
            continue

        # Floor the pixel size so a tiny/zero scale never produces an
        # invalid 0x0 (or 1x1) FFmpeg scale target — that fails the
        # conversion silently and the sticker just disappears.
        scale_w = max(24, int(width * scale))
        scale_h = max(24, int(height * scale))

        # Detect alpha from the real decoded pixel format, not the file
        # extension — GIFs can carry transparency too, and not every
        # .webp/.png actually has usable alpha.
        is_transparent = _has_alpha_channel(str(src_path))

        clip_path = str(
            Path(output_path).parent / f"_sticker_{idx}{'.mov' if is_transparent else '.mp4'}"
        )

        ok = _media_to_clip(str(src_path), clip_path, duration, scale_w, scale_h, is_transparent)
        if not ok and is_transparent:
            # Some sources report alpha-capable pixel formats but still fail
            # under qtrle (corrupt frame, unsupported variant, etc).
            # Retry once via the opaque h264 path so the sticker still shows
            # up — visibly imperfect (square background) beats invisible.
            print(f"[renderVideo] Sticker {idx}: alpha-path conversion failed — retrying as opaque")
            ok = _media_to_clip(str(src_path), clip_path.replace(".mov", ".mp4"), duration, scale_w, scale_h, False)
            if ok:
                clip_path = clip_path.replace(".mov", ".mp4")
                is_transparent = False

        if not ok:
            print(f"[renderVideo] Skipping sticker {idx} — conversion failed even after retry")
            clip_paths.append(None)
            has_alpha_flags.append(False)
        else:
            clip_paths.append(clip_path)
            has_alpha_flags.append(is_transparent)

    # ── Step 2 — build inputs list (main video + valid sticker clips + music) ──
    inputs = ["-i", str(input_video)]
    valid_entries = []
    for idx, (entry, clip, alpha) in enumerate(zip(timeline, clip_paths, has_alpha_flags)):
        if clip is None:
            continue
        inputs += ["-i", clip]
        valid_entries.append((entry, len(valid_entries) + 1, alpha))

    # Music is appended as the LAST input, after every sticker clip, so its
    # fixed index is easy to compute regardless of how many stickers exist.
    music_input_idx = None
    if has_music:
        inputs += ["-stream_loop", "-1", "-i", str(music_path)]
        music_input_idx = 1 + len(valid_entries)   # 0 is main video, 1..N are sticker clips

    # ── Step 2b — color grading filter (applied to the BASE video only,
    # before any sticker/caption is composited on top, so the look affects
    # the footage without washing out overlay graphics) ──
    filter_parts = []
    current_label = "0:v"

    if has_filter:
        filter_expr = VIDEO_FILTER_PRESETS.get(video_filter, video_filter)
        filter_parts.append(f"[0:v]{filter_expr}[graded]")
        current_label = "graded"

    # ── Step 3 — sticker overlay chain ──
    if valid_entries:
        for chain_idx, (entry, input_idx, has_alpha) in enumerate(valid_entries):
            x_expr, y_expr = _resolve_sticker_position(entry)
            start = float(entry["start"])
            end   = float(entry["end"])
            out_label = f"stk{chain_idx}"
            delayed_label = f"delayed{chain_idx}"

            filter_parts.append(
                f"[{input_idx}:v]setpts=PTS+{start}/TB[{delayed_label}]"
            )
            filter_parts.append(
                f"[{current_label}][{delayed_label}]"
                f"overlay={x_expr}:{y_expr}:enable='between(t,{start},{end})'"
                f"[{out_label}]"
            )
            current_label = out_label
    elif timeline:
        # All sticker conversions failed but we still have captions to burn in
        print("[renderVideo] All sticker conversions failed — continuing with captions only")

    # ── Step 4 — caption drawtext chain ──
    if captions:
        # Cache resolved font file paths per family so we don't re-search
        # the filesystem once per caption.
        font_path_cache: dict[str, str | None] = {}

        for c_idx, cap in enumerate(captions):
            pos = CAPTION_POSITION_MAP.get(cap["position"], CAPTION_POSITION_MAP["bottom-center"])
            safe_text = _escape_drawtext(cap["text"])
            start = float(cap["start"])
            end   = float(cap["end"])
            is_last_caption = (c_idx == len(captions) - 1)
            out_label = "vout" if is_last_caption else f"cap{c_idx}"

            style = _resolve_caption_style(cap, base_font_size, font_path_cache)

            filter_parts.append(
                f"[{current_label}]drawtext="
                f"{style['fontfile_clause']}"
                f"text='{safe_text}':"
                f"fontsize={style['font_size']}:"
                f"fontcolor={style['font_color']}:"
                f"borderw={style['border_width']}:bordercolor={style['border_color']}:"
                f"{style['box_clause']}"
                f"x={pos['x']}:y={pos['y']}:"
                f"enable='between(t,{start},{end})'"
                f"[{out_label}]"
            )
            current_label = out_label
    else:
        # No captions — the last sticker label (or raw video) becomes vout
        if current_label != "0:v":
            filter_parts.append(f"[{current_label}]null[vout]")
            current_label = "vout"

    # Bail to a plain copy ONLY if there's truly nothing to do — note this
    # must check has_music too, since music can be the only reason we're
    # rendering at all (no stickers/captions/filter, just adding a track).
    if not filter_parts and not has_music:
        cmd = ["ffmpeg", "-y", "-i", str(input_video), "-c", "copy", str(output_path)]
        subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=300)
        return output_path

    # Ensure final label is named "vout" even if current_label is "0:v" with no filters
    if current_label == "0:v":
        filter_parts.append("[0:v]null[vout]")
    elif current_label != "vout":
        filter_parts.append(f"[{current_label}]null[vout]")

    # ── Audio — mix in background music if provided, otherwise pass the
    # original video audio through unchanged ──
    #
    # IMPORTANT: -shortest alone is NOT reliable here. With an infinitely
    # looped (-stream_loop -1) audio input run through -filter_complex,
    # FFmpeg can keep encoding audio for a very long time after the video
    # stream has actually finished (observed: 13+ minutes of audio for a
    # 3-second video before being killed) — -shortest doesn't always stop
    # the muxer promptly when the limiting stream comes from a complex
    # filtergraph branch rather than a plain stream copy. So we explicitly
    # cap the music with atrim using the video's own known duration —
    # this is a hard, correct limit instead of an inferred one.
    video_duration = float(video_metadata.get("duration") or 0)

    audio_map_args = ["-map", "0:a?"]
    if has_music:
        source_has_audio = _has_audio_stream(str(input_video))
        trim_clause = f"atrim=0:{video_duration}," if video_duration > 0 else ""

        if source_has_audio:
            # Mix original audio with music, hard-capped to the video's length
            music_filter = (
                f"[0:a]volume={original_audio_volume}[origaud];"
                f"[{music_input_idx}:a]{trim_clause}volume={music_volume}[musicaud];"
                f"[origaud][musicaud]amix=inputs=2:duration=first:dropout_transition=2,"
                f"{trim_clause}asetpts=PTS-STARTPTS[aout]"
            )
        else:
            # Source video has no audio track at all — referencing [0:a] in a
            # filtergraph would hard-fail FFmpeg ("matches no streams"), so
            # use the music track alone instead of trying to mix with nothing.
            print("[renderVideo] Source video has no audio track — using music alone")
            music_filter = f"[{music_input_idx}:a]{trim_clause}volume={music_volume}[aout]"

        filter_parts.append(music_filter)
        audio_map_args = ["-map", "[aout]"]

    filter_complex = ";".join(filter_parts)

    cmd = [
        "ffmpeg", "-y",
        *inputs,
        "-filter_complex", filter_complex,
        "-map", "[vout]",
        *audio_map_args,
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "22",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-shortest",
        "-movflags", "+faststart",
        str(output_path)
    ]

    print(f"[renderVideo] Rendering {len(valid_entries)} sticker(s) + {len(captions)} caption chunk(s)"
          f"{' + filter:' + video_filter if has_filter else ''}"
          f"{' + music' if has_music else ''}…")
    result = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=600)

    for clip in clip_paths:
        if clip and Path(clip).exists():
            try:
                Path(clip).unlink()
            except Exception:
                pass

    if result.returncode != 0:
        print(f"[renderVideo] FFmpeg stderr:\n{result.stderr[-3000:]}")
        raise RuntimeError(f"FFmpeg render failed (exit {result.returncode})")

    print(f"[renderVideo] Done → {output_path}")
    return output_path


# Named font families the editor can offer, each with real candidate file
# paths per OS. "default" is the fallback used when a caption doesn't
# specify a family, or when none of a family's candidates exist on this
# system (in which case we fall back to whatever "default" resolves to).
FONT_FAMILIES = {
    "default": {
        "Windows": ["segoeui.ttf", "arial.ttf", "tahoma.ttf"],
        "Darwin":  ["/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Helvetica.ttc"],
        "Linux":   ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"],
    },
    "bold": {
        "Windows": ["arialbd.ttf", "segoeuib.ttf", "calibrib.ttf"],
        "Darwin":  ["/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/Library/Fonts/Arial Bold.ttf"],
        "Linux":   ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"],
    },
    "condensed": {
        "Windows": ["calibri.ttf", "tahoma.ttf", "arial.ttf"],
        "Darwin":  ["/System/Library/Fonts/Supplemental/Futura.ttc", "/System/Library/Fonts/Helvetica.ttc"],
        "Linux":   ["/usr/share/fonts/truetype/liberation/LiberationSansNarrow-Bold.ttf",
                    "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf"],
    },
    "serif": {
        "Windows": ["georgia.ttf", "times.ttf"],
        "Darwin":  ["/System/Library/Fonts/Supplemental/Georgia.ttf", "/System/Library/Fonts/Times.ttc"],
        "Linux":   ["/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
                    "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf"],
    },
    "mono": {
        "Windows": ["consola.ttf", "cour.ttf"],
        "Darwin":  ["/System/Library/Fonts/SFNSMono.ttf", "/System/Library/Fonts/Menlo.ttc"],
        "Linux":   ["/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
                    "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf"],
    },
    "comic": {
        "Windows": ["comic.ttf", "comicbd.ttf"],
        "Darwin":  ["/System/Library/Fonts/Supplemental/Comic Sans MS.ttf", "/System/Library/Fonts/Helvetica.ttc"],
        "Linux":   ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],  # closest playful fallback available on Linux
    },
}

_FONT_PATH_CACHE: dict[str, str | None] = {}


def _resolve_font_candidate_path(raw_path: str, system: str) -> str:
    """Windows candidates are bare filenames (looked up under %WINDIR%/Fonts); others are full paths already."""
    if system == "Windows" and "/" not in raw_path and "\\" not in raw_path:
        windir = os.environ.get("WINDIR", "C:/Windows").replace("\\", "/")
        return f"{windir}/Fonts/{raw_path}"
    return raw_path


def _find_font_file(family: str = "default") -> str | None:
    """
    Locate a usable TTF/OTF font file for drawtext's `fontfile=` option,
    for the requested named family (see FONT_FAMILIES above).

    drawtext normally resolves fonts via fontconfig, which often isn't set
    up on Windows FFmpeg builds (causes 'Fontconfig error: Cannot load
    default config file' and a hard crash). Passing fontfile= directly
    bypasses fontconfig entirely, so we search common per-OS locations.

    Falls back to the "default" family if the requested one isn't found
    on this system, and finally to None (caller omits fontfile= entirely,
    letting fontconfig take over) if even that comes up empty.
    """
    if family in _FONT_PATH_CACHE:
        cached = _FONT_PATH_CACHE[family]
        if cached:
            return cached
        # cached miss for this family — fall through to default below

    system = platform.system()
    family_map = FONT_FAMILIES.get(family, FONT_FAMILIES["default"])
    candidates = family_map.get(system, family_map.get("Linux", []))

    for raw in candidates:
        path = _resolve_font_candidate_path(raw, system)
        if Path(path).exists():
            _FONT_PATH_CACHE[family] = path
            print(f"[renderVideo] Using font '{family}': {path}")
            return path

    _FONT_PATH_CACHE[family] = None
    if family != "default":
        print(f"[renderVideo] Font family '{family}' not found on this system — falling back to default")
        return _find_font_file("default")

    print("[renderVideo] WARNING: no font file found in known locations — "
          "captions will rely on fontconfig and may crash on this system.")
    return None


# Named style presets — a curated, designed-together combination of
# color/background/outline so the editor can offer "looks" rather than
# forcing users to mix raw colors themselves. A caption can still override
# any individual field on top of a preset.
CAPTION_STYLE_PRESETS = {
    "classic": {"font_color": "white", "border_color": "black@0.8", "border_width": 3, "box": True,  "box_color": "black@0.45"},
    "bold-yellow": {"font_color": "yellow", "border_color": "black@0.9", "border_width": 4, "box": False, "box_color": "black@0.0"},
    "minimal": {"font_color": "white", "border_color": "black@0.6", "border_width": 1, "box": False, "box_color": "black@0.0"},
    "boxed-dark": {"font_color": "white", "border_color": "black@0.0", "border_width": 0, "box": True,  "box_color": "black@0.65"},
    "boxed-light": {"font_color": "black", "border_color": "white@0.0", "border_width": 0, "box": True,  "box_color": "white@0.75"},
    "neon-pink": {"font_color": "0xFF4FA3", "border_color": "black@0.85", "border_width": 3, "box": False, "box_color": "black@0.0"},
}

VALID_FONT_FAMILIES = set(FONT_FAMILIES.keys())


def _resolve_caption_style(cap: dict, base_font_size: int, font_path_cache: dict) -> dict:
    """
    Resolve the final drawtext styling for one caption, layering:
      1. the "classic" default
      2. a named style preset, if cap["style"] names one
      3. any individual field overrides on the caption itself
         (font_color, border_color, border_width, box, box_color, font_size_pct, font_family)

    This lets the editor offer quick style presets while still allowing
    fine-grained per-caption tweaks on top.
    """
    preset_name = cap.get("style") or "classic"
    preset = CAPTION_STYLE_PRESETS.get(preset_name, CAPTION_STYLE_PRESETS["classic"])

    font_color   = cap.get("font_color")   or preset["font_color"]
    border_color = cap.get("border_color") or preset["border_color"]
    border_width = cap.get("border_width") if cap.get("border_width") is not None else preset["border_width"]
    use_box      = cap.get("box") if cap.get("box") is not None else preset["box"]
    box_color    = cap.get("box_color") or preset["box_color"]

    # font_size_pct lets a caption scale relative to the computed base size
    # (100 = base, 130 = 30% bigger, 70 = 30% smaller). Defaults to 100.
    size_pct = cap.get("font_size_pct", 100)
    try:
        size_pct = max(40, min(220, float(size_pct)))
    except (TypeError, ValueError):
        size_pct = 100
    font_size = max(12, int(base_font_size * size_pct / 100))

    family = cap.get("font_family", "default")
    if family not in VALID_FONT_FAMILIES:
        family = "default"
    if family not in font_path_cache:
        font_path_cache[family] = _find_font_file(family)
    font_path = font_path_cache[family]
    fontfile_clause = f"fontfile='{_escape_font_path(font_path)}':" if font_path else ""

    box_clause = f"box=1:boxcolor={box_color}:boxborderw=14:" if use_box else "box=0:"

    return {
        "fontfile_clause": fontfile_clause,
        "font_size": font_size,
        "font_color": font_color,
        "border_color": border_color,
        "border_width": border_width,
        "box_clause": box_clause,
    }


def _escape_font_path(path: str) -> str:
    """
    Escape a filesystem path for use inside an FFmpeg filter argument.
    Windows paths contain both backslashes and a drive-letter colon,
    both of which are special characters inside filter strings.
    """
    escaped = path.replace("\\", "/")   # forward slashes are safer cross-platform in filters
    escaped = escaped.replace(":", "\\:")
    return escaped


def _escape_drawtext(text: str) -> str:
    """
    Escape special characters for FFmpeg's drawtext filter.
    drawtext text is wrapped in single quotes in the filter string, so we
    must escape: backslash, single quote, colon, percent.
    """
    text = text.replace("\\", "\\\\")
    text = text.replace("'", "\u2019")   # swap straight apostrophe for a typographic one — avoids quote-escaping issues entirely
    text = text.replace(":", "\\:")
    text = text.replace("%", "\\%")
    # Collapse any stray newlines
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _has_alpha_channel(src_path: str) -> bool:
    """
    Detect whether a sticker source actually has an alpha channel, by
    probing its real pixel format — not by guessing from the file extension.

    File extension is unreliable: GIFs can carry a transparent color index,
    and not every .webp/.png actually has usable alpha. ffprobe tells us
    the truth directly from the decoded stream.
    """
    try:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "stream=pix_fmt",
                "-of", "csv=p=0",
                str(src_path),
            ],
            capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL,
        )
        pix_fmt = result.stdout.strip().lower()
        alpha_formats = ("rgba", "bgra", "yuva", "argb", "abgr", "pal8")
        # pal8 (palette-based, used by GIF) MAY have a transparent index —
        # treated as a transparency candidate so it goes through the
        # alpha-safe qtrle path. Worst case: an opaque GIF gets encoded
        # through that path too, which still produces a correct result.
        return any(fmt in pix_fmt for fmt in alpha_formats)
    except Exception as e:
        print(f"[renderVideo] Could not probe pixel format for {src_path}: {e} — assuming transparent to be safe")
        return True  # safer default: treat unknown as transparent rather than risk a black/white box


def _media_to_clip(
    src_path: str,
    out_path: str,
    duration: float,
    scale_w: int,
    scale_h: int,
    preserve_alpha: bool,
) -> bool:
    """
    Convert a GIF/WebP/PNG sticker source into a fixed-duration clip.

    preserve_alpha=True  → encode as QuickTime Animation (qtrle) in a .mov
                            container, which keeps the RGBA alpha channel.
                            Used whenever the source actually has alpha.
    preserve_alpha=False → encode as standard h264/yuv420p .mp4.
                            Used only for confirmed-opaque sources.
    """
    if scale_w <= 0 or scale_h <= 0:
        print(f"[mediaToClip] Invalid target size {scale_w}x{scale_h} for {src_path} — skipping")
        return False

    # -ignore_loop is a GIF-demuxer-only flag; passing it for a static
    # image (PNG/JPG/single-frame WebP) makes some FFmpeg builds reject the
    # input outright ("Option not found"). Only apply it for .gif sources —
    # animated WebP loops are handled fine without it by FFmpeg's own
    # default looping behavior combined with -t to cap duration.
    loop_flag = ["-ignore_loop", "0"] if src_path.lower().endswith(".gif") else []

    if preserve_alpha:
        cmd = [
            "ffmpeg", "-y",
            *loop_flag,
            "-i", str(src_path),
            "-t", str(duration),
            "-vf", f"scale={scale_w}:{scale_h}:flags=lanczos",
            "-c:v", "qtrle",
            "-an",
            out_path
        ]
    else:
        cmd = [
            "ffmpeg", "-y",
            *loop_flag,
            "-i", str(src_path),
            "-t", str(duration),
            "-vf", f"scale={scale_w}:{scale_h}:flags=lanczos",
            "-c:v", "libx264",
            "-preset", "fast",
            "-crf", "18",
            "-pix_fmt", "yuv420p",
            "-an",
            out_path
        ]

    result = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=600)
    if result.returncode != 0:
        print(f"[mediaToClip] Failed for {src_path}:\n{result.stderr[-1000:]}")
        return False
    return True