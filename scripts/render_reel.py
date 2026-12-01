#!/usr/bin/env python3
"""
Video Engine v4 (Light Tech Studio Edition): 1080x1920 30fps Reel renderer.

Visual Identity:
  - Light, bright, airy daylight canvas with vibrant tech accents
  - Circuit-board wires, junction nodes, and animated data-pulse packets
  - Crisp anti-aliased vector icons (rendered via PyCairo)
  - Dynamic stage widgets: pipeline (connected nodes), terminal, comparison,
    ui_steps, metric, and Ken-Burns B-roll
  - Natural conversational AI voiceover (edge-tts + SoX warmth)
  - Word-by-word karaoke captions + transition SFX + bright background music
"""

import argparse
import asyncio
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import wave
import numpy as np
from PIL import Image, ImageDraw, ImageFont

try:
    import cairo
except ImportError:
    cairo = None

try:
    import edge_tts
except ImportError:
    edge_tts = None

WIDTH, HEIGHT = 1080, 1920
FPS = 30
SAFE_LEFT = 86
SAFE_RIGHT = 838
SAFE_TOP = 240
MAX_TEXT_W = SAFE_RIGHT - SAFE_LEFT
AUDIO_SR = 24000

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCAL_FONTS = os.path.join(REPO_ROOT, "fonts")
MUSIC_DIR = os.path.join(REPO_ROOT, "assets", "music")
SFX_DIR = os.path.join(REPO_ROOT, "assets", "sfx")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from fetch_broll import download_broll
except Exception:
    download_broll = None

# Bright daylight studio palettes: (bg_top, bg_bot, accent_primary, accent_secondary)
MOOD_PALETTES = {
    "hook": ((246, 250, 255), (222, 236, 255), (37, 99, 235),  (6, 182, 212)),
    "cool": ((242, 251, 255), (218, 243, 255), (2, 132, 199),  (14, 165, 233)),
    "rise": ((242, 253, 248), (214, 248, 232), (5, 150, 105),  (16, 185, 129)),
    "dark": ((255, 248, 242), (255, 232, 214), (234, 88, 12),  (249, 115, 22)),
    "flat": ((245, 246, 255), (226, 230, 255), (79, 70, 229),  (99, 102, 241)),
    "hero": ((248, 245, 255), (232, 222, 255), (124, 58, 237), (236, 72, 153)),
    "loop": ((244, 250, 255), (220, 240, 255), (37, 99, 235),  (16, 185, 129)),
}

INK_DARK = (15, 23, 42)       # #0F172A
INK_MUTED = (100, 116, 139)   # #64748B
INK_SOFT = (148, 163, 184)    # #94A3B8


def load_font(candidates, size):
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size)


FONT_CARD = load_font([
    os.path.join(LOCAL_FONTS, "BarlowSemiCondensed-Black.ttf"),
    "/system/fonts/BarlowSemiCondensed-Black.ttf",
    "/system/fonts/BarlowSemiCondensed-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/system/fonts/DroidSans-Bold.ttf",
], 74)

FONT_CAPTION = load_font([
    os.path.join(LOCAL_FONTS, "BarlowSemiCondensed-SemiBold.ttf"),
    "/system/fonts/BarlowSemiCondensed-SemiBold.ttf",
    "/system/fonts/BarlowSemiCondensed-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/system/fonts/DroidSans-Bold.ttf",
], 42)

FONT_BADGE = load_font([
    os.path.join(LOCAL_FONTS, "BarlowSemiCondensed-SemiBold.ttf"),
    "/system/fonts/BarlowSemiCondensed-SemiBold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/system/fonts/DroidSans-Bold.ttf",
], 26)

FONT_MONO = load_font([
    "/system/fonts/DroidSansMono.ttf",
    "/system/fonts/RobotoMono-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
    os.path.join(LOCAL_FONTS, "BarlowSemiCondensed-Medium.ttf"),
], 27)

FONT_UI = load_font([
    os.path.join(LOCAL_FONTS, "BarlowSemiCondensed-SemiBold.ttf"),
    "/system/fonts/BarlowSemiCondensed-Medium.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/system/fonts/DroidSans.ttf",
], 32)

FONT_METRIC = load_font([
    os.path.join(LOCAL_FONTS, "BarlowSemiCondensed-Black.ttf"),
    "/system/fonts/BarlowSemiCondensed-Black.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/system/fonts/DroidSans-Bold.ttf",
], 108)


def lerp(a, b, t):
    return a + (b - a) * t


def lerp_color(c1, c2, t):
    return tuple(int(lerp(c1[i], c2[i], t)) for i in range(3))


def ease_out_cubic(t):
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3


def wrap_text(draw, text, font, max_w):
    words = text.split()
    lines, cur = [], ""
    for w in words:
        test = (cur + " " + w).strip()
        bbox = draw.textbbox((0, 0), test, font=font)
        if cur and (bbox[2] - bbox[0]) > max_w:
            lines.append(cur)
            cur = w
        else:
            cur = test
    if cur:
        lines.append(cur)
    return lines


# ---------------------------------------------------------------------------
# Fast NumPy Bright Background + Subtle Architectural Dot Grid
# ---------------------------------------------------------------------------

_GRAD_T = np.linspace(0.0, 1.0, HEIGHT, dtype=np.float32)[:, None, None]

# Precompute subtle dot-grid mask once (every 48px)
_DOT_MASK = np.zeros((HEIGHT, WIDTH), dtype=bool)
_DOT_MASK[24::48, 24::48] = True
_DOT_MASK[25::48, 24::48] = True
_DOT_MASK[24::48, 25::48] = True
_DOT_MASK[25::48, 25::48] = True


def make_bright_bg(top_col, bot_col, acc_col):
    c1 = np.array(top_col, dtype=np.float32)[None, None, :]
    c2 = np.array(bot_col, dtype=np.float32)[None, None, :]
    col = (c1 + (c2 - c1) * _GRAD_T).astype(np.uint8)
    arr = np.broadcast_to(col, (HEIGHT, WIDTH, 3)).copy()
    # Blend subtle architectural grid dots
    dot_col = (np.array(acc_col, dtype=np.float32) * 0.22 + np.array(top_col, dtype=np.float32) * 0.78).astype(np.uint8)
    arr[_DOT_MASK] = dot_col
    alpha = np.full((HEIGHT, WIDTH, 1), 255, dtype=np.uint8)
    return Image.fromarray(np.concatenate([arr, alpha], axis=2), mode="RGBA")


