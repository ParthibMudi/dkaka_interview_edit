/* ═══════════════════════════════════════════════════════════════
   AutoSticker Editor — manual control over AI-placed stickers/captions
   before final render.
═══════════════════════════════════════════════════════════════ */

const POSITIONS = ["top-left","top-center","top-right","center","bottom-left","bottom-center","bottom-right"];
const CAPTION_POSITIONS = ["top-center","bottom-center","left-center","right-center"];

const state = {
  jobId: null,
  metadata: null,      // {width, height, duration}
  timeline: [],         // stickers: {id,start,end,gif,position,scale, x?,y?,w?,h?}  (x/y/w/h are editor-local overrides in % of frame)
  captions: [],         // {id,start,end,text,position, x?,y?}
  captionsEnabled: true,
  selectedId: null,     // currently selected sticker/caption id
  selectedType: null,   // 'sticker' | 'caption'
  pxPerSecond: 40,
  dirty: false,
  videoFilter: 'none',          // key into FILTER_PRESETS (mirrors backend VIDEO_FILTER_PRESETS)
  musicPath: null,              // server-side path to an uploaded music file, or null
  musicName: null,              // original filename, for display only
  musicVolume: 0.5,             // 0-1 gain on the music track
  originalAudioVolume: 1.0,     // 0-1 gain on the video's own audio (lowered when music is added)
  videoSegments: [],            // [{id,start,end,label}] — the base video, possibly split into pieces by the user
  selectedTrackType: null,      // 'sticker' | 'caption' | 'music' | 'video' — which track the current selection belongs to
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

const video = $('#previewVideo');
const stickerLayer = $('#stickerLayer');
const captionLayer = $('#captionLayer');
const previewStage = $('#previewStage');

/* ─────────────────────────────────────────────────────────────
   INIT
───────────────────────────────────────────────────────────── */
async function init() {
  const params = new URLSearchParams(window.location.search);
  state.jobId = params.get('job_id');

  if (!state.jobId) {
    showLoading(false);
    document.body.innerHTML = '<div style="padding:60px;text-align:center;color:#6b6b8a;font-family:monospace;">No job_id provided. Go back and upload a video first.</div>';
    return;
  }

  try {
    const res = await fetch(`/timeline/${state.jobId}`);
    if (!res.ok) throw new Error((await res.json()).detail || 'Could not load timeline');
    const data = await res.json();

    state.metadata = data.metadata;
    state.timeline = data.timeline || [];
    state.captions = data.captions || [];
    state.captionsEnabled = data.captions_enabled !== false;
    state.videoFilter = data.video_filter || 'none';
    state.musicPath = data.music_path || null;
    state.musicVolume = data.music_volume ?? 0.5;
    state.originalAudioVolume = data.original_audio_volume ?? 1.0;
    state.videoSegments = data.video_segments || [];   // empty until loadedmetadata seeds the default single segment
    state.musicName = data.music_name || null;

    video.src = `/preview-video/${state.jobId}`;
    $('#jobStatus').textContent = `${state.timeline.length} sticker(s) · ${state.captions.length} caption(s)`;
    $('#captionsToggleBtn').style.opacity = state.captionsEnabled ? '1' : '0.4';

    video.addEventListener('loadedmetadata', () => {
      sizeStageToVideo();
      // Start with the whole video as a single segment — split actions
      // later break this into multiple pieces with gaps where cuts happen.
      if (state.videoSegments.length === 0) {
        state.videoSegments = [{
          id: 'vidseg_' + Math.random().toString(36).slice(2, 10),
          start: 0,
          end: totalDuration(),
          label: 'Original video',
        }];
      }
      renderTimelineRuler();
      renderTimelineTracks();
      renderOverlaysForCurrentTime();
      applyFilterPreviewToVideo();   // restore any previously-saved filter immediately
      syncMusicAudioSource();        // restore any previously-attached music track
      video.volume = state.originalAudioVolume;
      showLoading(false);
    });
    video.addEventListener('timeupdate', onTimeUpdate);
    video.addEventListener('ended', () => { setPlayPauseIcon(false); musicAudioEl.pause(); });

  } catch (err) {
    showLoading(false);
    showToast('Failed to load: ' + err.message);
  }
}

function showLoading(visible) {
  $('#loadingOverlay').classList.toggle('hidden', !visible);
}

function showToast(msg, ms = 2200) {
  const t = $('#toast');
  t.textContent = msg;
  t.classList.add('visible');
  clearTimeout(t._hideTimer);
  t._hideTimer = setTimeout(() => t.classList.remove('visible'), ms);
}

/* ─────────────────────────────────────────────────────────────
   STAGE SIZING — keep preview stage matched to video aspect ratio
───────────────────────────────────────────────────────────── */
function sizeStageToVideo() {
  const pane = $('#previewPane');
  const vw = state.metadata?.width || video.videoWidth || 1280;
  const vh = state.metadata?.height || video.videoHeight || 720;
  const aspect = vw / vh;

  const paneW = pane.clientWidth - 32;
  const paneH = pane.clientHeight - 32;

  let stageW = paneW, stageH = paneW / aspect;
  if (stageH > paneH) { stageH = paneH; stageW = paneH * aspect; }

  previewStage.style.width = stageW + 'px';
  previewStage.style.height = stageH + 'px';
}
window.addEventListener('resize', rafThrottle(sizeStageToVideo));

/* ─────────────────────────────────────────────────────────────
   PLAYBACK
───────────────────────────────────────────────────────────── */

// A separate <audio> element mirrors the video's play/pause/seek state so
// the attached music track is actually audible in the editor preview —
// the video element only ever plays the original uploaded file's own
// audio, it has no way to mix in a second track on its own. This element
// is created once and its src/volume are updated whenever the music
// selection changes (upload, removal, volume slider).
const musicAudioEl = new Audio();
musicAudioEl.loop = true;   // mirrors the backend's -stream_loop -1 behavior
musicAudioEl.preload = 'auto';

function syncMusicAudioSource() {
  const wantedSrc = state.musicPath ? `/preview-music/${state.jobId}` : '';
  if (state.musicPath && musicAudioEl.dataset.srcFor !== state.musicPath) {
    musicAudioEl.src = wantedSrc;
    musicAudioEl.dataset.srcFor = state.musicPath;
    musicAudioEl.load();
  } else if (!state.musicPath && musicAudioEl.src) {
    musicAudioEl.pause();
    musicAudioEl.removeAttribute('src');
    musicAudioEl.dataset.srcFor = '';
  }
  musicAudioEl.volume = Math.max(0, Math.min(1, state.musicVolume));
}

$('#playPauseBtn').addEventListener('click', () => {
  if (video.paused) {
    video.play();
    if (state.musicPath) {
      syncMusicTimeTo(video.currentTime);
      musicAudioEl.play().catch(() => {});   // catch: browsers can reject autoplay until a user gesture — this click IS one, but guard anyway
    }
    setPlayPauseIcon(true);
  } else {
    video.pause();
    musicAudioEl.pause();
    setPlayPauseIcon(false);
  }
});
function setPlayPauseIcon(playing) {
  $('#playPauseBtn').textContent = playing ? '⏸' : '▶';
}

let _timeUpdatePending = false;
function onTimeUpdate() {
  // requestAnimationFrame-throttle the whole handler — timeupdate can fire
  // faster than the display can usefully redraw on some browsers/devices,
  // and there's no reason to do this work more than once per frame.
  if (_timeUpdatePending) return;
  _timeUpdatePending = true;
  requestAnimationFrame(() => {
    _timeUpdatePending = false;
    const t = video.currentTime;
    const dur = video.duration || state.metadata?.duration || 0;
    const timeText = `${fmtTime(t)} / ${fmtTime(dur)}`;

    // Skip redundant text writes — fmtTime rounds to whole seconds, so most
    // animation frames produce an identical string to the last one.
    const phEl = $('#playheadTime'), tbEl = $('#toolbarTime');
    if (phEl.textContent !== timeText) phEl.textContent = timeText;
    if (tbEl.textContent !== timeText) tbEl.textContent = timeText;

    movePlayheadLine(t);
    renderOverlaysForCurrentTime();
    followPlayheadIfNeeded(t);
  });
}

/**
 * During playback, keep the playhead within the visible scroll window —
 * scroll the timeline forward automatically when it's about to run off
 * the right edge, instead of leaving the user staring at a static view
 * while the actual position marker disappears off-screen.
 */
function followPlayheadIfNeeded(t) {
  if (video.paused) return;   // only auto-follow during active playback
  const el = $('#timelineScroll');
  const playheadX = 100 + t * state.pxPerSecond;
  const viewLeft = el.scrollLeft;
  const viewRight = viewLeft + el.clientWidth;

  if (playheadX > viewRight - 60) {
    el.scrollLeft = playheadX - el.clientWidth * 0.3;
  } else if (playheadX < viewLeft + 40) {
    el.scrollLeft = Math.max(0, playheadX - el.clientWidth * 0.3);
  }
}

function fmtTime(s) {
  s = Math.max(0, s || 0);
  const m = Math.floor(s / 60);
  const sec = Math.floor(s % 60);
  return `${m}:${sec.toString().padStart(2, '0')}`;
}

/* ─────────────────────────────────────────────────────────────
   OVERLAY RENDERING (preview pane) — shows stickers/captions
   active at the current playhead time, draggable/resizable.
───────────────────────────────────────────────────────────── */
const POSITION_PCT = {
  "top-left":      {x:2,  y:2},
  "top-center":    {x:50, y:2,  centerX:true},
  "top-right":     {x:98, y:2,  anchorRight:true},
  "center":        {x:50, y:50, centerX:true, centerY:true},
  "bottom-left":   {x:2,  y:98, anchorBottom:true},
  "bottom-center": {x:50, y:98, centerX:true, anchorBottom:true},
  "bottom-right":  {x:98, y:98, anchorRight:true, anchorBottom:true},
};
const CAPTION_POSITION_PCT = {
  "top-center":    {x:50, y:6,  centerX:true},
  "bottom-center": {x:50, y:92, centerX:true, anchorBottom:true},
  "left-center":   {x:4,  y:50, centerY:true},
  "right-center":  {x:96, y:50, centerY:true, anchorRight:true},
};

function activeStickersAt(t) {
  return state.timeline.filter(s => t >= s.start && t <= s.end);
}
function activeCaptionsAt(t) {
  if (!state.captionsEnabled) return [];
  return state.captions.filter(c => t >= c.start && t <= c.end);
}

// Track which sticker/caption elements currently exist in each layer,
// keyed by item id, so we only touch the DOM when the active SET changes
// (an item starts/ends) rather than rebuilding everything every tick.
const _liveStickerEls = new Map();   // id -> element
const _liveCaptionEls = new Map();   // id -> element

function renderOverlaysForCurrentTime() {
  const t = video.currentTime;
  diffLayer(stickerLayer, _liveStickerEls, activeStickersAt(t), buildStickerHandle, refreshStickerHandle);
  diffLayer(captionLayer, _liveCaptionEls, activeCaptionsAt(t), buildCaptionHandle, refreshCaptionHandle);
}

/**
 * Reconcile a layer's DOM children against the current active item list:
 *  - items no longer active get removed
 *  - items newly active get created
 *  - items still active get left in place but have their
 *    position/selection state refreshed in case it changed (drag, resize,
 *    style edit) without a full teardown/rebuild.
 */
function diffLayer(layerEl, liveMap, activeItems, buildFn, refreshFn) {
  const activeIds = new Set(activeItems.map(i => i.id));

  // Remove elements for items no longer active
  for (const [id, el] of liveMap) {
    if (!activeIds.has(id)) {
      el.remove();
      liveMap.delete(id);
    }
  }

  // Add or refresh elements for active items
  for (const item of activeItems) {
    let el = liveMap.get(item.id);
    if (!el) {
      el = buildFn(item);
      liveMap.set(item.id, el);
      layerEl.appendChild(el);
    } else {
      refreshFn(el, item);
    }
  }
}

function invalidateOverlayCaches() {
  // Call after structural changes (add/delete item, or any change that
  // should force a full rebuild on next render) so stale elements don't
  // linger with outdated content.
  _liveStickerEls.forEach(el => el.remove());
  _liveStickerEls.clear();
  _liveCaptionEls.forEach(el => el.remove());
  _liveCaptionEls.clear();
}

function resolveStickerRect(s) {
  // x/y/w/h are percentage-of-stage overrides set by dragging in the editor.
  // If not yet set, derive a starting position from the AI's named position + scale.
  if (s.x != null && s.y != null && s.w != null && s.h != null) {
    return { x: s.x, y: s.y, w: s.w, h: s.h };
  }
  const pct = POSITION_PCT[s.position] || POSITION_PCT["top-right"];
  const w = (s.scale || 0.3) * 100;
  const h = w; // square-ish default box; actual media aspect handled by object-fit:contain
  let x = pct.x, y = pct.y;
  if (pct.centerX) x = pct.x - w / 2; else if (pct.anchorRight) x = pct.x - w;
  if (pct.centerY) y = pct.y - h / 2; else if (pct.anchorBottom) y = pct.y - h;
  return { x: clampPct(x, w), y: clampPct(y, h), w, h };
}

function clampPct(v, size) { return Math.max(0, Math.min(100 - size, v)); }

// Apply a sticker's resolved rect to its element using `left/top/width/height`
// in percent (kept, since width/height-as-percent-of-parent has no GPU
// transform equivalent that's simpler than this) but skip the work
// entirely if nothing actually changed since last time — this is what
// makes repeated calls during idle playback cheap.
function applyStickerRect(el, rect, selected) {
  const cache = el._rectCache || {};
  if (cache.x !== rect.x || cache.y !== rect.y || cache.w !== rect.w || cache.h !== rect.h) {
    el.style.left = rect.x + '%';
    el.style.top = rect.y + '%';
    el.style.width = rect.w + '%';
    el.style.height = rect.h + '%';
    el._rectCache = rect;
  }
  if (cache.selected !== selected) {
    el.classList.toggle('selected', selected);
    el._rectCache = { ...(el._rectCache || rect), selected };
  }
}

function buildStickerHandle(s) {
  const rect = resolveStickerRect(s);
  const el = document.createElement('div');
  el.className = 'sticker-handle';
  el.dataset.id = s.id;

  const img = document.createElement('img');
  img.src = mediaPreviewUrl(s.gif);
  img.draggable = false;
  img.loading = 'eager';
  el.appendChild(img);
  el._img = img;

  const removeGrip = document.createElement('div');
  removeGrip.className = 'remove-grip';
  removeGrip.textContent = '×';
  removeGrip.addEventListener('click', (e) => { e.stopPropagation(); deleteSticker(s.id); });
  el.appendChild(removeGrip);

  const resizeGrip = document.createElement('div');
  resizeGrip.className = 'resize-grip';
  el.appendChild(resizeGrip);

  el.addEventListener('mousedown', (e) => startDragSticker(e, s, el));
  resizeGrip.addEventListener('mousedown', (e) => { e.stopPropagation(); startResizeSticker(e, s, el); });
  el.addEventListener('click', (e) => { e.stopPropagation(); selectItem(s.id, 'sticker'); });

  applyStickerRect(el, rect, state.selectedId === s.id);
  return el;
}

function refreshStickerHandle(el, s) {
  const rect = resolveStickerRect(s);
  applyStickerRect(el, rect, state.selectedId === s.id);
  // Image src rarely changes for an existing sticker, but guard cheaply anyway
  const wantedSrc = mediaPreviewUrl(s.gif);
  if (el._img && el._img.src !== wantedSrc && !el._img.src.endsWith(wantedSrc)) {
    el._img.src = wantedSrc;
  }
}

// CSS-side mirrors of the backend style presets (feature/renderVideo.py
// CAPTION_STYLE_PRESETS) so the editor preview visually matches what the
// final render will actually look like.
const CAPTION_CSS_PRESETS = {
  'classic':      { color: '#fff',    bg: 'rgba(0,0,0,.45)',     outline: '#000', outlineWidth: 2 },
  'bold-yellow':  { color: '#ffe600', bg: 'transparent',         outline: '#000', outlineWidth: 3 },
  'minimal':      { color: '#fff',    bg: 'transparent',         outline: '#000', outlineWidth: 1 },
  'boxed-dark':   { color: '#fff',    bg: 'rgba(0,0,0,.65)',     outline: 'transparent', outlineWidth: 0 },
  'boxed-light':  { color: '#111',    bg: 'rgba(255,255,255,.75)', outline: 'transparent', outlineWidth: 0 },
  'neon-pink':    { color: '#ff4fa3', bg: 'transparent',         outline: '#000', outlineWidth: 2 },
};
const CAPTION_CSS_FONTS = {
  'default':   "'Space Grotesk', sans-serif",
  'bold':      "'Space Grotesk', sans-serif",
  'condensed': "Arial Narrow, sans-serif",
  'serif':     "Georgia, 'Times New Roman', serif",
  'mono':      "'Space Mono', monospace",
  'comic':     "'Comic Sans MS', cursive",
};

// Build a cache key from everything that affects a caption's visual
// appearance/position, so refreshCaptionHandle can skip all DOM writes
// when nothing relevant has actually changed (the common case during
// idle playback, where this runs on every timeupdate tick).
function captionCacheKey(c, selected) {
  // Include every field that affects appearance — including the stage's
  // current pixel size, since font size is now computed relative to the
  // stage (portrait vs landscape need different absolute pixel sizes for
  // the same visual proportion). Without this, resizing the window or
  // switching between a portrait and landscape video wouldn't trigger a
  // re-render even though the correct font size changed underneath.
  const stageKey = `${previewStage.clientWidth}x${previewStage.clientHeight}`;
  return [c.position, c.style, c.font_family, c.font_color, c.font_size_pct, c.text, selected, stageKey].join('|');
}

function applyCaptionStyle(el, c, selected) {
  const key = captionCacheKey(c, selected);
  if (el._styleCacheKey === key) return;   // nothing changed — skip all writes
  el._styleCacheKey = key;

  const pct = CAPTION_POSITION_PCT[c.position] || CAPTION_POSITION_PCT["bottom-center"];
  let transform = '';
  if (pct.centerX) transform += ' translateX(-50%)';
  if (pct.centerY) transform += ' translateY(-50%)';
  if (pct.anchorRight) transform += ' translateX(-100%)';
  if (pct.anchorBottom) transform += ' translateY(-100%)';

  el.style.left = pct.x + '%';
  el.style.top = pct.y + '%';
  el.style.transform = transform.trim();
  el.textContent = c.text;
  el.classList.toggle('selected', selected);

  const preset = CAPTION_CSS_PRESETS[c.style || 'classic'] || CAPTION_CSS_PRESETS.classic;
  const fontFamily = CAPTION_CSS_FONTS[c.font_family || 'default'] || CAPTION_CSS_FONTS.default;
  const sizePct = c.font_size_pct ?? 100;

  // Font size relative to the STAGE's actual rendered pixel size, not the
  // page's base font-size. This mirrors the backend's render formula
  // (min(width,height) * a fixed fraction), so what you see in the editor
  // matches what gets burned into the final video — and so a narrow
  // portrait stage gets a proportionally smaller pixel size than a wide
  // landscape one, instead of both getting the same absolute em value.
  const stageMinDim = Math.min(previewStage.clientWidth || 360, previewStage.clientHeight || 640);
  const fontSizePx = Math.max(10, stageMinDim * 0.042 * (sizePct / 100));

  // Allow an individual color override on top of the preset (the "Color"
  // picker in the inspector), falling back to the preset's color otherwise.
  const fontColor = c.font_color || preset.color;

  el.style.background = preset.bg;
  el.style.color = fontColor;
  el.style.fontFamily = fontFamily;
  el.style.fontSize = fontSizePx + 'px';
  el.style.fontWeight = (c.font_family === 'bold') ? '700' : '600';
  el.style.webkitTextStroke = preset.outlineWidth > 0 ? `${Math.min(preset.outlineWidth, 2)}px ${preset.outline}` : 'none';
  el.style.padding = preset.bg === 'transparent' ? '0' : '6px 14px';

  // Let captions wrap onto multiple lines and size to the available width
  // instead of forcing a single line that gets ellipsis-truncated on
  // narrow (portrait) stages. max-width keeps long lines readable; the
  // box still won't overflow the stage edges thanks to the % positioning
  // plus this cap.
  el.style.whiteSpace = 'normal';
  el.style.wordBreak = 'break-word';
  el.style.textAlign = 'center';
  el.style.lineHeight = '1.25';
}

function buildCaptionHandle(c) {
  const el = document.createElement('div');
  el.className = 'caption-handle';
  el.dataset.id = c.id;

  el.addEventListener('mousedown', (e) => startDragCaption(e, c, el));
  el.addEventListener('click', (e) => { e.stopPropagation(); selectItem(c.id, 'caption'); });

  applyCaptionStyle(el, c, state.selectedId === c.id);
  return el;
}

function refreshCaptionHandle(el, c) {
  applyCaptionStyle(el, c, state.selectedId === c.id);
}

function mediaPreviewUrl(localPath) {
  // local_gif is a server filesystem path like temp/gifs/xyz.gif —
  // serve it through the static mount so <img> can load it directly.
  if (!localPath) return '';
  const cleaned = localPath.replace(/\\/g, '/').replace(/^\.?\//, '');
  return `/static/${cleaned}`;
}

/* ─────────────────────────────────────────────────────────────
   DRAG / RESIZE — sticker
───────────────────────────────────────────────────────────── */
/**
 * Wrap a mousemove handler so it only does real work once per animation
 * frame, no matter how many raw mousemove events the browser fires in
 * between (can be 60-240/sec on a fast mouse/high-polling-rate device).
 * This is the single biggest lag fix for drag/resize interactions.
 */
function rafThrottle(fn) {
  let pending = false;
  let lastEvent = null;
  return function throttled(ev) {
    lastEvent = ev;
    if (pending) return;
    pending = true;
    requestAnimationFrame(() => {
      pending = false;
      fn(lastEvent);
    });
  };
}

function startDragSticker(e, s, el) {
  e.preventDefault();
  selectItem(s.id, 'sticker');
  const stageRect = previewStage.getBoundingClientRect();
  const startX = e.clientX, startY = e.clientY;
  const rect = resolveStickerRect(s);
  const startXPct = rect.x, startYPct = rect.y;

  const onMove = rafThrottle((ev) => {
    const dxPct = ((ev.clientX - startX) / stageRect.width) * 100;
    const dyPct = ((ev.clientY - startY) / stageRect.height) * 100;
    const newX = clampPct(startXPct + dxPct, rect.w);
    const newY = clampPct(startYPct + dyPct, rect.h);
    el.style.left = newX + '%';
    el.style.top = newY + '%';
    s.x = newX; s.y = newY; s.w = rect.w; s.h = rect.h;
    el._rectCache = { x: newX, y: newY, w: rect.w, h: rect.h, selected: true };
  });
  function onUp() {
    document.removeEventListener('mousemove', onMove);
    document.removeEventListener('mouseup', onUp);
    markDirty();
    refreshInspectorIfSelected(s.id);
  }
  document.addEventListener('mousemove', onMove);
  document.addEventListener('mouseup', onUp);
}

function startResizeSticker(e, s, el) {
  e.preventDefault();
  selectItem(s.id, 'sticker');
  const stageRect = previewStage.getBoundingClientRect();
  const startX = e.clientX, startY = e.clientY;
  const rect = resolveStickerRect(s);
  const startW = rect.w, startH = rect.h;

  const onMove = rafThrottle((ev) => {
    const dxPct = ((ev.clientX - startX) / stageRect.width) * 100;
    const newW = Math.max(6, Math.min(70, startW + dxPct));
    const newH = newW; // keep square aspect for the bounding box
    el.style.width = newW + '%';
    el.style.height = newH + '%';
    s.x = rect.x; s.y = rect.y; s.w = newW; s.h = newH;
    el._rectCache = { x: rect.x, y: rect.y, w: newW, h: newH, selected: true };
  });
  function onUp() {
    document.removeEventListener('mousemove', onMove);
    document.removeEventListener('mouseup', onUp);
    // Derive a `scale` value from the resized width so the renderer (which
    // uses scale, not x/y/w/h) reflects the new size too.
    s.scale = Math.max(0.06, Math.min(0.7, s.w / 100));
    markDirty();
    refreshInspectorIfSelected(s.id);
  }
  document.addEventListener('mousemove', onMove);
  document.addEventListener('mouseup', onUp);
}

/* ─────────────────────────────────────────────────────────────
   DRAG — caption (position only, snaps to nearest named zone)
───────────────────────────────────────────────────────────── */
function startDragCaption(e, c, el) {
  e.preventDefault();
  selectItem(c.id, 'caption');
  const stageRect = previewStage.getBoundingClientRect();

  const onMove = rafThrottle((ev) => {
    const xPct = ((ev.clientX - stageRect.left) / stageRect.width) * 100;
    const yPct = ((ev.clientY - stageRect.top) / stageRect.height) * 100;
    el.style.left = xPct + '%';
    el.style.top = yPct + '%';
    el.style.transform = 'translate(-50%,-50%)';
    c._dragX = xPct; c._dragY = yPct;
  });
  function onUp() {
    document.removeEventListener('mousemove', onMove);
    document.removeEventListener('mouseup', onUp);
    if (c._dragX != null) {
      c.position = snapCaptionPosition(c._dragX, c._dragY);
      delete c._dragX; delete c._dragY;
      // Force a real re-apply next render even though cache-relevant fields
      // (style/font/text) didn't change — only position did, via direct
      // style writes during drag that bypassed applyCaptionStyle's cache.
      el._styleCacheKey = null;
      renderOverlaysForCurrentTime();
      markDirty();
      refreshInspectorIfSelected(c.id);
    }
  }
  document.addEventListener('mousemove', onMove);
  document.addEventListener('mouseup', onUp);
}

function snapCaptionPosition(xPct, yPct) {
  // Snap a free-dragged point to the nearest of the 4 supported caption zones
  let best = "bottom-center", bestDist = Infinity;
  for (const [name, pct] of Object.entries(CAPTION_POSITION_PCT)) {
    const d = Math.hypot(xPct - pct.x, yPct - pct.y);
    if (d < bestDist) { bestDist = d; best = name; }
  }
  return best;
}

/* ─────────────────────────────────────────────────────────────
   SELECTION + INSPECTOR PANEL
───────────────────────────────────────────────────────────── */
function selectItem(id, type) {
  state.selectedId = id;
  state.selectedType = type;
  renderOverlaysForCurrentTime();
  renderTimelineTracks();
  updateClipToolbarVisibility();
  switchTab('inspect');
  renderInspector();
}

function deselect() {
  state.selectedId = null;
  state.selectedType = null;
  renderOverlaysForCurrentTime();
  renderTimelineTracks();
  updateClipToolbarVisibility();
  renderInspector();
}
previewStage.addEventListener('click', (e) => { if (e.target === previewStage) deselect(); });

function refreshInspectorIfSelected(id) {
  if (state.selectedId === id) renderInspector();
}

function findSticker(id) { return state.timeline.find(s => s.id === id); }
function findCaption(id) { return state.captions.find(c => c.id === id); }
function findVideoSegment(id) { return state.videoSegments.find(v => v.id === id); }

/**
 * Show/hide the split/cut/delete/duplicate toolbar based on whether
 * something is currently selected, and disable actions that don't make
 * sense for the selected item's type (e.g. you can duplicate a video
 * segment but cutting the only segment to zero would leave nothing).
 */
function updateClipToolbarVisibility() {
  const toolbar = $('#clipToolbar');
  if (!state.selectedId || state.selectedType === 'music') {
    toolbar.style.display = 'none';
    return;
  }
  toolbar.style.display = 'flex';
}

function renderInspector() {
  const body = $('#panelBody');
  if (!state.selectedId) {
    body.innerHTML = '<div class="panel-empty">Select a sticker or caption on the video<br>or in the timeline below to edit it.</div>';
    return;
  }

  if (state.selectedType === 'sticker') {
    const s = findSticker(state.selectedId);
    if (!s) return deselect();
    body.innerHTML = stickerInspectorHTML(s);
    wireStickerInspector(s);
  } else if (state.selectedType === 'caption') {
    const c = findCaption(state.selectedId);
    if (!c) return deselect();
    body.innerHTML = captionInspectorHTML(c);
    wireCaptionInspector(c);
  } else if (state.selectedType === 'video') {
    const v = findVideoSegment(state.selectedId);
    if (!v) return deselect();
    body.innerHTML = videoSegmentInspectorHTML(v);
    wireVideoSegmentInspector(v);
  } else {
    body.innerHTML = '<div class="panel-empty">Nothing selected.</div>';
  }
}

function videoSegmentInspectorHTML(v) {
  const dur = state.metadata?.duration || 60;
  return `
    <div class="field-group">
      <span class="field-label">Video Segment</span>
      <p style="font-size:0.78rem;color:var(--muted);line-height:1.5;">
        This is a piece of your original video. Use Split to cut it at the playhead, or trim its start/end below.
      </p>
    </div>
    <div class="field-group">
      <span class="field-label">Timing (seconds)</span>
      <div class="field-row">
        <input type="number" id="insp-vid-start" min="0" max="${dur}" step="0.1" value="${v.start}">
        <input type="number" id="insp-vid-end" min="0" max="${dur}" step="0.1" value="${v.end}">
      </div>
    </div>
  `;
}

function wireVideoSegmentInspector(v) {
  $('#insp-vid-start').addEventListener('change', (e) => {
    v.start = parseFloat(e.target.value) || 0;
    refreshAfterClipEdit();
  });
  $('#insp-vid-end').addEventListener('change', (e) => {
    v.end = parseFloat(e.target.value) || v.start + 1;
    refreshAfterClipEdit();
  });
}

function stickerInspectorHTML(s) {
  const dur = state.metadata?.duration || 60;
  return `
    <div class="field-group">
      <span class="field-label">Preview</span>
      <div style="width:80px;height:80px;border-radius:8px;overflow:hidden;background:var(--surface2);border:1px solid var(--border);">
        <img src="${mediaPreviewUrl(s.gif)}" style="width:100%;height:100%;object-fit:contain;">
      </div>
    </div>
    <div class="field-group">
      <span class="field-label">Timing (seconds)</span>
      <div class="field-row">
        <input type="number" id="insp-start" min="0" max="${dur}" step="0.1" value="${s.start}">
        <input type="number" id="insp-end" min="0" max="${dur}" step="0.1" value="${s.end}">
      </div>
    </div>
    <div class="field-group">
      <span class="field-label">Size — ${Math.round((s.scale||0.3)*100)}%</span>
      <input type="range" id="insp-scale" min="6" max="70" value="${Math.round((s.scale||0.3)*100)}">
    </div>
    <div class="field-group">
      <span class="field-label">Snap to position</span>
      <div class="position-grid" id="insp-position-grid">
        ${POSITIONS.map(p => `<button class="position-cell ${s.position===p?'active':''}" data-pos="${p}"><span class="pip"></span></button>`).join('')}
      </div>
    </div>
    <button class="btn btn-danger-ghost btn-sm" id="insp-delete" style="width:100%;justify-content:center;margin-top:6px;">🗑 Remove sticker</button>
  `;
}

function wireStickerInspector(s) {
  $('#insp-start').addEventListener('change', (e) => {
    s.start = parseFloat(e.target.value) || 0;
    markDirty(); renderTimelineTracks(); renderOverlaysForCurrentTime();
  });
  $('#insp-end').addEventListener('change', (e) => {
    s.end = parseFloat(e.target.value) || s.start + 1;
    markDirty(); renderTimelineTracks(); renderOverlaysForCurrentTime();
  });
  $('#insp-scale').addEventListener('input', (e) => {
    s.scale = parseInt(e.target.value) / 100;
    // Clear manual x/y/w/h so the box re-derives from the new scale + named position
    delete s.x; delete s.y; delete s.w; delete s.h;
    $('.field-label', $('#panelBody')).textContent; // no-op, keep linter calm
    renderOverlaysForCurrentTime();
    markDirty();
  });
  $$('#insp-position-grid .position-cell').forEach(btn => {
    btn.addEventListener('click', () => {
      s.position = btn.dataset.pos;
      delete s.x; delete s.y; delete s.w; delete s.h;
      renderInspector();
      renderOverlaysForCurrentTime();
      renderTimelineTracks();
      markDirty();
    });
  });
  $('#insp-delete').addEventListener('click', () => deleteSticker(s.id));
}

const CAPTION_STYLE_PRESETS = [
  { id: 'classic',      label: 'Classic',      preview: { color: '#fff', bg: 'rgba(0,0,0,.45)', outline: '#000' } },
  { id: 'bold-yellow',  label: 'Bold Yellow',  preview: { color: '#ffe600', bg: 'transparent',   outline: '#000' } },
  { id: 'minimal',      label: 'Minimal',      preview: { color: '#fff', bg: 'transparent',      outline: '#000' } },
  { id: 'boxed-dark',   label: 'Boxed Dark',   preview: { color: '#fff', bg: 'rgba(0,0,0,.65)',  outline: 'transparent' } },
  { id: 'boxed-light',  label: 'Boxed Light',  preview: { color: '#111', bg: 'rgba(255,255,255,.75)', outline: 'transparent' } },
  { id: 'neon-pink',    label: 'Neon Pink',    preview: { color: '#ff4fa3', bg: 'transparent',   outline: '#000' } },
];

const FONT_FAMILIES = [
  { id: 'default',   label: 'Sans (default)' },
  { id: 'bold',      label: 'Sans Bold' },
  { id: 'condensed', label: 'Condensed' },
  { id: 'serif',     label: 'Serif' },
  { id: 'mono',      label: 'Monospace' },
  { id: 'comic',     label: 'Playful' },
];

function captionInspectorHTML(c) {
  const dur = state.metadata?.duration || 60;
  const currentStyle = c.style || 'classic';
  const currentFamily = c.font_family || 'default';
  const sizePct = c.font_size_pct ?? 100;

  return `
    <div class="field-group">
      <span class="field-label">Text</span>
      <textarea id="insp-cap-text">${escapeHtml(c.text)}</textarea>
    </div>
    <div class="field-group">
      <span class="field-label">Timing (seconds)</span>
      <div class="field-row">
        <input type="number" id="insp-cap-start" min="0" max="${dur}" step="0.1" value="${c.start}">
        <input type="number" id="insp-cap-end" min="0" max="${dur}" step="0.1" value="${c.end}">
      </div>
    </div>
    <div class="field-group">
      <span class="field-label">Position</span>
      <div class="field-row" style="flex-wrap:wrap;">
        ${CAPTION_POSITIONS.map(p => `<button class="btn btn-ghost btn-sm cap-pos-btn ${c.position===p?'btn-primary':''}" data-pos="${p}" style="flex:1 1 45%;margin-bottom:6px;">${p.replace('-',' ')}</button>`).join('')}
      </div>
    </div>
    <div class="field-group">
      <span class="field-label">Style</span>
      <div class="style-swatch-grid">
        ${CAPTION_STYLE_PRESETS.map(s => `
          <button class="style-swatch ${currentStyle===s.id?'active':''}" data-style="${s.id}" title="${s.label}">
            <span class="swatch-preview" style="background:${s.preview.bg==='transparent'?'#2a2a3d':s.preview.bg};color:${s.preview.color};-webkit-text-stroke:1px ${s.preview.outline};">Aa</span>
            <span class="swatch-label">${s.label}</span>
          </button>
        `).join('')}
      </div>
    </div>
    <div class="field-group">
      <span class="field-label">Font</span>
      <select id="insp-cap-font">
        ${FONT_FAMILIES.map(f => `<option value="${f.id}" ${currentFamily===f.id?'selected':''}>${f.label}</option>`).join('')}
      </select>
    </div>
    <div class="field-group">
      <span class="field-label">Text Color</span>
      <div class="color-picker-row">
        <input type="color" id="insp-cap-color" value="${currentFontColorHex(c)}">
        <div class="color-swatches">
          ${['#ffffff','#000000','#ffe600','#ff4fa3','#4af79a','#7c6af7'].map(hex =>
            `<button class="color-swatch" data-color="${hex}" style="background:${hex};" title="${hex}"></button>`
          ).join('')}
        </div>
        ${c.font_color ? '<button class="btn btn-ghost btn-sm" id="insp-cap-color-reset" style="margin-top:6px;width:100%;">Reset to style default</button>' : ''}
      </div>
    </div>
    <div class="field-group">
      <span class="field-label">Size — <span class="range-val">${sizePct}%</span></span>
      <input type="range" id="insp-cap-size" min="40" max="220" value="${sizePct}">
    </div>
    <button class="btn btn-danger-ghost btn-sm" id="insp-cap-delete" style="width:100%;justify-content:center;margin-top:6px;">🗑 Remove caption</button>
  `;
}

// Resolve the current effective color as a hex string for the <input type="color">
// element, which only accepts #rrggbb — falls back to the active style
// preset's color (converted from its CSS color value) when no manual
// override is set.
function currentFontColorHex(c) {
  if (c.font_color && /^#[0-9a-fA-F]{6}$/.test(c.font_color)) return c.font_color;
  const preset = CAPTION_CSS_PRESETS[c.style || 'classic'] || CAPTION_CSS_PRESETS.classic;
  return cssColorToHex(preset.color);
}

function cssColorToHex(cssColor) {
  // Cheap named-color -> hex map for the handful of colors our presets use;
  // falls back to white if something unexpected comes through.
  const known = { '#fff': '#ffffff', '#111': '#111111', '#ff4fa3': '#ff4fa3' };
  if (known[cssColor]) return known[cssColor];
  if (/^#[0-9a-fA-F]{6}$/.test(cssColor)) return cssColor;
  return '#ffffff';
}

function wireCaptionInspector(c) {
  $('#insp-cap-text').addEventListener('input', (e) => {
    c.text = e.target.value;
    markDirty(); renderTimelineTracks(); renderOverlaysForCurrentTime();
  });
  $('#insp-cap-start').addEventListener('change', (e) => {
    c.start = parseFloat(e.target.value) || 0;
    markDirty(); renderTimelineTracks(); renderOverlaysForCurrentTime();
  });
  $('#insp-cap-end').addEventListener('change', (e) => {
    c.end = parseFloat(e.target.value) || c.start + 1;
    markDirty(); renderTimelineTracks(); renderOverlaysForCurrentTime();
  });
  $$('.cap-pos-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      c.position = btn.dataset.pos;
      renderInspector(); renderOverlaysForCurrentTime();
      markDirty();
    });
  });
  $$('.style-swatch').forEach(btn => {
    btn.addEventListener('click', () => {
      c.style = btn.dataset.style;
      delete c.font_color; delete c.border_color; delete c.border_width; delete c.box; delete c.box_color;
      renderInspector(); renderOverlaysForCurrentTime();
      markDirty();
    });
  });
  $('#insp-cap-font').addEventListener('change', (e) => {
    c.font_family = e.target.value;
    markDirty(); renderOverlaysForCurrentTime();
  });
  $('#insp-cap-color').addEventListener('input', (e) => {
    c.font_color = e.target.value;
    renderInspector();
    renderOverlaysForCurrentTime();
    markDirty();
  });
  $$('.color-swatch').forEach(btn => {
    btn.addEventListener('click', () => {
      c.font_color = btn.dataset.color;
      renderInspector();
      renderOverlaysForCurrentTime();
      markDirty();
    });
  });
  const colorReset = $('#insp-cap-color-reset');
  if (colorReset) {
    colorReset.addEventListener('click', () => {
      delete c.font_color;
      renderInspector();
      renderOverlaysForCurrentTime();
      markDirty();
    });
  }
  $('#insp-cap-size').addEventListener('input', (e) => {
    c.font_size_pct = parseInt(e.target.value);
    renderInspector();
    renderOverlaysForCurrentTime();
    markDirty();
  });
  $('#insp-cap-delete').addEventListener('click', () => deleteCaption(c.id));
}

function escapeHtml(s) {
  return (s || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

function deleteSticker(id) {
  state.timeline = state.timeline.filter(s => s.id !== id);
  if (state.selectedId === id) deselect();
  renderOverlaysForCurrentTime(); renderTimelineTracks();
  $('#jobStatus').textContent = `${state.timeline.length} sticker(s) · ${state.captions.length} caption(s)`;
  markDirty();
}
function deleteCaption(id) {
  state.captions = state.captions.filter(c => c.id !== id);
  if (state.selectedId === id) deselect();
  renderOverlaysForCurrentTime(); renderTimelineTracks();
  $('#jobStatus').textContent = `${state.timeline.length} sticker(s) · ${state.captions.length} caption(s)`;
  markDirty();
}

/* ─────────────────────────────────────────────────────────────
   CLIP ACTIONS — split / cut / delete / duplicate
   Works generically across sticker, caption, and video-segment clips
   (music is excluded — its timing is derived, not independently editable).
───────────────────────────────────────────────────────────── */

// Map a track type to its backing array + a generator for a fresh unique id,
// so split/duplicate/delete can be written once instead of three times.
function collectionFor(type) {
  if (type === 'sticker') return { list: state.timeline, idPrefix: 'stk' };
  if (type === 'caption') return { list: state.captions, idPrefix: 'cap' };
  if (type === 'video')   return { list: state.videoSegments, idPrefix: 'vidseg' };
  return null;
}

function newId(prefix) {
  return `${prefix}_${Math.random().toString(36).slice(2, 10)}`;
}

function currentSelection() {
  if (!state.selectedId || !state.selectedType) return null;
  const coll = collectionFor(state.selectedType);
  if (!coll) return null;
  const item = coll.list.find(i => i.id === state.selectedId);
  if (!item) return null;
  return { type: state.selectedType, item, list: coll.list, idPrefix: coll.idPrefix };
}

/**
 * Split the selected clip into two at the current playhead position.
 * The first half keeps the original id (so any external references stay
 * valid); the second half gets a freshly generated id and a duplicated
 * copy of every other field (style, position, scale, etc.) so both halves
 * look identical except for their time range until edited independently.
 */
function splitSelectedAtPlayhead() {
  const sel = currentSelection();
  if (!sel) return;
  const t = video.currentTime;

  if (t <= sel.item.start + 0.05 || t >= sel.item.end - 0.05) {
    showToast('Move the playhead inside the clip to split it');
    return;
  }

  const secondHalf = { ...sel.item, id: newId(sel.idPrefix), start: Math.round(t * 10) / 10 };
  sel.item.end = Math.round(t * 10) / 10;

  // For video segments, label the pieces so it's clear they're split parts
  if (sel.type === 'video') {
    sel.item.label = 'Video (part)';
    secondHalf.label = 'Video (part)';
  }

  const idx = sel.list.indexOf(sel.item);
  sel.list.splice(idx + 1, 0, secondHalf);

  refreshAfterClipEdit();
  selectItem(secondHalf.id, sel.type);   // select the new right-hand piece
  showToast('Split at ' + fmtTime(t));
}

/**
 * Duplicate the selected clip, placing the copy immediately after the
 * original (back-to-back in time) so it's easy to see and immediately
 * drag into its intended new position.
 */
function duplicateSelected() {
  const sel = currentSelection();
  if (!sel) return;

  const duration = sel.item.end - sel.item.start;
  const newStart = Math.min(totalDuration() - duration, sel.item.end);
  const copy = {
    ...sel.item,
    id: newId(sel.idPrefix),
    start: Math.round(newStart * 10) / 10,
    end: Math.round((newStart + duration) * 10) / 10,
  };

  const idx = sel.list.indexOf(sel.item);
  sel.list.splice(idx + 1, 0, copy);

  refreshAfterClipEdit();
  selectItem(copy.id, sel.type);
  showToast('Duplicated');
}

/**
 * Cut = copy the clip's data to an in-memory clipboard, then delete it.
 * A subsequent "Duplicate" on a different clip won't use this clipboard
 * (duplicate always copies the currently-selected item) — this clipboard
 * exists so cut feels meaningfully different from delete, matching what
 * "cut" means in any other editor (the data is held, not just discarded).
 */
let _clipClipboard = null;

function cutSelected() {
  const sel = currentSelection();
  if (!sel) return;
  _clipClipboard = { type: sel.type, data: { ...sel.item } };
  deleteSelected({ skipConfirm: true });
  showToast('Cut — use Duplicate on another clip or re-add manually to paste');
}

/**
 * Delete the selected clip. For video segments, refuses to delete the
 * last remaining segment — a video with zero segments makes no sense to
 * render, so at least one must always remain (trim it down to almost
 * nothing instead if the goal is to effectively remove it).
 */
function deleteSelected({ skipConfirm = false } = {}) {
  const sel = currentSelection();
  if (!sel) return;

  if (sel.type === 'video' && sel.list.length <= 1) {
    showToast("Can't delete the only video segment — trim it instead");
    return;
  }

  const idx = sel.list.indexOf(sel.item);
  sel.list.splice(idx, 1);

  deselect();
  refreshAfterClipEdit();
  if (!skipConfirm) showToast('Deleted');
}

function refreshAfterClipEdit() {
  renderOverlaysForCurrentTime();
  renderTimelineTracks();
  $('#jobStatus').textContent = `${state.timeline.length} sticker(s) · ${state.captions.length} caption(s)`;
  markDirty();
}

// Wire the toolbar buttons
$('#ctbSplit').addEventListener('click', splitSelectedAtPlayhead);
$('#ctbDuplicate').addEventListener('click', duplicateSelected);
$('#ctbCut').addEventListener('click', cutSelected);
$('#ctbDelete').addEventListener('click', () => deleteSelected());

// Keyboard shortcuts — standard editor conventions, only active when not
// typing in a text field (so they don't interfere with caption text edits).
document.addEventListener('keydown', (e) => {
  const tag = (e.target.tagName || '').toLowerCase();
  if (tag === 'input' || tag === 'textarea') return;
  if (!state.selectedId) return;

  if (e.key === 'Delete' || e.key === 'Backspace') { e.preventDefault(); deleteSelected(); }
  else if (e.key === 's' && !e.metaKey && !e.ctrlKey) { splitSelectedAtPlayhead(); }
  else if (e.key === 'd' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); duplicateSelected(); }
  else if (e.key === 'x' && (e.metaKey || e.ctrlKey)) { cutSelected(); }
});

/* ─────────────────────────────────────────────────────────────
   PANEL TABS
───────────────────────────────────────────────────────────── */
$$('.panel-tab').forEach(tab => {
  tab.addEventListener('click', () => switchTab(tab.dataset.tab));
});
function switchTab(name) {
  $$('.panel-tab').forEach(t => t.classList.toggle('active', t.dataset.tab === name));
  if (name === 'inspect') renderInspector();
  else if (name === 'add-sticker') renderAddStickerTab();
  else if (name === 'captions-list') renderCaptionsListTab();
  else if (name === 'filters') renderFiltersTab();
  else if (name === 'music') renderMusicTab();
}

/* ─────────────────────────────────────────────────────────────
   ADD STICKER TAB — live search + add to timeline
───────────────────────────────────────────────────────────── */
function renderAddStickerTab() {
  const body = $('#panelBody');
  body.innerHTML = `
    <div class="search-row">
      <input type="text" id="sticker-search-input" placeholder="Search stickers… e.g. mind blown">
      <button class="btn btn-primary btn-sm" id="sticker-search-btn">Search</button>
    </div>
    <div class="sticker-results" id="sticker-results"></div>
  `;
  const input = $('#sticker-search-input');
  const doSearch = () => searchStickers(input.value.trim());
  $('#sticker-search-btn').addEventListener('click', doSearch);
  input.addEventListener('keydown', (e) => { if (e.key === 'Enter') doSearch(); });
}

async function searchStickers(query) {
  if (!query) return;
  const results = $('#sticker-results');
  results.innerHTML = '<div class="panel-empty" style="grid-column:1/4;">Searching…</div>';
  try {
    const res = await fetch('/search-stickers', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ query })
    });
    if (!res.ok) throw new Error((await res.json()).detail || 'Search failed');
    const data = await res.json();
    if (!data.results.length) {
      results.innerHTML = '<div class="panel-empty" style="grid-column:1/4;">No results. Try another search.</div>';
      return;
    }
    results.innerHTML = '';
    data.results.forEach(r => {
      const cell = document.createElement('div');
      cell.className = 'sticker-result';
      cell.innerHTML = `<img src="${r.url}" loading="lazy"><div class="add-badge">+</div>`;
      cell.addEventListener('click', () => addStickerFromSearch(r));
      results.appendChild(cell);
    });
  } catch (err) {
    results.innerHTML = `<div class="panel-empty" style="grid-column:1/4;">${escapeHtml(err.message)}</div>`;
  }
}

