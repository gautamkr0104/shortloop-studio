"""
ShortLoop Studio — vertical motion-graphics Short renderer.

Renders a 1080x1920 / 30fps Short from a small scene script:
  * per-scene voiceover with edge-tts
  * animated kinetic typography + editorial layouts
  * word captions, progress bar, brand chrome
  * original music bed + transition whooshes synthesized with numpy
  * H.264/AAC mp4 output

Usage:
    python render_short.py script.json out.mp4 [--poster poster.jpg] [--preview 3.0,7.5]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import re
import subprocess
import sys
import tempfile
import wave
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
FONT_DIR = ROOT / "assets" / "fonts"

W, H, FPS = 1080, 1920, 30
SR = 48000

# ---------------------------------------------------------------- palette


def hx(c: str):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


STYLES = {
    "lime": dict(bg="#C8FF3D", bg2="#B9F22C", fg="#0B0D0C", sub="#354310", accent="#FF5A36",
                 accent_fg="#0B0D0C", card="#F8F3E8", card_fg="#0B0D0C", card_sub="#5B625A",
                 line="#0B0D0C", chip="#0B0D0C", chip_fg="#F8F3E8", hl_bg="#0B0D0C",
                 hl_fg="#C8FF3D", deco="#0B0D0C"),
    "ink": dict(bg="#0B0D0C", bg2="#131815", fg="#F6F1E7", sub="#A7B0A6", accent="#C8FF3D",
                accent_fg="#0B0D0C", card="#F8F3E8", card_fg="#0B0D0C", card_sub="#5B625A",
                line="#2B322C", chip="#1B211C", chip_fg="#F6F1E7", hl_bg="#C8FF3D",
                hl_fg="#0B0D0C", deco="#C8FF3D"),
    "cream": dict(bg="#F6F1E7", bg2="#EFE7D7", fg="#0B0D0C", sub="#5B625A", accent="#2B59FF",
                  accent_fg="#F6F1E7", card="#FFFFFF", card_fg="#0B0D0C", card_sub="#5B625A",
                  line="#D9D1C1", chip="#0B0D0C", chip_fg="#F6F1E7", hl_bg="#C8FF3D",
                  hl_fg="#0B0D0C", deco="#FF5A36"),
    "coral": dict(bg="#FF5A36", bg2="#F04A26", fg="#0B0D0C", sub="#3E150B", accent="#F6F1E7",
                  accent_fg="#0B0D0C", card="#F8F3E8", card_fg="#0B0D0C", card_sub="#5B625A",
                  line="#0B0D0C", chip="#0B0D0C", chip_fg="#F6F1E7", hl_bg="#0B0D0C",
                  hl_fg="#F6F1E7", deco="#F6F1E7"),
}


# ---------------------------------------------------------------- helpers


def clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if v < lo else hi if v > hi else v


def ease_out(x: float) -> float:
    x = clamp(x)
    return 1 - (1 - x) ** 3


def ease_in_out(x: float) -> float:
    x = clamp(x)
    return x * x * (3 - 2 * x)


def ease_out_back(x: float) -> float:
    x = clamp(x)
    c1 = 1.70158
    c3 = c1 + 1
    return 1 + c3 * (x - 1) ** 3 + c1 * (x - 1) ** 2


def seg(t: float, a: float, b: float) -> float:
    if b <= a:
        return 1.0 if t >= b else 0.0
    return clamp((t - a) / (b - a))


@lru_cache(maxsize=256)
def font(family: str, weight: int, size: int, width: int = 92, opsz: int = 28):
    if family == "bricolage":
        f = ImageFont.truetype(str(FONT_DIR / "BricolageGrotesque.ttf"), size)
        f.set_variation_by_axes([96, weight, width])
    elif family == "inter":
        f = ImageFont.truetype(str(FONT_DIR / "Inter.ttf"), size)
        f.set_variation_by_axes([opsz, weight])
    elif family == "mono":
        f = ImageFont.truetype(str(FONT_DIR / "JetBrainsMono.ttf"), size)
        f.set_variation_by_axes([weight])
    else:
        raise ValueError(family)
    return f


def tokens(text: str):
    """'Your *first 3 seconds* matter.' -> [(word, highlight), ...] with punctuation glued to words."""
    out = []
    for part in re.split(r"(\*[^*]+\*)", text):
        hl = part.startswith("*") and part.endswith("*") and len(part) > 2
        clean = part.strip("*").strip()
        for w in clean.split():
            if re.fullmatch(r"[.,!?;:%\u2026]+", w) and out:
                prev, ph = out[-1]
                out[-1] = (prev + w, ph)
            else:
                out.append((w, hl))
    return out


def wrap_tokens(draw, toks, f, max_w: int, space_extra: float = 0.0):
    space = draw.textlength(" ", font=f) + space_extra
    lines, cur, cur_w = [], [], 0.0
    for word, hl in toks:
        w = draw.textlength(word, font=f)
        add = w if not cur else space + w
        if cur and cur_w + add > max_w:
            lines.append((cur, cur_w))
            cur, cur_w = [(word, hl, w)], w
        else:
            cur.append((word, hl, w))
            cur_w += add
    if cur:
        lines.append((cur, cur_w))
    return lines


def wrap_plain(draw, text, f, max_w):
    space = draw.textlength(" ", font=f)
    lines, cur, cur_w = [], "", 0.0
    for word in text.split():
        w = draw.textlength(word, font=f)
        add = w if not cur else space + w
        if cur and cur_w + add > max_w:
            lines.append(cur)
            cur, cur_w = word, w
        else:
            cur = (cur + " " + word).strip()
            cur_w += add
    if cur:
        lines.append(cur)
    return lines


def rr(d, box, radius, fill=None, outline=None, width=1):
    d.rounded_rectangle([int(v) for v in box], radius=int(radius), fill=fill, outline=outline, width=width)


def text_center(d, cx, y, text, f, fill, anchor="la", stroke=0, stroke_fill=None):
    d.text((cx, y), text, font=f, fill=fill, anchor=anchor, stroke_width=stroke, stroke_fill=stroke_fill)


# ---------------------------------------------------------------- brand chrome

LOOP_SVG_PATH = None


def draw_logo(d, x, y, size, fg, accent, bg=None):
    """Tiny loop mark: two interlocking rounded strokes + dot."""
    w = max(3, int(size * 0.11))
    if bg:
        rr(d, (x, y, x + size, y + size), size * 0.28, fill=bg)
    pad = size * 0.22
    d.rounded_rectangle([x + pad, y + pad, x + size - pad, y + size - pad],
                        radius=size * 0.16, outline=fg, width=w)
    d.ellipse([x + size * 0.40, y + size * 0.40, x + size * 0.60, y + size * 0.60], fill=accent)
    # notch on the right
    d.rectangle([x + size - pad - w, y + size * 0.42, x + size - pad + 1, y + size * 0.58], fill=bg or fg)


def draw_chrome(d, t, dur, gidx, total, style, scene_idx, scene_kicker, total_dur, global_t):
    fg, sub, accent = style["fg"], style["sub"], style["accent"]
    bg = style["bg"]

    # top progress bar
    d.rectangle([0, 0, W, 10], fill=style["line"])
    d.rectangle([0, 0, int(W * clamp(global_t / max(total_dur, 0.01))), 10], fill=accent)

    # kicker pill
    p = ease_out(seg(t, 0.0, 0.32))
    f_k = font("mono", 700, 25)
    kicker = scene_kicker.upper()
    tw = d.textlength(kicker, font=f_k)
    px0 = 80 - (1 - p) * 70
    px1 = px0 + tw + 56
    rr(d, (px0, 190, px1, 246), 28, fill=style["chip"])
    d.text((px0 + 28, 218), kicker, font=f_k, fill=style["chip_fg"], anchor="lm")

    # top-right brand
    bf = font("mono", 600, 23)
    label = "SHORTLOOP STUDIO"
    bw = d.textlength(label, font=bf)
    d.text((W - 80, 218), label, font=bf, fill=fg, anchor="rm")
    draw_logo(d, W - 80 - bw - 48, 196, 44, fg, accent if style["bg"] != accent else style["accent"], bg)

    # bottom brand line above the safe zone
    y = 1510
    d.line([80, y, W - 80, y], fill=style["line"], width=2)
    d.text((80, y + 34), f"{scene_idx + 1:02d} / {total:02d}", font=font("mono", 700, 25), fill=fg, anchor="la")
    d.text((W - 80, y + 34), "FIRST 2 SHORTS FREE  ·  SHORTLOOP STUDIO", font=font("mono", 600, 23),
           fill=fg, anchor="ra")


# ---------------------------------------------------------------- background


@lru_cache(maxsize=8)
def _noise(seed: int = 7):
    rng = np.random.default_rng(seed)
    return rng.normal(0, 7.5, (H, W, 1)).astype(np.float32)


def make_bg(style, idx: int, style_name: str):
    bg, bg2, fg, deco = hx(style["bg"]), hx(style["bg2"]), hx(style["fg"]), hx(style["deco"])
    # vertical gradient
    t = np.linspace(0, 1, H, dtype=np.float32)[:, None, None]
    arr = np.array(bg, dtype=np.float32)[None, None, :] * (1 - t) + np.array(bg2, dtype=np.float32)[None, None, :] * t
    arr = np.repeat(arr, W, axis=1)
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB").convert("RGBA")
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)

    # big soft circle
    d.ellipse([640, -160, 1340, 540], fill=deco + (18,))
    # outlined rings
    d.ellipse([-260, 1090, 420, 1770], outline=deco + (34,), width=3)
    d.ellipse([-180, 1170, 340, 1690], outline=deco + (22,), width=2)
    # dot grid
    for yy in range(300, 1500, 54):
        for xx in range(60, W - 40, 54):
            d.ellipse([xx, yy, xx + 3, yy + 3], fill=fg + (20,))
    # corner ticks
    for (cx, cy, sx, sy) in [(40, 40, 1, 1), (W - 40, 40, -1, 1), (40, H - 40, 1, -1), (W - 40, H - 40, -1, -1)]:
        d.line([cx, cy, cx + 28 * sx, cy], fill=fg + (120,), width=3)
        d.line([cx, cy, cx, cy + 28 * sy], fill=fg + (120,), width=3)
    img = Image.alpha_composite(img, ov)

    # watermark scene number
    wm = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    wd = ImageDraw.Draw(wm)
    wd.text((-30, 780), f"{idx + 1:02d}", font=font("bricolage", 800, 620, 80), fill=fg + (13,))
    img = Image.alpha_composite(img, wm)

    # grain
    arr = np.asarray(img.convert("RGB")).astype(np.float32) + _noise()
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB").convert("RGBA")


# ---------------------------------------------------------------- layout: big


def layout_big(t, dur, style, data, voice):
    """Huge editorial headline, word-by-word kinetic entrance."""
    d = ImageDraw.Draw(ov := Image.new("RGBA", (W, H), (0, 0, 0, 0)))
    fg, sub, accent = style["fg"], style["sub"], style["accent"]
    toks = tokens(data["text"])
    max_w, top = 910, 380
    note = data.get("sub")
    nf = font("inter", 620, 40, opsz=22)
    note_lines = wrap_plain(d, note, nf, 850)[:2] if note else []
    note_h = len(note_lines) * 48
    reserve = (note_h + 44) if note_lines else 0
    bottom = 1170 - reserve
    max_size = data.get("size", 126)
    sizes = [max_size, max_size - 12, max_size - 24, max_size - 36, max_size - 48, max_size - 60,
             max_size - 72, max_size - 86, 58, 50]
    chosen = None
    for size in sizes:
        f = font("bricolage", 800, size, 88)
        lines = wrap_tokens(d, toks, f, max_w, size * 0.06)
        lh = int(size * 1.03)
        if len(lines) * lh <= (bottom - top) and all(lw <= max_w + 2 for _, lw in lines):
            chosen = (size, f, lines, lh)
            break
    if chosen is None:
        size = 50
        f = font("bricolage", 800, size, 88)
        lines = wrap_tokens(d, toks, f, max_w, size * 0.06)
        chosen = (size, f, lines, int(size * 1.03))
    size, f, lines, lh = chosen
    total_h = len(lines) * lh
    y0 = top + ((bottom - top) - total_h) // 2
    space = d.textlength(" ", font=f) + size * 0.07
    wi = 0
    for li, (line, lw) in enumerate(lines):
        x = (W - lw) / 2
        base_y = y0 + li * lh + int(size * 0.82)
        for word, hl, ww in line:
            start = 0.10 + wi * 0.045
            p = ease_out(seg(t, start, start + 0.34))
            dy = (1 - p) * size * 0.62
            a = int(255 * clamp(p * 1.25))
            if p > 0.001:
                if hl:
                    pad = int(size * 0.04)
                    bx0, bx1 = x - pad, x + ww + pad
                    by0, by1 = base_y + dy - int(size * 0.80), base_y + dy + int(size * 0.18)
                    d.rounded_rectangle([bx0, by0, bx1, by1], radius=int(size * 0.11),
                                        fill=hx(style["hl_bg"]) + (a,))
                    d.text((x, base_y + dy), word, font=f, fill=hx(style["hl_fg"]) + (a,), anchor="ls")
                else:
                    d.text((x, base_y + dy), word, font=f, fill=hx(fg) + (a,), anchor="ls")
            x += ww + space
            wi += 1

    # optional subline sits directly under the headline block
    if note_lines:
        p = ease_out(seg(t, 0.55, 0.85))
        ny = y0 + total_h + 36 + (1 - p) * 14
        for i, line in enumerate(note_lines):
            d.text((W / 2, ny + i * 48), line, font=nf, fill=hx(sub) + (int(255 * p),), anchor="ma")
    return ov


# ---------------------------------------------------------------- layout: formula / steps


def layout_formula(t, dur, style, data, voice):
    d = ImageDraw.Draw(ov := Image.new("RGBA", (W, H), (0, 0, 0, 0)))
    fg, sub, accent, card, card_fg, card_sub = (style[k] for k in
                                                ("fg", "sub", "accent", "card", "card_fg", "card_sub"))
    title = data.get("title", "")
    y = 360
    if title:
        tf = font("bricolage", 800, 72, 92)
        for line in wrap_plain(d, title, tf, 900)[:2]:
            d.text((84, y), line, font=tf, fill=fg, anchor="la")
            y += 80
        y += 24
    items = data["items"]
    n = len(items)
    avail = 1230 - y
    gap = 22
    ch = min(210, (avail - gap * (n - 1)) // n)
    card_font = font("bricolage", 700, 46 if n <= 3 else 40, 90)
    for i, item in enumerate(items):
        p = ease_out(seg(t, 0.30 + i * max(0.32, (dur * 0.55) / n), 0.30 + i * max(0.32, (dur * 0.55) / n) + 0.42))
        if p <= 0:
            continue
        cy = y + i * (ch + gap)
        dx = (1 - p) * 90
        a = int(255 * clamp(p * 1.18))
        bx0, bx1 = 84 + dx, W - 84 + dx
        rr(d, (bx0, cy, bx1, cy + ch), 32, fill=hx(card) + (a,))
        # number chip
        num = item.get("n", f"{i + 1:02d}")
        nf = font("bricolage", 800, 40, 88)
        rr(d, (bx0 + 26, cy + 26, bx0 + 98, cy + 98), 22, fill=hx(accent) + (a,))
        d.text((bx0 + 62, cy + 62), num, font=nf, fill=hx(style["accent_fg"]) + (a,), anchor="mm")
        if item.get("label"):
            d.text((bx0 + 122, cy + 36), item["label"].upper(), font=font("mono", 700, 23),
                   fill=hx(card_sub) + (a,), anchor="la")
        lines = wrap_plain(d, item.get("line", ""), card_font, int(bx1 - bx0 - 150))
        ty = cy + (82 if item.get("label") else (ch - len(lines) * 54) // 2)
        for li, line in enumerate(lines[:2]):
            d.text((bx0 + 122, ty + li * 54), line, font=card_font, fill=hx(card_fg) + (a,), anchor="la")
    return ov


# ---------------------------------------------------------------- layout: checklist


def layout_list(t, dur, style, data, voice):
    d = ImageDraw.Draw(ov := Image.new("RGBA", (W, H), (0, 0, 0, 0)))
    fg, sub, accent = style["fg"], style["sub"], style["accent"]
    y = 380
    title = data.get("title", "")
    if title:
        tf = font("bricolage", 800, 78, 90)
        for line in wrap_plain(d, title, tf, 900)[:2]:
            d.text((84, y), line, font=tf, fill=fg, anchor="la")
            y += 86
        y += 34
    items = data["items"]
    n = len(items)
    ch = min(190, (1200 - y) // n - 22)
    row_font = font("bricolage", 700, 52 if n <= 4 else 44, 90)
    step = min(0.9, (dur * 0.62) / max(n, 1))
    for i, item in enumerate(items):
        start = 0.25 + i * step
        p = ease_out(seg(t, start, start + 0.36))
        if p <= 0:
            continue
        cy = y + i * (ch + 22)
        dx = (1 - p) * 70
        a = int(255 * clamp(p * 1.15))
        # row card
        rr(d, (84 + dx, cy, W - 84 + dx, cy + ch), 28, fill=hx(style["chip"]) + (int(a * 0.92),))
        # check box
        bx, by = 118 + dx, cy + ch / 2 - 29
        rr(d, (bx, by, bx + 58, by + 58), 16, outline=hx(accent) + (a,), width=5)
        # tick halfway after row appears
        tp = ease_out(seg(t, start + 0.30, start + 0.55))
        if tp > 0:
            pts = [(bx + 14, by + 31), (bx + 26, by + 43), (bx + 46, by + 17)]
            d.line(pts[:2], fill=hx(accent) + (int(255 * tp),), width=7, joint="curve")
            if tp > 0.45:
                d.line(pts[1:], fill=hx(accent) + (int(255 * tp),), width=7, joint="curve")
        txt = item if isinstance(item, str) else item.get("text", "")
        f2 = row_font
        lines = wrap_plain(d, txt, f2, int(W - 84 - (bx + 58) - 44))
        ty = cy + (ch - len(lines) * 58) // 2 - 4
        for li, line in enumerate(lines[:2]):
            d.text((bx + 86, ty + li * 58), line, font=f2, fill=hx(style["chip_fg"]) + (a,), anchor="la")
    return ov


# ---------------------------------------------------------------- layout: strike / mock post


def layout_strike(t, dur, style, data, voice):
    d = ImageDraw.Draw(ov := Image.new("RGBA", (W, H), (0, 0, 0, 0)))
    fg, sub, accent, card, card_fg, card_sub = (style[k] for k in
                                                ("fg", "sub", "accent", "card", "card_fg", "card_sub"))
    # mock video comment / intro card
    cx0, cy0, cx1, cy1 = 84, 390, W - 84, 1010
    p = ease_out(seg(t, 0.05, 0.4))
    dy = (1 - p) * 60
    rr(d, (cx0, cy0 + dy, cx1, cy1 + dy), 38, fill=hx(card) + (255,))
    # window dots
    for k, col in enumerate(["#FF5A36", "#FFC53D", "#3BC46A"]):
        d.ellipse([cx0 + 34 + k * 34, cy0 + 32 + dy, cx0 + 52 + k * 34, cy0 + 50 + dy], fill=hx(col))
    d.text((cx1 - 36, cy0 + 42 + dy), "FIRST 5 SECONDS", font=font("mono", 700, 23), fill=hx(card_sub), anchor="rm")
    d.line([cx0 + 30, cy0 + 82 + dy, cx1 - 30, cy0 + 82 + dy], fill=(0, 0, 0, 22), width=2)
    # label
    d.text((cx0 + 44, cy0 + 122 + dy), data.get("label", "YOUR INTRO"), font=font("mono", 700, 24),
           fill=hx(card_sub), anchor="la")
    # quoted text
    qf = font("bricolage", 800, 72, 90)
    lines = wrap_plain(d, data.get("quote", ""), qf, cx1 - cx0 - 88)
    qy = cy0 + 206 + dy
    for line in lines[:4]:
        d.text((cx0 + 44, qy), line, font=qf, fill=hx(card_fg), anchor="la")
        qy += 84
    # animated strike-through across each line
    sp = ease_in_out(seg(t, 0.95, 1.40))
    if sp > 0:
        qy2 = cy0 + 206 + dy + 40
        for li, line in enumerate(lines[:4]):
            lw = d.textlength(line, font=qf)
            sy = qy2 + li * 84
            d.line([(cx0 + 40, sy), (cx0 + 40 + (lw + 10) * sp, sy)], fill=hx("#E5322D"), width=11)
            # double slash for editorial feel
            d.line([(cx0 + 44, sy + 16), (cx0 + 44 + (lw + 10) * sp, sy + 16)], fill=hx("#E5322D"), width=4)
    # stamp
    st = ease_out_back(seg(t, 1.35, 1.72))
    if st > 0:
        stamp = data.get("stamp", "CUT IT")
        sf = font("bricolage", 800, 96, 82)
        sw = d.textlength(stamp, font=sf)
        scx, scy = W - 230, 1085
        stamp_img = Image.new("RGBA", (int(sw + 110), 190), (0, 0, 0, 0))
        sd = ImageDraw.Draw(stamp_img)
        rr(sd, (0, 0, sw + 110, 190), 24, outline=hx(accent) + (255,), width=10)
        sd.text(((sw + 110) / 2, 92), stamp, font=sf, fill=hx(accent) + (255,), anchor="mm")
        stamp_img = stamp_img.rotate(-9, expand=True, resample=Image.BICUBIC)
        sz = (int(stamp_img.width * st), int(stamp_img.height * st))
        if sz[0] > 0 and sz[1] > 0:
            stamp_img = stamp_img.resize(sz, Image.LANCZOS)
            ov.alpha_composite(stamp_img, (int(scx - stamp_img.width / 2), int(scy - stamp_img.height / 2)))
    # bottom note
    note = data.get("note")
    if note:
        np_ = ease_out(seg(t, 1.55, 1.9))
        nf = font("bricolage", 700, 54, 90)
        nf = font("bricolage", 700, 50, 90)
        for i, line in enumerate(wrap_plain(d, note, nf, 900)[:1]):
            d.text((W / 2, 1214 + (1 - np_) * 16 + i * 56), line, font=nf, fill=hx(fg) + (int(255 * np_),), anchor="ma")
    return ov


# ---------------------------------------------------------------- layout: inbox mock


def layout_inbox(t, dur, style, data, voice):
    d = ImageDraw.Draw(ov := Image.new("RGBA", (W, H), (0, 0, 0, 0)))
    fg, sub, accent, card, card_fg, card_sub = (style[k] for k in
                                                ("fg", "sub", "accent", "card", "card_fg", "card_sub"))
    p = ease_out(seg(t, 0.05, 0.4))
    dy = (1 - p) * 70
    cx0, cy0, cx1, cy1 = 84, 400, W - 84, 1110
    rr(d, (cx0, cy0 + dy, cx1, cy1 + dy), 38, fill=hx(card) + (255,))
    # header
    rr(d, (cx0, cy0 + dy, cx1, cy0 + 104 + dy), 38, fill=hx(style["chip"]) + (255,))
    d.rectangle([cx0, cy0 + 70 + dy, cx1, cy0 + 104 + dy], fill=hx(style["chip"]) + (255,))
    d.text((cx0 + 34, cy0 + 52 + dy), "NEW EMAIL", font=font("mono", 700, 24), fill=hx(style["chip_fg"]), anchor="lm")
    d.text((cx1 - 34, cy0 + 52 + dy), "DRAFT", font=font("mono", 700, 24), fill=hx(accent), anchor="rm")
    # fields
    ff = font("mono", 600, 24)
    yv = cy0 + 142 + dy
    for label, value in [("TO", data.get("to", "brands@company.com")), ("SUBJECT", data.get("subject", "Sponsorship?"))]:
        d.text((cx0 + 40, yv), label, font=ff, fill=hx(card_sub), anchor="la")
        d.text((cx0 + 186, yv), value, font=font("inter", 650, 29, opsz=20), fill=hx(card_fg), anchor="la")
        yv += 62
    d.line([cx0 + 34, yv - 8, cx1 - 34, yv - 8], fill=(0, 0, 0, 24), width=2)
    # body lines
    bf = font("inter", 560, 36, opsz=22)
    by = yv + 30
    for i, line in enumerate(data.get("lines", [])[:6]):
        lines = wrap_plain(d, line, bf, cx1 - cx0 - 80)
        for ln in lines[:2]:
            d.text((cx0 + 40, by), ln, font=bf, fill=hx(card_fg), anchor="la")
            by += 50
        by += 12
    # reply badge popping in
    rp = ease_out_back(seg(t, max(0.9, dur * 0.45), max(0.9, dur * 0.45) + 0.45))
    if rp > 0:
        label = data.get("reply", "No reply.")
        rf = font("bricolage", 800, 76, 84)
        tw = d.textlength(label, font=rf)
        bw, bh = tw + 90, 140
        cx, cy = W / 2, 1220
        w2, h2 = bw * rp, bh * rp
        if w2 > 10 and h2 > 10:
            rr(d, (cx - w2 / 2, cy - h2 / 2, cx + w2 / 2, cy + h2 / 2), 34, fill=hx("#E5322D") + (255,))
            if rp > 0.75:
                d.text((cx, cy - 3), label, font=rf, fill=hx("#FFF8EE") + (255,), anchor="mm")
    note = data.get("note")
    if note:
        np_ = ease_out(seg(t, dur * 0.62, dur * 0.62 + 0.4))
        nf = font("bricolage", 700, 52, 90)
        for i, line in enumerate(wrap_plain(d, note, nf, 900)[:2]):
            d.text((W / 2, 1320 + (1 - np_) * 18 + i * 60), line, font=nf, fill=hx(fg) + (int(255 * np_),), anchor="ma")
    return ov


# ---------------------------------------------------------------- layout: flow (1 long -> 8 shorts)


def layout_flow(t, dur, style, data, voice):
    d = ImageDraw.Draw(ov := Image.new("RGBA", (W, H), (0, 0, 0, 0)))
    fg, sub, accent, card, card_fg, card_sub = (style[k] for k in
                                                ("fg", "sub", "accent", "card", "card_fg", "card_sub"))
    p = ease_out(seg(t, 0.05, 0.4))
    # one big video card
    rr(d, (300, 360, 780, 640), 34, fill=hx(card) + (int(255 * p),))
    # play button
    cx, cy = 540, 480
    d.ellipse([cx - 56, cy - 56, cx + 56, cy + 56], fill=hx(accent) + (int(255 * p),))
    d.polygon([(cx - 16, cy - 26), (cx - 16, cy + 26), (cx + 30, cy)], fill=hx(style["accent_fg"]) + (int(255 * p),))
    d.text((540, 588), data.get("top", "1 LONG VIDEO"), font=font("mono", 700, 27), fill=hx(card_sub) + (int(255 * p),), anchor="mm")
    # arrow down
    ap = ease_out(seg(t, 0.45, 0.75))
    if ap > 0:
        ay1 = 660
        ay2 = 660 + int(56 * ap)
        d.line([(540, ay1), (540, ay2)], fill=hx(fg) + (255,), width=8)
        d.line([(516, ay2 - 16), (540, ay2 + 8), (564, ay2 - 16)], fill=hx(fg) + (255,), width=8, joint="curve")
    # 8 mini shorts grid
    labels = data.get("labels") or [f"{i + 1:02d}" for i in range(8)]
    cols, rows = 4, 2
    gw, gh, gx, gy = 214, 220, 16, 18
    start_x = (W - (cols * gw + (cols - 1) * gx)) // 2
    start_y = 746
    hp = data.get("headline", "8 SHORTS")
    d.text((W / 2, 678), hp, font=font("bricolage", 800, 42, 86), fill=fg, anchor="mm")
    for i in range(8):
        st = 0.62 + i * 0.09
        pp = ease_out_back(seg(t, st, st + 0.34))
        if pp <= 0:
            continue
        col, row = i % cols, i // cols
        x0 = start_x + col * (gw + gx)
        y0 = start_y + row * (gh + gy)
        sc = 0.86 + 0.14 * pp
        cw, chh = gw * sc, gh * sc
        cx0 = x0 + (gw - cw) / 2
        cy0 = y0 + (gh - chh) / 2
        a = int(255 * clamp(pp * 1.2))
        col_bg = [card, accent, card, accent][i % 4]
        col_fg = [card_fg, style["accent_fg"], card_fg, style["accent_fg"]][i % 4]
        rr(d, (cx0, cy0, cx0 + cw, cy0 + chh), 24, fill=hx(col_bg) + (a,))
        # mini play + number
        d.polygon([(cx0 + cw * 0.42, cy0 + chh * 0.36), (cx0 + cw * 0.42, cy0 + chh * 0.62),
                   (cx0 + cw * 0.62, cy0 + chh * 0.49)], fill=hx(col_fg) + (a,))
        d.text((cx0 + 18, cy0 + 16), labels[i], font=font("mono", 700, 22), fill=hx(col_fg) + (a,), anchor="la")
        if pp > 0.85:
            # caption bars inside card
            d.rounded_rectangle([cx0 + 20, cy0 + chh - 50, cx0 + cw * 0.72, cy0 + chh - 38], radius=6, fill=hx(col_fg) + (140,))
            d.rounded_rectangle([cx0 + 20, cy0 + chh - 32, cx0 + cw * 0.48, cy0 + chh - 20], radius=6, fill=hx(col_fg) + (90,))
    note = data.get("note")
    if note:
        np_ = ease_out(seg(t, dur * 0.55, dur * 0.55 + 0.4))
        d.text((W / 2, 1228), note, font=font("bricolage", 700, 42, 90), fill=hx(fg) + (int(255 * np_),), anchor="ma")
    return ov


# ---------------------------------------------------------------- layout: flow (promise -> payoff)


def layout_timeline(t, dur, style, data, voice):
    d = ImageDraw.Draw(ov := Image.new("RGBA", (W, H), (0, 0, 0, 0)))
    fg, sub, accent, card, card_fg = (style[k] for k in ("fg", "sub", "accent", "card", "card_fg"))
    # title
    tf = font("bricolage", 800, 84, 90)
    y = 420
    for line in wrap_plain(d, data.get("title", "Promise → payoff"), tf, 900)[:2]:
        d.text((84, y), line, font=tf, fill=fg, anchor="la")
        y += 92
    # timeline bar
    x0, x1, by = 110, W - 110, 790
    p1 = ease_out(seg(t, 0.2, 0.55))
    d.line([x0, by, x0 + (x1 - x0) * p1, by], fill=fg, width=10)
    pts = data.get("points", [("0s", "PROMISE"), ("3s", "HOOK"), ("10s", "PAYOFF")])
    for i, (mark, label) in enumerate(pts):
        st = 0.25 + i * 0.30
        pp = ease_out_back(seg(t, st, st + 0.38))
        if pp <= 0:
            continue
        x = x0 + (x1 - x0) * (i / (len(pts) - 1))
        r = 34 * pp
        d.ellipse([x - r, by - r, x + r, by + r], fill=hx(accent) if i == len(pts) - 1 else hx(fg))
        d.text((x, by - 86), mark, font=font("mono", 700, 30), fill=fg, anchor="mm")
        lf = font("bricolage", 800, 54, 88)
        d.text((x, by + 100 + (1 - pp) * 18), label, font=lf, fill=fg, anchor="mm")
    note = data.get("note")
    if note:
        np_ = ease_out(seg(t, 0.9, 1.25))
        nf = font("inter", 620, 40, opsz=22)
        for i, line in enumerate(wrap_plain(d, note, nf, 840)[:2]):
            d.text((W / 2, 1080 + (1 - np_) * 18 + i * 52), line, font=nf, fill=hx(sub) + (int(255 * np_),), anchor="ma")
    # bottom callout card
    if data.get("callout"):
        cp = ease_out(seg(t, dur * 0.5, dur * 0.5 + 0.4))
        rr(d, (160, 1128, W - 160, 1250), 30, fill=hx(card) + (int(255 * cp),))
        d.text((W / 2, 1188), data["callout"], font=font("bricolage", 700, 46, 90), fill=hx(card_fg) + (int(255 * cp),), anchor="mm")
    return ov


# ---------------------------------------------------------------- layout: end card


def draw_cta_bg(ov, t, style):
    d = ImageDraw.Draw(ov)
    accent = hx(style["accent"])
    # abstract arcs
    d.arc([-260, 140, 520, 920], 300, 120, fill=accent + (90,), width=34)
    d.arc([W - 440, 980, W + 240, 1760], 120, 300, fill=accent + (60,), width=34)
    for (x, y, r, col) in [(150, 1240, 26, accent), (W - 160, 420, 18, hx(style["fg"])), (W - 220, 520, 10, accent)]:
        d.ellipse([x - r, y - r, x + r, y + r], fill=col + (200,))


def layout_cta(t, dur, style, data, voice):
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw_cta_bg(ov, t, style)
    d = ImageDraw.Draw(ov)
    fg, sub, accent = style["fg"], style["sub"], style["accent"]
    # brand lockup
    p = ease_out(seg(t, 0.05, 0.4))
    d.text((W / 2, 560 + (1 - p) * 30), "SHORTLOOP STUDIO", font=font("mono", 700, 32), fill=fg, anchor="mm")
    draw_logo(d, W / 2 - 54, 380, 108, fg, accent, style["bg"])
    # headline
    hf = font("bricolage", 800, 108, 88)
    y = 720
    for line in wrap_plain(d, data.get("title", "Your next long video → a week of Shorts."), hf, 890)[:4]:
        d.text((84, y), line, font=hf, fill=fg, anchor="la")
        y += 112
    # offer pill
    op = ease_out(seg(t, 0.55, 0.9))
    if op > 0:
        offer = data.get("offer", "First 2 Shorts are free.")
        of = font("bricolage", 800, 62, 86)
        tw = d.textlength(offer, font=of)
        bx0, bx1 = (W - min(tw + 96, 916)) / 2, (W + min(tw + 96, 916)) / 2
        by0 = 1200
        rr(d, (bx0, by0, bx1, by0 + 128), 34, fill=hx(accent) + (int(255 * op),))
        d.text((W / 2, by0 + 62), offer, font=of, fill=hx(style["accent_fg"]) + (int(255 * op),), anchor="mm")
    # contact
    cf = font("inter", 650, 34, opsz=22)
    c1 = data.get("url", "gautamkr0104.github.io/shortloop-studio")
    c2 = data.get("contact", "0104.gautam@gmail.com  ·  @gautam_kumar_0104")
    d.text((W / 2, 1370), c1, font=cf, fill=fg, anchor="mm")
    d.text((W / 2, 1420), c2, font=font("inter", 500, 28, opsz=20), fill=sub, anchor="mm")
    return ov


LAYOUTS = {
    "big": layout_big, "formula": layout_formula, "list": layout_list, "strike": layout_strike,
    "inbox": layout_inbox, "flow": layout_flow, "timeline": layout_timeline, "cta": layout_cta,
}


# ---------------------------------------------------------------- captions


def chunk_text(text: str, max_chars: int = 27):
    chunks, cur = [], ""
    for w in text.split():
        if cur and len(cur) + 1 + len(w) > max_chars:
            chunks.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        chunks.append(cur)
    return chunks


def draw_captions(d, t, voice_len, style, voice):
    if not voice:
        return
    chunks = chunk_text(voice)
    if not chunks:
        return
    total = sum(len(c) for c in chunks)
    acc = 0.0
    active = chunks[-1]
    start = 0.0
    found = False
    for c in chunks:
        d0 = acc / total * voice_len + 0.04
        d1 = (acc + len(c)) / total * voice_len + 0.04
        if d0 <= t < d1 or (c is chunks[-1] and t >= d0):
            active, start = c, d0
            found = True
            break
        acc += len(c)
    if not found:
        return
    # caption styling
    cf = font("bricolage", 700, 48, 92)
    lines = wrap_plain(d, active, cf, 780)[:2]
    lh = 56
    box_w = min(880, max(int(d.textlength(ln, font=cf)) for ln in lines) + 76)
    box_h = len(lines) * lh + 48
    p = ease_out(seg(t, start, start + 0.16))
    dy = (1 - p) * 16
    x0 = (W - box_w) / 2
    y0 = 1290 - (box_h - (len(lines) * lh + 48)) / 2 + dy
    d.rounded_rectangle([x0, y0, x0 + box_w, y0 + box_h], radius=30, fill=hx(style["fg"]) + (242,))
    for i, line in enumerate(lines):
        d.text((W / 2, y0 + 24 + i * lh + lh / 2 - 2), line, font=cf, fill=hx(style["bg"]), anchor="mm")


# ---------------------------------------------------------------- audio


async def _tts(text, voice, rate, out_mp3: Path):
    import edge_tts
    last = None
    for _ in range(3):
        try:
            c = edge_tts.Communicate(text, voice, rate=rate)
            await c.save(str(out_mp3))
            if out_mp3.stat().st_size > 1000:
                return
        except Exception as e:  # noqa
            last = e
            await asyncio.sleep(1.0)
    raise RuntimeError(f"edge-tts failed: {last}")


def ffprobe_duration(path) -> float:
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
        "default=nw=1:nk=1", str(path)], text=True)
    return float(out.strip())


def decode_audio(path, sr=SR) -> np.ndarray:
    raw = subprocess.check_output([
        "ffmpeg", "-v", "error", "-i", str(path), "-ac", "2", "-ar", str(sr), "-f", "f32le", "-"])
    return np.frombuffer(raw, dtype=np.float32).reshape(-1, 2)


def synth_music(total_dur: float, bpm: float = 100.0, key: str = "uplift") -> np.ndarray:
    """Warm lofi-pop bed: soft pads, sub bass, kick, hat, airy snare."""
    n = int((total_dur + 0.5) * SR)
    beat = 60.0 / bpm
    bar = beat * 4
    t = np.arange(n, dtype=np.float32) / SR
    out = np.zeros((n, 2), dtype=np.float32)

    def note_hz(m):
        return 440.0 * 2 ** ((m - 69) / 12)

    if key == "uplift":
        prog = [[60, 64, 67, 71], [57, 60, 64, 67], [53, 57, 60, 64], [55, 59, 62, 64]]
    else:
        prog = [[57, 60, 64, 67], [53, 57, 60, 64], [60, 64, 67, 71], [55, 59, 62, 64]]
    roots = {prog[0][0] - 12: 48}
    bars = int(math.ceil(n / SR / bar)) + 1
    # pads
    for b in range(bars):
        chord = prog[b % len(prog)]
        t0 = b * bar
        if t0 >= n / SR:
            break
        i0 = int(t0 * SR)
        seg_n = min(int(bar * SR), n - i0)
        if seg_n <= 0:
            continue
        tl = np.arange(seg_n, dtype=np.float32) / SR
        env = np.minimum(tl / 0.7, 1.0) * np.minimum((bar - tl) / 0.5, 1.0)
        env = np.clip(env, 0, 1) ** 1.4
        pad = np.zeros(seg_n, dtype=np.float32)
        for m in chord:
            hz = note_hz(m)
            pad += 0.20 * np.sin(2 * np.pi * hz * tl) + 0.08 * np.sin(2 * np.pi * hz * 2 * tl + 0.3) * np.exp(-tl * 2)
        pad += 0.10 * np.sin(2 * np.pi * note_hz(chord[0] - 24) * tl)
        pan = 0.25 if b % 2 == 0 else -0.25
        out[i0:i0 + seg_n, 0] += pad * env * (0.8 - pan * 0.3)
        out[i0:i0 + seg_n, 1] += pad * env * (0.8 + pan * 0.3)

    def add(sig, start_s, gain=1.0, pan=0.0):
        i0 = int(start_s * SR)
        i1 = min(n, i0 + len(sig))
        if i1 <= i0:
            return
        s = sig[: i1 - i0] * gain
        out[i0:i1, 0] += s * (1 - max(pan, 0) * 0.7)
        out[i0:i1, 1] += s * (1 + min(pan, 0) * 0.7)

    # kick: 4 on floor soft
    for b in range(int(total_dur / beat) + 1):
        st = b * beat
        ln = int(0.22 * SR)
        tl = np.arange(ln, dtype=np.float32) / SR
        f = 132 * np.exp(-tl * 26) + 44
        sig = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-tl * 15)
        add(sig, st, 0.36)
        # hat on 8ths
        for half in (0.5,):
            hl = int(0.045 * SR)
            no = np.random.default_rng(int(st * 1000) + 3).normal(0, 1, hl).astype(np.float32)
            no = np.diff(no, prepend=0)  # crude highpass
            no *= np.exp(-np.arange(hl) / SR * 90)
            add(no, st + beat * half, 0.09, pan=0.2)
        # snare-ish on 2 & 4
        if b % 2 == 1:
            sl = int(0.10 * SR)
            no = np.random.default_rng(int(st * 977) + 5).normal(0, 1, sl).astype(np.float32)
            no = np.convolve(no, np.ones(6, dtype=np.float32) / 6, mode="same")
            no *= np.exp(-np.arange(sl) / SR * 38)
            add(no, st, 0.16, pan=-0.1)

    # gentle master fade
    fade = int(0.25 * SR)
    out[:fade] *= np.linspace(0, 1, fade, dtype=np.float32)[:, None]
    out[-fade:] *= np.linspace(1, 0, fade, dtype=np.float32)[:, None]
    return out


def make_whoosh(dur: float = 0.38) -> np.ndarray:
    n = int(dur * SR)
    rng = np.random.default_rng(41)
    no = rng.normal(0, 1, n).astype(np.float32)
    # moving bandpass: blend two smoothed signals
    k1 = np.convolve(no, np.ones(24, dtype=np.float32) / 24, mode="same")
    k2 = no - k1
    t = np.linspace(0, 1, n, dtype=np.float32)
    env = np.clip(np.sin(np.pi * t), 0, 1) ** 1.6
    sig = (k1 * (1 - t) + k2 * t * 0.8) * env
    return sig.astype(np.float32)


def build_audio(voice_lines, voice: str, rate: str, tmp: Path, total_visual_gap: float):
    """Returns (wav path, scene durations, voice durations)."""
    scene_durs, voice_durs, voices = [], [], []
    for i, line in enumerate(voice_lines):
        mp3 = tmp / f"vo_{i:02d}.mp3"
        asyncio.run(_tts(line, voice, rate, mp3))
        wav = decode_audio(mp3)
        vd = len(wav) / SR
        voice_durs.append(vd)
        voices.append(wav)
        scene_durs.append(vd + total_visual_gap)
    total = sum(scene_durs)
    n = int((total + 0.2) * SR)
    mix = np.zeros((n, 2), dtype=np.float32)
    start = 0
    for i, (wav, vd) in enumerate(zip(voices, voice_durs)):
        i0 = int(start * SR)
        i1 = min(n, i0 + len(wav))
        mix[i0:i1] += wav[: i1 - i0] * 1.15
        start += scene_durs[i]
    music = synth_music(total)
    # duck music slightly under voice by measuring envelope; simple -14dB overall
    m = min(len(music), n)
    mix[:m] += music[:m] * 0.22
    # whooshes at scene boundaries
    wh = make_whoosh(0.38)
    pos = 0.0
    for i, sd in enumerate(scene_durs):
        if i > 0:
            i0 = max(0, int((pos - 0.16) * SR))
            i1 = min(n, i0 + len(wh))
            if i1 > i0:
                mix[i0:i1, 0] += wh[: i1 - i0] * 0.22
                mix[i0:i1, 1] += wh[: i1 - i0] * 0.18
        pos += sd
    # soft peak limiter
    peak = float(np.max(np.abs(mix))) or 1.0
    if peak > 0.98:
        mix *= 0.98 / peak
    wav_path = tmp / "mix.wav"
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes((np.clip(mix, -1, 1) * 32767).astype("<i2").tobytes())
    return wav_path, scene_durs, voice_durs


# ---------------------------------------------------------------- render


_WORKER = None


def _init_worker(payload):
    global _WORKER
    _WORKER = payload


def _render_one(fi):
    w = _WORKER
    t = fi / FPS
    img = render_frame(t, w["scenes"], w["scene_durs"], w["voice_durs"], w["total_dur"], w["bgs"])
    img.save(Path(w["od"]) / f"f_{fi:05d}.jpg", quality=92, subsampling=1)


def render(script_path: Path, out_mp4: Path, poster: Path | None = None, preview_times=None, scale=1):
    script = json.loads(script_path.read_text(encoding="utf-8"))
    scenes = script["scenes"]
    voice = script.get("voice", "en-IN-PrabhatNeural")
    rate = script.get("rate", "+12%")
    gap = float(script.get("gap", 0.46))
    total_scenes = len(scenes)
    tmp = Path(tempfile.mkdtemp(prefix="shortloop_"))
    (tmp / "frames").mkdir(exist_ok=True)
    wav_path, scene_durs, voice_durs = build_audio([s["voice"] for s in scenes], voice, rate, tmp, gap)
    total_dur = sum(scene_durs)
    print(f"[{script_path.name}] scenes={total_scenes} total={total_dur:.2f}s voice={voice}")
    # backgrounds
    bgs = [make_bg(STYLES[s["style"]], i, s["style"]) for i, s in enumerate(scenes)]

    # previews only
    if preview_times is not None:
        outdir = out_mp4 if isinstance(out_mp4, Path) else Path(out_mp4)
        outdir.mkdir(parents=True, exist_ok=True)
        for pt in preview_times:
            img = render_frame(pt, scenes, scene_durs, voice_durs, total_dur, bgs)
            fp = outdir / f"preview_{pt:05.2f}.jpg"
            img.save(fp, quality=90)
            print("preview", fp)
        return

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    total_frames = int(round(total_dur * FPS))
    od = out_mp4.parent / (out_mp4.stem + "_frames")
    od.mkdir(exist_ok=True)
    # Render frames across CPU cores.
    import os
    from concurrent.futures import ProcessPoolExecutor, as_completed
    workers = max(1, min(4, (os.cpu_count() or 2)))
    _W = dict(scenes=scenes, scene_durs=scene_durs, voice_durs=voice_durs,
              total_dur=total_dur, od=str(od), bgs=bgs)
    done = 0
    if workers == 1:
        globals()["_WORKER"] = _W
        for fi in range(total_frames):
            _render_one(fi)
            done += 1
            if done % 90 == 0:
                print(f"  frames {done}/{total_frames}", flush=True)
    else:
        with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker, initargs=(_W,)) as ex:
            futs = [ex.submit(_render_one, fi) for fi in range(total_frames)]
            for fut in as_completed(futs):
                fut.result()
                done += 1
                if done % 120 == 0:
                    print(f"  frames {done}/{total_frames}", flush=True)
    cmd = [
        "ffmpeg", "-y", "-v", "error", "-framerate", str(FPS), "-i", str(od / "f_%05d.jpg"),
        "-i", str(wav_path), "-c:v", "libx264", "-preset", "medium", "-crf", "19",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-c:a", "aac", "-b:a", "192k",
        "-shortest", str(out_mp4)
    ]
    subprocess.run(cmd, check=True)
    print("wrote", out_mp4)
    # poster
    if poster:
        pt = script.get("poster_time")
        if pt is None:
            pt = sum(scene_durs[:min(1, len(scene_durs))]) + scene_durs[min(1, len(scene_durs) - 1)] * 0.72 if len(scene_durs) > 1 else scene_durs[0] * 0.72
        img = render_frame(min(pt, total_dur - 0.05), scenes, scene_durs, voice_durs, total_dur, bgs)
        img.save(poster, quality=92, subsampling=1)
        print("poster", poster)


def render_frame(t, scenes, scene_durs, voice_durs, total_dur, bgs):
    # find current scene
    acc = 0.0
    idx = len(scenes) - 1
    local = 0.0
    for i, sd in enumerate(scene_durs):
        if t < acc + sd or i == len(scenes) - 1:
            idx = i
            local = t - acc
            break
        acc += sd
    scene = scenes[idx]
    style = STYLES[scene["style"]]
    base = bgs[idx].copy()
    t_local = min(local, scene_durs[idx])
    if scene["layout"] == "cta":
        ov = layout_cta(t_local, scene_durs[idx], style, scene, scene["voice"])
    else:
        ov = LAYOUTS[scene["layout"]](t_local, scene_durs[idx], style, scene, scene["voice"])
        d = ImageDraw.Draw(ov)
        draw_captions(d, t_local, voice_durs[idx], style, scene["voice"])
        draw_chrome(d, t_local, scene_durs[idx], idx, len(scenes), style, idx, scene.get("kicker", "SHORTLOOP"),
                    total_dur, t)
    img = Image.alpha_composite(base, ov).convert("RGB")
    return img


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("script")
    ap.add_argument("out")
    ap.add_argument("--poster", default=None)
    ap.add_argument("--preview-times", default=None)
    a = ap.parse_args()
    if a.preview_times:
        pts = [float(x) for x in a.preview_times.split(",")]
        render(Path(a.script), Path(a.out), preview_times=pts)
    else:
        render(Path(a.script), Path(a.out), Path(a.poster) if a.poster else None)


if __name__ == "__main__":
    main()