def make_glow_sprite(size=600):
    y, x = np.ogrid[:size, :size]
    cx = size / 2.0
    d2 = ((x - cx) / cx) ** 2 + ((y - cx) / cx) ** 2
    val = np.where(d2 < 1.0, 255.0 * ((1.0 - np.minimum(d2, 1.0)) ** 2.0), 0.0)
    return Image.fromarray(val.astype(np.uint8), mode="L")


GLOW_MASK = make_glow_sprite(600)


# ---------------------------------------------------------------------------
# Crisp Anti-Aliased Vector Icon Engine (PyCairo + Pillow Fallback)
# ---------------------------------------------------------------------------

_ICON_CACHE = {}


def render_icon(name, color_rgb, size=64):
    """Render a crisp anti-aliased vector icon as a Pillow RGBA Image."""
    key = (name, color_rgb, size)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]

    if cairo is None:
        im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.ellipse([size * 0.15, size * 0.15, size * 0.85, size * 0.85], outline=color_rgb + (255,), width=4)
        _ICON_CACHE[key] = im
        return im

    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    ctx = cairo.Context(surf)
    ctx.scale(size / 24.0, size / 24.0)
    r, g, b = [c / 255.0 for c in color_rgb]
    ctx.set_source_rgba(r, g, b, 1.0)
    ctx.set_line_width(2.0)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)

    if name == "terminal":
        ctx.rectangle(3, 4, 18, 16)
        ctx.stroke()
        ctx.move_to(7, 10)
        ctx.line_to(10.5, 13)
        ctx.line_to(7, 16)
        ctx.stroke()
        ctx.move_to(13, 16)
        ctx.line_to(17, 16)
        ctx.stroke()
    elif name == "chip":
        ctx.rectangle(6, 6, 12, 12)
        ctx.stroke()
        ctx.rectangle(9.5, 9.5, 5, 5)
        ctx.fill()
        for p in (9, 12, 15):
            ctx.move_to(p, 2.5); ctx.line_to(p, 6)
            ctx.move_to(p, 18); ctx.line_to(p, 21.5)
            ctx.move_to(2.5, p); ctx.line_to(6, p)
            ctx.move_to(18, p); ctx.line_to(21.5, p)
        ctx.stroke()
    elif name == "nodes":
        ctx.move_to(6, 7); ctx.line_to(18, 12); ctx.line_to(6, 17)
        ctx.move_to(6, 7); ctx.line_to(6, 17)
        ctx.stroke()
        for cx, cy in ((6, 7), (18, 12), (6, 17)):
            ctx.arc(cx, cy, 2.8, 0, 2 * math.pi)
            ctx.fill()
    elif name == "cloud":
        ctx.arc(9.5, 11.5, 4.5, math.pi * 0.75, math.pi * 1.95)
        ctx.arc(15, 12, 4, math.pi * 1.3, math.pi * 0.45)
        ctx.line_to(7.5, 16)
        ctx.close_path()
        ctx.stroke()
        ctx.move_to(12, 19.5); ctx.line_to(12, 13.5)
        ctx.move_to(9.5, 15.5); ctx.line_to(12, 13); ctx.line_to(14.5, 15.5)
        ctx.stroke()
    elif name == "bolt":
        ctx.move_to(13.5, 2.5)
        ctx.line_to(5.5, 13.5)
        ctx.line_to(11.5, 13.5)
        ctx.line_to(10.5, 21.5)
        ctx.line_to(18.5, 10.5)
        ctx.line_to(12.5, 10.5)
        ctx.close_path()
        ctx.fill()
    elif name == "check":
        ctx.arc(12, 12, 9, 0, 2 * math.pi)
        ctx.stroke()
        ctx.move_to(8, 12.2)
        ctx.line_to(11, 15.2)
        ctx.line_to(16.5, 9.2)
        ctx.stroke()
    elif name == "wallet":
        ctx.rectangle(3, 6, 18, 13)
        ctx.stroke()
        ctx.move_to(3, 10); ctx.line_to(21, 10)
        ctx.stroke()
        ctx.arc(16.5, 14.5, 1.5, 0, 2 * math.pi)
        ctx.fill()
    else:  # sparkles
        for cx, cy, sc in ((12, 11, 7.5), (18, 5, 3.0), (5.5, 17.5, 2.6)):
            ctx.move_to(cx, cy - sc)
            ctx.line_to(cx + sc * 0.28, cy - sc * 0.28)
            ctx.line_to(cx + sc, cy)
            ctx.line_to(cx + sc * 0.28, cy + sc * 0.28)
            ctx.line_to(cx, cy + sc)
            ctx.line_to(cx - sc * 0.28, cy + sc * 0.28)
            ctx.line_to(cx - sc, cy)
            ctx.line_to(cx - sc * 0.28, cy - sc * 0.28)
            ctx.close_path()
            ctx.fill()

    buf = bytes(surf.get_data())
    im = Image.frombuffer("RGBA", (size, size), buf, "raw", "BGRA", 0, 1).copy()
    _ICON_CACHE[key] = im
    return im


