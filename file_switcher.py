import base64
import html
import json
import mimetypes
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog
from urllib.parse import quote

import pygame

try:
    from PIL import Image, ImageTk
except ImportError:  # Pillow is needed to show jpg/webp/etc.
    Image = ImageTk = None

try:
    import cv2  # OpenCV is needed to play video
except ImportError:
    cv2 = None

AUDIO_EXTENSIONS = (".mp3", ".wav", ".ogg", ".flac", ".m4a")
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp")
VIDEO_EXTENSIONS = (".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v")
PAIRINGS_FILE = "photo_pairings.json"  # saved inside the target folder
MAX_W, MAX_H = 480, 300
TICK_MS = 200        # how often we check playback when showing a photo
TICK_MS_VIDEO = 33   # faster checks while a video is on screen (~30 fps)
DEFAULT_STATUS = "← Previous  |  Space: Pause/Resume  |  → Next  |  I: Import  |  P: Add photo/video  |  O: Audio order  |  E: Export  |  F: Full screen"
UNSET = object()

MIME_BY_EXT = {
    ".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg", ".flac": "audio/flac", ".m4a": "audio/mp4",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
    ".bmp": "image/bmp", ".webp": "image/webp",
    ".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm",
    ".avi": "video/x-msvideo", ".mkv": "video/x-matroska",
}

# The exported slideshow: a single HTML page. __TITLE__ and __DATA__ are filled in at export time.
SLIDESHOW_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  :root { --bg:#111318; --panel:#1b1e26; --text:#eceef3; --muted:#98a0b3; --accent:#6aa9ff; }
  * { box-sizing: border-box; }
  html, body { height: 100%; margin: 0; background: var(--bg); color: var(--text);
               font-family: system-ui, -apple-system, "Segoe UI", Roboto, Arial, sans-serif; }
  body { display: flex; flex-direction: column; }
  header { display: flex; justify-content: space-between; gap: 12px; padding: 12px 18px; background: var(--panel); }
  #title { font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  #count { color: var(--muted); white-space: nowrap; }
  #stage { flex: 1; min-height: 0; display: flex; align-items: center; justify-content: center; padding: 12px; }
  #stage img, #stage video { max-width: 100%; max-height: 100%; object-fit: contain; border-radius: 6px; }
  .empty { color: var(--muted); font-size: 1.1rem; }
  #chips { display: flex; flex-wrap: wrap; gap: 6px; justify-content: center; padding: 0 12px 8px; min-height: 8px; }
  .chip { background: var(--panel); color: var(--muted); border: 1px solid #2c303b; border-radius: 999px;
          padding: 4px 12px; cursor: pointer; font-size: 0.85rem; }
  .chip.on { color: var(--text); border-color: var(--accent); background: #22324a; }
  #bar { display: flex; align-items: center; gap: 10px; padding: 12px 18px; background: var(--panel); }
  #bar button { background: #2a2f3b; color: var(--text); border: 0; border-radius: 6px; padding: 8px 14px;
                font-size: 0.95rem; cursor: pointer; }
  #bar button:hover { background: #343a49; }
  #audio { flex: 1; min-width: 0; height: 36px; }
  #overlay { position: fixed; inset: 0; background: rgba(10,11,15,0.92); display: flex; flex-direction: column;
             align-items: center; justify-content: center; gap: 10px; cursor: pointer; text-align: center; padding: 20px; }
  #overlay h1 { margin: 0; font-size: 1.6rem; }
  #overlay p { margin: 0; color: var(--muted); }
  /* full screen: only the picture, controls fade in when the mouse moves */
  body.fs { cursor: none; }
  body.fs.ui { cursor: default; }
  body.fs #stage { padding: 0; }
  body.fs #chips { display: none; }
  body.fs header, body.fs #bar { position: fixed; left: 0; right: 0; z-index: 5; opacity: 0;
                                 transition: opacity 0.2s; background: rgba(27,30,38,0.85); }
  body.fs header { top: 0; }
  body.fs #bar { bottom: 0; }
  body.fs.ui header, body.fs.ui #bar { opacity: 1; }
</style>
</head>
<body>
<header><div id="title"></div><div id="count"></div></header>
<div id="stage"></div>
<div id="chips"></div>
<div id="bar">
  <button id="prev" title="Previous slide (Left arrow)">&larr; Prev</button>
  <button id="play" title="Play / pause (Space)">Play / Pause</button>
  <button id="next" title="Next slide (Right arrow)">Next &rarr;</button>
  <button id="full" title="Full screen (F)">Full screen</button>
  <audio id="audio" controls></audio>
</div>
<div id="overlay"><h1>__TITLE__</h1><p>Click or press any key to start</p><p>&larr; &rarr; change slides &nbsp;|&nbsp; Space: play / pause &nbsp;|&nbsp; F: full screen</p></div>

