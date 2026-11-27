/* Katie Video Editor — a small, dependency-free, in-browser video editor.
 *
 * Model
 *   A project is an ordered list of clips (videos or photos) laid end to end,
 *   a list of text overlays placed on the same timeline, an optional music
 *   track, and one global "look" (colour adjustments + film effects).
 *
 * Engine
 *   One <canvas> is the compositor. Every animation frame we work out which
 *   clip sits under the playhead, keep that clip's <video> element playing at
 *   the right spot, and draw it plus effects and text to the canvas.
 *   Exporting simply plays the project from the start while a MediaRecorder
 *   records the canvas stream and a Web Audio mix of clip sound + music.
 */
'use strict';
(() => {
  // ---------------------------------------------------------------- helpers
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  const uid = () => Math.random().toString(36).slice(2, 10);
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const fmt = (t) => {
    t = Math.max(0, t || 0);
    const m = Math.floor(t / 60);
    const s = t - m * 60;
    return `${m}:${s.toFixed(1).padStart(4, '0')}`;
  };
  const once = (el, ev, timeout = 4000) => new Promise((res) => {
    let done = false;
    const fin = () => { if (!done) { done = true; el.removeEventListener(ev, fin); res(); } };
    el.addEventListener(ev, fin);
    setTimeout(fin, timeout);
  });

  // --------------------------------------------------------------- constants
  const ASPECTS = {
    '9:16': { w: 1080, h: 1920, label: '9:16 · Reels / TikTok' },
    '4:5': { w: 1080, h: 1350, label: '4:5 · Feed post' },
    '1:1': { w: 1080, h: 1080, label: '1:1 · Square' },
    '16:9': { w: 1920, h: 1080, label: '16:9 · Landscape' },
  };
  const PREVIEW_SCALE = 0.5;
  const IMAGE_DEFAULT = 3;
  const TRANSITION = 0.3;
  const MIN_LEN = 0.2;

  const LOOK_ZERO = { brightness: 1, contrast: 1, saturation: 1, warmth: 0, fade: 0, grain: 0, vignette: 0 };
  // The Aesthetic Society grades: warm and natural with soft contrast. Skin
  // tones must stay natural, so saturation never goes above 1.
  const PRESETS = {
    society: { label: 'Society Editorial', swatch: 'linear-gradient(135deg,#f3ece2,#b8a48c)', brightness: 1.02, contrast: 0.95, saturation: 0.95, warmth: 0.16, fade: 0.08, grain: 0.05, vignette: 0.12 },
    clinical: { label: 'Clinical Clean', swatch: 'linear-gradient(135deg,#fbf9f5,#d9d2c7)', brightness: 1.03, contrast: 1, saturation: 0.97, warmth: 0.04, fade: 0, grain: 0, vignette: 0.04 },
    founder: { label: 'Founder Cinematic', swatch: 'linear-gradient(135deg,#e7d8c0,#7d6a58)', brightness: 1, contrast: 0.97, saturation: 0.92, warmth: 0.22, fade: 0.12, grain: 0.1, vignette: 0.26 },
    serious: { label: 'Serious & Clear', swatch: 'linear-gradient(135deg,#e6e2dc,#4a4440)', brightness: 1, contrast: 1.03, saturation: 0.86, warmth: 0, fade: 0.04, grain: 0.03, vignette: 0.18 },
    documentary: { label: 'Documentary', swatch: 'linear-gradient(135deg,#ece4d8,#9a8a78)', brightness: 1.01, contrast: 0.98, saturation: 0.94, warmth: 0.1, fade: 0.06, grain: 0.14, vignette: 0.1 },
    champagne: { label: 'Champagne', swatch: 'linear-gradient(135deg,#f5e9cf,#c8a96a)', brightness: 1.04, contrast: 0.94, saturation: 0.95, warmth: 0.32, fade: 0.1, grain: 0.05, vignette: 0.16 },
    mono: { label: 'Monochrome', swatch: 'linear-gradient(135deg,#efede9,#1a1715)', brightness: 1.02, contrast: 1.08, saturation: 0, warmth: 0, fade: 0.06, grain: 0.1, vignette: 0.2 },
    none: { label: 'Original', swatch: 'linear-gradient(135deg,#d9d4cf,#8f8a86)', ...LOOK_ZERO },
  };
  const SLIDERS = [
    ['brightness', 'Brightness', 0.5, 1.5, 0.01],
    ['contrast', 'Contrast', 0.5, 1.5, 0.01],
    ['saturation', 'Saturation', 0, 2, 0.01],
    ['warmth', 'Warmth', -1, 1, 0.01],
    ['fade', 'Fade', 0, 1, 0.01],
    ['grain', 'Grain', 0, 1, 0.01],
    ['vignette', 'Vignette', 0, 1, 0.01],
  ];
  const TEXT_STYLES = {
    heading: { label: 'Heading', css: '500 16px "Playfair Display", Georgia, serif', font: (s) => `500 ${s}px "Playfair Display", Georgia, serif` },
    editorial: { label: 'Editorial', css: 'italic 500 16px "Playfair Display", Georgia, serif', font: (s) => `italic 500 ${s}px "Playfair Display", Georgia, serif` },
    caption: { label: 'Caption', css: '500 14px Inter, sans-serif', font: (s) => `500 ${s}px Inter, system-ui, sans-serif` },
    label: { label: 'Label', css: '600 12px Inter, sans-serif', font: (s) => `600 ${s}px Inter, system-ui, sans-serif`, caps: true, spacing: 0.16 },
  };
  // ivory, white, champagne gold, beige, warm taupe, black
  const TEXT_COLORS = ['#f8f4ee', '#ffffff', '#c8a96a', '#e6d9c6', '#8b7b6e', '#1a1715'];
  const BOX_COLORS = ['#f8f4ee', '#e6d9c6', '#8b7b6e', '#1a1715', '#c8a96a'];
  const ANIMS = { fade: 'Fade', rise: 'Rise', type: 'Type-on', none: 'None' };
  const MIME_CANDIDATES = [
    'video/mp4;codecs=avc1.640028,mp4a.40.2',
    'video/mp4;codecs=avc1,mp4a',
    'video/mp4;codecs=avc1',
    'video/webm;codecs=vp9,opus',
    'video/webm;codecs=vp8,opus',
    'video/webm',
    'video/mp4',
  ];

  // ------------------------------------------------------------------- state
  const state = {
    clips: [],
    texts: [],
    music: null,
    musicVolume: 0.7,
    aspect: '9:16',
    fit: 'blur',
    transitions: true,
    preset: 'society',
    look: pickLook('society'),
    logo: null, // { img, url, pos, size, opacity }
    safeZones: false,
    time: 0,
    playing: false,
    exporting: false,
    selClip: null,
    selText: null,
    tab: 'look',
    zoom: 50,
  };
  function pickLook(key) {
    const p = PRESETS[key];
    const out = {};
    for (const k of Object.keys(LOOK_ZERO)) out[k] = p[k];
    return out;
  }

  // -------------------------------------------------------------------- DOM
  const canvas = $('#canvas');
  const ctx = canvas.getContext('2d');
  const bgCanvas = document.createElement('canvas');
  const bgCtx = bgCanvas.getContext('2d');
  const tinyCanvas = document.createElement('canvas');
  const tinyCtx = tinyCanvas.getContext('2d');
  const pool = $('#media-pool');
  const panel = $('#panel');
  const tlScroll = $('#tl-scroll');
  const timeline = $('#timeline');
  const tlRuler = $('#tl-ruler');
  const tlClips = $('#tl-clips');
  const tlTexts = $('#tl-texts');
  const tlAudio = $('#tl-audio');
  const tlPlayhead = $('#tl-playhead');
  const scrub = $('#scrub');
  const timeLabel = $('#time');
  const playBtn = $('#btn-play');

  const supportsFilter = detectCanvasFilter();
  function detectCanvasFilter() {
    if (/[?&]nofilter\b/.test(location.search)) return false; // test hook
    try {
      const c = document.createElement('canvas');
      c.width = c.height = 1;
      const x = c.getContext('2d', { willReadFrequently: true });
      if (!('filter' in x)) return false;
      x.filter = 'grayscale(1)';
      x.fillStyle = '#f00';
      x.fillRect(0, 0, 1, 1);
      const d = x.getImageData(0, 0, 1, 1).data;
      return Math.abs(d[0] - d[1]) < 16;
    } catch { return false; }
  }
  const IS_SAFARI = /safari/i.test(navigator.userAgent) && !/chrome|chromium|crios|android/i.test(navigator.userAgent);
  let renderScale = PREVIEW_SCALE;
  let needsRender = true;
  let activeClip = null;
  const invalidate = () => { needsRender = true; };

  // ------------------------------------------------------------- timeline math
  const clipLen = (c) => Math.max(MIN_LEN, c.out - c.in);
  const totalDuration = () => state.clips.reduce((s, c) => s + clipLen(c), 0);
  function segments() {
    let s = 0;
    return state.clips.map((clip, index) => {
      const seg = { clip, index, start: s, len: clipLen(clip) };
      s += seg.len;
      return seg;
    });
  }
  function locate(t) {
    const segs = segments();
    if (!segs.length) return null;
    for (const g of segs) if (t < g.start + g.len) return { ...g, local: Math.max(0, t - g.start), count: segs.length };
    const g = segs[segs.length - 1];
    return { ...g, local: g.len, count: segs.length };
  }
  const clipStart = (clip) => segments().find((g) => g.clip === clip)?.start ?? 0;

  // ------------------------------------------------------------------- audio
  let audioCtx = null;
  let recDest = null;
  function ensureAudio() {
    if (!audioCtx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      audioCtx = new AC();
      recDest = audioCtx.createMediaStreamDestination();
    }
    for (const c of state.clips) if (c.kind === 'video') hookAudio(c.el);
    if (state.music) hookAudio(state.music.el);
  }
  function hookAudio(el) {
    if (!audioCtx || el._gain) return;
    try {
      const src = audioCtx.createMediaElementSource(el);
      const gain = audioCtx.createGain();
      src.connect(gain);
      gain.connect(audioCtx.destination);
      gain.connect(recDest);
      el._gain = gain;
    } catch (err) {
      console.warn('Audio routing failed', err);
    }
  }
  function setGain(el, v) {
    if (el._gain) el._gain.gain.value = v;
    else el.volume = clamp(v, 0, 1);
  }

  // ------------------------------------------------------------------ import
  async function addFiles(fileList) {
    const files = [...fileList];
    if (!files.length) return;
    let added = 0;
    for (const f of files) {
      const kind = fileKind(f);
      if (kind === 'video') added += (await addVideo(f)) ? 1 : 0;
      else if (kind === 'image') added += (await addImage(f)) ? 1 : 0;
      else if (kind === 'audio') await setMusic(f);
      else toast(`Skipped ${f.name} — not a video, photo or audio file`);
    }
    if (added && !state.selClip) state.selClip = state.clips[0];
    refreshAll();
  }

  function fileKind(f) {
    const t = (f.type || '').split('/')[0];
    if (['video', 'image', 'audio'].includes(t)) return t;
    const ext = (f.name.split('.').pop() || '').toLowerCase();
    if (['mp4', 'mov', 'm4v', 'webm', '3gp', 'mkv'].includes(ext)) return 'video';
    if (['jpg', 'jpeg', 'png', 'gif', 'webp', 'heic', 'heif', 'avif'].includes(ext)) return 'image';
    if (['mp3', 'm4a', 'aac', 'wav', 'ogg', 'oga', 'flac', 'opus'].includes(ext)) return 'audio';
    return '';
  }

  async function addVideo(file) {
    const url = URL.createObjectURL(file);
    const v = document.createElement('video');
    v.preload = 'auto';
    v.playsInline = true;
    v.setAttribute('playsinline', '');
    v.src = url;
    pool.appendChild(v);
    v.load();
    const ok = await new Promise((res) => {
      v.addEventListener('loadedmetadata', () => res(true), { once: true });
      v.addEventListener('error', () => res(false), { once: true });
    });
    if (!ok || !v.videoWidth) {
      toast(`Couldn't open ${file.name} — try MP4 or WebM`);
      v.remove(); URL.revokeObjectURL(url);
      return false;
    }
    if (!isFinite(v.duration)) {
      // Some recorded WebM files report Infinity until you seek to the end.
      v.currentTime = 1e7;
      await once(v, 'durationchange', 3000);
      v.currentTime = 0;
      await once(v, 'seeked', 2000);
    }
    const dur = isFinite(v.duration) && v.duration > 0 ? v.duration : 1;
    v.addEventListener('seeked', invalidate);
    v.addEventListener('loadeddata', invalidate);
    const clip = { id: uid(), kind: 'video', name: file.name, el: v, url, srcDur: dur, in: 0, out: dur, volume: 1, thumb: '' };
    clip.thumb = await videoThumb(v, Math.min(dur / 2, 0.6));
    hookAudio(v);
    state.clips.push(clip);
    return true;
  }

  async function videoThumb(v, at) {
    try {
      if (v.readyState < 2) await once(v, 'loadeddata', 3000);
      v.currentTime = at;
      await once(v, 'seeked', 3000);
      const c = document.createElement('canvas');
      c.height = 96; c.width = Math.round(96 * v.videoWidth / v.videoHeight) || 54;
      c.getContext('2d').drawImage(v, 0, 0, c.width, c.height);
      v.currentTime = 0;
      return c.toDataURL('image/jpeg', 0.7);
    } catch { return ''; }
  }

  async function addImage(file) {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.src = url;
    try { await img.decode(); } catch {
      toast(`Couldn't open ${file.name}`);
      URL.revokeObjectURL(url);
      return false;
    }
    const c = document.createElement('canvas');
    c.height = 96; c.width = Math.round(96 * img.naturalWidth / img.naturalHeight) || 54;
    c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
    state.clips.push({
      id: uid(), kind: 'image', name: file.name, el: img, url, srcDur: 60,
      in: 0, out: IMAGE_DEFAULT, volume: 0, kenBurns: true, thumb: c.toDataURL('image/jpeg', 0.7),
    });
    return true;
  }

  async function setMusic(file) {
    const url = URL.createObjectURL(file);
    const a = document.createElement('audio');
    a.preload = 'auto';
    a.src = url;
    pool.appendChild(a);
    a.load();
    const ok = await new Promise((res) => {
      a.addEventListener('loadedmetadata', () => res(true), { once: true });
      a.addEventListener('error', () => res(false), { once: true });
    });
    if (!ok) { toast(`Couldn't open ${file.name}`); a.remove(); URL.revokeObjectURL(url); return; }
    removeMusic();
    state.music = { name: file.name, el: a, url, duration: a.duration };
    hookAudio(a);
    toast(`Music added: ${file.name}`);
    refreshAll();
  }
  function removeMusic() {
    if (!state.music) return;
    state.music.el.pause();
    state.music.el.remove();
    URL.revokeObjectURL(state.music.url);
    state.music = null;
  }

  // ------------------------------------------------------------------ editing
  function removeClip(clip) {
    const i = state.clips.indexOf(clip);
    if (i < 0) return;
    state.clips.splice(i, 1);
    const shared = state.clips.some((c) => c.el === clip.el);
    if (!shared) {
      if (clip.kind === 'video') { clip.el.pause(); clip.el.remove(); }
      URL.revokeObjectURL(clip.url);
    }
    if (state.selClip === clip) state.selClip = state.clips[Math.min(i, state.clips.length - 1)] || null;
    activeClip = null;
    clampTime();
    refreshAll();
  }
  function splitAtPlayhead() {
    const loc = locate(state.time);
    if (!loc) return toast('Add a clip first');
    const a = loc.clip;
    if (loc.local < MIN_LEN || loc.len - loc.local < MIN_LEN) return toast('Move the playhead inside a clip to split it');
    const cut = a.in + loc.local;
    const b = { ...a, id: uid(), in: cut };
    a.out = cut;
    state.clips.splice(loc.index + 1, 0, b);
    state.selClip = b;
    activeClip = null;
    refreshAll();
  }
  function duplicateClip(clip) {
    const i = state.clips.indexOf(clip);
    const copy = { ...clip, id: uid() };
    state.clips.splice(i + 1, 0, copy);
    state.selClip = copy;
    refreshAll();
  }
  function moveClip(clip, toIndex) {
    const from = state.clips.indexOf(clip);
    if (from < 0) return;
    state.clips.splice(from, 1);
    if (toIndex > from) toIndex -= 1;
    state.clips.splice(clamp(toIndex, 0, state.clips.length), 0, clip);
    activeClip = null;
    refreshAll();
  }
  function addText() {
    const total = totalDuration();
    let start = state.time;
    if (total && start >= total - 0.5) start = Math.max(0, total - 3);
    const end = total ? Math.min(total, start + 3) : start + 3;
    const t = {
      id: uid(), text: 'Education that goes\nbeyond the injection', style: 'heading', size: 76, color: '#f8f4ee',
      bg: 'shadow', boxColor: '#f8f4ee', anim: 'fade', x: 0.5, y: 0.64, start, end: Math.max(end, start + 0.5),
    };
    state.texts.push(t);
    selectText(t);
    refreshAll();
    setTimeout(() => { const ta = $('#t-text'); if (ta) { ta.focus(); ta.select(); } }, 0);
  }
  function removeText(t) {
    state.texts = state.texts.filter((x) => x !== t);
    if (state.selText === t) state.selText = null;
    refreshAll();
  }
  function deleteSelection() {
    if (state.tab === 'text' && state.selText) return removeText(state.selText);
    if (state.selClip) return removeClip(state.selClip);
    if (state.selText) return removeText(state.selText);
  }
  function selectClip(c, { tab = true } = {}) {
    state.selClip = c;
    if (tab) state.tab = 'clip';
    refreshAll();
  }
  function selectText(t) {
    state.selText = t;
    state.tab = 'text';
    renderTabs();
    renderPanel();
    renderTimeline();
    invalidate();
  }
  function clampTime() { state.time = clamp(state.time, 0, totalDuration()); invalidate(); }

  // ----------------------------------------------------------------- playback
  function play() {
    if (!state.clips.length) return;
    ensureAudio();
    if (audioCtx && audioCtx.state !== 'running') audioCtx.resume().catch(() => {});
    unlockMedia();
    if (state.time >= totalDuration() - 0.02) state.time = 0;
    state.playing = true;
    activeClip = null;
    playBtn.classList.add('is-playing');
    playBtn.setAttribute('aria-label', 'Pause');
    syncMedia(); // start the current clip inside the tap itself (required on iOS)
  }
  // iOS Safari only lets a media element play unmuted if play() was first
  // called during a user gesture. Touch every element once while we have one.
  function unlockMedia() {
    const els = new Set(state.clips.filter((c) => c.kind === 'video').map((c) => c.el));
    if (state.music) els.add(state.music.el);
    for (const el of els) {
      if (el._unlocked) continue;
      el._unlocked = true;
      const t = el.currentTime;
      const wasMuted = el.muted;
      el.muted = true;
      const p = el.play();
      if (p && p.catch) p.catch(() => {});
      el.pause();
      el.muted = wasMuted;
      try { el.currentTime = t; } catch { /* ignore */ }
    }
  }
  function pause() {
    state.playing = false;
    activeClip = null;
    for (const c of state.clips) if (c.kind === 'video' && !c.el.paused) c.el.pause();
    if (state.music && !state.music.el.paused) state.music.el.pause();
    playBtn.classList.remove('is-playing');
    playBtn.setAttribute('aria-label', 'Play');
    invalidate();
  }
  const togglePlay = () => (state.playing ? pause() : play());
  function seek(t) {
    state.time = clamp(t, 0, totalDuration());
    activeClip = null;
    invalidate();
  }

  function advance(dt) {
    const total = totalDuration();
    const loc = locate(state.time);
    if (!loc) { pause(); return; }
    const c = loc.clip;
    if (c.kind === 'video') {
      const v = c.el;
      if (activeClip === c && !v.paused && !v.seeking && v.readyState >= 2) {
        const t = loc.start + (v.currentTime - c.in);
        if (t > state.time) state.time = Math.min(t, loc.start + loc.len);
        if (v.currentTime >= c.out - 0.02 || v.ended) state.time = loc.start + loc.len;
      } else if (v.ended) {
        state.time = loc.start + loc.len;
      }
    } else {
      state.time = Math.min(state.time + dt, loc.start + loc.len);
    }
    if (state.time >= total - 1e-4) {
      state.time = total;
      finishPlayback();
    }
  }

  function syncMedia() {
    const loc = locate(state.time);
    const cur = loc ? loc.clip : null;
    const curEl = cur && cur.kind === 'video' ? cur.el : null;
    for (const c of state.clips) if (c.kind === 'video' && c.el !== curEl && !c.el.paused) c.el.pause();

    if (curEl) {
      const target = cur.in + loc.local;
      if (state.playing) {
        if (activeClip !== cur) {
          activeClip = cur;
          if (Math.abs(curEl.currentTime - target) > 0.1) curEl.currentTime = target;
        }
        if (curEl.paused && curEl.currentTime < cur.out - 0.03) curEl.play().catch(() => {});
      } else {
        if (!curEl.paused) curEl.pause();
        if (!curEl.seeking && Math.abs(curEl.currentTime - target) > 0.03) curEl.currentTime = target;
      }
      setGain(curEl, cur.volume);
    } else {
      activeClip = cur;
    }

    // Pre-roll: park the next clip's video on its first frame so the cut is instant.
    if (state.playing && loc && loc.len - loc.local < 0.8) {
      const next = state.clips[loc.index + 1];
      if (next && next.kind === 'video' && next.el !== curEl && next.el.paused && !next.el.seeking
        && Math.abs(next.el.currentTime - next.in) > 0.05) next.el.currentTime = next.in;
    }

    if (state.music) {
      const m = state.music.el;
      const total = totalDuration();
      const md = isFinite(m.duration) && m.duration > 0 ? m.duration : 0;
      if (state.playing && md && state.time < total) {
        const target = state.time % md;
        if (m.paused) { m.currentTime = target; m.play().catch(() => {}); }
        else if (Math.abs(m.currentTime - target) > 0.35 && md - target > 0.4) m.currentTime = target;
        const fadeOut = clamp((total - state.time) / 1.5, 0, 1);
        setGain(m, state.musicVolume * fadeOut);
      } else if (!m.paused) {
        m.pause();
      }
    }
  }

  function finishPlayback() {
    pause();
    if (state.exporting) finishExport();
  }

  // ------------------------------------------------------------------ render
  function designSize() { const a = ASPECTS[state.aspect]; return [a.w, a.h]; }
  function applyCanvasSize() {
    const [W, H] = designSize();
    canvas.width = Math.round(W * renderScale);
    canvas.height = Math.round(H * renderScale);
    bgCanvas.width = Math.round(W / 10);
    bgCanvas.height = Math.round(H / 10);
    invalidate();
  }

  let grainPattern = null;
  function getGrain() {
    if (grainPattern) return grainPattern;
    const n = document.createElement('canvas');
    n.width = n.height = 256;
    const nctx = n.getContext('2d');
    const img = nctx.createImageData(256, 256);
    for (let i = 0; i < img.data.length; i += 4) {
      const v = 128 + (Math.random() - 0.5) * 255;
      img.data[i] = img.data[i + 1] = img.data[i + 2] = v;
      img.data[i + 3] = 255;
    }
    nctx.putImageData(img, 0, 0);
    grainPattern = ctx.createPattern(n, 'repeat');
    return grainPattern;
  }

  const filterString = (L) => `brightness(${L.brightness}) contrast(${L.contrast}) saturate(${L.saturation})`;

  function drawFit(el, sw, sh, W, H, mode, zoom = 1) {
    const s = (mode === 'cover' ? Math.max(W / sw, H / sh) : Math.min(W / sw, H / sh)) * zoom;
    const dw = sw * s, dh = sh * s;
    ctx.drawImage(el, (W - dw) / 2, (H - dh) / 2, dw, dh);
  }

  function render() {
    const [W, H] = designSize();
    ctx.setTransform(renderScale, 0, 0, renderScale, 0, 0);
    ctx.globalCompositeOperation = 'source-over';
    ctx.globalAlpha = 1;
    if (supportsFilter) ctx.filter = 'none';
    ctx.fillStyle = '#0d0b0b';
    ctx.fillRect(0, 0, W, H);

    const loc = locate(state.time);
    if (loc) {
      const c = loc.clip;
      const el = c.el;
      const sw = c.kind === 'video' ? el.videoWidth : el.naturalWidth;
      const sh = c.kind === 'video' ? el.videoHeight : el.naturalHeight;
      const ready = sw && sh && (c.kind !== 'video' || el.readyState >= 2);
      if (ready) {
        const zoom = c.kind === 'image' && c.kenBurns ? 1 + 0.08 * (loc.local / loc.len) : 1;
        const filter = filterString(state.look);
        if (state.fit === 'blur') {
          bgCtx.filter = supportsFilter ? 'blur(3px)' : 'none';
          const bw = bgCanvas.width, bh = bgCanvas.height;
          const s = Math.max(bw / sw, bh / sh) * 1.15;
          if (supportsFilter) {
            bgCtx.drawImage(el, (bw - sw * s) / 2, (bh - sh * s) / 2, sw * s, sh * s);
          } else {
            // No canvas blur: shrink hard, then scale back up for a soft, smooth backdrop.
            const tw = tinyCanvas.width = Math.max(4, Math.round(bw / 5));
            const th = tinyCanvas.height = Math.max(4, Math.round(bh / 5));
            const ts = Math.max(tw / sw, th / sh) * 1.15;
            tinyCtx.drawImage(el, (tw - sw * ts) / 2, (th - sh * ts) / 2, sw * ts, sh * ts);
            bgCtx.imageSmoothingQuality = 'high';
            bgCtx.drawImage(tinyCanvas, 0, 0, bw, bh);
          }
          if (supportsFilter) ctx.filter = `${filter} brightness(0.72)`;
          ctx.imageSmoothingQuality = 'high';
          ctx.drawImage(bgCanvas, 0, 0, W, H);
          if (!supportsFilter) { ctx.fillStyle = 'rgba(0,0,0,0.28)'; ctx.fillRect(0, 0, W, H); }
        }
        if (supportsFilter) ctx.filter = filter;
        drawFit(el, sw, sh, W, H, state.fit === 'cover' ? 'cover' : 'contain', zoom);
        if (supportsFilter) ctx.filter = 'none';
        else emulateFilter(W, H);
      }
      applyLook(W, H);

      if (state.transitions && loc.count > 1) {
        const fd = Math.min(TRANSITION, loc.len / 3);
        let a = 1;
        if (loc.index > 0) a = Math.min(a, loc.local / fd);
        if (loc.index < loc.count - 1) a = Math.min(a, (loc.len - loc.local) / fd);
        if (a < 1) {
          ctx.globalAlpha = 1 - clamp(a, 0, 1);
          ctx.fillStyle = '#000';
          ctx.fillRect(0, 0, W, H);
          ctx.globalAlpha = 1;
        }
      }
    } else {
      const g = ctx.createLinearGradient(0, 0, W, H);
      g.addColorStop(0, '#2a2120');
      g.addColorStop(1, '#151211');
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, W, H);
    }

    for (const t of state.texts) drawText(t, W, H, state.time);
    drawLogo(W, H);
    if (state.safeZones && !state.exporting) drawSafeZones(W, H);
  }

  // The logo is drawn exactly as supplied: aspect ratio locked, never recoloured.
  function drawLogo(W, H) {
    const L = state.logo;
    if (!L || !L.img.naturalWidth) return;
    const w = W * L.size;
    const h = w * (L.img.naturalHeight / L.img.naturalWidth);
    const m = W * 0.06;
    const top = H * 0.13; // below the Reels / TikTok header safe zone
    const bottom = H * 0.23; // above the caption / button safe zone
    const pos = {
      tl: [m, top], tr: [W - m - w, top], tc: [(W - w) / 2, top],
      bl: [m, H - bottom - h], br: [W - m - w, H - bottom - h], bc: [(W - w) / 2, H - bottom - h],
    }[L.pos] || [W - m - w, top];
    ctx.save();
    ctx.globalAlpha = L.opacity;
    ctx.drawImage(L.img, pos[0], pos[1], w, h);
    ctx.restore();
  }

  // Approximate areas Instagram / TikTok cover with their own interface.
  function drawSafeZones(W, H) {
    ctx.save();
    ctx.fillStyle = 'rgba(200,169,106,0.18)';
    ctx.strokeStyle = 'rgba(200,169,106,0.9)';
    ctx.lineWidth = 3;
    ctx.setLineDash([16, 12]);
    const zones = [[0, 0, W, H * 0.12], [0, H * 0.78, W, H * 0.22], [W * 0.86, H * 0.4, W * 0.14, H * 0.38]];
    for (const [x, y, w, h] of zones) { ctx.fillRect(x, y, w, h); ctx.strokeRect(x, y, w, h); }
    ctx.fillStyle = 'rgba(248,244,238,0.9)';
    ctx.font = `500 ${Math.round(W * 0.026)}px Inter, sans-serif`;
    ctx.textAlign = 'center';
    ctx.fillText('app interface — keep text and logo clear', W / 2, H * 0.78 + W * 0.05);
    ctx.restore();
  }

  function applyLook(W, H) {
    const L = state.look;
    ctx.save();
    if (L.warmth) {
      ctx.globalCompositeOperation = 'soft-light';
      ctx.globalAlpha = Math.min(1, Math.abs(L.warmth) * 0.6);
      ctx.fillStyle = L.warmth > 0 ? '#ff9a3c' : '#4a8cff';
      ctx.fillRect(0, 0, W, H);
    }
    if (L.fade) {
      ctx.globalCompositeOperation = 'screen';
      ctx.globalAlpha = 1;
      const v = Math.round(L.fade * 85);
      ctx.fillStyle = `rgb(${v + 4},${v},${Math.max(0, v - 4)})`;
      ctx.fillRect(0, 0, W, H);
    }
    if (L.vignette) {
      ctx.globalCompositeOperation = 'source-over';
      ctx.globalAlpha = 1;
      const r = Math.hypot(W, H) / 2;
      const g = ctx.createRadialGradient(W / 2, H / 2, r * 0.35, W / 2, H / 2, r);
      g.addColorStop(0, 'rgba(0,0,0,0)');
      g.addColorStop(1, `rgba(0,0,0,${L.vignette * 0.85})`);
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, W, H);
    }
    if (L.grain) {
      ctx.globalCompositeOperation = 'overlay';
      ctx.globalAlpha = L.grain * 0.55;
      ctx.fillStyle = getGrain();
      const ox = Math.floor(Math.random() * 256), oy = Math.floor(Math.random() * 256);
      ctx.translate(-ox, -oy);
      ctx.scale(2, 2);
      ctx.fillRect(0, 0, (W + 512) / 2, (H + 512) / 2);
    }
    ctx.restore();
  }

  // Approximates brightness / contrast / saturation with blend modes, for
  // browsers (some Safari versions) that ignore ctx.filter.
  function emulateFilter(W, H) {
    const L = state.look;
    ctx.save();
    if (L.saturation < 0.99) {
      ctx.globalCompositeOperation = 'saturation';
      ctx.globalAlpha = clamp(1 - L.saturation, 0, 1);
      ctx.fillStyle = '#808080';
      ctx.fillRect(0, 0, W, H);
    }
    if (L.contrast < 0.99) {
      ctx.globalCompositeOperation = 'source-over';
      ctx.globalAlpha = clamp(1 - L.contrast, 0, 1);
      ctx.fillStyle = '#808080';
      ctx.fillRect(0, 0, W, H);
    } else if (L.contrast > 1.01) {
      ctx.globalCompositeOperation = 'overlay';
      ctx.globalAlpha = clamp((L.contrast - 1) * 1.6, 0, 1);
      ctx.drawImage(canvas, 0, 0, W, H);
    }
    if (L.brightness < 0.99) {
      ctx.globalCompositeOperation = 'multiply';
      ctx.globalAlpha = 1;
      const v = Math.round(255 * clamp(L.brightness, 0, 1));
      ctx.fillStyle = `rgb(${v},${v},${v})`;
      ctx.fillRect(0, 0, W, H);
    } else if (L.brightness > 1.01) {
      ctx.globalCompositeOperation = 'screen';
      ctx.globalAlpha = 1;
      const v = Math.round(255 * clamp(L.brightness - 1, 0, 1) * 0.8);
      ctx.fillStyle = `rgb(${v},${v},${v})`;
      ctx.fillRect(0, 0, W, H);
    }
    ctx.restore();
  }

  function roundRectPath(x, y, w, h, r) {
    ctx.beginPath();
    if (ctx.roundRect) { ctx.roundRect(x, y, w, h, r); return; }
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }

  function drawText(t, W, H, time) {
    const dur = t.end - t.start;
    const local = time - t.start;
    t._box = null;
    if (dur <= 0 || local < 0 || local > dur || !t.text.trim()) return;
    const st = TEXT_STYLES[t.style] || TEXT_STYLES.heading;
    const size = t.size;
    const full = st.caps ? t.text.toUpperCase() : t.text;
    const lines = full.split('\n');

    ctx.save();
    ctx.font = st.font(size);
    if ('letterSpacing' in ctx) ctx.letterSpacing = `${(st.spacing || 0) * size}px`;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    const lh = size * 1.22;
    const widths = lines.map((l) => ctx.measureText(l).width);
    const maxW = Math.max(1, ...widths);
    const blockH = lh * lines.length;

    const fd = Math.min(0.35, dur / 3);
    let alpha = 1, dy = 0, visible = Infinity;
    if (t.anim !== 'none') alpha = clamp(Math.min(local / fd, (dur - local) / fd), 0, 1);
    if (t.anim === 'rise') {
      const p = clamp(local / 0.6, 0, 1);
      dy = Math.pow(1 - p, 3) * size * 0.7;
    }
    if (t.anim === 'type') {
      alpha = clamp((dur - local) / fd, 0, 1);
      const chars = full.replace(/\n/g, '').length;
      visible = Math.floor(chars * clamp(local / Math.min(1.6, dur * 0.6), 0, 1));
    }

    const cx = t.x * W, cy = t.y * H + dy;
    const top = cy - blockH / 2;
    const padX = size * 0.55, padY = size * 0.32;
    const box = { x: cx - maxW / 2 - padX, y: top - padY, w: maxW + padX * 2, h: blockH + padY * 2 };

    ctx.globalAlpha = alpha;
    if (t.bg === 'box') {
      ctx.fillStyle = t.boxColor;
      roundRectPath(box.x, box.y, box.w, box.h, size * 0.38);
      ctx.fill();
    } else if (t.bg === 'shadow') {
      ctx.shadowColor = 'rgba(0,0,0,0.45)';
      ctx.shadowBlur = size * 0.4;
      ctx.shadowOffsetY = size * 0.04;
    }
    ctx.fillStyle = t.color;
    let remaining = visible;
    lines.forEach((line, i) => {
      let s = line;
      if (remaining !== Infinity) { s = line.slice(0, Math.max(0, remaining)); remaining -= line.length; }
      if (s) ctx.fillText(s, cx - widths[i] / 2, top + lh * (i + 0.5));
    });
    ctx.restore();

    t._box = box;
    if (!state.exporting && state.selText === t) {
      ctx.save();
      ctx.strokeStyle = 'rgba(255,255,255,0.85)';
      ctx.lineWidth = 3;
      ctx.setLineDash([14, 10]);
      roundRectPath(box.x - 6, box.y - 6, box.w + 12, box.h + 12, 12);
      ctx.stroke();
      ctx.restore();
    }
  }

  // ------------------------------------------------------------------- loop
  let lastTs = performance.now();
  let lastLabel = '';
  function tick(ts) {
    const dt = Math.min(0.1, Math.max(0, (ts - lastTs) / 1000));
    lastTs = ts;
    if (state.playing) advance(dt);
    syncMedia();
    if (state.playing || needsRender) {
      needsRender = false;
      render();
      updateTransport();
    }
    requestAnimationFrame(tick);
  }

  function updateTransport() {
    const total = totalDuration();
    const label = `${fmt(state.time)} / ${fmt(total)}`;
    if (label !== lastLabel) { timeLabel.textContent = label; lastLabel = label; }
    scrub.max = String(total);
    if (document.activeElement !== scrub) scrub.value = String(state.time);
    const x = state.time * state.zoom;
    tlPlayhead.style.transform = `translateX(${x}px)`;
    if (state.playing) {
      const left = tlScroll.scrollLeft, w = tlScroll.clientWidth;
      if (x < left || x > left + w - 40) tlScroll.scrollLeft = Math.max(0, x - 40);
    }
    if (state.exporting) updateExportProgress();
  }

  // ----------------------------------------------------------- preview drag
  let textDrag = null;
  function toDesign(e) {
    const r = canvas.getBoundingClientRect();
    const [W, H] = designSize();
    return { x: ((e.clientX - r.left) / r.width) * W, y: ((e.clientY - r.top) / r.height) * H };
  }
  canvas.addEventListener('pointerdown', (e) => {
    if (state.exporting) return;
    const p = toDesign(e);
    const hit = [...state.texts].reverse().find((t) => t._box && p.x >= t._box.x && p.x <= t._box.x + t._box.w && p.y >= t._box.y && p.y <= t._box.y + t._box.h);
    if (!hit) {
      if (state.selText) { state.selText = null; renderPanel(); renderTimeline(); invalidate(); }
      return;
    }
    const [W, H] = designSize();
    if (state.selText !== hit) selectText(hit);
    textDrag = { t: hit, ox: p.x - hit.x * W, oy: p.y - hit.y * H };
    canvas.setPointerCapture(e.pointerId);
    e.preventDefault();
  });
  canvas.addEventListener('pointermove', (e) => {
    const [W, H] = designSize();
    if (!textDrag) {
      const p = toDesign(e);
      const over = state.texts.some((t) => t._box && p.x >= t._box.x && p.x <= t._box.x + t._box.w && p.y >= t._box.y && p.y <= t._box.y + t._box.h);
      canvas.style.cursor = over ? 'move' : 'default';
      return;
    }
    const p = toDesign(e);
    let x = (p.x - textDrag.ox) / W;
    const y = (p.y - textDrag.oy) / H;
    if (Math.abs(x - 0.5) < 0.015) x = 0.5; // snap to centre
    textDrag.t.x = clamp(x, 0, 1);
    textDrag.t.y = clamp(y, 0, 1);
    invalidate();
  });
  const endDrag = () => { textDrag = null; };
  canvas.addEventListener('pointerup', endDrag);
  canvas.addEventListener('pointercancel', endDrag);

  // ----------------------------------------------------------------- timeline
  function niceStep(minSec) {
    for (const s of [0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300]) if (s >= minSec) return s;
    return 600;
  }
  const LANE_H = window.matchMedia && matchMedia('(pointer: coarse)').matches ? 34 : 26;
  function renderTimeline() {
    const px = state.zoom;
    const total = totalDuration();
    const width = Math.max(tlScroll.clientWidth - 28, (total + 3) * px);
    timeline.style.width = `${width}px`;

    const step = niceStep(70 / px);
    const minor = step / (step >= 5 ? 5 : 2);
    const ticks = [];
    const maxT = width / px;
    for (let t = 0, i = 0; t <= maxT; i++, t = i * minor) {
      const major = Math.abs(t / step - Math.round(t / step)) < 1e-6;
      ticks.push(`<div class="tick${major ? ' major' : ''}" style="left:${t * px}px"></div>`);
      if (major) ticks.push(`<div class="tick-label" style="left:${t * px}px">${t < 60 ? `${+t.toFixed(1)}s` : fmt(t).replace(/\.0$/, '')}</div>`);
    }
    tlRuler.innerHTML = ticks.join('');

    tlClips.innerHTML = segments().map((g) => {
      const c = g.clip;
      const sel = c === state.selClip ? ' is-selected' : '';
      return `<div class="tl-clip${sel}" draggable="true" data-id="${c.id}" title="${esc(c.name)}"
        style="left:${g.start * px}px;width:${Math.max(4, g.len * px - 3)}px;background-image:url('${c.thumb}')">
        <span class="lbl">${c.kind === 'image' ? '◻ ' : ''}${fmt(g.len)}</span></div>`;
    }).join('') || '<div class="tl-empty">Clips appear here — drag to reorder</div>';

    const lanes = [];
    const sorted = [...state.texts].sort((a, b) => a.start - b.start);
    const rows = sorted.map((t) => {
      let lane = lanes.findIndex((end) => end <= t.start + 1e-6);
      if (lane < 0) { lane = lanes.length; lanes.push(0); }
      lanes[lane] = t.end;
      const sel = t === state.selText ? ' is-selected' : '';
      return `<div class="tl-text${sel}" data-id="${t.id}" style="left:${t.start * px}px;width:${Math.max(10, (t.end - t.start) * px)}px;top:${lane * LANE_H}px">
        <span class="h l" data-h="l"></span>${esc(t.text.split('\n')[0] || ' ')}<span class="h r" data-h="r"></span></div>`;
    });
    tlTexts.style.height = `${Math.max(1, lanes.length) * LANE_H}px`;
    tlTexts.innerHTML = rows.join('') || '<div class="tl-empty">Text overlays — press “+ Text”</div>';

    tlAudio.innerHTML = state.music
      ? `<div class="tl-music" style="width:${Math.max(60, total * px)}px">♪ ${esc(state.music.name)}</div>`
      : '<div class="tl-empty">Music — add a track in the Audio tab</div>';

    $('#btn-export').disabled = !state.clips.length;
    $('#empty').hidden = state.clips.length > 0;
    invalidate();
  }

  // seek by clicking/dragging on ruler or empty track space
  let scrubbing = false;
  function tlTime(e) {
    const r = timeline.getBoundingClientRect();
    return (e.clientX - r.left) / state.zoom;
  }
  tlRuler.addEventListener('pointerdown', (e) => {
    scrubbing = true;
    tlRuler.setPointerCapture(e.pointerId);
    seek(tlTime(e));
  });
  tlRuler.addEventListener('pointermove', (e) => { if (scrubbing) seek(tlTime(e)); });
  tlRuler.addEventListener('pointerup', () => { scrubbing = false; });
  [tlClips, tlAudio].forEach((el) => el.addEventListener('click', (e) => {
    if (e.target === el) seek(tlTime(e));
  }));

  tlClips.addEventListener('click', (e) => {
    const block = e.target.closest('.tl-clip');
    if (!block) return;
    const clip = state.clips.find((c) => c.id === block.dataset.id);
    if (!clip) return;
    seek(tlTime(e));
    selectClip(clip);
  });

  // drag-to-reorder (HTML5 DnD)
  let dragClipId = null;
  tlClips.addEventListener('dragstart', (e) => {
    const block = e.target.closest('.tl-clip');
    if (!block) return;
    dragClipId = block.dataset.id;
    block.classList.add('is-dragging');
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', dragClipId);
  });
  tlClips.addEventListener('dragend', () => {
    dragClipId = null;
    $$('.tl-clip', tlClips).forEach((b) => b.classList.remove('is-dragging', 'drop-before', 'drop-after'));
  });
  tlClips.addEventListener('dragover', (e) => {
    if (!dragClipId) return;
    e.preventDefault();
    const block = e.target.closest('.tl-clip');
    $$('.tl-clip', tlClips).forEach((b) => b.classList.remove('drop-before', 'drop-after'));
    if (!block) return;
    const r = block.getBoundingClientRect();
    block.classList.add(e.clientX < r.left + r.width / 2 ? 'drop-before' : 'drop-after');
  });
  tlClips.addEventListener('drop', (e) => {
    if (!dragClipId) return;
    e.preventDefault();
    e.stopPropagation();
    const clip = state.clips.find((c) => c.id === dragClipId);
    const block = e.target.closest('.tl-clip');
    if (!clip) return;
    let to = state.clips.length;
    if (block) {
      const target = state.clips.findIndex((c) => c.id === block.dataset.id);
      const r = block.getBoundingClientRect();
      to = e.clientX < r.left + r.width / 2 ? target : target + 1;
    }
    moveClip(clip, to);
  });

  // text bars: drag to move, drag edges to trim
  let barDrag = null;
  tlTexts.addEventListener('pointerdown', (e) => {
    const bar = e.target.closest('.tl-text');
    if (!bar) { if (e.target === tlTexts) seek(tlTime(e)); return; }
    const t = state.texts.find((x) => x.id === bar.dataset.id);
    if (!t) return;
    barDrag = { t, mode: e.target.dataset.h || 'move', x0: e.clientX, s0: t.start, e0: t.end, moved: false };
    tlTexts.setPointerCapture(e.pointerId);
    if (state.selText !== t) selectText(t);
  });
  tlTexts.addEventListener('pointermove', (e) => {
    if (!barDrag) return;
    const d = (e.clientX - barDrag.x0) / state.zoom;
    if (Math.abs(e.clientX - barDrag.x0) > 2) barDrag.moved = true;
    const { t, s0, e0, mode } = barDrag;
    const maxEnd = Math.max(totalDuration(), e0);
    if (mode === 'move') {
      const len = e0 - s0;
      t.start = clamp(s0 + d, 0, Math.max(0, maxEnd - len));
      t.end = t.start + len;
    } else if (mode === 'l') {
      t.start = clamp(s0 + d, 0, e0 - MIN_LEN);
    } else {
      t.end = clamp(e0 + d, s0 + MIN_LEN, maxEnd);
    }
    renderTimeline();
    syncTextTimeInputs();
  });
  tlTexts.addEventListener('pointerup', (e) => {
    if (barDrag && !barDrag.moved) seek(tlTime(e));
    barDrag = null;
  });

  // ------------------------------------------------------------------ panels
  function renderTabs() {
    $$('.tab').forEach((b) => b.classList.toggle('is-active', b.dataset.tab === state.tab));
  }
  function renderPanel() {
    const fn = { look: panelLook, text: panelText, clip: panelClip, audio: panelAudio }[state.tab];
    fn();
  }

  function panelLook() {
    const L = state.look;
    panel.innerHTML = `
      <div class="section">
        <h3>Presets</h3>
        <div class="presets">
          ${Object.entries(PRESETS).map(([k, p]) => `
            <button class="preset${state.preset === k ? ' is-active' : ''}" data-preset="${k}">
              <span class="preset-swatch" style="background:${p.swatch}"></span>${p.label}
            </button>`).join('')}
        </div>
      </div>
      <div class="section">
        <h3>Adjust</h3>
        ${SLIDERS.map(([k, label, min, max, step]) => `
          <div class="slider-row">
            <label for="s-${k}">${label}</label>
            <input type="range" id="s-${k}" data-k="${k}" min="${min}" max="${max}" step="${step}" value="${L[k]}">
            <output id="o-${k}">${showVal(k, L[k])}</output>
          </div>`).join('')}
        ${supportsFilter ? '' : '<p class="hint">This browser uses a lighter-weight approximation for brightness, contrast and saturation, so colours may differ slightly from desktop Chrome.</p>'}
      </div>
      <div class="section">
        <h3>Framing</h3>
        <div class="segmented" id="fit">
          <button data-fit="blur" class="${state.fit === 'blur' ? 'is-active' : ''}">Blur fill</button>
          <button data-fit="cover" class="${state.fit === 'cover' ? 'is-active' : ''}">Crop to fill</button>
          <button data-fit="contain" class="${state.fit === 'contain' ? 'is-active' : ''}">Fit</button>
        </div>
        <label class="toggle"><span>Soft fade between clips</span>
          <input type="checkbox" id="transitions" ${state.transitions ? 'checked' : ''}></label>
        <label class="toggle"><span>Show Reels / TikTok safe zones</span>
          <input type="checkbox" id="safezones" ${state.safeZones ? 'checked' : ''}></label>
      </div>
      <div class="section">
        <h3>Brand logo</h3>
        ${state.logo ? `
          <div class="music-card"><img src="${state.logo.url}" alt="" class="logo-thumb"><span class="n">Logo added</span>
            <button class="btn btn-sm btn-ghost btn-danger" id="logo-del">Remove</button></div>
          <div class="field"><span>Position</span>
            <div class="segmented" id="logo-pos">
              ${[['tl', 'Top left'], ['tc', 'Top'], ['tr', 'Top right'], ['bc', 'Bottom']].map(([k, l]) => `<button data-pos="${k}" class="${state.logo.pos === k ? 'is-active' : ''}">${l}</button>`).join('')}
            </div>
          </div>
          <div class="slider-row" style="margin-top:10px"><label for="logo-size">Size</label>
            <input type="range" id="logo-size" min="0.06" max="0.4" step="0.01" value="${state.logo.size}"><output id="o-logo-size">${Math.round(state.logo.size * 100)}%</output></div>
          <div class="slider-row"><label for="logo-op">Opacity</label>
            <input type="range" id="logo-op" min="0.2" max="1" step="0.01" value="${state.logo.opacity}"><output id="o-logo-op">${Math.round(state.logo.opacity * 100)}%</output></div>
          <p class="hint">Shown exactly as supplied — proportions are locked. Remembered on this device only.</p>
        ` : `
          <button class="btn btn-block" id="logo-add">+ Add AS logo (PNG)</button>
          <p class="hint">Use your official logo file, ideally a transparent PNG. It’s never recoloured or reshaped.</p>
        `}
      </div>`;
    $$('.preset', panel).forEach((b) => b.addEventListener('click', () => {
      state.preset = b.dataset.preset;
      state.look = pickLook(state.preset);
      panelLook();
      invalidate();
    }));
    $$('input[type=range]', panel).forEach((inp) => inp.addEventListener('input', () => {
      const k = inp.dataset.k;
      state.look[k] = parseFloat(inp.value);
      $(`#o-${k}`).textContent = showVal(k, state.look[k]);
      state.preset = 'custom';
      $$('.preset', panel).forEach((b) => b.classList.remove('is-active'));
      invalidate();
    }));
    $$('#fit button', panel).forEach((b) => b.addEventListener('click', () => {
      state.fit = b.dataset.fit;
      $$('#fit button', panel).forEach((x) => x.classList.toggle('is-active', x === b));
      invalidate();
    }));
    $('#transitions').addEventListener('change', (e) => { state.transitions = e.target.checked; invalidate(); });
    $('#safezones').addEventListener('change', (e) => { state.safeZones = e.target.checked; invalidate(); });
    if (state.logo) {
      $('#logo-del').addEventListener('click', () => { removeLogo(); panelLook(); });
      $$('#logo-pos button', panel).forEach((b) => b.addEventListener('click', () => {
        state.logo.pos = b.dataset.pos;
        $$('#logo-pos button', panel).forEach((x) => x.classList.toggle('is-active', x === b));
        saveLogoPrefs(); invalidate();
      }));
      $('#logo-size').addEventListener('input', (e) => { state.logo.size = +e.target.value; $('#o-logo-size').textContent = `${Math.round(state.logo.size * 100)}%`; saveLogoPrefs(); invalidate(); });
      $('#logo-op').addEventListener('input', (e) => { state.logo.opacity = +e.target.value; $('#o-logo-op').textContent = `${Math.round(state.logo.opacity * 100)}%`; saveLogoPrefs(); invalidate(); });
    } else {
      $('#logo-add').addEventListener('click', () => logoInput.click());
    }
  }

  // ------------------------------------------------------------------- logo
  const LOGO_KEY = 'tas-logo-v1';
  const logoInput = document.createElement('input');
  logoInput.type = 'file';
  logoInput.accept = 'image/png,image/svg+xml,image/webp,image/*';
  logoInput.hidden = true;
  document.body.appendChild(logoInput);
  logoInput.addEventListener('change', async () => {
    const f = logoInput.files[0];
    logoInput.value = '';
    if (!f) return;
    const url = await new Promise((res) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = () => res(null); r.readAsDataURL(f); });
    if (!url || !(await setLogo(url, {}))) { toast('Couldn’t open that logo file'); return; }
    try { localStorage.setItem(LOGO_KEY, JSON.stringify({ url, pos: state.logo.pos, size: state.logo.size, opacity: state.logo.opacity })); }
    catch { toast('Logo added (too large to remember for next time)'); }
    if (state.tab === 'look') panelLook();
  });
  async function setLogo(url, { pos = 'tr', size = 0.16, opacity = 0.92 }) {
    const img = new Image();
    img.src = url;
    try { await img.decode(); } catch { return false; }
    state.logo = { img, url, pos, size, opacity };
    invalidate();
    return true;
  }
  function saveLogoPrefs() {
    try {
      const raw = JSON.parse(localStorage.getItem(LOGO_KEY) || 'null');
      if (raw) localStorage.setItem(LOGO_KEY, JSON.stringify({ ...raw, pos: state.logo.pos, size: state.logo.size, opacity: state.logo.opacity }));
    } catch { /* storage unavailable */ }
  }
  function removeLogo() {
    state.logo = null;
    try { localStorage.removeItem(LOGO_KEY); } catch { /* ignore */ }
    invalidate();
  }
  async function restoreLogo() {
    try {
      const raw = JSON.parse(localStorage.getItem(LOGO_KEY) || 'null');
      if (raw && raw.url && (await setLogo(raw.url, raw)) && state.tab === 'look') panelLook();
    } catch { /* storage unavailable */ }
  }
  function showVal(k, v) {
    if (['brightness', 'contrast', 'saturation'].includes(k)) return `${Math.round(v * 100)}%`;
    if (k === 'warmth') return v > 0 ? `+${Math.round(v * 100)}` : `${Math.round(v * 100)}`;
    return `${Math.round(v * 100)}`;
  }

  function panelText() {
    const t = state.selText;
    const list = [...state.texts].sort((a, b) => a.start - b.start).map((x) => `
      <button class="text-item${x === t ? ' is-active' : ''}" data-id="${x.id}">
        <span class="t">${esc(x.text.split('\n')[0] || '(empty)')}</span>
        <span class="d">${fmt(x.start)}–${fmt(x.end)}</span>
      </button>`).join('');
    panel.innerHTML = `
      <div class="section">
        <button class="btn btn-primary btn-block" id="t-add">+ Add text at playhead</button>
        ${list ? `<div class="text-list">${list}</div>` : '<p class="hint">Serif for headings, sans for captions. Drag text on the preview; turn on safe zones in Look to keep it clear of the app interface.</p>'}
      </div>
      ${t ? textEditor(t) : ''}`;
    $('#t-add').addEventListener('click', addText);
    $$('.text-item', panel).forEach((b) => b.addEventListener('click', () => {
      const x = state.texts.find((q) => q.id === b.dataset.id);
      if (x) { seek(x.start + 0.01); selectText(x); }
    }));
    if (t) bindTextEditor(t);
  }
  function textEditor(t) {
    return `
      <div class="section">
        <h3>Edit text</h3>
        <label class="field"><span>Words</span><textarea id="t-text" rows="3">${esc(t.text)}</textarea></label>
        <div class="field"><span>Style</span>
          <div class="style-grid">
            ${Object.entries(TEXT_STYLES).map(([k, s]) => `<button class="style-btn${t.style === k ? ' is-active' : ''}" data-style="${k}" style="font:${s.css}${s.caps ? ';letter-spacing:.14em' : ''}">${s.caps ? s.label.toUpperCase() : s.label}</button>`).join('')}
          </div>
        </div>
        <div class="field"><span>Size</span>
          <input type="range" id="t-size" min="32" max="220" step="1" value="${t.size}">
        </div>
        <div class="field"><span>Colour</span>
          <div class="swatches" id="t-colors">
            ${TEXT_COLORS.map((c) => `<button class="swatch${t.color === c ? ' is-active' : ''}" data-c="${c}" style="background:${c}" aria-label="${c}"></button>`).join('')}
            <input type="color" id="t-color" value="${t.color}" aria-label="Custom colour">
          </div>
        </div>
        <div class="field"><span>Background</span>
          <div class="segmented" id="t-bg">
            ${['shadow', 'box', 'none'].map((b) => `<button data-bg="${b}" class="${t.bg === b ? 'is-active' : ''}">${{ shadow: 'Soft shadow', box: 'Label', none: 'None' }[b]}</button>`).join('')}
          </div>
          <div class="swatches" id="t-boxcolors" ${t.bg === 'box' ? '' : 'hidden'}>
            ${BOX_COLORS.map((c) => `<button class="swatch${t.boxColor === c ? ' is-active' : ''}" data-c="${c}" style="background:${c}" aria-label="${c}"></button>`).join('')}
          </div>
        </div>
        <div class="field"><span>Animation</span>
          <div class="segmented" id="t-anim">
            ${Object.entries(ANIMS).map(([k, l]) => `<button data-anim="${k}" class="${t.anim === k ? 'is-active' : ''}">${l}</button>`).join('')}
          </div>
        </div>
        <div class="row">
          <label class="field"><span>Starts</span>
            <span class="time-input"><input type="number" id="t-start" min="0" step="0.1" value="${t.start.toFixed(1)}">
            <button class="btn btn-sm" id="t-start-ph" title="Set to playhead">⇤</button></span></label>
          <label class="field"><span>Ends</span>
            <span class="time-input"><input type="number" id="t-end" min="0" step="0.1" value="${t.end.toFixed(1)}">
            <button class="btn btn-sm" id="t-end-ph" title="Set to playhead">⇥</button></span></label>
        </div>
        <div class="btn-row">
          <button class="btn btn-sm" id="t-center">Centre</button>
          <button class="btn btn-sm" id="t-dup">Duplicate</button>
          <button class="btn btn-sm btn-danger" id="t-del">Delete</button>
        </div>
      </div>`;
  }
  function bindTextEditor(t) {
    const changed = () => { invalidate(); renderTimeline(); refreshTextList(); };
    $('#t-text').addEventListener('input', (e) => { t.text = e.target.value; changed(); });
    $$('.style-btn', panel).forEach((b) => b.addEventListener('click', () => {
      t.style = b.dataset.style;
      $$('.style-btn', panel).forEach((x) => x.classList.toggle('is-active', x === b));
      invalidate();
    }));
    $('#t-size').addEventListener('input', (e) => { t.size = +e.target.value; invalidate(); });
    $$('#t-colors .swatch', panel).forEach((b) => b.addEventListener('click', () => {
      t.color = b.dataset.c;
      $('#t-color').value = t.color;
      $$('#t-colors .swatch', panel).forEach((x) => x.classList.toggle('is-active', x === b));
      invalidate();
    }));
    $('#t-color').addEventListener('input', (e) => {
      t.color = e.target.value;
      $$('#t-colors .swatch', panel).forEach((x) => x.classList.remove('is-active'));
      invalidate();
    });
    $$('#t-bg button', panel).forEach((b) => b.addEventListener('click', () => {
      t.bg = b.dataset.bg;
      $$('#t-bg button', panel).forEach((x) => x.classList.toggle('is-active', x === b));
      $('#t-boxcolors').hidden = t.bg !== 'box';
      if (t.bg === 'box' && t.color === t.boxColor) t.color = t.boxColor === '#1a1715' ? '#f8f4ee' : '#1a1715';
      invalidate();
    }));
    $$('#t-boxcolors .swatch', panel).forEach((b) => b.addEventListener('click', () => {
      t.boxColor = b.dataset.c;
      if (t.color === t.boxColor) t.color = t.boxColor === '#1a1715' ? '#f8f4ee' : '#1a1715';
      $$('#t-boxcolors .swatch', panel).forEach((x) => x.classList.toggle('is-active', x === b));
      invalidate();
    }));
    $$('#t-anim button', panel).forEach((b) => b.addEventListener('click', () => {
      t.anim = b.dataset.anim;
      $$('#t-anim button', panel).forEach((x) => x.classList.toggle('is-active', x === b));
      seek(t.start);
    }));
    $('#t-start').addEventListener('change', (e) => {
      t.start = clamp(parseFloat(e.target.value) || 0, 0, t.end - MIN_LEN);
      syncTextTimeInputs(); changed();
    });
    $('#t-end').addEventListener('change', (e) => {
      t.end = Math.max(t.start + MIN_LEN, parseFloat(e.target.value) || 0);
      syncTextTimeInputs(); changed();
    });
    $('#t-start-ph').addEventListener('click', () => { t.start = Math.min(state.time, t.end - MIN_LEN); syncTextTimeInputs(); changed(); });
    $('#t-end-ph').addEventListener('click', () => { t.end = Math.max(state.time, t.start + MIN_LEN); syncTextTimeInputs(); changed(); });
    $('#t-center').addEventListener('click', () => { t.x = 0.5; t.y = 0.5; invalidate(); });
    $('#t-dup').addEventListener('click', () => {
      const len = t.end - t.start;
      const copy = { ...t, id: uid(), start: t.end, end: t.end + len, _box: null };
      state.texts.push(copy);
      selectText(copy);
      seek(copy.start + 0.01);
    });
    $('#t-del').addEventListener('click', () => removeText(t));
  }
  function syncTextTimeInputs() {
    const t = state.selText;
    if (!t || state.tab !== 'text') return;
    const s = $('#t-start'), e = $('#t-end');
    if (s && document.activeElement !== s) s.value = t.start.toFixed(1);
    if (e && document.activeElement !== e) e.value = t.end.toFixed(1);
    refreshTextList();
  }
  function refreshTextList() {
    $$('.text-item', panel).forEach((b) => {
      const x = state.texts.find((q) => q.id === b.dataset.id);
      if (!x) return;
      b.querySelector('.t').textContent = x.text.split('\n')[0] || '(empty)';
      b.querySelector('.d').textContent = `${fmt(x.start)}–${fmt(x.end)}`;
    });
  }

  function panelClip() {
    const c = state.selClip;
    if (!c || !state.clips.includes(c)) {
      panel.innerHTML = `<div class="section"><p class="muted">${state.clips.length ? 'Select a clip on the timeline to trim it.' : 'Add a video or photo to get started.'}</p></div>${shortcuts()}`;
      return;
    }
    const idx = state.clips.indexOf(c);
    const isVid = c.kind === 'video';
    panel.innerHTML = `
      <div class="section">
        <div class="clip-head">
          <div class="clip-thumb" style="background-image:url('${c.thumb}')"></div>
          <div><div class="clip-name">${esc(c.name)}</div>
          <div class="muted">${isVid ? `Video · ${fmt(c.srcDur)} source` : 'Photo'} · clip ${idx + 1} of ${state.clips.length}</div></div>
        </div>
      </div>
      <div class="section">
        <h3>${isVid ? 'Trim' : 'Duration'}</h3>
        ${isVid ? `
          <div class="slider-row"><label for="c-in">Start</label>
            <input type="range" id="c-in" min="0" max="${c.srcDur}" step="0.01" value="${c.in}"><output id="o-in">${fmt(c.in)}</output></div>
          <div class="slider-row"><label for="c-out">End</label>
            <input type="range" id="c-out" min="0" max="${c.srcDur}" step="0.01" value="${c.out}"><output id="o-out">${fmt(c.out)}</output></div>
          <p class="hint" id="c-len">Clip length ${fmt(clipLen(c))}</p>
        ` : `
          <div class="slider-row"><label for="c-dur">Show for</label>
            <input type="range" id="c-dur" min="0.5" max="15" step="0.1" value="${clipLen(c)}"><output id="o-dur">${clipLen(c).toFixed(1)}s</output></div>
          <label class="toggle"><span>Slow zoom (Ken Burns)</span><input type="checkbox" id="c-kb" ${c.kenBurns ? 'checked' : ''}></label>
        `}
      </div>
      ${isVid ? `
      <div class="section">
        <h3>Sound</h3>
        <div class="slider-row"><label for="c-vol">Volume</label>
          <input type="range" id="c-vol" min="0" max="1.5" step="0.01" value="${c.volume}"><output id="o-vol">${Math.round(c.volume * 100)}%</output></div>
      </div>` : ''}
      <div class="section">
        <h3>Arrange</h3>
        <div class="btn-row">
          <button class="btn btn-sm" id="c-left" ${idx === 0 ? 'disabled' : ''}>← Move</button>
          <button class="btn btn-sm" id="c-right" ${idx === state.clips.length - 1 ? 'disabled' : ''}>Move →</button>
          <button class="btn btn-sm" id="c-split">Split at playhead</button>
          <button class="btn btn-sm" id="c-dup">Duplicate</button>
          <button class="btn btn-sm btn-danger" id="c-del">Delete</button>
        </div>
      </div>
      ${shortcuts()}`;

    if (isVid) {
      const inEl = $('#c-in'), outEl = $('#c-out');
      const onTrim = (which) => {
        let a = parseFloat(inEl.value), b = parseFloat(outEl.value);
        if (which === 'in') a = Math.min(a, b - MIN_LEN); else b = Math.max(b, a + MIN_LEN);
        c.in = clamp(a, 0, c.srcDur - MIN_LEN);
        c.out = clamp(b, c.in + MIN_LEN, c.srcDur);
        inEl.value = c.in; outEl.value = c.out;
        $('#o-in').textContent = fmt(c.in);
        $('#o-out').textContent = fmt(c.out);
        $('#c-len').textContent = `Clip length ${fmt(clipLen(c))}`;
        const start = clipStart(c);
        seek(which === 'in' ? start : start + clipLen(c) - 0.03);
        renderTimeline();
      };
      inEl.addEventListener('input', () => onTrim('in'));
      outEl.addEventListener('input', () => onTrim('out'));
      $('#c-vol').addEventListener('input', (e) => { c.volume = +e.target.value; $('#o-vol').textContent = `${Math.round(c.volume * 100)}%`; });
    } else {
      $('#c-dur').addEventListener('input', (e) => {
        c.out = c.in + +e.target.value;
        $('#o-dur').textContent = `${(+e.target.value).toFixed(1)}s`;
        clampTime();
        renderTimeline();
      });
      $('#c-kb').addEventListener('change', (e) => { c.kenBurns = e.target.checked; invalidate(); });
    }
    $('#c-left').addEventListener('click', () => moveClip(c, idx - 1));
    $('#c-right').addEventListener('click', () => moveClip(c, idx + 2));
    $('#c-split').addEventListener('click', splitAtPlayhead);
    $('#c-dup').addEventListener('click', () => duplicateClip(c));
    $('#c-del').addEventListener('click', () => removeClip(c));
  }
  function shortcuts() {
    return `<div class="section"><h3>Shortcuts</h3><ul class="kbd-list">
      <li><span>Play / pause</span><kbd>Space</kbd></li>
      <li><span>Split clip</span><kbd>S</kbd></li>
      <li><span>Add text</span><kbd>T</kbd></li>
      <li><span>Delete selection</span><kbd>Del</kbd></li>
      <li><span>Step frame / 1s</span><span><kbd>←</kbd> <kbd>→</kbd> + <kbd>Shift</kbd></span></li>
    </ul></div>`;
  }

  function panelAudio() {
    const m = state.music;
    panel.innerHTML = `
      <div class="section">
        <h3>Music</h3>
        ${m ? `
          <div class="music-card"><span aria-hidden="true">♪</span><span class="n" title="${esc(m.name)}">${esc(m.name)}</span>
            <button class="btn btn-sm btn-ghost btn-danger" id="m-del">Remove</button></div>
          <div class="slider-row" style="margin-top:12px"><label for="m-vol">Volume</label>
            <input type="range" id="m-vol" min="0" max="1.5" step="0.01" value="${state.musicVolume}"><output id="o-mvol">${Math.round(state.musicVolume * 100)}%</output></div>
          <p class="hint">Music starts with your first clip, loops if it’s shorter than the edit, and fades out over the last 1.5 seconds.</p>
          <div class="btn-row"><button class="btn btn-sm" id="m-add">Replace track</button></div>
        ` : `
          <button class="btn btn-primary btn-block" id="m-add">+ Add music</button>
          <p class="hint">MP3, M4A, WAV or OGG from your device.</p>
        `}
      </div>
      <div class="section">
        <h3>Clip sound</h3>
        <p class="muted" style="margin:0 0 8px">Each video keeps its own sound. Change it per clip in the Clip tab.</p>
        <div class="btn-row">
          <button class="btn btn-sm" id="a-mute">Mute all clips</button>
          <button class="btn btn-sm" id="a-unmute">Unmute all</button>
        </div>
      </div>`;
    $('#m-add').addEventListener('click', () => $('#file-music').click());
    if (m) {
      $('#m-del').addEventListener('click', () => { removeMusic(); refreshAll(); });
      $('#m-vol').addEventListener('input', (e) => { state.musicVolume = +e.target.value; $('#o-mvol').textContent = `${Math.round(state.musicVolume * 100)}%`; });
    }
    $('#a-mute').addEventListener('click', () => { state.clips.forEach((c) => { if (c.kind === 'video') c.volume = 0; }); toast('All clips muted'); });
    $('#a-unmute').addEventListener('click', () => { state.clips.forEach((c) => { if (c.kind === 'video') c.volume = 1; }); toast('Clip sound restored'); });
  }

  function refreshAll() {
    clampTime();
    renderTabs();
    renderPanel();
    renderTimeline();
  }

  // ------------------------------------------------------------------ export
  let recorder = null;
  let chunks = [];
  let exportCancelled = false;
  let exportMime = '';
  let lastExportUrl = null;

  function pickMime() {
    if (!window.MediaRecorder) return null;
    const list = IS_SAFARI ? ['video/mp4', ...MIME_CANDIDATES] : MIME_CANDIDATES;
    return list.find((m) => { try { return MediaRecorder.isTypeSupported(m); } catch { return false; } }) || '';
  }

  async function startExport() {
    if (!state.clips.length || state.exporting) return;
    const mime = pickMime();
    if (mime === null || !canvas.captureStream) {
      showModal(`<h2>Can’t export here</h2><p class="muted">This browser doesn’t support recording video from the page. Try the latest Chrome, Edge or Firefox.</p>
        <div class="modal-actions"><button class="btn" data-close>Close</button></div>`);
      return;
    }
    pause();
    ensureAudio();
    if (audioCtx && audioCtx.state !== 'running') audioCtx.resume().catch(() => {});
    unlockMedia();
    showModal(`<h2>Exporting…</h2>
      <p class="muted">Your edit is playing through once to record it. Keep this tab open and the screen on.</p>
      <div class="progress"><div id="ex-bar"></div></div>
      <p class="muted" id="ex-label">Preparing…</p>
      <div class="modal-actions"><button class="btn" id="ex-cancel">Cancel</button></div>`, { closable: false });
    $('#ex-cancel').addEventListener('click', cancelExport);

    try { await document.fonts.ready; } catch { /* ignore */ }

    renderScale = 1;
    applyCanvasSize();
    state.exporting = true;
    exportCancelled = false;
    state.time = 0;
    activeClip = null;

    // make sure the very first frame is decoded before we start recording
    const first = state.clips[0];
    if (first.kind === 'video') {
      first.el.currentTime = first.in;
      await once(first.el, 'seeked', 2000);
    }
    render();

    const stream = canvas.captureStream(30);
    if (recDest) recDest.stream.getAudioTracks().forEach((tr) => stream.addTrack(tr));
    exportMime = mime;
    const opts = { videoBitsPerSecond: 10_000_000, audioBitsPerSecond: 192_000 };
    if (mime) opts.mimeType = mime;
    try {
      recorder = new MediaRecorder(stream, opts);
    } catch (err) {
      recorder = new MediaRecorder(stream);
    }
    exportMime = recorder.mimeType || mime || 'video/webm';
    chunks = [];
    recorder.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
    recorder.onstop = onRecorderStop;
    play();
    syncMedia();
    if (first.kind === 'video' && first.el.paused) await once(first.el, 'playing', 1500);
    if (exportCancelled) return;
    recorder.start(500);
  }

  function updateExportProgress() {
    const total = totalDuration() || 1;
    const p = clamp(state.time / total, 0, 1);
    const bar = $('#ex-bar');
    if (bar) bar.style.width = `${(p * 100).toFixed(1)}%`;
    const lbl = $('#ex-label');
    if (lbl) lbl.textContent = `${Math.round(p * 100)}% · ${fmt(state.time)} of ${fmt(total)}`;
  }

  function finishExport() {
    // let the final frame land in the stream before stopping
    setTimeout(() => { if (recorder && recorder.state !== 'inactive') recorder.stop(); }, 250);
  }
  function cancelExport() {
    exportCancelled = true;
    pause();
    if (recorder && recorder.state !== 'inactive') recorder.stop();
    else endExportState();
  }
  function endExportState() {
    state.exporting = false;
    renderScale = PREVIEW_SCALE;
    applyCanvasSize();
    recorder = null;
  }
  function onRecorderStop() {
    const cancelled = exportCancelled;
    const type = exportMime.split(';')[0] || 'video/webm';
    const blob = new Blob(chunks, { type });
    chunks = [];
    endExportState();
    if (cancelled) { hideModal(); toast('Export cancelled'); return; }
    if (lastExportUrl) URL.revokeObjectURL(lastExportUrl);
    lastExportUrl = URL.createObjectURL(blob);
    const ext = type.includes('mp4') ? 'mp4' : 'webm';
    const stamp = new Date().toISOString().slice(0, 16).replace(/[-:T]/g, '');
    const name = `aesthetic-society-${stamp}.${ext}`;
    const mb = (blob.size / 1048576).toFixed(1);
    let shareFile = null;
    try {
      const f = new File([blob], name, { type });
      if (navigator.canShare && navigator.canShare({ files: [f] })) shareFile = f;
    } catch { /* File constructor or canShare unavailable */ }
    showModal(`<h2>Your video is ready ✦</h2>
      <video src="${lastExportUrl}" controls playsinline></video>
      <p class="muted">${ext.toUpperCase()} · ${ASPECTS[state.aspect].w}×${ASPECTS[state.aspect].h} · ${mb} MB</p>
      ${ext === 'webm' ? '<p class="hint">Your browser saves WebM. Most apps accept it; for the iPhone camera roll, export from Safari or a recent Chrome to get MP4.</p>' : ''}
      ${shareFile ? '<p class="hint">On iPhone, tap “Save or share” and choose “Save Video” to put it in Photos.</p>' : ''}
      <div class="modal-actions">
        ${shareFile ? '<button class="btn btn-primary" id="ex-share">Save or share</button>' : ''}
        <a class="btn${shareFile ? '' : ' btn-primary'}" id="ex-dl" href="${lastExportUrl}" download="${name}">Download</a>
        <button class="btn" data-close>Back to editing</button>
      </div>`);
    if (shareFile) {
      $('#ex-share').addEventListener('click', () => {
        navigator.share({ files: [shareFile], title: 'The Aesthetic Society' }).catch(() => {});
      });
    }
    window.__lastExport = { size: blob.size, type, name }; // handy for automated checks
  }

  function showModal(html, { closable = true } = {}) {
    const m = $('#modal');
    $('#modal-body').innerHTML = html;
    m.hidden = false;
    m.dataset.closable = closable ? '1' : '';
    $$('[data-close]', m).forEach((b) => b.addEventListener('click', hideModal));
  }
  function hideModal() {
    const m = $('#modal');
    m.hidden = true;
    const v = $('video', m);
    if (v) v.pause();
    $('#modal-body').innerHTML = '';
  }
  $('#modal').addEventListener('click', (e) => {
    if (e.target.id === 'modal' && e.currentTarget.dataset.closable) hideModal();
  });

  // ------------------------------------------------------------------ toasts
  function toast(msg) {
    const el = document.createElement('div');
    el.className = 'toast';
    el.textContent = msg;
    $('#toasts').appendChild(el);
    setTimeout(() => el.remove(), 2800);
  }

  // ------------------------------------------------------------------ wiring
  const aspectSel = $('#aspect');
  aspectSel.innerHTML = Object.entries(ASPECTS).map(([k, a]) => `<option value="${k}">${a.label}</option>`).join('');
  aspectSel.value = state.aspect;
  aspectSel.addEventListener('change', () => { state.aspect = aspectSel.value; applyCanvasSize(); });

  const clipInput = $('#file-clips');
  const openPicker = () => clipInput.click();
  $('#btn-import').addEventListener('click', openPicker);
  $('#btn-import-empty').addEventListener('click', openPicker);
  clipInput.addEventListener('change', async () => { await addFiles(clipInput.files); clipInput.value = ''; });
  const musicInput = $('#file-music');
  musicInput.addEventListener('change', async () => { if (musicInput.files[0]) await setMusic(musicInput.files[0]); musicInput.value = ''; });

  $('#btn-export').addEventListener('click', startExport);
  playBtn.addEventListener('click', togglePlay);
  scrub.addEventListener('input', () => seek(parseFloat(scrub.value)));
  $('#btn-split').addEventListener('click', splitAtPlayhead);
  $('#btn-add-text').addEventListener('click', addText);
  $('#btn-delete').addEventListener('click', deleteSelection);
  const zoomEl = $('#zoom');
  zoomEl.value = state.zoom;
  zoomEl.addEventListener('input', () => { state.zoom = +zoomEl.value; renderTimeline(); });
  $$('.tab').forEach((b) => b.addEventListener('click', () => { state.tab = b.dataset.tab; renderTabs(); renderPanel(); }));

  // drag & drop files anywhere
  const stage = $('#stage');
  let dragDepth = 0;
  const hasFiles = (e) => e.dataTransfer && [...e.dataTransfer.types].includes('Files');
  window.addEventListener('dragenter', (e) => { if (hasFiles(e)) { dragDepth++; stage.classList.add('is-drop'); } });
  window.addEventListener('dragleave', (e) => { if (hasFiles(e) && --dragDepth <= 0) { dragDepth = 0; stage.classList.remove('is-drop'); } });
  window.addEventListener('dragover', (e) => { if (hasFiles(e)) e.preventDefault(); });
  window.addEventListener('drop', (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    dragDepth = 0;
    stage.classList.remove('is-drop');
    if (!state.exporting) addFiles(e.dataTransfer.files);
  });

  window.addEventListener('keydown', (e) => {
    if (state.exporting) return;
    const tag = (e.target.tagName || '').toLowerCase();
    if (['input', 'textarea', 'select'].includes(tag) && e.target.type !== 'range') return;
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === ' ') { e.preventDefault(); togglePlay(); }
    else if (e.key === 's' || e.key === 'S') splitAtPlayhead();
    else if (e.key === 't' || e.key === 'T') { e.preventDefault(); addText(); }
    else if (e.key === 'Delete' || e.key === 'Backspace') { e.preventDefault(); deleteSelection(); }
    else if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
      if (e.target.type === 'range') return;
      e.preventDefault();
      const step = e.shiftKey ? 1 : 1 / 30;
      seek(state.time + (e.key === 'ArrowLeft' ? -step : step));
    } else if (e.key === 'Home') seek(0);
    else if (e.key === 'End') seek(totalDuration());
    else if (e.key === 'Escape' && !$('#modal').hidden && $('#modal').dataset.closable) hideModal();
  });

  document.addEventListener('visibilitychange', () => {
    if (document.hidden && state.exporting) toast('Keep this tab visible while exporting');
  });
  if (document.fonts) document.fonts.addEventListener?.('loadingdone', invalidate);
  window.addEventListener('resize', () => renderTimeline());

  // ------------------------------------------------------------------- boot
  if (window.matchMedia && matchMedia('(pointer: coarse)').matches) {
    $('#empty-title').textContent = 'Add videos or photos';
    $('#empty-sub').hidden = true;
  }
  applyCanvasSize();
  refreshAll();
  restoreLogo();
  requestAnimationFrame(tick);

  // exposed for debugging / automated tests
  window.katie = { state, addFiles, play, pause, seek, startExport, totalDuration, splitAtPlayhead, addText };
})();