async function addStickerFromSearch(result) {
  showToast('Adding sticker…');
  try {
    const res = await fetch('/download-sticker', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({ url: result.url })
    });
    if (!res.ok) throw new Error((await res.json()).detail || 'Download failed');
    const data = await res.json();

    const t = video.currentTime;
    const newSticker = {
      id: 'stk_' + Math.random().toString(36).slice(2, 10),
      start: Math.round(t * 10) / 10,
      end: Math.round((t + 3) * 10) / 10,
      gif: data.local_path,
      position: 'top-right',
      scale: 0.3,
    };
    state.timeline.push(newSticker);
    renderOverlaysForCurrentTime();
    renderTimelineTracks();
    $('#jobStatus').textContent = `${state.timeline.length} sticker(s) · ${state.captions.length} caption(s)`;
    markDirty();
    selectItem(newSticker.id, 'sticker');
    showToast('Sticker added at ' + fmtTime(t));
  } catch (err) {
    showToast('Failed to add sticker: ' + err.message);
  }
}

/* ─────────────────────────────────────────────────────────────
   CAPTIONS LIST TAB
───────────────────────────────────────────────────────────── */
function renderCaptionsListTab() {
  const body = $('#panelBody');
  if (!state.captions.length) {
    body.innerHTML = `
      <div class="panel-empty">No captions yet.</div>
      <button class="btn btn-primary btn-sm" id="add-caption-btn" style="width:100%;justify-content:center;margin-top:10px;">+ Add caption at playhead</button>
    `;
  } else {
    body.innerHTML = `
      <button class="btn btn-primary btn-sm" id="add-caption-btn" style="width:100%;justify-content:center;margin-bottom:14px;">+ Add caption at playhead</button>
      ${state.captions.map(c => `
        <div class="field-group" style="background:var(--surface2);border:1px solid var(--border);border-radius:8px;padding:10px;cursor:pointer;" data-cap-id="${c.id}">
          <div style="font-family:var(--mono);font-size:0.66rem;color:var(--muted);margin-bottom:4px;">${fmtTime(c.start)} – ${fmtTime(c.end)} · ${c.position}</div>
          <div style="font-size:0.8rem;">${escapeHtml(c.text)}</div>
        </div>
      `).join('')}
    `;
    $$('[data-cap-id]').forEach(row => {
      row.addEventListener('click', () => {
        const c = findCaption(row.dataset.capId);
        seekTo(c.start);
        selectItem(c.id, 'caption');
      });
    });
  }
  $('#add-caption-btn').addEventListener('click', addCaptionAtPlayhead);
}