<script id="data" type="application/json">__DATA__</script>
<script>
  const DATA = JSON.parse(document.getElementById('data').textContent);
  const MEDIA = DATA.media, SLIDES = DATA.slides;
  const $ = id => document.getElementById(id);
  const stage = $('stage'), audio = $('audio'), chips = $('chips');
  let idx = 0, active = -2, started = false, curVideo = null, sched = null;

  function fmt(s) { s = Math.floor(s); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); }

  function clearStage() { stage.textContent = ''; curVideo = null; }

  function showMedia(kind, src, standalone) {
    clearStage();
    if (!src) {
      const p = document.createElement('div');
      p.className = 'empty';
      p.textContent = 'Nothing at this moment';
      stage.appendChild(p);
      return;
    }
    let el;
    if (kind === 'video') {
      el = document.createElement('video');
      el.playsInline = true;
      if (standalone) { el.controls = true; } else { el.muted = true; el.loop = true; }
      el.src = src;
      curVideo = el;
      stage.appendChild(el);
      if (started && (standalone || !audio.paused)) el.play().catch(() => {});
    } else {
      el = document.createElement('img');
      el.src = src;
      stage.appendChild(el);
    }
  }

  function renderChips() {
    chips.textContent = '';
    const s = SLIDES[idx];
    if (!s.audio) {  // a photo with timed audio: list its audios
      (s.sounds || []).forEach((c, i) => {
        const b = document.createElement('button');
        b.className = 'chip' + (sched && i === sched.cur ? ' on' : '');
        b.textContent = fmt(c.time) + '  \uD83D\uDD0A ' + c.name;
        b.onclick = () => { if (sched) { sched.elapsed = c.time; sched.next = i; } };
        chips.appendChild(b);
      });
      return;
    }
    s.cues.forEach((c, i) => {
      const b = document.createElement('button');
      b.className = 'chip' + (i === active ? ' on' : '');
      b.textContent = fmt(c.time) + '  ' + (c.kind === 'video' ? '\uD83C\uDFAC ' : '\uD83D\uDDBC ') + c.name;
      b.onclick = () => { audio.currentTime = c.time; update(); };
      chips.appendChild(b);
    });
  }

  function update() {
    const s = SLIDES[idx];
    if (!s.audio) return;
    const t = audio.currentTime;
    let a = -1;
    s.cues.forEach((c, i) => { if (c.time <= t + 0.01) a = i; });
    if (a === active) return;
    active = a;
    renderChips();
    if (a < 0) showMedia('', null, false);
    else showMedia(s.cues[a].kind, MEDIA[s.cues[a].media], false);
  }

  function show(i) {
    idx = (i + SLIDES.length) % SLIDES.length;
    const s = SLIDES[idx];
    audio.pause();
    active = -2;
    sched = null;
    clearStage();
    $('title').textContent = s.title;
    $('count').textContent = (idx + 1) + ' / ' + SLIDES.length;
    if (s.audio) {
      audio.style.visibility = 'visible';
      audio.src = MEDIA[s.audio];
      update();
      if (started) audio.play().catch(() => {});
    } else {
      audio.removeAttribute('src');
      audio.load();
      audio.style.visibility = 'hidden';
      chips.textContent = '';
      const c = s.cues[0];
      showMedia(c.kind, MEDIA[c.media], true);
      if (s.sounds && s.sounds.length) {
        audio.style.visibility = 'visible';
        sched = { elapsed: 0, last: performance.now(), running: started, next: 0, cur: -1 };
        renderChips();
      }
    }
  }

  function toggle() {
    const s = SLIDES[idx];
    if (s.audio) { if (audio.paused) audio.play().catch(() => {}); else audio.pause(); }
    else if (sched) {
      sched.running = !sched.running;
      if (sched.running) { if (!audio.ended) audio.play().catch(() => {}); } else audio.pause();
    }
    else if (curVideo) { if (curVideo.paused) curVideo.play().catch(() => {}); else curVideo.pause(); }
  }

  function start() {
    if (started) return;
    started = true;
    $('overlay').style.display = 'none';
    show(idx);
  }

  function toggleFullscreen() {
    if (document.fullscreenElement) document.exitFullscreen();
    else document.documentElement.requestFullscreen().catch(() => {});
  }
  document.addEventListener('fullscreenchange', () => {
    document.body.classList.toggle('fs', !!document.fullscreenElement);
  });
  let uiTimer;
  document.addEventListener('mousemove', () => {
    document.body.classList.add('ui');
    clearTimeout(uiTimer);
    uiTimer = setTimeout(() => document.body.classList.remove('ui'), 2500);
  });
  stage.addEventListener('dblclick', toggleFullscreen);
  $('full').onclick = toggleFullscreen;

  audio.addEventListener('timeupdate', update);
  audio.addEventListener('seeked', update);
  audio.addEventListener('play', () => { if (curVideo) curVideo.play().catch(() => {}); });
  audio.addEventListener('pause', () => { if (curVideo && SLIDES[idx].audio) curVideo.pause(); });
  setInterval(update, 150);

  function schedTick() {  // starts each timed audio of a photo slide when its time comes
    if (!sched) return;
    const list = SLIDES[idx].sounds || [];
    const now = performance.now();
    if (sched.running) sched.elapsed += (now - sched.last) / 1000;
    sched.last = now;
    while (sched.running && sched.next < list.length && list[sched.next].time <= sched.elapsed + 0.01) {
      const i = sched.next++;
      audio.src = MEDIA[list[i].media];
      audio.play().catch(() => {});
      sched.cur = i;
      renderChips();
    }
  }
  setInterval(schedTick, 100);

  $('prev').onclick = () => show(idx - 1);
  $('next').onclick = () => show(idx + 1);
  $('play').onclick = toggle;
  $('overlay').onclick = start;

  document.addEventListener('keydown', e => {
    if (!started) { e.preventDefault(); start(); return; }
    if (e.key === 'ArrowRight') { e.preventDefault(); e.stopPropagation(); show(idx + 1); }
    else if (e.key === 'ArrowLeft') { e.preventDefault(); e.stopPropagation(); show(idx - 1); }
    else if (e.key === ' ') { e.preventDefault(); e.stopPropagation(); toggle(); }
    else if (e.key === 'f' || e.key === 'F') { e.preventDefault(); e.stopPropagation(); toggleFullscreen(); }
  }, true);

  show(0);