def paste_icon_badge(canvas, icon_name, cx, cy, acc_col, badge_size=74, icon_size=40):
    """Draw a bright white/tinted circular icon badge with soft shadow and crisp icon."""
    draw = ImageDraw.Draw(canvas)
    r = badge_size // 2
    draw.ellipse([cx - r + 2, cy - r + 4, cx + r + 2, cy + r + 4], fill=(15, 23, 42, 22))
    tint = tuple(int(c * 0.12 + 255 * 0.88) for c in acc_col)
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=tint + (255,), outline=acc_col + (180,), width=3)
    ic = render_icon(icon_name, acc_col, icon_size)
    canvas.paste(ic, (cx - icon_size // 2, cy - icon_size // 2), ic)


# ---------------------------------------------------------------------------
# Tech Circuit Wires, Nodes & Traveling Signal Pulses
# ---------------------------------------------------------------------------

def _point_on_polyline(pts, prog):
    segs = []
    total = 0.0
    for i in range(len(pts) - 1):
        d = math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
        segs.append((pts[i], pts[i + 1], d))
        total += d
    if total == 0:
        return pts[0]
    target = (prog % 1.0) * total
    acc = 0.0
    for p1, p2, d in segs:
        if acc + d >= target:
            frac = (target - acc) / max(1e-6, d)
            return (p1[0] + (p2[0] - p1[0]) * frac, p1[1] + (p2[1] - p1[1]) * frac)
        acc += d
    return pts[-1]


def draw_circuit_wires(draw, t, acc_col, acc2_col, caption_bottom_y):
    """Draw PCB/node-graph wires connecting the UI components + animated pulses."""
    wire_soft = acc_col + (75,)
    wire_mid = acc_col + (135,)

    traces = [
        # Left bus rail feeding from top down to caption & timeline
        ([(42, 160), (42, 370), (86, 370)], 0.35, acc_col),
        ([(42, 370), (42, 720), (86, 720)], 0.45, acc2_col),
        ([(42, 720), (42, 1140), (86, 1140)], 0.52, acc_col),
        # Upper right subtle circuit branch (stays inside top/safe edge, clear of IG action rail)
        ([(780, 268), (860, 268), (890, 298), (890, 480)], 0.38, acc2_col),
        # Connector from Headline card bottom to Visual Stage top
        ([(165, 515), (165, 558)], 0.8, acc_col),
        ([(760, 515), (760, 558)], 0.8, acc2_col),
        # Connector from Visual Stage bottom to Karaoke Caption box
        ([(210, 882), (210, 955), (245, 990), (245, 1025)], 0.6, acc_col),
        ([(710, 882), (710, 955), (675, 990), (675, 1025)], 0.6, acc2_col),
        # Lower circuit wires from Caption box down to timeline bar
        ([(460, caption_bottom_y), (460, 1392)], 0.7, acc_col),
        ([(140, caption_bottom_y), (140, 1345), (185, 1392)], 0.48, acc2_col),
        # Decorative bottom circuit grid lines below IG safe zone
        ([(86, 1404), (86, 1490), (140, 1544), (580, 1544)], 0.3, acc_col),
        ([(838, 1404), (838, 1465), (790, 1513), (380, 1513)], 0.33, acc2_col),
    ]

    for pts, speed, col in traces:
        draw.line(pts, fill=wire_soft, width=3, joint="curve")
        # Terminal pin rings at endpoints
        for px, py in (pts[0], pts[-1]):
            draw.ellipse([px - 6, py - 6, px + 6, py + 6], fill=(255, 255, 255, 240), outline=col + (210,), width=3)
        # Animated signal pulse traveling along trace
        pulse_x, pulse_y = _point_on_polyline(pts, t * speed)
        draw.ellipse([pulse_x - 9, pulse_y - 9, pulse_x + 9, pulse_y + 9], fill=col + (75,))
        draw.ellipse([pulse_x - 5, pulse_y - 5, pulse_x + 5, pulse_y + 5], fill=col + (255,))
        # Subtle highlight segment
        if len(pts) >= 2:
            draw.line(pts[:2], fill=wire_mid, width=3)


# ---------------------------------------------------------------------------
# Voiceover & SFX Audio Pipeline (Natural Conversational Narration + Music)
# ---------------------------------------------------------------------------

async def _synth_clip(text, voice, rate, out_mp3):
    comm = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
    boundaries = []
    with open(out_mp3, "wb") as fh:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                fh.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                s = chunk["offset"] / 1e7
                e = (chunk["offset"] + chunk["duration"]) / 1e7
                boundaries.append({"text": chunk["text"], "start": s, "end": e})
    return boundaries


def align_words(disp_words, boundaries, total_tts_dur):
    if not disp_words:
        return []
    n_d = len(disp_words)
    if not boundaries:
        step = total_tts_dur / n_d
        return [(i * step, (i + 1) * step) for i in range(n_d)]
    n_b = len(boundaries)
    if n_d == n_b:
        return [(b["start"], b["end"]) for b in boundaries]
    timings = []
    for i in range(n_d):
        bi_start = min(n_b - 1, int(i * n_b / n_d))
        bi_end = min(n_b - 1, max(bi_start, int((i + 1) * n_b / n_d) - 1))
        timings.append((boundaries[bi_start]["start"], boundaries[bi_end]["end"]))
    return timings


def synthesize_voiceover(beats, voice, rate, tmp_dir):
    if edge_tts is None:
        return None
    pcm_chunks = []
    clock = 0.0
    for idx, b in enumerate(beats):
        spoken = b.get("spoken") or b["caption"]
        mp3_path = os.path.join(tmp_dir, f"vo_{idx:02d}.mp3")
        raw_path = os.path.join(tmp_dir, f"vo_{idx:02d}.pcm")
        boundaries = []
        ok = False
        for _ in range(3):
            try:
                boundaries = asyncio.run(_synth_clip(spoken, voice, rate, mp3_path))
                if os.path.exists(mp3_path) and os.path.getsize(mp3_path) > 200:
                    ok = True
                    break
            except Exception:
                pass
        if not ok:
            return None

        subprocess.run(
            ["ffmpeg", "-y", "-i", mp3_path, "-f", "s16le", "-ac", "1", "-ar", str(AUDIO_SR), raw_path],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        pcm = open(raw_path, "rb").read()
        tts_dur = len(pcm) / (2 * AUDIO_SR)
        dur = max(0.90, round(tts_dur + 0.18, 3))
        b["start"] = round(clock, 3)
        b["dur"] = dur
        b["word_timings"] = align_words(b["caption"].split(), boundaries, tts_dur)

        target_bytes = int(round(dur * AUDIO_SR)) * 2
        if len(pcm) < target_bytes:
            pcm += b"\x00" * (target_bytes - len(pcm))
        else:
            pcm = pcm[:target_bytes]
        pcm_chunks.append(pcm)
        clock += dur

    raw_wav = os.path.join(tmp_dir, "vo_raw.wav")
    mastered_wav = os.path.join(tmp_dir, "voiceover.wav")
    with wave.open(raw_wav, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(AUDIO_SR)
        wf.writeframes(b"".join(pcm_chunks))

    if shutil.which("sox"):
        subprocess.run(
            ["sox", raw_wav, mastered_wav, "highpass", "80",
             "compand", "0.02,0.18", "6:-60,-42,-22,-14,-10,-6", "-2", "-90", "0.05",
             "norm", "-1.2"],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        return mastered_wav
    return raw_wav


def _load_sfx_pcm(sfx_name, tmp_dir):
    mp3 = os.path.join(SFX_DIR, f"{sfx_name}.mp3")
    if not os.path.exists(mp3):
        return None
    raw = os.path.join(tmp_dir, f"sfx_{sfx_name}.pcm")
    if not os.path.exists(raw):
        subprocess.run(
            ["ffmpeg", "-y", "-i", mp3, "-f", "s16le", "-ac", "1", "-ar", str(AUDIO_SR), raw],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    return np.fromfile(raw, dtype=np.int16).astype(np.float32)


def build_sfx_track(beats, total_dur, tmp_dir):
    n_total = int(round(total_dur * AUDIO_SR))
    mix = np.zeros(n_total, dtype=np.float32)
    cache = {}
    prev_mood = None
    any_sfx = False

    for idx, b in enumerate(beats):
        mood = b.get("mood", "cool")
        vtype = (b.get("visual") or {}).get("type", "")
        sfx_name = b.get("sfx")
        gain = 0.28
        if not sfx_name:
            if idx == 0 or mood == "hero":
                sfx_name, gain = "impact", 0.30
            elif vtype in ("ui_steps", "terminal", "pipeline"):
                sfx_name, gain = "click", 0.25
            elif prev_mood and mood != prev_mood:
                sfx_name, gain = "whoosh", 0.22
        prev_mood = mood

        if not sfx_name:
            continue
        if sfx_name not in cache:
            cache[sfx_name] = _load_sfx_pcm(sfx_name, tmp_dir)
        clip = cache[sfx_name]
        if clip is None:
            continue
        start_i = int(round(b["start"] * AUDIO_SR))
        end_i = min(n_total, start_i + len(clip))
        if end_i > start_i:
            mix[start_i:end_i] += clip[:end_i - start_i] * gain
            any_sfx = True

    if not any_sfx:
        return None
    mix = np.clip(mix, -32767, 32767).astype(np.int16)
    sfx_wav = os.path.join(tmp_dir, "sfx_track.wav")
    with wave.open(sfx_wav, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(AUDIO_SR)
        wf.writeframes(mix.tobytes())
    return sfx_wav


# ---------------------------------------------------------------------------
# Light Studio Stage Widgets (y=558..882, x=86..838) with Icons & Wires
# ---------------------------------------------------------------------------

def pick_beat_icon(beat):
    if beat.get("icon"):
        return beat["icon"]
    vis = beat.get("visual") or {}
    vt = vis.get("type", "")
    txt = (beat.get("card", "") + " " + beat.get("caption", "")).lower()
    if vt == "terminal":
        return "terminal"
    if vt == "pipeline":
        return "nodes"
    if vt == "ui_steps":
        return "check"
    if "$0" in txt or "free" in txt or "pay" in txt:
        return "wallet"
    if "cloud" in txt or "api" in txt:
        return "cloud"
    if "local" in txt or "chip" in txt or "ram" in txt:
        return "chip"
    return "bolt" if beat.get("mood") == "hook" else "sparkles"


def infer_visual(beat):
    if "visual" in beat and isinstance(beat["visual"], dict):
        return beat["visual"]
    card = beat["card"]
    cap = beat["caption"]
    mood = beat.get("mood", "cool")
    if any(k in cap.lower() for k in ("mcp", "connect", "wire", "sync", "pipeline", "docs")):
        return {
            "type": "pipeline",
            "nodes": [
                {"icon": "terminal", "label": "YOUR IDE"},
                {"icon": "nodes", "label": "MCP WIRE"},
                {"icon": "cloud", "label": "LIVE DOCS"},
            ],
        }
    if any(k in cap.lower() for k in ("api", "curl", "endpoint", "token", "tpm", "413", "429", ":free", "model")):
        return {
            "type": "terminal",
            "title": "api-setup ~ zsh",
            "lines": [
                f"$ check --topic \"{card.lower()}\"",
                "-> status: 200 OK (free tier)",
                f"-> {cap[:38]}",
            ],
        }
    if any(k in cap.lower() for k in ("settings", "billing", "click", "open", "menu", "tab")):
        return {
            "type": "ui_steps",
            "title": "Account Setup",
            "steps": ["1. Open Settings", "2. Billing & Plans", "3. Save Info ($0)"],
            "active": 1 if "billing" in cap.lower() else 0,
        }
    m = re.search(r"(\$?\d[\d,.]*[kKmM%]?)", card + " " + cap)
    if m:
        return {"type": "metric", "value": m.group(1), "label": card}
    if mood in ("dark", "flat"):
        return {
            "type": "comparison",
            "left_title": "PAID PLAN",
            "left_val": "$20/mo",
            "right_title": "FREE TIER",
            "right_val": "$0",
        }
    return {"type": "metric", "value": "FREE", "label": card}


def draw_card_frame(draw, box, acc_col, fill_rgb=(255, 255, 255), alpha=248):
    x1, y1, x2, y2 = box
    # Soft studio elevation shadow
    draw.rounded_rectangle([x1 + 4, y1 + 8, x2 + 4, y2 + 8], radius=24, fill=(15, 23, 42, 22))
    draw.rounded_rectangle([x1, y1, x2, y2], radius=24, fill=fill_rgb + (alpha,), outline=acc_col + (155,), width=3)


def draw_pipeline_visual(overlay, draw, box, vis, elapsed, dur, acc_col, acc2_col):
    """3 connected icon nodes linked by animated data wires."""
    x1, y1, x2, y2 = box
    draw_card_frame(draw, box, acc_col)
    draw.text((x1 + 28, y1 + 20), vis.get("title", "CONNECTED WORKFLOW"), font=FONT_BADGE, fill=acc_col + (240,))

    nodes = vis.get("nodes", [
        {"icon": "terminal", "label": "EDITOR"},
        {"icon": "nodes", "label": "BRIDGE"},
        {"icon": "cloud", "label": "AI API"},
    ])[:3]

    cy = (y1 + y2) // 2 + 12
    xs = [x1 + 125, (x1 + x2) // 2, x2 - 125]

    # Draw connecting wires between node centers BEFORE badges
    for i in range(len(nodes) - 1):
        wx1, wx2 = xs[i] + 46, xs[i + 1] - 46
        draw.line([(wx1, cy), (wx2, cy)], fill=acc_col + (85,), width=5)
        # Moving packet dot
        p = ((elapsed * 1.4) + i * 0.45) % 1.0
        px = lerp(wx1, wx2, p)
        draw.ellipse([px - 10, cy - 10, px + 10, cy + 10], fill=acc2_col + (90,))
        draw.ellipse([px - 6, cy - 6, px + 6, cy + 6], fill=acc_col + (255,))

    for i, node in enumerate(nodes):
        col = acc_col if i != 1 else acc2_col
        paste_icon_badge(overlay, node.get("icon", "chip"), xs[i], cy, col, badge_size=92, icon_size=48)
        lbl = node.get("label", "")
        lw = draw.textbbox((0, 0), lbl, font=FONT_BADGE)[2]
        draw.text((xs[i] - lw // 2, cy + 58), lbl, font=FONT_BADGE, fill=INK_DARK + (245,))


def draw_terminal_visual(overlay, draw, box, vis, elapsed, dur, acc_col):
    x1, y1, x2, y2 = box
    draw_card_frame(draw, box, acc_col)
    # Crisp light header + dark-slate inner code viewport for dev contrast
    draw.text((x1 + 115, y1 + 15), vis.get("title", "terminal"), font=FONT_BADGE, fill=INK_MUTED + (240,))
    for i, dot_col in enumerate([(239, 68, 68), (245, 158, 11), (16, 185, 129)]):
        cx, cy = x1 + 32 + i * 26, y1 + 28
        draw.ellipse([cx - 8, cy - 8, cx + 8, cy + 8], fill=dot_col + (245,))

    vx1, vy1, vx2, vy2 = x1 + 20, y1 + 54, x2 - 20, y2 - 20
    draw.rounded_rectangle([vx1, vy1, vx2, vy2], radius=16, fill=(15, 23, 42, 250))

    lines = vis.get("lines", ["$ run free-tier", "-> 200 OK"])
    all_text = "\n".join(lines)
    progress = min(1.0, elapsed / max(0.4, dur * 0.72))
    shown = all_text[:max(1, int(len(all_text) * progress))]

    cur_y = vy1 + 22
    for ln in shown.split("\n"):
        for wl in wrap_text(draw, ln, FONT_MONO, (vx2 - vx1) - 36):
            col = (52, 211, 153, 255) if wl.startswith("->") or "200 OK" in wl else (241, 245, 249, 255)
            if wl.startswith("$"):
                col = (96, 165, 250, 255)
            draw.text((vx1 + 20, cur_y), wl, font=FONT_MONO, fill=col)
            cur_y += 38
            if cur_y > vy2 - 36:
                return
    if int(elapsed * 4) % 2 == 0 and cur_y <= vy2 - 32:
        draw.rectangle([vx1 + 20, cur_y, vx1 + 34, cur_y + 26], fill=(56, 189, 248, 255))


def draw_comparison_visual(overlay, draw, box, vis, elapsed, dur, acc_col):
    x1, y1, x2, y2 = box
    mid = (x1 + x2) // 2
    gap = 20
    pop = ease_out_cubic(elapsed / 0.35)

    # Left card (old paid)
    lbox = (x1, y1, mid - gap // 2, y2)
    draw_card_frame(draw, lbox, (239, 68, 68), fill_rgb=(255, 248, 248))
    draw.text((x1 + 28, y1 + 28), vis.get("left_title", "PAID"), font=FONT_BADGE, fill=(185, 28, 28, 220))
    draw.text((x1 + 28, y1 + 98), vis.get("left_val", "$20/mo"), font=FONT_CARD, fill=(153, 27, 27, 220))
    if pop > 0.35:
        sx2 = int(lerp(x1 + 24, mid - gap // 2 - 24, min(1.0, (pop - 0.35) / 0.65)))
        draw.line([(x1 + 24, y1 + 140), (sx2, y1 + 140)], fill=(239, 68, 68, 240), width=6)

    # Right card (free tier)
    rx1 = mid + gap // 2
    rbox = (rx1, y1, x2, y2)
    draw_card_frame(draw, rbox, acc_col, fill_rgb=(255, 255, 255))
    draw.text((rx1 + 28, y1 + 28), vis.get("right_title", "FREE TIER"), font=FONT_BADGE, fill=acc_col + (245,))
    draw.text((rx1 + 28, y1 + 98), vis.get("right_val", "$0"), font=FONT_CARD, fill=INK_DARK + (255,))
    paste_icon_badge(overlay, "check", x2 - 58, y1 + 54, (16, 185, 129), badge_size=56, icon_size=30)

    bar_w = int(((x2 - rx1) - 56) * pop)
    draw.rectangle([rx1 + 28, y2 - 38, x2 - 28, y2 - 24], fill=(226, 232, 240, 255))
    if bar_w > 0:
        draw.rectangle([rx1 + 28, y2 - 38, rx1 + 28 + bar_w, y2 - 24], fill=(16, 185, 129, 255))

    # Wire connector between left & right cards
    draw.line([(mid - gap // 2, (y1 + y2) // 2), (rx1, (y1 + y2) // 2)], fill=acc_col + (220,), width=4)


def draw_ui_steps_visual(overlay, draw, box, vis, elapsed, dur, acc_col):
    x1, y1, x2, y2 = box
    draw_card_frame(draw, box, acc_col)
    draw.text((x1 + 28, y1 + 20), vis.get("title", "Quick Setup"), font=FONT_BADGE, fill=acc_col + (245,))

    steps = vis.get("steps", ["Step 1", "Step 2", "Step 3"])[:3]
    active = vis.get("active", min(len(steps) - 1, int(elapsed / max(0.35, dur / len(steps)))))
    row_h, cur_y = 66, y1 + 66

    # Vertical wire connecting step dots
    wire_x = x1 + 54
    draw.line([(wire_x, cur_y + row_h // 2), (wire_x, cur_y + (len(steps) - 1) * (row_h + 14) + row_h // 2)],
              fill=acc_col + (120,), width=3)

    for i, st in enumerate(steps):
        is_act = (i == active)
        bg = tuple(int(c * 0.10 + 255 * 0.90) for c in acc_col) if is_act else (248, 250, 252)
        ol = acc_col + (235,) if is_act else (226, 232, 240, 255)
        draw.rounded_rectangle([x1 + 24, cur_y, x2 - 24, cur_y + row_h], radius=14, fill=bg + (255,), outline=ol, width=2)
        cy = cur_y + row_h // 2
        if is_act:
            draw.ellipse([wire_x - 10, cy - 10, wire_x + 10, cy + 10], fill=acc_col + (255,))
            paste_icon_badge(overlay, "check", x2 - 60, cy, acc_col, badge_size=44, icon_size=24)
        else:
            draw.ellipse([wire_x - 7, cy - 7, wire_x + 7, cy + 7], fill=(255, 255, 255, 255), outline=acc_col + (180,), width=2)
        col = INK_DARK + (255,) if is_act else INK_MUTED + (235,)
        draw.text((x1 + 82, cur_y + 15), st, font=FONT_UI, fill=col)
        cur_y += row_h + 14


def draw_metric_visual(overlay, draw, box, vis, elapsed, dur, acc_col, acc2_col):
    x1, y1, x2, y2 = box
    draw_card_frame(draw, box, acc_col)
    pop = ease_out_cubic(elapsed / 0.3)
    val = str(vis.get("value", "FREE"))
    lbl = str(vis.get("label", ""))

    cx, cy, r = x2 - 125, (y1 + y2) // 2, 74
    draw.arc([cx - r, cy - r, cx + r, cy + r], start=0, end=360, fill=(226, 232, 240, 255), width=14)
    draw.arc([cx - r, cy - r, cx + r, cy + r], start=-90, end=-90 + int(295 * pop), fill=acc_col + (255,), width=14)
    paste_icon_badge(overlay, vis.get("icon", "bolt"), cx, cy, acc2_col, badge_size=68, icon_size=34)

    draw.text((x1 + 36, y1 + 48), val, font=FONT_METRIC, fill=INK_DARK + (int(255 * pop),))
    draw.text((x1 + 38, y1 + 196), lbl[:32], font=FONT_BADGE, fill=acc_col + (245,))


def load_broll_image(src, tmp_dir):
    if not src:
        return None
    if os.path.exists(src):
        return Image.open(src).convert("RGBA")
    if src.startswith("http"):
        cache = os.path.join(tmp_dir, f"broll_{abs(hash(src))}.img")
        if not os.path.exists(cache):
            req = urllib.request.Request(src, headers={"User-Agent": "ig-studio/4.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                open(cache, "wb").write(r.read())
        return Image.open(cache).convert("RGBA")
    return None


def draw_broll_visual(overlay, draw, box, img_obj, elapsed, dur, acc_col):
    x1, y1, x2, y2 = box
    bw, bh = x2 - x1, y2 - y1
    prog = min(1.0, elapsed / max(0.5, dur))
    zoom = 1.0 + 0.12 * prog
    iw, ih = img_obj.size
    scale = max(bw / iw, bh / ih) * zoom
    nw, nh = int(iw * scale), int(ih * scale)
    resized = img_obj.resize((nw, nh), Image.Resampling.BILINEAR)
    cx = max(0, (nw - bw) // 2 + int(12 * prog))
    cy = max(0, (nh - bh) // 2)
    crop = resized.crop((cx, cy, cx + bw, cy + bh))
    mask = Image.new("L", (bw, bh), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, bw, bh], radius=24, fill=255)
    overlay.paste(crop, (x1, y1), mask)
    draw.rounded_rectangle([x1, y1, x2, y2], radius=24, outline=acc_col + (215,), width=3)


# ---------------------------------------------------------------------------
# Light Studio Karaoke Captions (Elevated White Card + Vivid Highlight Pill)
# ---------------------------------------------------------------------------

def draw_karaoke_captions(draw, beat, elapsed, pop, acc_col):
    words = beat["caption"].split()
    if not words:
        return 1120
    timings = beat.get("word_timings")
    if not timings or len(timings) != len(words):
        step = beat["dur"] / len(words)
        timings = [(i * step, (i + 1) * step) for i in range(len(words))]

    active_idx = len(words) - 1
    for i, (_, e) in enumerate(timings):
        if elapsed < e:
            active_idx = i
            break

    max_w = MAX_TEXT_W - 48
    lines, cur_line, cur_w = [], [], 0
    space_w = draw.textbbox((0, 0), " ", font=FONT_CAPTION)[2]
    for idx_w, w in enumerate(words):
        ww = draw.textbbox((0, 0), w, font=FONT_CAPTION)[2]
        if cur_line and cur_w + space_w + ww > max_w:
            lines.append(cur_line)
            cur_line = [(idx_w, w, ww)]
            cur_w = ww
        else:
            cur_w = ww if not cur_line else cur_w + space_w + ww
            cur_line.append((idx_w, w, ww))
    if cur_line:
        lines.append(cur_line)

    cap_y, line_h = 1040, 58
    cap_box_h = len(lines) * line_h + 36
    box = (SAFE_LEFT, cap_y - 18, SAFE_RIGHT, cap_y - 18 + cap_box_h)
    draw.rounded_rectangle([box[0] + 4, box[1] + 8, box[2] + 4, box[3] + 8], radius=20, fill=(15, 23, 42, int(22 * pop)))
    draw.rounded_rectangle(box, radius=20, fill=(255, 255, 255, int(248 * pop)), outline=acc_col + (int(150 * pop),), width=3)

    cur_y = cap_y
    for line in lines:
        cur_x = SAFE_LEFT + 24
        for idx_w, w, ww in line:
            if idx_w == active_idx:
                draw.rounded_rectangle(
                    [cur_x - 8, cur_y - 3, cur_x + ww + 8, cur_y + 47],
                    radius=10, fill=acc_col + (int(245 * pop),),
                )
                txt_col = (255, 255, 255, int(255 * pop))
            elif idx_w < active_idx:
                txt_col = INK_DARK + (int(255 * pop),)
            else:
                txt_col = INK_MUTED + (int(225 * pop),)
            draw.text((cur_x, cur_y), w, font=FONT_CAPTION, fill=txt_col)
            cur_x += ww + space_w
        cur_y += line_h
    return box[3]


# ---------------------------------------------------------------------------
# Main Frame Pipeline
# ---------------------------------------------------------------------------

def find_beat(beats, t):
    for idx, b in enumerate(beats):
        if b["start"] <= t < b["start"] + b["dur"]:
            return idx, b
    return len(beats) - 1, beats[-1]


def blend_mood_colors(beats, t):
    idx, beat = find_beat(beats, t)
    local_t = (t - beat["start"]) / max(0.01, beat["dur"])
    mood = beat.get("mood", "cool")
    c_top, c_bot, c_acc, c_acc2 = MOOD_PALETTES.get(mood, MOOD_PALETTES["cool"])
    if idx + 1 < len(beats) and local_t > 0.7:
        nxt_mood = beats[idx + 1].get("mood", "cool")
        n_top, n_bot, n_acc, n_acc2 = MOOD_PALETTES.get(nxt_mood, MOOD_PALETTES["cool"])
        blend = (local_t - 0.7) / 0.3
        return (
            lerp_color(c_top, n_top, blend),
            lerp_color(c_bot, n_bot, blend),
            lerp_color(c_acc, n_acc, blend),
            lerp_color(c_acc2, n_acc2, blend),
        )
    return c_top, c_bot, c_acc, c_acc2


def render_frame(frame_idx, beats, total_dur, badge_prefix, broll_cache):
    t = frame_idx / FPS
    idx, beat = find_beat(beats, t)
    beat_elapsed = t - beat["start"]
    mood = beat.get("mood", "cool")

    top_col, bot_col, acc_col, acc2_col = blend_mood_colors(beats, t)
    img = make_bright_bg(top_col, bot_col, acc_col)

    # Soft bright luminous halo behind stage
    pulse = 0.94 + 0.06 * math.sin(t * 2.2 + idx)
    glow_size = int(740 * pulse)
    glow_layer = Image.new("RGBA", (glow_size, glow_size), acc2_col + (0,))
    mask = GLOW_MASK.resize((glow_size, glow_size), Image.Resampling.BILINEAR)
    mask = mask.point(lambda p: int(p * 0.16))
    glow_layer.putalpha(mask)
    gx = 460 - glow_size // 2 + int(22 * math.sin(t * 0.8))
    gy = 640 - glow_size // 2 + int(18 * math.cos(t * 0.6))
    img.paste(glow_layer, (gx, gy), glow_layer)

    overlay = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    if idx == 0:
        pop = 1.0
        slide_y = int(8 * math.sin(min(1.0, t * 4.0) * math.pi * 0.5))
    else:
        pop = ease_out_cubic(beat_elapsed / 0.20)
        slide_y = int(20 * (1.0 - pop))
    alpha_card = int(255 * pop)

    # Top header pill inside safe zone (y=244..294)
    badge = f"{badge_prefix}  //  {idx + 1:02d}/{len(beats):02d}"
    bw = draw.textbbox((0, 0), badge, font=FONT_BADGE)[2]
    draw.rounded_rectangle([SAFE_LEFT, SAFE_TOP + 2, SAFE_LEFT + bw + 36, SAFE_TOP + 46],
                           radius=22, fill=(255, 255, 255, 240), outline=acc_col + (180,), width=2)
    draw.text((SAFE_LEFT + 18, SAFE_TOP + 10), badge, font=FONT_BADGE, fill=acc_col + (255,))
    draw.line([(SAFE_LEFT + bw + 44, SAFE_TOP + 24), (SAFE_RIGHT, SAFE_TOP + 24)],
              fill=acc_col + (85,), width=2)

    # Headline Card + Vector Icon Badge (y=316..515)
    icon_name = pick_beat_icon(beat)
    card_top_y = 324 + slide_y
    paste_icon_badge(overlay, icon_name, SAFE_LEFT + 44, card_top_y + 52, acc_col, badge_size=84, icon_size=44)

    card_lines = wrap_text(draw, beat["card"], FONT_CARD, MAX_TEXT_W - 115)[:2]
    cur_y = card_top_y + 4
    for line in card_lines:
        h = draw.textbbox((0, 0), line, font=FONT_CARD)[3]
        draw.text((SAFE_LEFT + 106, cur_y), line, font=FONT_CARD, fill=INK_DARK + (alpha_card,))
        cur_y += h + 8

    # Dynamic visual stage (y=558..882)
    vis = infer_visual(beat)
    vtype = vis.get("type", "metric")
    box = (SAFE_LEFT, 558, SAFE_RIGHT, 882)
    if vtype in ("broll", "image") and broll_cache.get(idx) is not None:
        draw_broll_visual(overlay, draw, box, broll_cache[idx], beat_elapsed, beat["dur"], acc_col)
    elif vtype == "pipeline":
        draw_pipeline_visual(overlay, draw, box, vis, beat_elapsed, beat["dur"], acc_col, acc2_col)
    elif vtype == "terminal":
        draw_terminal_visual(overlay, draw, box, vis, beat_elapsed, beat["dur"], acc_col)
    elif vtype == "comparison":
        draw_comparison_visual(overlay, draw, box, vis, beat_elapsed, beat["dur"], acc_col)
    elif vtype == "ui_steps":
        draw_ui_steps_visual(overlay, draw, box, vis, beat_elapsed, beat["dur"], acc_col)
    else:
        draw_metric_visual(overlay, draw, box, vis, beat_elapsed, beat["dur"], acc_col, acc2_col)

    # Karaoke captions
    cap_bottom = draw_karaoke_captions(draw, beat, beat_elapsed, pop, acc_col)

    # Tech circuit wires & traveling signal packets connecting the whole layout
    draw_circuit_wires(draw, t, acc_col, acc2_col, cap_bottom)

    # Bottom safe-zone timeline bar (y=1392)
    prog = min(1.0, t / total_dur)
    draw.rounded_rectangle([SAFE_LEFT, 1392, SAFE_RIGHT, 1404], radius=6, fill=(203, 213, 225, 220))
    fill_prog_w = int(MAX_TEXT_W * prog)
    if fill_prog_w > 8:
        draw.rounded_rectangle([SAFE_LEFT, 1392, SAFE_LEFT + fill_prog_w, 1404], radius=6, fill=acc_col + (255,))

    img = Image.alpha_composite(img, overlay)
    if t > total_dur - 0.5:
        fade = max(0.0, (total_dur - t) / 0.5)
        veil = Image.new("RGBA", (WIDTH, HEIGHT), (246, 250, 255, int(160 * (1.0 - fade))))
        img = Image.alpha_composite(img, veil)

    return img.convert("RGB").tobytes()


def resolve_music_path(music_name):
    if not music_name or music_name == "none":
        return None
    if os.path.exists(music_name):
        return music_name
    cand = os.path.join(MUSIC_DIR, music_name if music_name.endswith(".mp3") else f"{music_name}.mp3")
    return cand if os.path.exists(cand) else None


def render_from_spec(spec_path, output_path=None):
    with open(spec_path, encoding="utf-8") as fh:
        spec = json.load(fh)
    beats = spec["beats"]
    out_video = output_path or spec["output"]
    badge_prefix = spec.get("badge_prefix", "TECH STUDIO")
    voice = spec.get("voice", "en-US-BrianMultilingualNeural")
    voice_rate = spec.get("voice_rate", "+2%")
    music_path = resolve_music_path(spec.get("music", "bright_tech"))

    with tempfile.TemporaryDirectory() as tmp_dir:
        broll_cache = {}
        for idx, b in enumerate(beats):
            vis = b.get("visual", {})
            src = None
            if isinstance(vis, dict) and vis.get("type") in ("broll", "image"):
                src = vis.get("path") or vis.get("url")
            if not src and b.get("broll_query") and download_broll:
                try:
                    src = download_broll(b["broll_query"], os.path.join(tmp_dir, "broll"))
                    if src and src.endswith(".jpg"):
                        b["visual"] = {"type": "broll", "path": src}
                except Exception:
                    src = None
            if src:
                try:
                    broll_cache[idx] = load_broll_image(src, tmp_dir)
                except Exception:
                    broll_cache[idx] = None

        vo_wav = synthesize_voiceover(beats, voice, voice_rate, tmp_dir) if spec.get("tts", True) else None

        clock = 0.0
        for b in beats:
            b["start"] = round(clock, 3)
            clock = b["start"] + b["dur"]
        total_dur = clock
        total_frames = round(total_dur * FPS)

        sfx_wav = build_sfx_track(beats, total_dur, tmp_dir) if spec.get("sfx", True) else None

        raw_video = os.path.join(tmp_dir, "video_only.mp4")
        v_cmd = [
            "ffmpeg", "-y",
            "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
            "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS), "-i", "-",
            "-c:v", "libx264", "-preset", "fast", "-crf", "22",
            "-pix_fmt", "yuv420p",
            raw_video,
        ]
        proc = subprocess.Popen(v_cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        for frame in range(total_frames):
            proc.stdin.write(render_frame(frame, beats, total_dur, badge_prefix, broll_cache))
        proc.stdin.close()
        stderr = proc.stderr.read().decode("utf-8", errors="replace")
        if proc.wait() != 0:
            raise RuntimeError(f"ffmpeg video failed:\n{stderr}")

        fade_st = max(0.2, total_dur - 1.2)
        inputs = ["-i", raw_video]
        filters, mix_labels = [], []
        idx_in = 1
        if vo_wav:
            inputs += ["-i", vo_wav]
            filters.append(f"[{idx_in}:a]volume=1.18[vo]")
            mix_labels.append("[vo]")
            idx_in += 1
        if sfx_wav:
            inputs += ["-i", sfx_wav]
            filters.append(f"[{idx_in}:a]volume=0.48[sfx]")
            mix_labels.append("[sfx]")
            idx_in += 1
        if music_path:
            inputs += ["-stream_loop", "-1", "-i", music_path]
            vol = "0.14" if vo_wav else "0.35"
            filters.append(f"[{idx_in}:a]volume={vol},afade=t=in:st=0:d=0.4,afade=t=out:st={fade_st:.2f}:d=1.2[bg]")
            mix_labels.append("[bg]")

        if mix_labels:
            if len(mix_labels) > 1:
                fc = ";".join(filters) + f";{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:normalize=0[aout]"
            else:
                fc = ";".join(filters) + f";{mix_labels[0]}anull[aout]"
            mix_cmd = (
                ["ffmpeg", "-y"] + inputs +
                ["-filter_complex", fc, "-map", "0:v", "-map", "[aout]",
                 "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "44100",
                 "-shortest", "-movflags", "+faststart", out_video]
            )
        else:
            mix_cmd = ["ffmpeg", "-y", "-i", raw_video, "-c", "copy", "-movflags", "+faststart", out_video]

        subprocess.run(mix_cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    return out_video, total_dur


def main():
    ap = argparse.ArgumentParser(description="Render a Light Tech Studio Reel (v4) from JSON spec.")
    ap.add_argument("spec", help="Path to JSON beat specification")
    ap.add_argument("--output", help="Override output MP4 path")
    args = ap.parse_args()
    out, dur = render_from_spec(args.spec, args.output)
    size_mb = os.path.getsize(out) / (1024 * 1024)
    print(f"Rendered {dur:.1f}s -> {out} ({size_mb:.2f} MB)")


if __name__ == "__main__":
    main()