function addCaptionAtPlayhead() {
  const t = video.currentTime;
  const newCaption = {
    id: 'cap_' + Math.random().toString(36).slice(2, 10),
    start: Math.round(t * 10) / 10,
    end: Math.round((t + 2.5) * 10) / 10,
    text: 'New caption',
    position: 'bottom-center',
  };
  state.captions.push(newCaption);
  state.captionsEnabled = true;
  $('#captionsToggleBtn').style.opacity = '1';
  renderOverlaysForCurrentTime();
  renderTimelineTracks();
  $('#jobStatus').textContent = `${state.timeline.length} sticker(s) · ${state.captions.length} caption(s)`;
  markDirty();
  switchTab('inspect');
  selectItem(newCaption.id, 'caption');
}

/* ─────────────────────────────────────────────────────────────
   FILTERS TAB — color grading, mirrors backend VIDEO_FILTER_PRESETS
───────────────────────────────────────────────────────────── */

// CSS filter() approximations of each backend FFmpeg preset, purely for
// the live preview — the actual render uses the real FFmpeg eq/colorbalance
// filters server-side. These don't need to match exactly, just give a
// reasonable sense of the look before committing to a render.
const FILTER_PRESETS = [
  { id: 'none',    label: 'None',    css: 'none' },
  { id: 'warm',    label: 'Warm',    css: 'saturate(1.25) sepia(0.12) brightness(1.03)' },
  { id: 'cool',    label: 'Cool',    css: 'saturate(1.05) hue-rotate(-8deg) brightness(1.02)' },
  { id: 'vintage', label: 'Vintage', css: 'saturate(0.7) sepia(0.25) contrast(1.05) brightness(1.0)' },
  { id: 'bw',      label: 'B&W',     css: 'grayscale(1) contrast(1.1)' },
  { id: 'vivid',   label: 'Vivid',   css: 'saturate(1.5) contrast(1.15)' },
  { id: 'moody',   label: 'Moody',   css: 'saturate(0.85) contrast(1.18) brightness(0.92)' },
  { id: 'soft',    label: 'Soft',    css: 'saturate(0.95) contrast(0.9) brightness(1.03) blur(0.3px)' },
];