</script>
</body>
</html>
"""


def fmt_time(seconds):
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def parse_time(text):
    """Accepts '90', '1:30' or '1:02:03' and returns seconds."""
    parts = text.strip().split(":")
    if not 1 <= len(parts) <= 3:
        raise ValueError("bad time")
    total = 0.0
    for part in parts:
        total = total * 60 + float(part)
    if total < 0:
        raise ValueError("negative time")
    return total


def is_video(path):
    return bool(path) and path.lower().endswith(VIDEO_EXTENSIONS)


class AudioSwitcherApp:
    def __init__(self, root, directory=".", fullscreen=False):
        self.root = root
        self.root.title("Audio + Photo + Video Slideshow")
        self.root.geometry("560x780")

        pygame.mixer.init()

        self.directory = os.path.abspath(directory)
        self.pairings_path = os.path.join(self.directory, PAIRINGS_FILE)
        # cues per audio file: {audio_key: [{"time": s, "photo": path}, ...]}, plus imported file paths
        self.pairings, self.imports, self.audio_cues = self.load_project()

        self.slides = []
        self.index = 0
        self.paused = False
        self.last_pos = 0.0
        self.active_cue = UNSET
        self.photo_ref = None  # keep a reference so Tk doesn't garbage-collect the image
        self.fullscreen = False
        self.panel = None  # the audio order panel window
        self.sound_next = 0  # index of the next timed audio waiting to start

        # video state
        self.video_cap = None
        self.video_fps = 30.0
        self.video_frames = 0
        self.video_duration = 0.0
        self.video_idx = -1
        self.video_start = 0.0  # time (in the slide's clock) when the current video cue began

        # clock for slides with no audio (silent video / photos)
        self.use_music_clock = False
        self.timer_start = 0.0
        self.timer_elapsed = 0.0
        self.timer_running = False

        # audio extracted from standalone video files
        self.temp_dir = None
        self.audio_cache = {}

        # --- UI ---
        self.label = tk.Label(root, text="", font=("Arial", 12, "bold"), wraplength=500, pady=10)
        self.label.pack()

        self.photo_label = tk.Label(root, text="", width=60, height=17, relief="groove")
        self.photo_label.pack(padx=10, pady=5)

        timeline_label = tk.Label(root, text="Photo / video timeline (time → file):", font=("Arial", 10, "bold"))
        timeline_label.pack(pady=(8, 0))
        self.cue_list = tk.Listbox(root, height=5, width=60, exportselection=False, takefocus=0)
        self.cue_list.pack(padx=10, pady=4)

        slide_buttons = tk.Frame(root)
        slide_buttons.pack(pady=(6, 2))
        tk.Button(slide_buttons, text="Import files… (I)", command=self.import_files, takefocus=0).pack(
            side="left", padx=4
        )
        tk.Button(slide_buttons, text="Remove this slide", command=self.remove_slide, takefocus=0).pack(
            side="left", padx=4
        )
        tk.Button(slide_buttons, text="Export slideshow… (E)", command=self.export_project, takefocus=0).pack(
            side="left", padx=4
        )

        cue_buttons = tk.Frame(root)
        cue_buttons.pack(pady=(2, 6))
        tk.Button(cue_buttons, text="Add photo/video at time… (P)", command=self.attach_media, takefocus=0).pack(
            side="left", padx=4
        )
        tk.Button(cue_buttons, text="Remove selected (Del)", command=self.remove_cue, takefocus=0).pack(
            side="left", padx=4
        )
        tk.Button(cue_buttons, text="Full screen (F)", command=self.toggle_fullscreen, takefocus=0).pack(
            side="left", padx=4
        )

        panel_buttons = tk.Frame(root)
        panel_buttons.pack(pady=(0, 6))
        tk.Button(panel_buttons, text="Audio order panel… (O)", command=self.open_order_panel, takefocus=0).pack(
            side="left", padx=4
        )

        self.status = tk.Label(root, text=DEFAULT_STATUS, font=("Arial", 10), wraplength=500)
        self.status.pack()

        self.normal_layout = [
            (self.label, {}),
            (self.photo_label, {"padx": 10, "pady": 5}),
            (timeline_label, {"pady": (8, 0)}),
            (self.cue_list, {"padx": 10, "pady": 4}),
            (slide_buttons, {"pady": (6, 2)}),
            (cue_buttons, {"pady": (2, 6)}),
            (panel_buttons, {"pady": (0, 6)}),
            (self.status, {}),
        ]
        self.photo_defaults = {k: self.photo_label.cget(k) for k in ("bg", "fg", "relief", "bd", "highlightthickness")}
        self.root_bg = root.cget("bg")

        self.root.bind("<Left>", self.prev_track)
        self.root.bind("<Right>", self.next_track)
        self.root.bind("<space>", self.toggle_pause)

        def windowed(action):  # dialogs can hide behind a full-screen window, so leave it first
            return lambda event=None: (self.set_fullscreen(False), action(event))

        self.root.bind("<i>", windowed(self.import_files))
        self.root.bind("<I>", windowed(self.import_files))
        self.root.bind("<e>", windowed(self.export_project))
        self.root.bind("<E>", windowed(self.export_project))
        self.root.bind("<p>", windowed(self.attach_media))
        self.root.bind("<P>", windowed(self.attach_media))
        self.root.bind("<o>", windowed(self.open_order_panel))
        self.root.bind("<O>", windowed(self.open_order_panel))
        self.root.bind("<f>", self.toggle_fullscreen)
        self.root.bind("<F>", self.toggle_fullscreen)
        self.root.bind("<F11>", self.toggle_fullscreen)
        self.root.bind("<Escape>", lambda event=None: self.set_fullscreen(False))
        self.root.bind("<Delete>", self.remove_cue)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.build_slides()
        self.show_current()
        self.tick()
        if fullscreen:
            self.set_fullscreen(True)

    # ---------- data ----------
    def load_project(self):
        """Returns (photo/video cues, imported paths, timed audio per photo). Older save formats still load."""
        try:
            with open(self.pairings_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return {}, [], {}
        if not isinstance(data, dict):
            return {}, [], {}

        imports = []
        if isinstance(data.get("cues"), dict):  # current format
            raw_cues = data["cues"]
            if isinstance(data.get("imports"), list):
                imports = [p for p in data["imports"] if isinstance(p, str)]
        else:  # older format: the whole file was {audio_name: cues}
            raw_cues = data

        clean = {}
        for audio, value in raw_cues.items():
            if isinstance(value, str):  # oldest format: one photo, no time
                value = [{"time": 0.0, "photo": value}]
            if isinstance(value, list):
                clean[audio] = [
                    {"time": float(c["time"]), "photo": c["photo"]}
                    for c in value
                    if isinstance(c, dict) and "time" in c and "photo" in c
                ]
        audio_cues = {}  # timed audio per photo: {photo_key: [{"time": s, "audio": path}, ...]}
        raw_audio = data.get("audio_cues") if isinstance(data.get("cues"), dict) else None
        if isinstance(raw_audio, dict):
            for key, value in raw_audio.items():
                if isinstance(value, list):
                    audio_cues[key] = [
                        {"time": float(c["time"]), "audio": c["audio"]}
                        for c in value
                        if isinstance(c, dict) and "time" in c and "audio" in c
                    ]
        return clean, imports, audio_cues

    def save_pairings(self):
        try:
            with open(self.pairings_path, "w", encoding="utf-8") as f:
                json.dump({"cues": self.pairings, "imports": self.imports, "audio_cues": self.audio_cues}, f, indent=2)
        except OSError as e:
            self.status.config(text=f"Could not save the slideshow: {e}")

    def cue_key(self, audio_path):
        """Audio in the folder is saved by file name; imported audio by full path."""
        path = os.path.abspath(audio_path)
        return os.path.basename(path) if os.path.dirname(path) == self.directory else path

    def make_audio_slide(self, audio, same_name=None):
        cues = [dict(c) for c in self.pairings.get(self.cue_key(audio), []) if os.path.exists(c["photo"])]
        if same_name and not any(c["time"] <= 0 for c in cues):
            cues.append({"time": 0.0, "photo": same_name, "auto": True})
        cues.sort(key=lambda c: c["time"])
        return {"audio": audio, "cues": cues}

    def build_slides(self):
        """Each slide is {"audio": path or None, "cues": [{"time", "photo", "auto"?}, ...]}.

        A cue's "photo" can be a photo or a video. Order: the folder's files
        sorted by name, then imported files in the order you imported them.
        An audio file's cues come from the timeline you saved (P key). A photo
        or video with the same name (song.mp3 + song.jpg) also shows from 0:00
        unless you've added your own cue at 0:00. Photos/videos not used by any
        audio file become their own slides.
        """
        names = sorted(os.listdir(self.directory))
        folder_audio = [os.path.join(self.directory, n) for n in names if n.lower().endswith(AUDIO_EXTENSIONS)]
        visual_files = [
            os.path.join(self.directory, n) for n in names if n.lower().endswith(IMAGE_EXTENSIONS + VIDEO_EXTENSIONS)
        ]
        visual_by_stem = {}
        for path in visual_files:  # photos win over videos when names collide
            if not is_video(path):
                visual_by_stem.setdefault(os.path.splitext(os.path.basename(path))[0].lower(), path)
        for path in visual_files:
            visual_by_stem.setdefault(os.path.splitext(os.path.basename(path))[0].lower(), path)

        folder_set = {os.path.abspath(p) for p in folder_audio + visual_files}
        imported = []  # imported files that still exist and aren't already in the folder
        for path in self.imports:
            path = os.path.abspath(path)
            if os.path.exists(path) and path not in folder_set and path not in imported:
                imported.append(path)

        audio_slides = {}
        for audio in folder_audio:
            stem = os.path.splitext(os.path.basename(audio))[0].lower()
            audio_slides[audio] = self.make_audio_slide(audio, visual_by_stem.get(stem))
        for path in imported:
            if path.lower().endswith(AUDIO_EXTENSIONS):
                audio_slides[path] = self.make_audio_slide(path)
        used = {os.path.abspath(c["photo"]) for slide in audio_slides.values() for c in slide["cues"]}

        def visual_slide(path, is_imported=False):
            slide = {"audio": None, "cues": [{"time": 0.0, "photo": path}], "imported": is_imported}
            if not is_video(path):  # photos can have timed audio (see the audio order panel)
                slide["sounds"] = self.sounds_for(path)
            return slide

        folder_slides = [audio_slides[a] for a in folder_audio]
        folder_slides += [visual_slide(p) for p in visual_files if os.path.abspath(p) not in used]
        folder_slides.sort(key=lambda s: os.path.basename(s["audio"] or s["cues"][0]["photo"]).lower())

        imported_slides = []
        for path in imported:
            if path in audio_slides:
                audio_slides[path]["imported"] = True
                imported_slides.append(audio_slides[path])
            elif path.lower().endswith(IMAGE_EXTENSIONS + VIDEO_EXTENSIONS) and path not in used:
                imported_slides.append(visual_slide(path, True))

        self.slides = folder_slides + imported_slides

    @staticmethod
    def is_video_slide(slide):
        return slide["audio"] is None and is_video(slide["cues"][0]["photo"])

    # ---------- video helpers ----------
    def extract_audio(self, video_path):
        """Pull the sound out of a video into a temp .wav (needs ffmpeg). Returns a path or None."""
        if video_path in self.audio_cache:
            return self.audio_cache[video_path]

        result = None
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg:
            self.status.config(text="Extracting video audio…")
            self.root.update_idletasks()
            if self.temp_dir is None:
                self.temp_dir = tempfile.mkdtemp(prefix="switcher_")
            out = os.path.join(self.temp_dir, f"{len(self.audio_cache)}.wav")
            try:
                subprocess.run(
                    [ffmpeg, "-y", "-i", video_path, "-vn", "-acodec", "pcm_s16le", "-ar", "44100", "-ac", "2", out],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=True,
                    timeout=180,
                )
                if os.path.exists(out):
                    result = out
            except (subprocess.SubprocessError, OSError):
                result = None  # no audio track, or ffmpeg failed
        self.audio_cache[video_path] = result
        return result

    def close_video(self):
        if self.video_cap is not None:
            self.video_cap.release()
        self.video_cap = None
        self.video_idx = -1

    def open_video(self, path):
        if cv2 is None or Image is None:
            self.photo_label.config(
                image="", text="Install OpenCV + Pillow to play video:\npip install opencv-python pillow",
                width=60, height=17,
            )
            self.photo_ref = None
            return
        cap = cv2.VideoCapture(path)
        if not cap.isOpened():
            self.photo_label.config(image="", text="Could not open video:\n" + os.path.basename(path), width=60, height=17)
            self.photo_ref = None
            return
        self.video_cap = cap
        self.video_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        self.video_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        self.video_duration = self.video_frames / self.video_fps if self.video_frames else 0.0
        self.video_idx = -1

    def render_video_frame(self, t, loop):
        cap = self.video_cap
        if cap is None:
            return
        t = max(t, 0.0)
        if self.video_duration > 0:
            if loop:
                t %= self.video_duration  # a short clip repeats while the song keeps going
            else:
                t = min(t, max(self.video_duration - 1 / self.video_fps, 0.0))  # hold the last frame
        target = int(t * self.video_fps)
        if target == self.video_idx:
            return

        gap = target - self.video_idx
        if 1 <= gap <= 6:
            for _ in range(gap - 1):  # skip a few frames if we fell behind, no costly seek
                cap.grab()
        else:
            cap.set(cv2.CAP_PROP_POS_FRAMES, target)
        ok, frame = cap.read()
        if not ok:
            return
        self.video_idx = target

        h, w = frame.shape[:2]
        scale = self.fit_scale(w, h)
        if abs(scale - 1.0) > 0.01:
            frame = cv2.resize(frame, (max(1, int(w * scale)), max(1, int(h * scale))))
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        self.photo_ref = ImageTk.PhotoImage(Image.fromarray(rgb))
        self.photo_label.config(image=self.photo_ref, text="", width=0, height=0)

    # ---------- full screen ----------
    def fit_scale(self, w, h):
        """Scale that fits a w x h picture in the window. Full screen also enlarges small pictures."""
        if self.fullscreen:
            box_w, box_h = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
            return min(box_w / w, box_h / h)
        return min(MAX_W / w, MAX_H / h, 1.0)

    def toggle_fullscreen(self, event=None):
        self.set_fullscreen(not self.fullscreen)

    def set_fullscreen(self, on):
        """Full screen shows only the picture/video on black. Esc or F leaves it."""
        if on == self.fullscreen:
            return
        self.fullscreen = on
        self.root.attributes("-fullscreen", on)

        for widget, _ in self.normal_layout:
            widget.pack_forget()
        if on:
            self.root.configure(bg="black")
            self.photo_label.configure(bg="black", fg="white", relief="flat", bd=0, highlightthickness=0)
            self.photo_label.pack(expand=True, fill="both")
        else:
            self.root.configure(bg=self.root_bg)
            self.photo_label.configure(**self.photo_defaults)
            for widget, options in self.normal_layout:
                widget.pack(**options)

        self.root.update_idletasks()
        self.active_cue = UNSET  # redraw the current picture at the new size
        self.video_idx = -1
        self.update_visual()

    # ---------- clock ----------
    def start_manual_timer(self):
        self.timer_start = time.monotonic()
        self.timer_elapsed = 0.0
        self.timer_running = True

    def current_position(self):
        if self.use_music_clock:
            pos = pygame.mixer.music.get_pos()  # ms of actual playing time, -1 if stopped/finished
            if pos >= 0:
                self.last_pos = pos / 1000
            return self.last_pos
        if self.timer_running:
            return self.timer_elapsed + (time.monotonic() - self.timer_start)
        return self.timer_elapsed

    # ---------- display ----------
    def show_photo(self, photo_path, has_audio):
        if not photo_path:
            hint = "Nothing at this moment.\nPress P to add a photo or video." if has_audio else ""
            self.photo_label.config(image="", text=hint, width=60, height=17)
            self.photo_ref = None
            return

        if Image is None:
            self.photo_label.config(
                image="", text="Install Pillow to show photos:\npip install pillow", width=60, height=17
            )
            self.photo_ref = None
            return

        try:
            img = Image.open(photo_path)
            scale = self.fit_scale(*img.size)
            if abs(scale - 1.0) > 0.01:
                resample = getattr(Image, "Resampling", Image).LANCZOS
                img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), resample)
            self.photo_ref = ImageTk.PhotoImage(img)
            self.photo_label.config(image=self.photo_ref, text="", width=0, height=0)
        except Exception as e:
            self.photo_label.config(image="", text=f"Could not open photo:\n{e}", width=60, height=17)
            self.photo_ref = None

    def open_cue(self, path, has_audio):
        self.close_video()
        if path and is_video(path):
            self.open_video(path)
        else:
            self.show_photo(path, has_audio)

    def refresh_cue_list(self):
        self.cue_list.delete(0, tk.END)
        if not self.slides:
            return
        slide = self.slides[self.index]
        if not slide["audio"]:
            return
        for cue in slide["cues"]:
            tag = "  (same filename)" if cue.get("auto") else ""
            kind = "🎬" if is_video(cue["photo"]) else "🖼"
            self.cue_list.insert(
                tk.END, f"{fmt_time(cue['time'])}  →  {kind} {os.path.basename(cue['photo'])}{tag}"
            )

    def highlight_active_cue(self):
        for i in range(self.cue_list.size()):
            self.cue_list.itemconfig(i, background="#cfe8ff" if i == self.active_cue else "")

    def update_visual(self):
        """Show the photo/video whose start time is the latest one already reached."""
        if not self.slides:
            return
        slide = self.slides[self.index]
        pos = self.current_position()

        if slide["audio"] is None:
            active = 0
        else:
            active = None
            for i, cue in enumerate(slide["cues"]):
                if cue["time"] <= pos:
                    active = i

        if active != self.active_cue:
            self.active_cue = active
            cue = slide["cues"][active] if active is not None else None
            self.video_start = cue["time"] if cue else 0.0
            self.open_cue(cue["photo"] if cue else None, has_audio=slide["audio"] is not None)
            self.highlight_active_cue()

        if self.video_cap is not None:
            self.render_video_frame(pos - self.video_start, loop=slide["audio"] is not None)

    def tick(self):
        self.update_visual()
        self.update_sounds()
        self.root.after(TICK_MS_VIDEO if self.video_cap is not None else TICK_MS, self.tick)

    def show_current(self):
        self.close_video()
        if not self.slides:
            self.label.config(text="No audio, photo or video files found in this folder.")
            self.photo_label.config(image="", text="")
            self.cue_list.delete(0, tk.END)
            return

        slide = self.slides[self.index]
        position = f"[{self.index + 1}/{len(self.slides)}]"
        self.paused = False
        self.last_pos = 0.0
        self.sound_next = 0
        self.active_cue = UNSET
        self.status.config(text=DEFAULT_STATUS)
        self.refresh_cue_list()

        play_path = slide["audio"]
        note = ""
        if slide["audio"]:
            self.label.config(text=f"{position} Playing:\n{os.path.basename(slide['audio'])}")
        elif self.is_video_slide(slide):
            video = slide["cues"][0]["photo"]
            self.label.config(text=f"{position} Video:\n{os.path.basename(video)}")
            play_path = self.extract_audio(video)
            if not play_path:
                note = "Video plays without sound (needs ffmpeg and an audio track)."
        else:
            self.label.config(text=f"{position} Photo:\n{os.path.basename(slide['cues'][0]['photo'])}")

        self.use_music_clock = False
        if play_path:
            try:
                pygame.mixer.music.load(play_path)
                pygame.mixer.music.play()
                self.use_music_clock = True
            except pygame.error as e:
                self.label.config(text=f"Error playing {os.path.basename(play_path)}:\n{e}")
        else:
            pygame.mixer.music.stop()  # silent slide: silence the previous track
        if not self.use_music_clock:
            self.start_manual_timer()

        self.status.config(text=note or DEFAULT_STATUS)
        self.update_visual()
        self.refresh_panel()

    # ---------- sliding ----------
    def next_track(self, event=None):
        if self.slides:
            self.index = (self.index + 1) % len(self.slides)
            self.show_current()

    def prev_track(self, event=None):
        if self.slides:
            self.index = (self.index - 1) % len(self.slides)
            self.show_current()

    def toggle_pause(self, event=None):
        if not self.slides:
            return
        slide = self.slides[self.index]
        if not (slide["audio"] or self.is_video_slide(slide) or slide.get("sounds")):
            return

        if self.use_music_clock:
            if self.paused:
                pygame.mixer.music.unpause()
            else:
                pygame.mixer.music.pause()
        else:  # our own clock (silent video, or a photo with timed audio)
            if self.paused:
                self.timer_start = time.monotonic()
                self.timer_running = True
                if slide.get("sounds"):
                    pygame.mixer.music.unpause()
            else:
                self.timer_elapsed += time.monotonic() - self.timer_start
                self.timer_running = False
                if slide.get("sounds"):
                    pygame.mixer.music.pause()
        self.paused = not self.paused

    # ---------- photo / video timeline ----------
    def attach_media(self, event=None):
        if not self.slides or not self.slides[self.index]["audio"]:
            self.status.config(text="Go to an audio slide first, then add a photo or video.")
            return

        audio_path = self.slides[self.index]["audio"]
        base = self.cue_key(audio_path)
        heard_at = self.current_position()  # where the song was when you pressed P

        patterns = " ".join(f"*{ext}" for ext in IMAGE_EXTENSIONS + VIDEO_EXTENSIONS)
        media = filedialog.askopenfilename(
            title="Choose a photo or video",
            initialdir=self.directory,
            filetypes=[("Photos and videos", patterns), ("All files", "*.*")],
        )
        if not media:
            return

        answer = simpledialog.askstring(
            "Start time",
            "When should this appear?\nUse seconds (90) or m:ss (1:30).",
            initialvalue=fmt_time(heard_at),
            parent=self.root,
        )
        if answer is None:
            return
        try:
            start = round(parse_time(answer), 2)
        except ValueError:
            self.status.config(text=f"'{answer}' isn't a valid time. Try 90 or 1:30.")
            return

        entries = self.pairings.setdefault(base, [])
        entries[:] = [e for e in entries if abs(e["time"] - start) > 0.01]  # same time → replace
        entries.append({"time": start, "photo": os.path.abspath(media)})
        entries.sort(key=lambda e: e["time"])
        self.save_pairings()

        self.rebuild_keep_position(audio_path)
        self.status.config(text=f"Added {os.path.basename(media)} at {fmt_time(start)} ✔")

    def remove_cue(self, event=None):
        if not self.slides or not self.slides[self.index]["audio"]:
            return
        selection = self.cue_list.curselection()
        if not selection:
            self.status.config(text="Click a line in the timeline first, then remove it.")
            return

        slide = self.slides[self.index]
        cue = slide["cues"][selection[0]]
        if cue.get("auto"):
            self.status.config(text="That file shows because its name matches the audio. Rename it to unlink.")
            return

        audio_path = slide["audio"]
        base = self.cue_key(audio_path)
        self.pairings[base] = [
            e
            for e in self.pairings.get(base, [])
            if not (abs(e["time"] - cue["time"]) < 0.01 and e["photo"] == cue["photo"])
        ]
        if not self.pairings[base]:
            del self.pairings[base]
        self.save_pairings()

        self.rebuild_keep_position(audio_path)
        self.status.config(text="Removed from timeline.")

    # ---------- import / remove slides ----------
    def import_files(self, event=None):
        media_exts = IMAGE_EXTENSIONS + VIDEO_EXTENSIONS + AUDIO_EXTENSIONS
        patterns = " ".join(f"*{ext}" for ext in media_exts)
        picked = filedialog.askopenfilenames(
            title="Import photos, videos or audio as slides",
            initialdir=self.directory,
            filetypes=[("Photos, videos and audio", patterns), ("All files", "*.*")],
        )
        if not picked:
            return

        added = []
        for path in picked:
            path = os.path.abspath(path)
            if not path.lower().endswith(media_exts):
                continue  # not a type we can show
            if os.path.dirname(path) == self.directory:
                continue  # files in this folder are already slides
            if path not in self.imports:
                self.imports.append(path)
                added.append(path)
        if not added:
            self.status.config(text="Nothing new to import (already slides, or not a supported file).")
            return

        self.save_pairings()
        self.build_slides()
        for i, slide in enumerate(self.slides):  # jump to the first imported slide
            first_visual = slide["cues"][0]["photo"] if slide["cues"] else None
            if slide["audio"] == added[0] or (slide["audio"] is None and first_visual == added[0]):
                self.index = i
                break
        self.show_current()
        self.status.config(text=f"Imported {len(added)} file(s) ✔  They're added after the folder's slides.")

    def remove_slide(self, event=None):
        if not self.slides:
            return
        slide = self.slides[self.index]
        if not slide.get("imported"):
            self.status.config(text="Only imported slides can be removed here. Delete the file from the folder to remove others.")
            return

        path = slide["audio"] or slide["cues"][0]["photo"]
        self.imports = [p for p in self.imports if os.path.abspath(p) != path]
        self.save_pairings()
        self.build_slides()
        self.index = min(self.index, max(len(self.slides) - 1, 0))
        self.show_current()
        self.status.config(text="Slide removed from the show (the file itself is untouched).")

    # ---------- timed audio on a photo + the audio order panel ----------
    @staticmethod
    def is_photo_slide(slide):
        return slide["audio"] is None and not is_video(slide["cues"][0]["photo"])

    def sounds_for(self, image_path):
        key = self.cue_key(image_path)
        items = [dict(c) for c in self.audio_cues.get(key, []) if os.path.exists(c["audio"])]
        items.sort(key=lambda c: c["time"])
        return items

    def update_sounds(self):
        """Start each timed audio of the current photo when the slide clock reaches its time."""
        if not self.slides:
            return
        sounds = self.slides[self.index].get("sounds")
        if not sounds:
            return
        pos = self.current_position()
        while self.sound_next < len(sounds) and sounds[self.sound_next]["time"] <= pos + 0.01:
            self.play_sound(sounds[self.sound_next]["audio"])
            self.sound_next += 1

    def play_sound(self, path):
        try:
            pygame.mixer.music.load(path)  # starting a new audio replaces the previous one
            pygame.mixer.music.play()
            self.status.config(text=f"♪ Now playing: {os.path.basename(path)}")
        except pygame.error as e:
            self.status.config(text=f"Error playing {os.path.basename(path)}: {e}")

    def current_photo_slide(self):
        if self.slides and self.is_photo_slide(self.slides[self.index]):
            return self.slides[self.index]
        return None

    def open_order_panel(self, event=None):
        if self.panel is not None and self.panel.winfo_exists():
            self.panel.deiconify()
            self.panel.lift()
            self.refresh_panel()
            return

        win = tk.Toplevel(self.root)
        win.title("Audio order panel")
        win.geometry("460x420")
        self.panel = win

        self.panel_title = tk.Label(win, text="", font=("Arial", 11, "bold"), wraplength=420, pady=8)
        self.panel_title.pack()
        tk.Label(
            win,
            text="Each audio starts at its time while this photo is on screen.\n"
            "A new audio replaces the one still playing.",
            font=("Arial", 9),
            wraplength=420,
        ).pack()

        self.panel_list = tk.Listbox(win, height=10, exportselection=False)
        self.panel_list.pack(fill="both", expand=True, padx=10, pady=8)

        row = tk.Frame(win)
        row.pack(pady=4)
        self.panel_buttons = [
            tk.Button(row, text="Add audio…", command=self.panel_add, takefocus=0),
            tk.Button(row, text="Change time…", command=self.panel_change_time, takefocus=0),
            tk.Button(row, text="Remove", command=self.panel_remove, takefocus=0),
            tk.Button(row, text="Play from selected", command=self.panel_play_from, takefocus=0),
        ]
        for button in self.panel_buttons:
            button.pack(side="left", padx=3)
        tk.Button(win, text="Close", command=self.close_panel, takefocus=0).pack(pady=(4, 10))

        win.bind("<Left>", self.prev_track)  # keep sliding while the panel has focus
        win.bind("<Right>", self.next_track)
        win.bind("<space>", self.toggle_pause)
        win.protocol("WM_DELETE_WINDOW", self.close_panel)
        self.refresh_panel()

    def close_panel(self):
        if self.panel is not None and self.panel.winfo_exists():
            self.panel.destroy()
        self.panel = None

    def refresh_panel(self):
        """Show the audio list of the current photo (the panel follows the slide you are on)."""
        if self.panel is None or not self.panel.winfo_exists():
            return
        self.panel_list.delete(0, tk.END)
        slide = self.current_photo_slide()
        for button in self.panel_buttons:
            button.config(state="normal" if slide else "disabled")

        if slide is None:
            self.panel_title.config(
                text="Slide to a photo to attach audio to it.\n"
                "(Videos use their own sound, and a photo with a same-name audio belongs to that audio.)"
            )
            return

        sounds = slide.get("sounds", [])
        title = f"Audio for: {os.path.basename(slide['cues'][0]['photo'])}"
        self.panel_title.config(text=title if sounds else title + "\nNo audio yet. Click Add audio…")
        for snd in sounds:
            self.panel_list.insert(tk.END, f"{fmt_time(snd['time'])}  ♪ {os.path.basename(snd['audio'])}")

    def selected_sound(self, slide):
        selection = self.panel_list.curselection()
        sounds = slide.get("sounds", [])
        if not selection or selection[0] >= len(sounds):
            messagebox.showinfo("Audio order panel", "Click a line in the list first.", parent=self.panel)
            return None
        return selection[0]

    @staticmethod
    def audio_length(path):
        try:
            return pygame.mixer.Sound(path).get_length()
        except Exception:
            return None  # some formats can't be measured; the next start time is then just suggested as the same

    def panel_add(self):
        slide = self.current_photo_slide()
        if slide is None:
            return
        image = slide["cues"][0]["photo"]
        key = self.cue_key(image)

        patterns = " ".join(f"*{ext}" for ext in AUDIO_EXTENSIONS)
        picked = filedialog.askopenfilenames(
            parent=self.panel,
            title="Choose one or more audio files",
            initialdir=self.directory,
            filetypes=[("Audio", patterns), ("All files", "*.*")],
        )
        if not picked:
            return

        entries = [dict(c) for c in self.audio_cues.get(key, [])]
        suggestion = self.current_position()
        for path in picked:
            if not path.lower().endswith(AUDIO_EXTENSIONS):
                continue
            answer = simpledialog.askstring(
                "Start time",
                f"When should\n{os.path.basename(path)}\nstart? Use seconds (90) or m:ss (1:30).",
                initialvalue=fmt_time(suggestion),
                parent=self.panel,
            )
            if answer is None:
                break  # cancel stops adding the remaining files
            try:
                start = round(parse_time(answer), 2)
            except ValueError:
                messagebox.showinfo("Audio order panel", f"'{answer}' isn't a valid time, skipped.", parent=self.panel)
                continue
            entries = [c for c in entries if abs(c["time"] - start) > 0.01]  # same time → replace
            entries.append({"time": start, "audio": os.path.abspath(path)})
            suggestion = start + (self.audio_length(path) or 0)  # next one: right after this one ends

        entries.sort(key=lambda c: c["time"])
        self.audio_cues[key] = entries
        self.save_pairings()
        self.rebuild_keep_image(image)

    def panel_change_time(self):
        slide = self.current_photo_slide()
        if slide is None:
            return
        index = self.selected_sound(slide)
        if index is None:
            return
        snd = slide["sounds"][index]
        answer = simpledialog.askstring(
            "Start time",
            f"New start time for\n{os.path.basename(snd['audio'])}:",
            initialvalue=fmt_time(snd["time"]),
            parent=self.panel,
        )
        if answer is None:
            return
        try:
            start = round(parse_time(answer), 2)
        except ValueError:
            messagebox.showinfo("Audio order panel", f"'{answer}' isn't a valid time.", parent=self.panel)
            return

        image = slide["cues"][0]["photo"]
        entries = self.audio_cues.get(self.cue_key(image), [])
        for entry in entries:
            if abs(entry["time"] - snd["time"]) < 0.01 and entry["audio"] == snd["audio"]:
                entry["time"] = start
                entries[:] = [c for c in entries if c is entry or abs(c["time"] - start) > 0.01]
                break
        entries.sort(key=lambda c: c["time"])
        self.save_pairings()
        self.rebuild_keep_image(image)

    def panel_remove(self):
        slide = self.current_photo_slide()
        if slide is None:
            return
        index = self.selected_sound(slide)
        if index is None:
            return
        snd = slide["sounds"][index]
        image = slide["cues"][0]["photo"]
        key = self.cue_key(image)
        self.audio_cues[key] = [
            c
            for c in self.audio_cues.get(key, [])
            if not (abs(c["time"] - snd["time"]) < 0.01 and c["audio"] == snd["audio"])
        ]
        if not self.audio_cues[key]:
            del self.audio_cues[key]
        self.save_pairings()
        self.rebuild_keep_image(image)

    def panel_play_from(self):
        """Jump the slide clock to the selected audio's start time and play from there."""
        slide = self.current_photo_slide()
        if slide is None:
            return
        index = self.selected_sound(slide)
        if index is None:
            return
        pygame.mixer.music.stop()
        self.timer_elapsed = slide["sounds"][index]["time"]
        self.timer_start = time.monotonic()
        self.timer_running = True
        self.paused = False
        self.sound_next = index

    def rebuild_keep_image(self, image_path):
        """Rebuild after an audio-list edit; the photo stays up and whatever is playing keeps playing."""
        self.build_slides()
        for i, slide in enumerate(self.slides):
            if slide["audio"] is None and slide["cues"][0]["photo"] == image_path:
                self.index = i
                break
        pos = self.current_position()
        sounds = self.slides[self.index].get("sounds", [])
        self.sound_next = sum(1 for c in sounds if c["time"] <= pos + 0.01)  # already-passed ones don't restart
        self.refresh_panel()

    # ---------- export ----------
    @staticmethod
    def mime_for(path):
        ext = os.path.splitext(path)[1].lower()
        return MIME_BY_EXT.get(ext) or mimetypes.guess_type(path)[0] or "application/octet-stream"

    def export_project(self, event=None):
        """Save the whole show as one HTML page that plays in any browser."""
        if not self.slides:
            self.status.config(text="Nothing to export yet.")
            return

        # every distinct file the show uses
        paths = []
        for slide in self.slides:
            if slide["audio"]:
                paths.append(slide["audio"])
            paths.extend(cue["photo"] for cue in slide["cues"])
            paths.extend(snd["audio"] for snd in slide.get("sounds", []))
        unique = list(dict.fromkeys(os.path.abspath(p) for p in paths))
        total_mb = sum(os.path.getsize(p) for p in unique if os.path.exists(p)) / (1024 * 1024)

        question = (
            f"This slideshow uses {len(unique)} file(s), {total_mb:.1f} MB in total.\n\n"
            "Yes  = embed everything inside one portable .html file\n"
            "No   = save the .html plus a media folder next to it (smaller, faster for big videos)\n"
            "Cancel = don't export"
        )
        if total_mb > 150:
            question += "\n\nTip: this is large. Embedding may be slow and use a lot of memory; 'No' is safer."
        choice = messagebox.askyesnocancel("Export slideshow", question, parent=self.root)
        if choice is None:
            return
        embed = bool(choice)

        title = os.path.basename(self.directory) or "Slideshow"
        out_path = filedialog.asksaveasfilename(
            title="Save slideshow as",
            initialdir=self.directory,
            initialfile=f"{title}_slideshow.html",
            defaultextension=".html",
            filetypes=[("HTML slideshow", "*.html")],
        )
        if not out_path:
            return

        self.status.config(text="Exporting…")
        self.root.update_idletasks()

        media, ids = {}, {}
        media_dirname = os.path.splitext(os.path.basename(out_path))[0] + "_media"
        media_dir = os.path.join(os.path.dirname(out_path), media_dirname)

        def media_ref(path):
            path = os.path.abspath(path)
            if path in ids:
                return ids[path]
            mid = f"m{len(ids)}"
            ids[path] = mid
            if embed:
                with open(path, "rb") as f:
                    b64 = base64.b64encode(f.read()).decode("ascii")
                media[mid] = f"data:{self.mime_for(path)};base64,{b64}"
            else:
                os.makedirs(media_dir, exist_ok=True)
                filename = f"{len(ids) - 1:03d}_{os.path.basename(path)}"
                shutil.copy2(path, os.path.join(media_dir, filename))
                media[mid] = f"{quote(media_dirname)}/{quote(filename)}"
            return mid

        try:
            slides_out = []
            for slide in self.slides:
                slides_out.append(
                    {
                        "title": os.path.basename(slide["audio"] or slide["cues"][0]["photo"]),
                        "audio": media_ref(slide["audio"]) if slide["audio"] else None,
                        "cues": [
                            {
                                "time": cue["time"],
                                "media": media_ref(cue["photo"]),
                                "kind": "video" if is_video(cue["photo"]) else "image",
                                "name": os.path.basename(cue["photo"]),
                            }
                            for cue in slide["cues"]
                        ],
                        "sounds": [
                            {
                                "time": snd["time"],
                                "media": media_ref(snd["audio"]),
                                "name": os.path.basename(snd["audio"]),
                            }
                            for snd in slide.get("sounds", [])
                        ],
                    }
                )

            data_json = json.dumps({"media": media, "slides": slides_out}).replace("</", "<\\/")
            page = SLIDESHOW_TEMPLATE.replace("__TITLE__", html.escape(title)).replace("__DATA__", data_json)
            with open(out_path, "w", encoding="utf-8") as f:
                f.write(page)
        except (OSError, MemoryError) as e:
            self.status.config(text=f"Export failed: {e}")
            return

        where = "one file" if embed else f"the .html and its '{media_dirname}' folder (keep them together)"
        self.status.config(text=f"Exported ✔ {os.path.basename(out_path)} as {where}. Open it in a browser.")

    def rebuild_keep_position(self, audio_path):
        """Rebuild slides after a timeline edit, without restarting the song."""
        self.build_slides()
        for i, slide in enumerate(self.slides):
            if slide["audio"] == audio_path:
                self.index = i
                break
        self.refresh_cue_list()
        self.active_cue = UNSET
        self.update_visual()

    def on_close(self):
        self.close_video()
        pygame.mixer.quit()
        if self.temp_dir:
            shutil.rmtree(self.temp_dir, ignore_errors=True)
        self.root.destroy()


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    target_dir = args[0] if args else "."
    root = tk.Tk()
    app = AudioSwitcherApp(root, target_dir, fullscreen="--fullscreen" in sys.argv)
    root.mainloop()