function renderFiltersTab() {
  const body = $('#panelBody');
  body.innerHTML = `
    <div class="field-group">
      <span class="field-label">Color Filter</span>
      <div class="filter-grid">
        ${FILTER_PRESETS.map(f => `
          <button class="filter-card ${state.videoFilter===f.id?'active':''}" data-filter="${f.id}">
            <div class="filter-swatch" style="filter:${f.css};"></div>
            <span class="filter-name">${f.label}</span>
          </button>
        `).join('')}
      </div>
    </div>
    <p style="font-size:0.7rem;color:var(--muted);margin-top:4px;line-height:1.5;">
      Preview is an approximation — the exported video uses the real color grading, which may look slightly different from this swatch.
    </p>
  `;
  $$('.filter-card').forEach(btn => {
    btn.addEventListener('click', () => {
      state.videoFilter = btn.dataset.filter;
      applyFilterPreviewToVideo();
      renderFiltersTab();
      markDirty();
      showToast(`Filter set to "${FILTER_PRESETS.find(f=>f.id===state.videoFilter)?.label}"`);
    });
  });
}

function applyFilterPreviewToVideo() {
  const preset = FILTER_PRESETS.find(f => f.id === state.videoFilter);
  video.style.filter = preset ? preset.css : 'none';
}

/* ─────────────────────────────────────────────────────────────
   MUSIC TAB — upload background music + volume controls
───────────────────────────────────────────────────────────── */
function renderMusicTab() {
  const body = $('#panelBody');

  const trackRowHtml = state.musicPath ? `
    <div class="music-track-row">
      <span class="music-icon">🎵</span>
      <span class="music-name">${escapeHtml(state.musicName || 'Background track')}</span>
      <span class="music-remove" id="music-remove-btn" title="Remove">×</span>
    </div>
    <div class="field-group" style="margin-top:16px;">
      <span class="field-label">Music Volume — <span class="range-val">${Math.round(state.musicVolume*100)}%</span></span>
      <input type="range" id="music-volume-slider" min="0" max="100" value="${Math.round(state.musicVolume*100)}">
    </div>
    <div class="field-group">
      <span class="field-label">Original Audio Volume — <span class="range-val">${Math.round(state.originalAudioVolume*100)}%</span></span>
      <input type="range" id="orig-volume-slider" min="0" max="100" value="${Math.round(state.originalAudioVolume*100)}">
    </div>
  ` : '';

  body.innerHTML = `
    <div class="field-group">
      <span class="field-label">Background Music</span>
      <div class="music-upload-zone" id="music-upload-zone">
        <input type="file" id="music-file-input" accept=".mp3,.wav,.m4a,.aac,.ogg">
        🎵 Drop an audio file or click to upload
      </div>
      ${trackRowHtml}
    </div>
    <p style="font-size:0.7rem;color:var(--muted);margin-top:4px;line-height:1.5;">
      Music loops automatically to match your video's length. Lower the original audio volume if your video has dialogue you still want to hear under the music.
    </p>
  `;

  $('#music-file-input').addEventListener('change', (e) => {
    const file = e.target.files[0];
    if (file) uploadMusicFile(file);
  });

  const removeBtn = $('#music-remove-btn');
  if (removeBtn) {
    removeBtn.addEventListener('click', () => {
      state.musicPath = null;
      state.musicName = null;
      syncMusicAudioSource();
      renderMusicTab();
      renderTimelineTracks();
      markDirty();
      showToast('Music removed');
    });
  }

  const musicSlider = $('#music-volume-slider');
  if (musicSlider) {
    musicSlider.addEventListener('input', (e) => {
      state.musicVolume = parseInt(e.target.value) / 100;
      musicAudioEl.volume = state.musicVolume;
      renderMusicTab();
      markDirty();
    });
  }

  const origSlider = $('#orig-volume-slider');
  if (origSlider) {
    origSlider.addEventListener('input', (e) => {
      state.originalAudioVolume = parseInt(e.target.value) / 100;
      video.volume = state.originalAudioVolume;
      renderMusicTab();
      markDirty();
    });
  }
}

async function uploadMusicFile(file) {
  showToast('Uploading music…');
  try {
    const fd = new FormData();
    fd.append('file', file);
    const res = await fetch('/upload-music', { method: 'POST', body: fd });
    if (!res.ok) throw new Error((await res.json()).detail || 'Upload failed');
    const data = await res.json();

    state.musicPath = data.music_path;
    state.musicName = data.filename;
    // Default original-audio volume down a bit when music is first added,
    // so dialogue/ambient sound doesn't immediately fight the new track —
    // the user can still raise it back up via the slider.
    if (state.originalAudioVolume === 1.0) {
      state.originalAudioVolume = 0.7;
      video.volume = 0.7;
    }

    // The /preview-music endpoint reads music_path from the SERVER-SIDE job
    // record, which only knows about state changes after a save — so we
    // must save immediately here rather than waiting for the normal 1.2s
    // autosave debounce, otherwise the very next syncMusicAudioSource()
    // call would 404 trying to preview music the server doesn't know about yet.
    state.dirty = true;
    await saveTimelineToServer();

    syncMusicAudioSource();
    renderMusicTab();
    renderTimelineTracks();
    showToast('Music added — it will loop to match your video length. Press play to preview it.');
  } catch (err) {
    showToast('Music upload failed: ' + err.message);
  }
}

/* ─────────────────────────────────────────────────────────────
   CAPTIONS GLOBAL TOGGLE
───────────────────────────────────────────────────────────── */
$('#captionsToggleBtn').addEventListener('click', () => {
  state.captionsEnabled = !state.captionsEnabled;
  $('#captionsToggleBtn').style.opacity = state.captionsEnabled ? '1' : '0.4';
  renderOverlaysForCurrentTime();
  renderTimelineTracks();
  markDirty();
  showToast(state.captionsEnabled ? 'Captions enabled' : 'Captions disabled');
});

/* ─────────────────────────────────────────────────────────────
   TIMELINE — ruler + draggable/resizable clip blocks
───────────────────────────────────────────────────────────── */
function totalDuration() {
  return state.metadata?.duration || video.duration || 60;
}

// Single source of truth for the timeline's total content width, used by
// BOTH the ruler and the tracks so they never disagree on how far the
// scrollable area should extend (a previous mismatch here made the
// effective scroll boundary ambiguous and could clip the right side of
// the timeline / make scrolling feel like it "didn't work").
function timelineContentWidth() {
  return totalDuration() * state.pxPerSecond + 60;
}

function renderTimelineRuler() {
  const ruler = $('#timelineRuler');
  ruler.innerHTML = '';
  const dur = totalDuration();
  const step = dur > 120 ? 10 : dur > 60 ? 5 : 2;
  for (let t = 0; t <= dur; t += step) {
    const tick = document.createElement('div');
    tick.className = 'ruler-tick';
    tick.style.left = (t * state.pxPerSecond) + 'px';
    tick.textContent = fmtTime(t);
    ruler.appendChild(tick);
  }
  ruler.style.width = timelineContentWidth() + 'px';
}

const _liveStickerClipEls = new Map();   // id -> clip element (sticker track)
const _liveCaptionClipEls = new Map();   // id -> clip element (caption track)
const _liveMusicClipEls = new Map();     // id -> clip element (music track)
const _liveVideoClipEls = new Map();     // id -> clip element (video track)
let _timelineTracksWidthCache = null;

function renderTimelineTracks() {
  const stickerTrack = $('#stickerTrack');
  const captionTrack = $('#captionTrack');
  const musicTrack = $('#musicTrack');
  const videoTrack = $('#videoTrack');
  // Tracks content width is relative to the 100px label column already
  // accounted for via CSS padding-left, so we only need the same
  // time-based width as the ruler, not a separately-guessed buffer.
  const totalWidth = timelineContentWidth() + 100;

  if (_timelineTracksWidthCache !== totalWidth) {
    $('#timelineTracks').style.width = totalWidth + 'px';
    _timelineTracksWidthCache = totalWidth;
  }

  diffTimelineTrack(videoTrack, _liveVideoClipEls, state.videoSegments, 'video',
    v => v.label || 'Original video');
  diffTimelineTrack(musicTrack, _liveMusicClipEls, musicTrackItems(), 'music',
    m => m.label);
  diffTimelineTrack(stickerTrack, _liveStickerClipEls, state.timeline, 'sticker',
    s => s.gif_title || stickerLabel(s));
  diffTimelineTrack(captionTrack, _liveCaptionClipEls, state.captions, 'caption',
    c => c.text);
}

/**
 * The music track shows a single clip spanning the full video duration
 * (since the backend loops the uploaded track to match), as long as a
 * music file is attached. Returns [] when no music is set, so the diff
 * function correctly removes any stale clip.
 */
function musicTrackItems() {
  if (!state.musicPath) return [];
  return [{
    id: 'music_track_item',   // stable synthetic id — there's only ever one
    start: 0,
    end: totalDuration(),
    label: state.musicName || 'Background music',
  }];
}

/**
 * Same diff-instead-of-rebuild approach as the preview overlay layers:
 * remove clips for items that no longer exist, add clips for new items,
 * and update position/width/label in place for items that already have
 * a clip element — instead of destroying and recreating every clip on
 * every single edit (which causes visible flicker and wasted work).
 */
function diffTimelineTrack(trackEl, liveMap, items, type, labelFn) {
  const currentIds = new Set(items.map(i => i.id));

  for (const [id, el] of liveMap) {
    if (!currentIds.has(id)) {
      el.remove();
      liveMap.delete(id);
    }
  }

  for (const item of items) {
    const label = labelFn(item);
    let el = liveMap.get(item.id);
    if (!el) {
      el = buildTimelineClip(item, type, label);
      liveMap.set(item.id, el);
      trackEl.appendChild(el);
    } else {
      updateTimelineClip(el, item, label);
    }
  }
}

function updateTimelineClip(el, item, label) {
  const left = (item.start * state.pxPerSecond) + 'px';
  const width = Math.max(10, (item.end - item.start) * state.pxPerSecond) + 'px';
  const selected = state.selectedId === item.id;

  if (el._left !== left) { el.style.left = left; el._left = left; }
  if (el._width !== width) { el.style.width = width; el._width = width; }
  if (el._label !== label) {
    // textContent would also wipe the resize grips we appended as children —
    // update via a dedicated text node instead of clobbering the whole clip.
    if (!el._labelNode) {
      el._labelNode = document.createTextNode(label);
      el.insertBefore(el._labelNode, el.firstChild);
    } else {
      el._labelNode.textContent = label;
    }
    el._label = label;
  }
  if (el._selected !== selected) {
    el.classList.toggle('selected', selected);
    el._selected = selected;
  }
}

function stickerLabel(s) {
  const name = (s.gif || '').split(/[\\/]/).pop();
  return name || 'sticker';
}

const TYPE_CLASS = { caption: 'caption-clip', music: 'music-clip', video: 'video-clip' };

function buildTimelineClip(item, type, label) {
  const el = document.createElement('div');
  const typeClass = TYPE_CLASS[type] || '';
  el.className = 'track-clip' + (typeClass ? ' ' + typeClass : '') + (state.selectedId === item.id ? ' selected' : '');
  const left = (item.start * state.pxPerSecond) + 'px';
  const width = Math.max(10, (item.end - item.start) * state.pxPerSecond) + 'px';
  el.style.left = left;
  el.style.width = width;
  el._left = left; el._width = width; el._selected = state.selectedId === item.id;

  el._labelNode = document.createTextNode(label);
  el._label = label;
  el.appendChild(el._labelNode);
  el.dataset.id = item.id;
  el.dataset.type = type;

  // Music's timing is derived (always full video length, since it loops
  // to match) — not independently draggable/resizable/clickable-for-split
  // the same way sticker/caption/video clips are.
  const isEditable = type !== 'music';

  if (isEditable) {
    const leftGrip = document.createElement('div');
    leftGrip.className = 'clip-resize left';
    const rightGrip = document.createElement('div');
    rightGrip.className = 'clip-resize right';
    el.appendChild(leftGrip);
    el.appendChild(rightGrip);

    el.addEventListener('click', (e) => {
      e.stopPropagation();
      selectItem(item.id, type);
    });

    // Move the whole clip (drag body, not the edge grips)
    el.addEventListener('mousedown', (e) => {
      if (e.target === leftGrip || e.target === rightGrip) return;
      startDragClip(e, item, el);
    });
    leftGrip.addEventListener('mousedown', (e) => { e.stopPropagation(); startResizeClip(e, item, el, 'left'); });
    rightGrip.addEventListener('mousedown', (e) => { e.stopPropagation(); startResizeClip(e, item, el, 'right'); });
  } else {
    el.style.cursor = 'default';
    el.addEventListener('click', (e) => {
      e.stopPropagation();
      switchTab('music');
    });
  }

  return el;
}

function startDragClip(e, item, el) {
  e.preventDefault();
  selectItem(item.id, el.dataset.type || (item.text !== undefined ? 'caption' : 'sticker'));
  const startX = e.clientX;
  const startLeft = item.start;
  const duration = item.end - item.start;
  const maxStart = totalDuration() - duration;

  const onMove = rafThrottle((ev) => {
    const dx = (ev.clientX - startX) / state.pxPerSecond;
    let newStart = Math.max(0, Math.min(maxStart, startLeft + dx));
    newStart = Math.round(newStart * 10) / 10;
    item.start = newStart;
    item.end = Math.round((newStart + duration) * 10) / 10;
    el.style.left = (item.start * state.pxPerSecond) + 'px';
    // Live-update the video preview overlay too, not just the timeline
    // block, so dragging a clip shows where it'll actually appear.
    renderOverlaysForCurrentTime();
  });
  function onUp() {
    document.removeEventListener('mousemove', onMove);
    document.removeEventListener('mouseup', onUp);
    renderOverlaysForCurrentTime();
    refreshInspectorIfSelected(item.id);
    markDirty();
  }
  document.addEventListener('mousemove', onMove);
  document.addEventListener('mouseup', onUp);
}

function startResizeClip(e, item, el, side) {
  e.preventDefault();
  selectItem(item.id, el.dataset.type || (item.text !== undefined ? 'caption' : 'sticker'));
  const startX = e.clientX;
  const startStart = item.start, startEnd = item.end;

  const onMove = rafThrottle((ev) => {
    const dx = (ev.clientX - startX) / state.pxPerSecond;
    if (side === 'left') {
      let newStart = Math.max(0, Math.min(startEnd - 0.3, startStart + dx));
      item.start = Math.round(newStart * 10) / 10;
    } else {
      let newEnd = Math.max(startStart + 0.3, Math.min(totalDuration(), startEnd + dx));
      item.end = Math.round(newEnd * 10) / 10;
    }
    el.style.left = (item.start * state.pxPerSecond) + 'px';
    el.style.width = Math.max(10, (item.end - item.start) * state.pxPerSecond) + 'px';
    renderOverlaysForCurrentTime();
  });
  function onUp() {
    document.removeEventListener('mousemove', onMove);
    document.removeEventListener('mouseup', onUp);
    renderOverlaysForCurrentTime();
    refreshInspectorIfSelected(item.id);
    markDirty();
  }
  document.addEventListener('mousemove', onMove);
  document.addEventListener('mouseup', onUp);
}

/* ── playhead + scrubbing ── */
let _playheadLineEl = null;
function movePlayheadLine(t) {
  if (!_playheadLineEl) _playheadLineEl = $('#playheadLine');
  // transform is GPU-composited and skips layout recalculation entirely,
  // unlike animating `left` which forces the browser to recompute layout
  // on every single update — this runs on every video frame during playback.
  _playheadLineEl.style.transform = `translateX(${t * state.pxPerSecond}px)`;
}
/**
 * Click-to-scrub AND click-and-drag-to-pan on the same surface.
 *
 * Distinguishing the two: if the mouse moves more than a few pixels
 * before release, treat it as a pan (drag the visible time window left/
 * right) instead of a scrub-jump. This is what makes it possible to
 * "move the timeline left/right to see [other parts of] the video" —
 * previously the only way to do that was an OS scrollbar that may be
 * invisible/easy to miss, with no drag-to-pan at all.
 */
const timelineScrollEl = $('#timelineScroll');
let _panState = null;

$('#timelineTracks').addEventListener('mousedown', (e) => {
  if (e.target.closest('.track-clip')) return;   // let clip drag/resize handlers own this
  _panState = {
    startX: e.clientX,
    startScrollLeft: timelineScrollEl.scrollLeft,
    moved: false,
  };
  timelineScrollEl.classList.add('panning');
});

document.addEventListener('mousemove', rafThrottle((e) => {
  if (!_panState) return;
  const dx = e.clientX - _panState.startX;
  if (Math.abs(dx) > 4) _panState.moved = true;
  timelineScrollEl.scrollLeft = _panState.startScrollLeft - dx;
}));

document.addEventListener('mouseup', (e) => {
  if (!_panState) return;
  const wasPan = _panState.moved;
  const startX = _panState.startX;
  _panState = null;
  timelineScrollEl.classList.remove('panning');

  if (!wasPan) {
    // Treat as a plain click — scrub the playhead to that position.
    if (e.target.closest('.track-clip')) return;
    const tracksRect = $('#timelineTracks').getBoundingClientRect();
    const x = startX - tracksRect.left - 100;
    const t = Math.max(0, x / state.pxPerSecond);
    seekTo(Math.min(t, totalDuration()));
  }
});

// Mouse wheel also pans horizontally — lets users scroll with a normal
// wheel/trackpad without needing to grab anything first.
timelineScrollEl.addEventListener('wheel', (e) => {
  if (Math.abs(e.deltaX) > Math.abs(e.deltaY)) return; // let native horizontal wheel/trackpad gestures work unmodified
  e.preventDefault();
  timelineScrollEl.scrollLeft += e.deltaY;
}, { passive: false });

/**
 * Seek the video and immediately refresh everything that depends on the
 * current time — don't rely solely on the browser firing `timeupdate`,
 * since that event is unreliable (delayed or skipped entirely on some
 * browsers) for a programmatic seek while the video is paused. This is
 * what makes stickers/captions actually show up right after scrubbing
 * or clicking a caption in the list, not just during active playback.
 */
function seekTo(t) {
  video.currentTime = t;
  syncMusicTimeTo(t);
  movePlayheadLine(t);
  renderOverlaysForCurrentTime();
  const dur = video.duration || state.metadata?.duration || 0;
  const timeText = `${fmtTime(t)} / ${fmtTime(dur)}`;
  $('#playheadTime').textContent = timeText;
  $('#toolbarTime').textContent = timeText;
}

/**
 * Position the music audio element to match a given video timestamp,
 * wrapping around using the music's own (typically shorter) duration —
 * this mirrors the backend's infinite-loop behavior so scrubbing to e.g.
 * video time 47s with a 12s music clip correctly lands at music time
 * 47 % 12 = 11s, not just 0s or an out-of-range value.
 */
function syncMusicTimeTo(videoTime) {
  if (!state.musicPath) return;
  const musicDur = musicAudioEl.duration;
  if (!musicDur || !isFinite(musicDur) || musicDur <= 0) return;
  musicAudioEl.currentTime = videoTime % musicDur;
}

/* ── zoom ── */
$('#zoomInBtn').addEventListener('click', () => setZoom(state.pxPerSecond * 1.3));
$('#zoomOutBtn').addEventListener('click', () => setZoom(state.pxPerSecond / 1.3));
function setZoom(px) {
  state.pxPerSecond = Math.max(8, Math.min(200, px));
  $('#zoomLabel').textContent = Math.round((state.pxPerSecond / 40) * 100) + '%';
  renderTimelineRuler();
  renderTimelineTracks();
  movePlayheadLine(video.currentTime);
}

/* ─────────────────────────────────────────────────────────────
   SAVE / EXPORT
───────────────────────────────────────────────────────────── */
function markDirty() {
  state.dirty = true;
  scheduleAutosave();
}

let autosaveTimer = null;
function scheduleAutosave() {
  clearTimeout(autosaveTimer);
  autosaveTimer = setTimeout(saveTimelineToServer, 1200);
}

function currentEditPayload() {
  return {
    timeline: state.timeline,
    captions: state.captions,
    captions_enabled: state.captionsEnabled,
    video_filter: state.videoFilter,
    music_path: state.musicPath,
    music_name: state.musicName,
    music_volume: state.musicVolume,
    original_audio_volume: state.originalAudioVolume,
    video_segments: state.videoSegments,
  };
}

async function saveTimelineToServer() {
  if (!state.dirty) return;
  try {
    await fetch(`/timeline/${state.jobId}`, {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify(currentEditPayload())
    });
    state.dirty = false;
  } catch (err) {
    console.error('[editor] autosave failed', err);
  }
}

$('#exportBtn').addEventListener('click', async () => {
  const btn = $('#exportBtn');
  btn.disabled = true;
  btn.textContent = 'Saving edits…';

  await saveTimelineToServer();

  try {
    btn.textContent = 'Starting render…';
    const res = await fetch(`/render/${state.jobId}`, {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify(currentEditPayload())
    });
    if (!res.ok) throw new Error((await res.json()).detail || 'Render failed to start');

    btn.textContent = 'Rendering…';
    pollRenderStatus(btn);
  } catch (err) {
    showToast('Export failed: ' + err.message);
    btn.disabled = false;
    btn.textContent = '⬇ Export Video';
  }
});

function pollRenderStatus(btn) {
  const interval = setInterval(async () => {
    try {
      const res = await fetch(`/status/${state.jobId}`);
      const data = await res.json();
      if (data.status === 'done') {
        clearInterval(interval);
        window.location.href = `/edit?job_id=${state.jobId}&result=1`;
      } else if (data.status === 'render_error') {
        clearInterval(interval);
        showToast('Render failed: ' + (data.step || 'unknown error'));
        btn.disabled = false;
        btn.textContent = '⬇ Export Video';
      } else {
        btn.textContent = `Rendering… ${data.progress || 0}%`;
      }
    } catch (e) { /* keep polling through transient errors */ }
  }, 1500);
}

/* ─────────────────────────────────────────────────────────────
   GO
───────────────────────────────────────────────────────────── */
init();
