#!/usr/bin/env python3
"""Motion graphics video maker. Storyboard JSON in, MP4 with music and sound effects out.

  python make_video.py doctor                     what works on this computer
  python make_video.py check  story.json          find mistakes, print scene times
  python make_video.py sheet  story.json          one PNG with a frame from every scene
  python make_video.py render story.json -o video.mp4   (run again to continue if it stops)

studio.py holds the white 3D-camera look, audio.py the music and sound.

Needs Python 3.9+, numpy and Pillow, plus one video writer (ffmpeg, imageio-ffmpeg, PyAV or OpenCV).
"""
import argparse
import base64
import contextlib
import hashlib
import io
import json
import math
import multiprocessing as mp
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
warnings.filterwarnings("ignore", category=DeprecationWarning)

try:
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
except ImportError as err:
    print("MISSING: %s. Try: pip install numpy pillow imageio-ffmpeg" % err.name)
    print("If there is no internet, ask the user to turn on 'Network access for remote computer' in Gemini's task settings.")
    sys.exit(3)


def _safe_round(self, xy, radius=0, *a, _draw=ImageDraw.ImageDraw.rounded_rectangle, **k):
    """Some Pillow versions crash when the corners meet exactly, so keep the radius a little smaller."""
    x0, y0, x1, y1 = [float(v) for v in xy]
    return _draw(self, (x0, y0, max(x0, x1), max(y0, y1)), max(0, min(int(radius), int((x1 - x0) / 2) - 1, int((y1 - y0) / 2) - 1)), *a, **k)


ImageDraw.ImageDraw.rounded_rectangle = _safe_round

import audio  # noqa: E402
import studio  # noqa: E402

FPS = 30
SIZES = {"9:16": (1080, 1920), "4:5": (1080, 1350), "1:1": (1080, 1080), "16:9": (1920, 1080)}
#          headline zone   body zone     caption centre  HUD y
ZONES = {"9:16": ((240, 620), (650, 1310), 1440, 150), "4:5": ((105, 370), (405, 1065), 1190, 48),
         "1:1": ((95, 300), (325, 865), 965, 42), "16:9": ((95, 275), (300, 870), 965, 42)}
THEMES = {
    "lime": dict(bg="#070A04", glow="#34440F", accent="#CFF050", ink="#F4F6EE", dim="#7D8470", card="#12160C", line="#2E3522"),
    "ocean": dict(bg="#040A14", glow="#0E3A66", accent="#4CC9FF", ink="#EFF6FC", dim="#72849A", card="#0B1523", line="#1F3148"),
    "violet": dict(bg="#0A0614", glow="#3D1F78", accent="#B794FF", ink="#F5F1FD", dim="#857A9C", card="#150E24", line="#30234C"),
    "sunset": dict(bg="#120704", glow="#6B2410", accent="#FF9A4D", ink="#FDF4EE", dim="#9A7F72", card="#20100A", line="#45261A"),
    "rose": dict(bg="#12050B", glow="#6A1740", accent="#FF7EB0", ink="#FDF0F5", dim="#99707F", card="#200C15", line="#471F31"),
    "paper": dict(bg="#F4F1EA", glow="#FFFFFF", accent="#FF5A2A", ink="#16140F", dim="#8D877A", card="#FFFFFF", line="#DAD4C6"),
}
THEMES["paper"]["light"] = True
THEMES.update(studio.THEMES)
BAD = "#EF5350"
TYPES = ("hook", "kinetic", "list", "step", "prompt", "counter", "compare", "bars", "phone", "flow", "image", "cta",
         "text", "prop", "notify")


# ------------------------------------------------------------------ small helpers
def rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def blend(a, b, p):
    a, b = (rgb(x) if isinstance(x, str) else x for x in (a, b))
    return tuple(int(x + (y - x) * p) for x, y in zip(a, b))


def on_color(c):
    r, g, b = rgb(c)
    return "#0B0D08" if 0.299 * r + 0.587 * g + 0.114 * b > 130 else "#FFFFFF"


def clamp(x, a=0.0, b=1.0):
    return a if x < a else b if x > b else x


def out_cubic(p):
    return 1 - (1 - clamp(p)) ** 3


def out_back(p, s=1.5):
    p = clamp(p) - 1
    return p * p * ((s + 1) * p + s) + 1


def clusters(text):
    """Letters with their vowel signs kept together, so typing looks right in Malayalam too."""
    out = []
    for ch in text:
        if out and (unicodedata.category(ch)[0] == "M" or ch in "\u200c\u200d" or out[-1][-1] in "\u0d4d\u200d"):
            out[-1] += ch
        else:
            out.append(ch)
    return out


def clean(text):
    """Drop emoji (no emoji font here) and tidy spaces."""
    text = unicodedata.normalize("NFC", str(text))
    text = re.sub("[\U0001F000-\U0001FFFF\u2600-\u2712\u2716\u2718-\u27bf\ufe0f]", "", text)
    for a, b in zip("\u0d23\u0d28\u0d30\u0d32\u0d33\u0d15", "\u0d7a\u0d7b\u0d7c\u0d7d\u0d7e\u0d7f"):    # old-style chillu letters
        text = text.replace(a + "\u0d4d\u200d", b)
    return re.sub(r"\s+", " ", text).strip()


def plain(text):
    return clean(text).replace("{", "").replace("}", "")


def weight(word):
    """Rough speaking time of a word."""
    if word.isascii():
        w = 0
        for part in re.findall(r"[A-Za-z]+|\d", word):
            w += 1.6 if part.isdigit() else len(part) * 0.9 if part.isupper() and len(part) < 5 else max(1, len(re.findall(r"[aeiouy]+", part.lower())))
    else:
        w = sum(1 for c in clusters(word) if unicodedata.category(c[0])[0] == "L")
    return max(1.0, w)


def rest(word):
    """How strong the pause after a word is."""
    return 2 if word[-1:] in ".!?\u2026" else 1 if word[-1:] in ",;:" else 0


# ------------------------------------------------------------------ fonts and text
class Fonts:
    """Malayalam needs letter shaping. The shapes are precomputed in fonts.json (ml_shapes), so it
    looks right on any computer, without extra libraries."""
    _raw = _ml = None
    _SYL = re.compile("([\u0d15-\u0d39](?:\u0d4d[\u0d15-\u0d39])*)([\u0d3e-\u0d4c\u0d57]?\u0d4d?)|.", re.S)

    @classmethod
    def shape(cls, text):
        rules, table, out = cls._ml["rules"], cls._ml["map"], []
        for m in cls._SYL.finditer(text):
            if not m.group(1):
                out.append("" if m.group(0) in "\u200c\u200d" else table.get(m.group(0), "\u25cc" if "\u0d3e" <= m.group(0) <= "\u0d57" else m.group(0)))
                continue
            cons, v = m.group(1).split("\u0d4d"), m.group(2)
            while len(cons) > 1 and "\u0d4d".join(cons) not in table:    # letters that do not join: show the chandrakkala
                n = next(k for k in range(len(cons) - 1, 0, -1) if "\u0d4d".join(cons[:k]) in table)
                out.append(cls._join("\u0d4d".join(cons[:n]), "\u0d4d", rules, table))
                cons = cons[n:]
            out.append(cls._join("\u0d4d".join(cons), v, rules, table))
        return "".join(out)

    @staticmethod
    def _join(c, v, rules, table):
        if not v:
            return table[c]
        if c + v in table:
            return table[c + v]
        if v in rules:
            return rules[v][0] + table[c] + rules[v][1]
        return table[c] + "".join(rules.get(x, ["", ""])[1] for x in v)

    def __init__(self):
        if Fonts._raw is None:
            with open(os.path.join(HERE, "fonts.json"), encoding="utf-8") as f:
                data = json.load(f)
            data.pop("license", None)
            Fonts._ml = data.pop("ml_shapes")
            Fonts._raw = {k: base64.b64decode(v) for k, v in data.items()}
        self.cache = {}

    def get(self, kind, size):
        key = (kind, int(size))
        if key not in self.cache:
            self.cache[key] = ImageFont.truetype(io.BytesIO(Fonts._raw[kind]), int(size), layout_engine=ImageFont.Layout.BASIC)
        return self.cache[key]

    def runs(self, text, kind):
        """Split text into (string, font kind) runs: Malayalam letters use the Malayalam font."""
        ml = {"black": "ml_black"}.get(kind, "ml_bold")
        la = {"black": "sans_black", "bold": "sans_bold", "mono": "mono"}[kind]
        out = []
        for ch in text:
            if "\u0d00" <= ch <= "\u0d7f" or ch in "\u200c\u200d":
                k = ml
            else:
                k = la
            if out and out[-1][1] == k:
                out[-1][0] += ch
            else:
                out.append([ch, k])
        return [(self.shape(s) if k == ml else s, k) for s, k in out]

    def scale(self, k, size):                         # Malayalam letters are wide: draw them a bit smaller
        return size * 0.86 if k.startswith("ml") else size

    def width(self, text, kind, size):
        return sum(self.get(k, self.scale(k, size)).getlength(s) for s, k in self.runs(text, kind))

    def draw(self, d, x, base, text, kind, size, fill):
        for s, k in self.runs(text, kind):
            f = self.get(k, self.scale(k, size))
            d.text((x, base), s, font=f, fill=fill, anchor="ls")
            x += f.getlength(s)


# ------------------------------------------------------------------ engine: sprites on a frame
class Engine:
    def __init__(self, story, scale=1.0):
        self.story = story
        self.W0, self.H0 = SIZES[story["format"]]
        self.S = scale
        self.W, self.H = int(self.W0 * scale) // 2 * 2, int(self.H0 * scale) // 2 * 2
        self.head, self.body, self.cap_y, self.hud_y = ZONES[story["format"]]
        self.T = story["_theme"]
        self.F = Fonts()
        self.C = {}
        self.alpha, self.dx, self.cam, self.depth = 1.0, 0.0, None, 0
        self.u = min((self.W0 - 120) / 960.0, (self.body[1] - self.body[0]) / 660.0)
        self.bg = self._background()
        self.frame = None

    # --- cache
    def memo(self, key, make):
        if key not in self.C:
            if len(self.C) > (2500 if self.S <= 1 else 500):
                self.C.clear()
            self.C[key] = make()
        return self.C[key]

    # --- background
    def _background(self):
        W, H, T = self.W, self.H, self.T
        y, x = np.mgrid[0:H, 0:W].astype(np.float32)
        d = np.sqrt(((x - W / 2) / (0.75 * max(W, H * .6))) ** 2 + ((y - H * 0.02) / (0.55 * H)) ** 2)
        g = (np.clip(1 - d, 0, 1) ** 1.6)[..., None]
        bg, gl = np.array(rgb(T["bg"]), np.float32), np.array(rgb(T["glow"]), np.float32)
        a = bg + (gl - bg) * g
        step = max(8, int(72 * self.S))
        if T.get("studio"):                                           # fine dots, strongest in the middle
            r2 = ((x % step - step / 2) ** 2 + (y % step - step / 2) ** 2) ** .5
            dots = np.clip(2.1 * self.S + .5 - r2, 0, 1) * np.clip(1 - np.hypot((x - W / 2) / (.7 * W), (y - H * .45) / (.45 * H)), 0, 1)
            a = bg + (np.array(rgb(T["accent"]), np.float32) - bg) * (dots * .5)[..., None]
        else:
            grid = ((x.astype(int) % step == 0) | (y.astype(int) % step == 0))[..., None]
            a = np.where(grid, a + (np.array(rgb(T["ink"]), np.float32) - a) * 0.035, a)
        a += np.random.default_rng(1).normal(0, 0.8, (H, W, 1))        # dither, avoids banding
        return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8), "RGB")

    # --- put a sprite on the frame (device pixels, centre position)
    def put(self, img, cx, cy, scale=1.0, alpha=1.0, blur=0.0, rot=0.0, sx=1.0):
        alpha *= self.alpha
        if self.cam:
            cx, cy, k = studio.project(self, cx, cy)
            scale *= k
            reach = max(img.width, img.height) * scale
            if not (-reach < cx < self.W + reach and -reach < cy < self.H + reach):
                return
        if alpha <= 0.01 or scale <= 0.02:
            return
        if rot:
            img = img.rotate(rot, Image.BILINEAR, expand=True)
        if blur * self.S >= 1:
            b = max(1, int(blur * self.S / 2) * 2)
            src = img
            img = self.memo(("blur", id(src), b), lambda: (self._blur(src, b), src))[0]
        if abs(scale - 1) > 0.004 or sx != 1:
            img = img.resize((max(1, int(img.width * scale * sx)), max(1, int(img.height * scale))), Image.BILINEAR, reducing_gap=2.0 if scale < .6 else None)
        mask = img.getchannel("A")
        if alpha < 0.99:
            a = int(alpha * 255)
            mask = mask.point([v * a // 255 for v in range(256)])
        self.frame.paste(img.convert("RGB"), (int(round(cx + self.dx - img.width / 2)), int(round(cy - img.height / 2))), mask)

    @staticmethod
    def _blur(img, b):
        pad = b * 2
        big = Image.new("RGBA", (img.width + 2 * pad, img.height + 2 * pad))
        big.paste(img, (pad, pad))
        return big.convert("RGBa").filter(ImageFilter.GaussianBlur(b)).convert("RGBA")

    # --- sprites
    def canvas(self, w, h):
        return Image.new("RGBA", (max(1, int(math.ceil(w))), max(1, int(math.ceil(h)))))

    def text(self, s, size, color=None, kind="bold", box=None, outline=None):
        """One line of text, drawn at size (design px). box = fill colour behind it."""
        size = max(6, size * self.S)
        color = color or self.T["ink"]

        def make():
            w = self.F.width(s, kind, size)
            px, py = (size * .22, size * .10) if box else (size * .12, size * .12)
            im = self.canvas(w + 2 * px, size * 1.34 + 2 * py)
            if box or outline:
                im = self._rr(im.width, im.height, size * .2, box, outline, max(2, 3 * self.S))
            d = ImageDraw.Draw(im)
            rgbc = rgb(color)
            if not (box or outline):
                im.paste(rgbc + (0,), (0, 0, im.width, im.height))
            self.F.draw(d, px, py + size * 1.0, s, kind, size, rgbc + (255,))
            return im
        return self.memo(("t", s, round(size, 1), color, kind, box, outline), make)

    @staticmethod
    def _rr(w, h, r, fill, line=None, lw=0):
        """Smooth rounded box, from the distance to its edge."""
        W, H = max(1, int(math.ceil(w))), max(1, int(math.ceil(h)))
        r = min(r, W / 2, H / 2)
        qx = np.abs(np.arange(W, dtype=np.float32) + .5 - W / 2)[None] - (W / 2 - r)
        qy = np.abs(np.arange(H, dtype=np.float32) + .5 - H / 2)[:, None] - (H / 2 - r)
        d = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - r
        shape = np.clip(.5 - d, 0, 1)
        ring = np.clip(d + lw + .5, 0, 1) if line and lw else np.zeros_like(d)
        c0 = np.array(rgb(fill or line), np.float32)
        c1 = np.array(rgb(line or fill), np.float32)
        out = np.empty((H, W, 4), np.uint8)
        out[..., :3] = c0 + (c1 - c0) * ring[..., None]
        out[..., 3] = 255 * shape * (1 if fill else ring)
        return Image.fromarray(out, "RGBA")

    def rect(self, w, h, r, fill, line=None, lw=2, glow=None, strength=0.5):
        """Rounded box in design px, with an optional soft glow around it."""
        key = ("r", round(w, 1), round(h, 1), r, fill, line, lw, glow, strength)
        S = self.S

        soft = self.T.get("shadow") and not glow and fill == self.T["card"]

        def make():
            base = self._rr(w * S, h * S, r * S, fill, line, max(1, lw * S))
            if soft:                                                  # white cards stand on a soft shadow
                return self._shadow(base, int(44 * S))
            if not glow:
                return base
            p = int(60 * S)
            g = Image.new("RGBA", (base.width + 2 * p, base.height + 2 * p), rgb(glow) + (0,))
            solid = self._rr(w * S, h * S, r * S, glow)
            g.paste(solid, (p, p), solid)
            g = g.filter(ImageFilter.GaussianBlur(p / 2.6))
            g.putalpha(g.getchannel("A").point([int(v * strength) for v in range(256)]))
            g.alpha_composite(base, (p, p))
            return g
        return self.memo(key, make)

    @staticmethod
    def _shadow(base, p):
        g = Image.new("RGBA", (base.width + 2 * p, base.height + 2 * p), (38, 28, 84, 0))
        a = base.getchannel("A").point([int(v * .20) for v in range(256)])
        m = Image.new("L", g.size)
        m.paste(a, (p, p + p // 4))
        g.putalpha(m.filter(ImageFilter.GaussianBlur(max(1, p / 2.8))))
        g.alpha_composite(base, (p, p))
        return g

    def halo(self, d, color, power=0.5):
        def make():
            n = int(d * self.S)
            y, x = np.mgrid[0:n, 0:n]
            q = np.clip(1 - np.hypot(x - n / 2, y - n / 2) / (n / 2), 0, 1) ** 2 * 255 * power
            im = Image.new("RGBA", (n, n), rgb(color) + (0,))
            im.putalpha(Image.fromarray(q.astype(np.uint8), "L"))
            return im
        return self.memo(("halo", d, color, power), make)

    def arc(self, d, width, p, color, start=-90):
        p = round(p * 120) / 120

        def make():
            n, k = int(d * self.S), 2
            im = Image.new("RGBA", (n * k, n * k), rgb(color) + (0,))
            if p > 0:
                ImageDraw.Draw(im).arc((2, 2, n * k - 3, n * k - 3), start, start + 360 * p, fill=rgb(color) + (255,), width=int(width * self.S * k))
            return im.resize((n, n), Image.LANCZOS)
        return self.memo(("arc", d, width, p, color, start), make)

    def icon(self, name, size, color):
        def make():
            n = int(size * self.S)
            k = 4
            im = Image.new("RGBA", (n * k, n * k), rgb(color) + (0,))
            draw_icon(ImageDraw.Draw(im), name, n * k, rgb(color) + (255,))
            return im.resize((n, n), Image.LANCZOS)
        return self.memo(("i", name, size, color), make)

    # --- text layout
    def fit(self, s, size, maxw, kind="bold"):
        while size > 12 and self.F.width(s, kind, size) > maxw:
            size *= 0.95
        return size

    def wrap(self, s, size, maxw, kind="bold"):
        lines, cur = [], ""
        for w in s.split():
            t = (cur + " " + w).strip()
            if cur and self.F.width(t, kind, size) > maxw:
                lines.append(cur)
                cur = w
            else:
                cur = t
        return lines + [cur] if cur else lines

    def wrapfit(self, s, size, maxw, maxh, kind="bold", lh=1.3):
        while True:
            lines = self.wrap(s, size, maxw, kind)
            if size < 16 or (len(lines) * size * lh <= maxh and all(self.F.width(x, kind, size) <= maxw for x in lines)):
                return lines, size
            size *= 0.94

    def headline(self, text, zone, size, t, t0=0.05, maxw=None, step=0.085):
        """Words blur in one by one. {word} gets the accent box."""
        maxw = maxw or self.W0 - 130

        def make():
            toks = []
            for m in re.finditer(r"\{([^{}]+)\}[.,!?\u2026]*|[^{}]+", text):
                toks += [(m.group(0).replace("{", "").replace("}", ""), True)] if m.group(1) else [(w, False) for w in m.group(0).split()]
            sz = size
            while True:
                gap = sz * .24
                rows, row, x = [], [], 0
                for w, h in toks:
                    ww = self.F.width(w, "black", sz) + (sz * .44 if h else 0)
                    if row and x + ww > maxw:
                        rows.append((row, x - gap))
                        row, x = [], 0
                    row.append((w, h, x, ww))
                    x += ww + gap
                rows.append((row, x - gap))
                lh = sz * (1.44 if len(rows) > 1 and any(h for _, h in toks) else 1.24)
                if sz < 24 or (len(rows) * lh <= zone[1] - zone[0] and max(r[1] for r in rows) <= maxw):
                    break
                sz *= 0.95
            y = (zone[0] + zone[1]) / 2 - lh * (len(rows) - 1) / 2
            out = []
            for i, (r, rw) in enumerate(rows):
                for w, h, x, ww in r:
                    out.append((w, h, self.W0 / 2 - rw / 2 + x + ww / 2, y + i * lh))
            return out, sz
        words, sz = self.memo(("head", text, zone, size, maxw), make)
        step = min(step, 0.8 / max(1, len(words)))
        for i, (w, h, x, y) in enumerate(words):
            p = (t - t0 - i * step) / 0.34
            if p <= 0:
                continue
            S = self.S
            if self.T.get("studio"):
                self.depth = 520 * (1 - out_cubic(p))
                self.put(self.text(w, sz, self.T["accent"] if h else None, "black"), x * S, y * S, 1, clamp(p * 2), 8 * (1 - clamp(p * 1.3)))
                self.depth = 0
            elif h:
                im = self.text(w, sz, on_color(self.T["accent"]), "black", box=self.T["accent"])
                pulse = 0.5 + 0.12 * math.sin(t * 3)
                self.put(self.halo(int(im.width / S * 1.5), self.T["accent"], 0.35), x * S, y * S, 1, pulse * clamp(p))
                self.put(im, x * S, y * S, 0.7 + 0.3 * out_back(p, 2.2), clamp(p * 2))
            else:
                im = self.text(w, sz, None, "black")
                self.put(im, x * S, (y + 26 * (1 - out_cubic(p))) * S, 1, clamp(p * 1.4), 12 * (1 - clamp(p * 1.15)))

    # --- body helpers: coordinates are -480..480 by -330..330 around the centre of the body zone
    def b(self, img, x, y, t=9, t0=0, kind="pop", scale=1.0, alpha=1.0, dur=0.34, rot=0.0):
        p = (t - t0) / dur
        if p <= 0:
            return
        cx, cy = (self.W0 / 2 + x * self.u) * self.S, ((self.body[0] + self.body[1]) / 2 + y * self.u) * self.S
        if p >= 1:
            return self.put(img, cx, cy, scale, alpha, 0, rot)
        q = out_cubic(p)
        if kind == "up":
            self.put(img, cx, cy + 46 * (1 - q) * self.S, scale, alpha * q, 8 * (1 - p))
        elif kind == "left":
            self.put(img, cx - 90 * (1 - q) * self.S, cy, scale, alpha * q, 8 * (1 - p))
        elif kind == "right":
            self.put(img, cx + 90 * (1 - q) * self.S, cy, scale, alpha * q, 8 * (1 - p))
        else:
            self.put(img, cx, cy, scale * (0.82 + 0.18 * out_back(p, 2)), alpha * clamp(p * 2), 0, rot)

    def bt(self, s, size, color=None, kind="bold", maxw=900, box=None):
        size = self.fit(s, size * self.u, maxw * self.u, kind)
        return self.text(s, size, color, kind, box)

    def br(self, w, h, r, fill, line=None, lw=2, glow=None, strength=0.5):
        u = self.u
        return self.rect(w * u, h * u, r * u, fill, line, lw, glow, strength)

    def bl(self, img, x):                              # centre x for left-aligned text starting at x
        return x + img.width / self.S / self.u / 2


# ------------------------------------------------------------------ icons
ICONS = ("check", "cross", "play", "spark", "mic", "file", "search", "bolt", "heart", "chat", "clock", "user",
         "video", "music", "code", "upload", "download", "star", "lock", "money", "chart", "phone", "gear", "globe")


def draw_icon(d, name, n, c):
    L = max(1, int(n * 0.085))

    def P(*a):
        return [(x * n, y * n) for x, y in a]

    def line(*a):
        pts = P(*a)
        d.line(pts, fill=c, width=L, joint="curve")
        for x, y in (pts[0], pts[-1]):
            d.ellipse((x - L / 2, y - L / 2, x + L / 2, y + L / 2), fill=c)

    def box(x0, y0, x1, y1, r=.08, fill=None):
        d.rounded_rectangle((x0 * n, y0 * n, x1 * n, y1 * n), r * n, outline=c, width=L, fill=fill)

    def ring(x, y, r, fill=None):
        d.ellipse(((x - r) * n, (y - r) * n, (x + r) * n, (y + r) * n), outline=c, width=L, fill=fill)

    def star(k, r1, r2, off=-90):
        d.polygon([((.5 + (r1 if i % 2 == 0 else r2) * math.cos(math.radians(off + i * 180 / k))) * n,
                    (.5 + (r1 if i % 2 == 0 else r2) * math.sin(math.radians(off + i * 180 / k))) * n) for i in range(2 * k)], fill=c)
    if name == "check":
        line((.2, .54), (.42, .74), (.8, .28))
    elif name == "cross":
        line((.25, .25), (.75, .75))
        line((.75, .25), (.25, .75))
    elif name == "play":
        d.polygon(P((.3, .18), (.82, .5), (.3, .82)), fill=c)
    elif name == "spark":
        star(4, .42, .13)
    elif name == "star":
        star(5, .42, .18)
    elif name == "mic":
        box(.37, .12, .63, .58, .12, c)
        d.arc((.24 * n, .3 * n, .76 * n, .74 * n), 0, 180, fill=c, width=L)
        line((.5, .74), (.5, .88))
        line((.36, .88), (.64, .88))
    elif name == "file":
        box(.22, .12, .78, .88)
        line((.36, .4), (.64, .4))
        line((.36, .58), (.64, .58))
    elif name == "search":
        ring(.43, .43, .28)
        line((.64, .64), (.84, .84))
    elif name == "bolt":
        d.polygon(P((.58, .08), (.2, .56), (.46, .56), (.4, .92), (.8, .42), (.53, .42)), fill=c)
    elif name == "heart":
        d.ellipse((.13 * n, .2 * n, .53 * n, .6 * n), fill=c)
        d.ellipse((.47 * n, .2 * n, .87 * n, .6 * n), fill=c)
        d.polygon(P((.165, .5), (.835, .5), (.5, .86)), fill=c)
    elif name == "chat":
        box(.12, .18, .88, .7, .14)
        d.polygon(P((.28, .68), (.5, .68), (.28, .88)), fill=c)
    elif name == "clock":
        ring(.5, .5, .38)
        line((.5, .28), (.5, .5), (.66, .6))
    elif name == "user":
        ring(.5, .32, .18, c)
        d.pieslice((.16 * n, .56 * n, .84 * n, 1.24 * n), 180, 360, fill=c)
    elif name == "video":
        box(.1, .24, .66, .76, .1)
        d.polygon(P((.7, .46), (.9, .3), (.9, .7), (.7, .54)), fill=c)
    elif name == "music":
        ring(.3, .74, .13, c)
        ring(.7, .66, .13, c)
        line((.395, .74), (.395, .24), (.795, .16), (.795, .66))
    elif name == "code":
        line((.32, .28), (.1, .5), (.32, .72))
        line((.68, .28), (.9, .5), (.68, .72))
        line((.57, .2), (.43, .8))
    elif name in ("upload", "download"):
        line((.14, .64), (.14, .86), (.86, .86), (.86, .64))
        line((.5, .14), (.5, .64))
        line(*(((.3, .34), (.5, .14), (.7, .34)) if name == "upload" else ((.3, .44), (.5, .64), (.7, .44))))
    elif name == "lock":
        box(.2, .44, .8, .88, .08, c)
        d.arc((.3 * n, .12 * n, .7 * n, .68 * n), 180, 360, fill=c, width=L)
    elif name == "money":
        ring(.5, .5, .4)
        line((.63, .36), (.5, .31), (.38, .39), (.5, .5), (.62, .6), (.5, .69), (.37, .63))
        line((.5, .23), (.5, .77))
    elif name == "chart":
        for x, y in ((.14, .56), (.41, .36), (.68, .14)):
            d.rounded_rectangle((x * n, y * n, (x + .18) * n, .86 * n), .03 * n, fill=c)
    elif name == "phone":
        box(.28, .08, .72, .92, .09)
        line((.45, .8), (.55, .8))
    elif name == "gear":
        for i in range(8):
            a = math.radians(i * 45)
            line((.5 + .28 * math.cos(a), .5 + .28 * math.sin(a)), (.5 + .4 * math.cos(a), .5 + .4 * math.sin(a)))
        d.ellipse((.2 * n, .2 * n, .8 * n, .8 * n), outline=c, width=int(L * 1.6))
    elif name == "globe":
        ring(.5, .5, .4)
        d.ellipse((.32 * n, .1 * n, .68 * n, .9 * n), outline=c, width=L)
        line((.12, .5), (.88, .5))


# ------------------------------------------------------------------ scene timing
def item_times(s, items, a=0.14, z=0.72):
    """When each item appears: on its "cue" word if it has one, else spread over the scene."""
    D, n, out = s["_dur"], len(items), []
    for i, it in enumerate(items):
        t = D * (a + (z - a) * i / max(1, n - 1)) if n > 1 else D * a
        cue = plain(it.get("cue", "")).lower().split() if isinstance(it, dict) else []
        if cue:
            norm = [re.sub(r"[^\w]", "", w.lower()) for w, _, _ in s["_words"]]
            want = [re.sub(r"[^\w]", "", c) for c in cue]
            for j in range(len(norm) - len(want) + 1):
                if norm[j:j + len(want)] == want and (not out or s["_words"][j][1] > out[-1]):
                    t = s["_words"][j][1]
                    break
        t = max(t, out[-1] + 0.15) if out else t
        out.append(min(t, D - 0.4))
    return out


def as_items(v):
    return [x if isinstance(x, dict) else {"text": str(x)} for x in (v or [])]


# ------------------------------------------------------------------ scenes: draw(engine, scene, t) and events(scene)
def d_hook(e, s, t):
    T, a = e.T, e.T["accent"]
    b0, b1 = e.body
    cy = 20
    beat = 0.5 + 0.5 * math.sin(t * 4.2)
    e.b(e.halo(int(860 * e.u), a, 0.5), 0, cy, t, 0.1, alpha=0.45 + 0.25 * beat)
    for i, (d, sp, part) in enumerate(((520, 46, .62), (430, -70, .4), (600, 24, .16))):
        ring = e.arc(d * e.u, 5 if i else 8, part, a if i != 1 else T["ink"], 0)
        e.b(ring, 0, cy, t, 0.12 + i * .1, alpha=(0.9, 0.45, 0.4)[i], rot=-(t * sp) % 360 or 0.01)
    e.b(e.br(260, 260, 74, a, glow=a, strength=0.55), 0, cy, t, 0.15, scale=1 + 0.03 * beat)
    e.b(e.icon(s.get("icon", "spark"), 150 * e.u, on_color(a)), 0, cy, t, 0.3, scale=1 + 0.05 * beat)
    for i, it in enumerate(as_items(s.get("tags"))[:4]):
        x, y = ((-315, -215), (315, -165), (-300, 235), (310, 265))[i]
        im = e.bt(it["text"], 34, T["ink"], "mono", 250)
        w = im.width / e.S / e.u + 44
        tt = 0.5 + i * 0.22
        y += 9 * math.sin(t * 1.9 + i * 1.7)
        e.b(e.br(w, 78, 39, T["card"], T["line"]), x, y, t, tt)
        e.b(im, x, y, t, tt)


def e_hook(s):
    return [(0.05, "hit", .8)] + [(0.5 + i * .22, "pop", .8) for i in range(len(s.get("tags") or []))]


def d_list(e, s, t):
    T, a = e.T, e.T["accent"]
    items = as_items(s["items"])[:5]
    ts = item_times(s, items)
    n = len(items)
    h = min(128, 640 / n - 18)
    cur = max([i for i in range(n) if t >= ts[i]], default=-1)
    for i, it in enumerate(items):
        y = (i - (n - 1) / 2) * (h + 18)
        bad = it.get("mark", s.get("mark")) == "cross"
        col = BAD if bad else a
        live = i == cur
        e.b(e.br(920, h, 26, T["card"], col if live else T["line"], 3 if live else 2, col if live else None, 0.28), 0, y, t, ts[i], "left")
        r = h * .58
        e.b(e.br(r, r, r * .3, col), -460 + 28 + r / 2, y, t, ts[i] + .12)
        mark = it.get("mark", s.get("mark", "check"))
        if mark == "number":
            e.b(e.bt(str(i + 1), r * .62, on_color(col), "black"), -460 + 28 + r / 2, y, t, ts[i] + .12)
        else:
            e.b(e.icon(it.get("icon") or mark, r * .66 * e.u, on_color(col)), -460 + 28 + r / 2, y, t, ts[i] + .16)
        x0 = -460 + 28 + r + 26
        sub = plain(it.get("sub", ""))
        tx = e.bt(plain(it["text"]), h * .37, T["ink"], "bold", 460 - 24 - x0)
        e.b(tx, e.bl(tx, x0 - 6), y - (h * .17 if sub else 0), t, ts[i] + .06, "left")
        if sub:
            sb = e.bt(sub, h * .22, T["dim"], "bold", 460 - 24 - x0)
            e.b(sb, e.bl(sb, x0 - 4), y + h * .24, t, ts[i] + .14, "left")


def e_list(s):
    items = as_items(s["items"])[:5]
    return [(x + .05, "wrong" if it.get("mark", s.get("mark")) == "cross" else "pop", 1) for x, it in zip(item_times(s, items), items)]


def d_step(e, s, t):
    T, a = e.T, e.T["accent"]
    bob = 6 * math.sin(t * 1.8)
    e.b(e.halo(int(700 * e.u), a, .5), 0, -120, t, 0.1, alpha=.5 + .12 * math.sin(t * 3))
    e.b(e.br(920, 300, 40, T["card"], T["line"]), 0, 150, t, 0.2, "up")
    e.b(e.br(280, 280, 76, a, glow=a, strength=.5), 0, -135 + bob, t, 0.12)
    if s.get("icon"):
        e.b(e.icon(s["icon"], 165 * e.u, on_color(a)), 0, -135 + bob, t, 0.24)
        if s.get("number") is not None:
            e.b(e.br(96, 96, 48, T["ink"]), 132, -258 + bob, t, 0.45)
            e.b(e.bt(str(s["number"]), 54, T["bg"], "black", 80), 132, -258 + bob, t, 0.45)
    else:
        e.b(e.bt(str(s.get("number", 1)), 190, on_color(a), "black", 240), 0, -135 + bob, t, 0.2)
    ti, sub = plain(s["title"]), plain(s.get("sub", ""))
    e.b(e.bt(ti, 66, T["ink"], "black", 840), 0, 110 if sub else 150, t, 0.34, "up")
    if sub:
        lines, sz = e.memo(("st", sub), lambda: e.wrapfit(sub, 38 * e.u, 830 * e.u, 110 * e.u))
        for i, ln in enumerate(lines):
            e.b(e.text(ln, sz, T["dim"]), 0, 205 + (i - (len(lines) - 1) / 2) * sz / e.u * 1.3, t, 0.6 + i * .12, "up")
    p = clamp((t - .5) / max(.5, s["_dur"] - .9))
    if p > 0.02:
        w = round(920 * p / 6) * 6
        e.b(e.br(max(12, w), 8, 4, a), -460 + max(12, w) / 2, 322, t, .5)


def e_step(s):
    return [(.12, "pop", 1), (.45, "click", .8)]


def typing(s, text):
    n = len(clusters(text))
    t0 = .45
    return t0, n, n / max(.8, min(s["_dur"] * .55, n / 14.0))        # start, letters, letters per second


def d_prompt(e, s, t):
    T, a = e.T, e.T["accent"]
    text = plain(s["text"])
    t0, n, cps = typing(s, text)
    t1 = t0 + n / cps                                                # typing ends
    tc = min(t1 + .35, s["_dur"] - .7)                               # click
    done = plain(s.get("result", ""))
    e.b(e.br(940, 400, 44, T["card"], a if t > tc else T["line"], 3, a, .22), 0, -95, t, .1, "up")
    lab = e.bt(plain(s.get("label", "PROMPT")), 28, T["dim"], "mono", 500)
    e.b(e.icon("spark", 40 * e.u, a), -415, -245, t, .2)
    e.b(lab, e.bl(lab, -385), -245, t, .2)
    lines, sz = e.memo(("pt", text), lambda: e.wrapfit(text, 50 * e.u, 850 * e.u, 200 * e.u))
    k = int(clamp((t - t0) * cps, 0, n))
    y = -175
    cx, cy = -430, y
    for ln in lines:
        c = clusters(ln)
        if k <= 0:
            break
        im = e.text("".join(c[:k]), sz)
        e.b(im, e.bl(im, -436), y)
        cx, cy = -436 + im.width / e.S / e.u + 4, y
        k -= len(c) + 1
        y += sz / e.u * 1.32
    if t > .2 and (t < t1 or int(t * 2.4) % 2 == 0) and t < tc + .1:
        e.b(e.br(16, sz / e.u * 1.05, 4, a), cx + 8, cy)
    btn = plain(s.get("button", "Generate"))
    im = e.bt(btn, 36, on_color(a), "black", 300)
    w = im.width / e.S / e.u + 70
    press = 1 - .1 * math.sin(clamp((t - tc) / .22) * math.pi)
    e.b(e.br(w, 84, 42, a, glow=a, strength=.5), 430 - w / 2, 45, t, .3, scale=press)
    e.b(im, 430 - w / 2, 45, t, .3, scale=press)
    if t > tc:
        end = max(tc + .6, s["_dur"] - .45)
        p = out_cubic((t - tc) / (end - tc)) if t < end else 1
        e.b(e.br(940, 130, 34, T["card"], T["line"]), 0, 225, t, tc + .05, "up")
        if p < 1 or not done:
            l2 = e.bt(plain(s.get("progress", "Working...")), 34, T["ink"], "bold", 600)
            e.b(l2, e.bl(l2, -434), 200, t, tc + .12)
            pc = e.bt("%d%%" % round(p * 100), 34, a, "mono")
            e.b(pc, 434 - pc.width / e.S / e.u / 2, 200, t, tc + .12)
            e.b(e.br(860, 14, 7, T["line"]), 0, 256, t, tc + .12)
            wb = max(16, round(860 * p / 8) * 8)
            e.b(e.br(wb, 14, 7, a), -430 + wb / 2, 256, t, tc + .12)
        else:
            e.b(e.br(72, 72, 36, a), -395, 225, t, end)
            e.b(e.icon("check", 50 * e.u, on_color(a)), -395, 225, t, end)
            l2 = e.bt(done, 40, T["ink"], "black", 720)
            e.b(l2, e.bl(l2, -340), 225, t, end, "left")


def e_prompt(s):
    t0, n, cps = typing(s, plain(s["text"]))
    t1 = t0 + n / cps
    tc = min(t1 + .35, s["_dur"] - .7)
    ev = [(t0 + i * .085, "key", .7 + .3 * ((i * 7) % 5) / 5) for i in range(int((t1 - t0) / .085))] + [(tc, "click", 1.2)]
    if s.get("result"):
        ev.append((max(tc + .6, s["_dur"] - .45), "ding", .7))
    return ev


def d_counter(e, s, t):
    T, a = e.T, e.T["accent"]
    v0, v1 = float(s.get("from", 0)), float(s["value"])
    d = min(1.6, s["_dur"] * .55)
    p = out_cubic((t - .25) / d)
    dec = int(s.get("decimals", 0 if v1 == int(v1) else 1))
    num = "{}{:,.{}f}{}".format(s.get("prefix", ""), v0 + (v1 - v0) * p, dec, s.get("suffix", ""))
    ring = float(s.get("percent", 100)) / 100
    e.b(e.halo(int(900 * e.u), a, .45), 0, -30, t, .1, alpha=.4 + .2 * p)
    e.b(e.arc(560 * e.u, 26, 1, T["line"]), 0, -30, t, .1)
    e.b(e.arc(560 * e.u, 26, ring * p, a), 0, -30, t, .1)
    size = e.fit("{}{:,.{}f}{}".format(s.get("prefix", ""), v1, dec, s.get("suffix", "")), 170 * e.u, 460 * e.u, "black")
    e.b(e.text(num, size, T["ink"], "black"), 0, -40, t, .2, scale=1 + .06 * math.sin(clamp((t - .25 - d) / .3) * math.pi))
    e.b(e.bt(plain(s.get("label", "")) or " ", 42, T["dim"], "bold", 420), 0, 80, t, .5, "up")
    if s.get("note"):
        im = e.bt(plain(s["note"]), 38, on_color(a), "black", 820, box=a)
        e.b(im, 0, 300, t, .3 + d)


def e_counter(s):
    d = min(1.6, s["_dur"] * .55)
    return [(.25 + d * (1 - (1 - i / 14) ** .45), "tick", .7) for i in range(14)] + [(.25 + d, "ding", .6)]


def d_compare(e, s, t):
    T, a = e.T, e.T["accent"]
    D = s["_dur"]
    for side, x, col, t0, kind in (("left", -240, BAD, .12, "left"), ("right", 240, a, D * .42, "right")):
        c = s[side]
        if c.get("cue"):
            t0 = item_times(s, [c], .12 if side == "left" else .42)[0]
        e.b(e.br(450, 630, 40, T["card"], col, 3, col, .25), x, 0, t, t0, kind)
        e.b(e.br(110, 110, 34, col), x, -220, t, t0 + .12)
        e.b(e.icon(c.get("icon") or ("cross" if side == "left" else "check"), 70 * e.u, on_color(col)), x, -220, t, t0 + .16)
        e.b(e.bt(plain(c["title"]), 48, T["ink"], "black", 390), x, -115, t, t0 + .2, "up")
        pts = [plain(q) for q in c.get("points", [])][:4]
        for i, q in enumerate(pts):
            ti = t0 + .4 + i * min(.35, D * .08)
            lines, sz = e.memo(("cp", q), lambda q=q: e.wrapfit(q, 34 * e.u, 330 * e.u, 84 * e.u))
            y = -30 + i * 92
            e.b(e.br(16, 16, 8, col), x - 185, y, t, ti)
            for j, ln in enumerate(lines):
                im = e.text(ln, sz, T["ink"])
                e.b(im, e.bl(im, x - 164), y + (j - (len(lines) - 1) / 2) * sz / e.u * 1.25, t, ti, "up")
    e.b(e.br(92, 92, 46, T["ink"]), 0, 0, t, D * .42 - .1)
    e.b(e.bt("VS", 38, T["bg"], "black"), 0, 0, t, D * .42 - .1)


def e_compare(s):
    r = item_times(s, [s["right"]], .42)[0] if s["right"].get("cue") else s["_dur"] * .42
    return [(.15, "wrong", 1), (r, "pop", 1), (r + .15, "ding", .5)]


def d_bars(e, s, t):
    T, a = e.T, e.T["accent"]
    items = as_items(s["items"])[:5]
    ts = item_times(s, items, .1, .55)
    top = max(abs(float(i["value"])) for i in items) or 1
    n = len(items)
    h = min(150, 640 / n)
    for i, it in enumerate(items):
        y = (i - (n - 1) / 2) * h
        hot = it.get("highlight")
        p = out_cubic((t - ts[i] - .1) / .9)
        lb = e.bt(plain(it.get("label", it.get("text", ""))), 36, T["ink"], "bold", 640)
        e.b(lb, e.bl(lb, -462), y - h * .24, t, ts[i], "left")
        v = float(it["value"]) * p
        tx = "{}{:,.{}f}{}".format(s.get("prefix", ""), v, 0 if float(it["value"]) == int(float(it["value"])) else 1, s.get("suffix", ""))
        im = e.bt(tx, 38, a if hot else T["ink"], "black", 280)
        e.b(im, 456 - im.width / e.S / e.u / 2, y - h * .24, t, ts[i])
        e.b(e.br(920, 40, 20, T["card"], T["line"]), 0, y + h * .16, t, ts[i], "left")
        w = max(40, round(920 * p * abs(float(it["value"])) / top / 6) * 6)
        if p > 0:
            e.b(e.br(w, 40, 20, a if hot else blend_hex(T["dim"], T["ink"], .25), glow=a if hot else None, strength=.4), -460 + w / 2, y + h * .16, t, ts[i])


def blend_hex(a, b, p):
    return "#%02x%02x%02x" % blend(a, b, p)


def e_bars(s):
    return [(x, "pop", .8) for x in item_times(s, as_items(s["items"])[:5], .1, .55)]


def d_phone(e, s, t):
    T, a = e.T, e.T["accent"]
    ms = [m if isinstance(m, dict) else {"text": m} for m in s["messages"]][:5]
    ts = item_times(s, ms, .12, .74)
    bob = 5 * math.sin(t * 1.5)
    e.b(e.halo(int(1000 * e.u), a, .35), 0, 0, t, .05, alpha=.6)
    e.b(e.br(560, 655, 62, "#1B1A17" if T.get("light") else "#050505", blend_hex(T["line"], T["ink"], .25), 5), 0, bob, t, .08, "up")
    e.b(e.br(532, 627, 50, T["card"]), 0, bob, t, .08, "up")
    e.b(e.br(130, 26, 13, "#050505"), 0, -292 + bob, t, .12)
    e.b(e.br(62, 62, 31, a), -205, -232 + bob, t, .2)
    e.b(e.icon(s.get("icon", "chat"), 38 * e.u, on_color(a)), -205, -232 + bob, t, .2)
    nm = e.bt(plain(s.get("name", "Chat")), 32, T["ink"], "black", 330)
    e.b(nm, e.bl(nm, -162), -232 + bob, t, .2)
    laid = e.memo(("ph", json.dumps(ms, ensure_ascii=False, sort_keys=True)), lambda: _bubbles(e, ms))
    for m, (lines, sz, w, h, y), ti in zip(ms, laid, ts):
        me = m.get("from") == "me"
        x = (246 - w / 2) if me else (-246 + w / 2)
        e.b(e.br(w, h, 26, a if me else T["line"]), x, y + bob, t, ti, "right" if me else "left")
        for j, ln in enumerate(lines):
            im = e.text(ln, sz, on_color(a) if me else T["ink"])
            e.b(im, e.bl(im, x - w / 2 + 18), y + bob + (j - (len(lines) - 1) / 2) * sz / e.u * 1.28, t, ti + .05, "right" if me else "left")


def _bubbles(e, ms):
    size = 33.0
    while True:
        out, y = [], -180.0
        for m in ms:
            lines = e.wrap(plain(m["text"]), size * e.u, 340 * e.u)
            w = max(e.F.width(x, "bold", size * e.u) for x in lines) / e.u + 48
            h = len(lines) * size * 1.28 + 28
            out.append((lines, size * e.u, w, h, y + h / 2))
            y += h + 14
        if y < 305 or size < 16:
            return out
        size *= .94


def e_phone(s):
    return [(x, "pop", .9) for x in item_times(s, [m if isinstance(m, dict) else {} for m in s["messages"]][:5], .12, .74)]


def d_flow(e, s, t):
    T, a = e.T, e.T["accent"]
    items = as_items(s["items"])[:4]
    n = len(items)
    ts = item_times(s, items, .1, .66)
    gap = 940 / n
    w = min(220, gap - 44)
    xs = [(i - (n - 1) / 2) * gap for i in range(n)]
    for i in range(n - 1):
        p = out_cubic((t - ts[i + 1] + .25) / .3)
        L = (gap - w) * p
        if L > 4:
            e.b(e.br(round(L), 8, 4, a), xs[i] + w / 2 + L / 2, -50)
    cur = max([i for i in range(n) if t >= ts[i]], default=-1)
    for i, it in enumerate(items):
        on = i == cur
        e.b(e.br(w, w, w * .26, a if on else T["card"], a, 3, a if on else None, .5), xs[i], -50, t, ts[i], scale=1 + (.03 * math.sin(t * 5) if on else 0))
        e.b(e.icon(it.get("icon", "spark"), w * .5 * e.u, on_color(a) if on else a), xs[i], -50, t, ts[i] + .06)
        lines, sz = e.memo(("fl", it["text"], n), lambda it=it: e.wrapfit(plain(it["text"]), 36 * e.u, (gap - 14) * e.u, 130 * e.u))
        for j, ln in enumerate(lines):
            e.b(e.text(ln, sz, T["ink"]), xs[i], w / 2 + 5 + (j) * sz / e.u * 1.28, t, ts[i] + .12, "up")
    if cur == n - 1 and n > 1 and t > ts[-1] + .4:
        q = ((t - ts[-1] - .4) / 1.5) % 1
        e.b(e.halo(int(120 * e.u), T["accent"] if T.get("light") else T["ink"], .9), xs[0] + (xs[-1] - xs[0]) * q, -50, alpha=math.sin(q * math.pi))


def e_flow(s):
    return [(x, "pop", 1) for x in item_times(s, as_items(s["items"])[:4], .1, .66)]


def d_kinetic(e, s, t):
    T, a = e.T, e.T["accent"]
    items = as_items(s["lines"])
    ts = item_times(s, items, .02, .02 + .86 * (len(items) - 1) / max(1, len(items)))
    i = max([k for k in range(len(items)) if t >= ts[k]], default=-1)
    if i < 0:
        return
    S, txt = e.S, items[i]["text"]
    zone = (e.H0 * .24, e.H0 * .68)
    if i % 2 and not s.get("calm") and not T.get("studio"):
        e.frame.paste(blend(T["bg"], a, e.alpha), (0, 0, e.W, e.H))
        ink, box, oi = on_color(a), on_color(a), a
    else:
        ink, box, oi = T["ink"], a, on_color(a)
    words = plain(txt).split()
    lines, sz = e.memo(("kn", txt), lambda: e.wrapfit(" ".join(words), min(e.W0, 1080) * .21, e.W0 * .86, zone[1] - zone[0], "black", 1.18))
    hot = set(" ".join(re.findall(r"\{([^}]*)\}", clean(txt))).split())
    t -= ts[i]
    z = 1 + .05 * clamp(t / 1.5)
    k = 0
    for r, ln in enumerate(lines):
        y = (zone[0] + zone[1]) / 2 + (r - (len(lines) - 1) / 2) * sz * 1.22 * z
        ws = ln.split()
        gap = sz * .22
        wd = [e.F.width(w, "black", sz) for w in ws]
        x = e.W0 / 2 - (sum(wd) + gap * (len(ws) - 1)) / 2 * z
        for w, ww in zip(ws, wd):
            p = (t - k * .07) / .22
            if p > 0:
                im = e.text(w, sz * (.86 if w in hot else 1), oi if w in hot else ink, "black", box=box if w in hot else None)
                e.put(im, (x + ww * z / 2) * S, y * S, (1.5 - .5 * out_cubic(p)) * z, clamp(p * 2), 10 * (1 - clamp(p)))
            x += (ww + gap) * z
            k += 1


def e_kinetic(s):
    items = as_items(s["lines"])
    ts = item_times(s, items, .02, .02 + .86 * (len(items) - 1) / max(1, len(items)))
    return [(x, "hit", .9 if i % 2 else .6) for i, x in enumerate(ts)]


def d_image(e, s, t):
    T, a = e.T, e.T["accent"]

    def load():
        im = Image.open(s["_path"]).convert("RGB")
        mw, mh = 940 * e.u * e.S, 640 * e.u * e.S
        k = min(mw / im.width, mh / im.height)
        w, h = int(im.width * k), int(im.height * k)
        big = im.resize((int(w * 1.14), int(h * 1.14)), Image.LANCZOS)
        m = e._rr(w, h, 34 * e.S, "#ffffff").getchannel("A")
        return big, m, w, h
    big, m, w, h = e.memo(("img", s["_path"]), load)
    q = clamp(t / s["_dur"])
    cw, ch = big.width - (big.width - w) * q, big.height - (big.height - h) * q
    x, y = (big.width - cw) / 2, (big.height - ch) / 2
    im = big.resize((w, h), Image.BILINEAR, (x, y, x + cw, y + ch)).convert("RGBA")
    im.putalpha(m)
    e.b(e.rect(w / e.S + 8, h / e.S + 8, 38, a, glow=a, strength=.35), 0, 0, t, .1)
    e.b(im, 0, 0, t, .1)


def d_cta(e, s, t):
    T, a = e.T, e.T["accent"]
    D = s["_dur"]
    kw = plain(s.get("keyword", ""))
    big = kw or plain(s.get("button", "Follow"))
    im = e.bt(big, 150 if kw else 96, on_color(a), "black", 820)
    w = max(360, im.width / e.S / e.u + 90)
    beat = 1 + .025 * math.sin(t * 6)
    tk = item_times(s, [{"cue": kw}], .12)[0] if kw else .2
    tk = min(tk, D * .45)
    e.b(e.halo(int(1000 * e.u), a, .45), 0, -200, t, .1, alpha=.6)
    e.b(e.br(w, 210, 46, a, glow=a, strength=.7), 0, -200, t, min(tk, .35), scale=beat)
    e.b(im, 0, -200, t, min(tk, .35), scale=beat)
    if kw:
        t0 = max(.8, tk + .25)
        c = clusters(kw)
        cps = 9
        tp = t0 + len(c) / cps + .25
        e.b(e.br(900, 112, 56, T["card"], T["line"], 3), 0, 0, t, .5, "up")
        e.b(e.br(72, 72, 36, T["line"]), -385, 0, t, .55)
        e.b(e.icon("user", 44 * e.u, T["dim"]), -385, 0, t, .55)
        k = int(clamp((t - t0) * cps, 0, len(c)))
        ct = e.bt("".join(c[:k]), 44, T["ink"], "bold", 480) if k else e.bt(plain(s.get("placeholder", "Add a comment...")), 38, T["dim"], "bold", 480)
        e.b(ct, e.bl(ct, -335), 0, t, .55)
        ok = t > tp
        pb = e.bt(plain(s.get("posted", "Posted")) if ok else plain(s.get("post", "Post")), 38, a, "black", 190)
        e.b(pb, 345, 0, t, .55 if not ok else tp)
    if s.get("handle"):
        h = e.bt(plain(s.get("follow_text", "Follow")) + " " + plain(s["handle"]), 38, T["ink"], "black", 780)
        hw = h.width / e.S / e.u + 100
        e.b(e.br(hw, 88, 44, T["card"], a, 3), 0, 130, t, .7, "up")
        e.b(e.icon("check" if t > D * .5 else "user", 36 * e.u, a), -hw / 2 + 48, 130, t, .75)
        e.b(h, 24, 130, t, .7, "up")
    if s.get("note"):
        tn = max(1.4, D * .55)
        e.b(e.br(900, 130, 36, T["card"], a, 2, a, .25), 0, 258, t, tn, "up")
        e.b(e.br(82, 82, 26, a), -380, 258, t, tn + .08)
        e.b(e.icon(s.get("icon", "chat"), 52 * e.u, on_color(a)), -380, 258, t, tn + .1)
        nt = e.bt(plain(s["note"]), 38, T["ink"], "bold", 730)
        e.b(nt, e.bl(nt, -322), 258, t, tn + .05, "up")


def e_cta(s):
    kw = plain(s.get("keyword", ""))
    ev = [(.2, "hit", .7)]
    if kw:
        t0 = max(.8, min(item_times(s, [{"cue": kw}], .12)[0], s["_dur"] * .45) + .25)
        n = len(clusters(kw))
        ev += [(t0 + i / 9, "key", 1) for i in range(n)] + [(t0 + n / 9 + .25, "click", 1)]
    if s.get("note"):
        ev.append((max(1.4, s["_dur"] * .55), "ding", .9))
    return ev


DRAW = {k[2:]: v for k, v in globals().items() if k.startswith("d_") and callable(v)}
EVENTS = {k[2:]: v for k, v in globals().items() if k.startswith("e_") and callable(v)}


# ------------------------------------------------------------------ captions, HUD, whole frame
def caption_chunks(words):
    out, cur = [], []
    for w in words:
        cur.append(w)
        n = sum(len(clusters(x[0])) for x in cur)
        if len(cur) >= 4 or n >= 15 or w[0][-1:] in ".!?\u2026,":
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def draw_captions(e, s, t):
    chunks = s["_chunks"]
    i = max([k for k, c in enumerate(chunks) if t >= c[0][1] - .05], default=-1)
    if i < 0 or (t > chunks[i][-1][2] + .5):
        return
    c = chunks[i]
    T, S = e.T, e.S
    size = 50 if e.W0 == 1080 else 46
    gap = 12
    while True:
        wd = [e.F.width(w, "bold", size) + size * .44 for w, _, _ in c]
        tot = sum(wd) + gap * (len(c) - 1)
        if tot <= min(e.W0 - 120, 1100) or size < 20:
            break
        size *= .95
    x = e.W0 / 2 - tot / 2
    p = clamp((t - c[0][1] + .05) / .16)
    for (w, a, b), ww in zip(c, wd):
        if a <= t < b or (w is c[-1][0] and t >= b):
            im, z = e.text(w, size, on_color(T["accent"]), "bold", box=T["accent"]), 1.05
        elif t >= b:
            im, z = e.text(w, size, T["ink"], "bold", box=T["card"]), 1
        else:
            im, z = e.text(w, size, T["dim"], "bold", box=T["card"]), 1
        e.put(im, (x + ww / 2) * S, (e.cap_y + 14 * (1 - p)) * S, z, p)
        x += ww + gap


def draw_hud(e, i, s, gt):
    T, S = e.T, e.S
    st = e.story
    y = e.hud_y
    left = e.text(plain(s.get("label_top") or st.get("title", "")).upper()[:34] or " ", 24, T["dim"], "mono")
    right = e.text("%02d / %02d" % (i + 1, len(st["scenes"])), 24, T["dim"], "mono")
    e.put(e.rect(14, 14, 7, T["accent"]), 70 * S, y * S, 1, .6 + .4 * math.sin(gt * 4))
    e.put(left, 88 * S + left.width / 2, y * S)
    e.put(right, (e.W0 - 62) * S - right.width / 2, y * S)
    full = e.W0 - 124
    e.put(e.rect(full, 4, 2, T["line"]), e.W / 2, (y + 32) * S)
    w = max(6, round(full * clamp(gt / st["_total"]) / 4) * 4)
    e.put(e.rect(w, 4, 2, T["accent"]), (62 + w / 2) * S, (y + 32) * S)


def draw_frame(e, gt):
    if e.T.get("studio"):
        studio.frame(e, gt)
        return finish_studio(e, gt)
    st = e.story
    sc = st["scenes"]
    i = max([k for k, s in enumerate(sc) if gt >= s["_start"]], default=0)
    s = sc[i]
    t = gt - s["_start"]
    S = e.S
    e.frame = e.bg.copy()
    e.alpha, e.dx = 1.0, 0.0
    e.put(e.halo(900, e.T["accent"], .10), (e.W0 * (.5 + .38 * math.sin(gt * .31))) * S, e.H0 * (.5 + .25 * math.cos(gt * .23)) * S)
    for k in range(16):                                              # floating dust
        x = (k * 397 % e.W0) + 30 * math.sin(gt * .5 + k)
        y = (k * 683 - gt * (14 + k % 5 * 9)) % e.H0
        e.put(e.halo(16 + k % 4 * 8, e.T["accent"], .8), x * S, y * S, 1, .25 + .2 * math.sin(gt * 2 + k))
    left = s["_dur"] - t
    last = i == len(sc) - 1
    if left < .16 and not last:                                      # quick exit
        e.alpha = clamp(left / .16)
        e.dx = -50 * S * (1 - e.alpha)
    kin = s["type"] == "kinetic"
    ta = t + (.3 if i == 0 else 0)                                   # the very first frame is already a picture
    if not kin and s.get("headline"):
        z = e.head
        e.headline(clean(s["headline"]), z, (128 if s["type"] == "hook" else 98) * (1 if e.W0 == 1080 else .9), ta)
    DRAW[s["type"]](e, s, ta)
    e.alpha, e.dx = 1.0, 0.0
    if st.get("hud", True) and not kin:
        draw_hud(e, i, s, gt)
    if st.get("captions", True):
        draw_captions(e, s, t)
    if st.get("watermark"):
        e.put(e.text(plain(st["watermark"]), 26, e.T["dim"], "mono"), e.W / 2, (e.cap_y + (95 if e.H0 > 1200 else 62)) * S)
    for k in (i, i + 1):                                             # light bar across every scene change
        if 0 < k < len(sc):
            q = (gt - sc[k]["_start"] + .2) / .5
            if 0 < q < 1:
                bar = e.memo("bar", lambda: _bar(e))
                e.put(bar, (-.15 + 1.3 * (q * q * (3 - 2 * q))) * e.W, e.H / 2)
    return e.frame


def finish_studio(e, gt):
    """Things that stay still in front of the camera."""
    st, sc = e.story, e.story["scenes"]
    i = max([k for k, s in enumerate(sc) if gt >= s["_start"]], default=0)
    e.alpha, e.dx = 1.0, 0.0
    if st.get("hud", False):
        draw_hud(e, i, sc[i], gt)
    if st.get("captions", False):
        draw_captions(e, sc[i], gt - sc[i]["_start"])
    if st.get("watermark"):
        e.put(e.text(plain(st["watermark"]), 28, e.T["dim"], "mono"), e.W / 2, (e.cap_y + (95 if e.H0 > 1200 else 62)) * e.S)
    return e.frame


def _bar(e):
    w, n = int(420 * e.S), e.H
    x = np.abs(np.linspace(-1, 1, w))
    a = np.clip(1 - x, 0, 1) ** 3 * 190 + np.clip(1 - x * 40, 0, 1) * 65
    im = Image.new("RGBA", (w, n), rgb(blend_hex(e.T["accent"], "#ffffff", .25)) + (0,))
    im.putalpha(Image.fromarray(np.repeat(a[None].astype(np.uint8), n, 0), "L"))
    return im


# ------------------------------------------------------------------ storyboard loading
NEED = {"list": ["items"], "step": ["title"], "prompt": ["text"], "counter": ["value"], "compare": ["left", "right"],
        "bars": ["items"], "phone": ["messages"], "flow": ["items"], "kinetic": ["lines"], "image": ["path"], "hook": ["headline"], "cta": []}


studio.install(globals())


def load_story(path, ffmpeg):
    errs, warn = [], []
    try:
        with open(path, encoding="utf-8-sig") as f:
            st = json.load(f)
    except (OSError, ValueError) as x:
        raise SystemExit("ERROR: cannot read the storyboard: %s" % x)
    base = os.path.dirname(os.path.abspath(path))
    st.setdefault("format", "9:16")
    if st["format"] not in SIZES:
        errs.append('format must be one of %s' % ", ".join(SIZES))
    th = dict(THEMES.get(st.get("theme", "lime"), THEMES["lime"]))
    if st.get("theme", "lime") not in THEMES:
        errs.append("theme must be one of %s" % ", ".join(THEMES))
    if st.get("accent"):
        if re.fullmatch(r"#[0-9a-fA-F]{6}", str(st["accent"])):
            th["accent"] = st["accent"]
        else:
            errs.append('accent must look like "#CFF050"')
    st["_theme"] = th
    sc = st.get("scenes") or []
    if not isinstance(sc, list) or not sc:
        raise SystemExit('ERROR: the storyboard needs a "scenes" list')
    for i, s in enumerate(sc):
        n = "scene %d" % (i + 1)
        k = s.get("type")
        if k not in TYPES:
            errs.append("%s: type must be one of %s" % (n, ", ".join(TYPES)))
            continue
        errs += ['%s (%s): "%s" is missing' % (n, k, f) for f in NEED[k] if f not in s]
        if k == "compare":
            for side in ("left", "right"):
                if not (isinstance(s.get(side), dict) and s[side].get("title")):
                    errs.append('%s: "%s" must be an object with a "title"' % (n, side))
        for f in ("items", "lines", "messages"):
            if f in s and (not isinstance(s[f], list) or not s[f]):
                errs.append('%s: "%s" must be a list with something in it' % (n, f))
            elif f in NEED[k]:
                for it in s.get(f, []):
                    if k == "bars" and not (isinstance(it, dict) and isinstance(it.get("value"), (int, float))):
                        errs.append('%s: every bar needs a "label" and a number "value"' % n)
                    elif k != "bars" and isinstance(it, dict) and "text" not in it:
                        errs.append('%s: every entry in "%s" needs "text"' % (n, f))
        if k == "counter" and not isinstance(s.get("value"), (int, float)):
            errs.append('%s: "value" must be a number (put symbols in "prefix" or "suffix")' % n)
        if k == "prop" and s.get("prop") not in studio.PROPS:
            errs.append("%s: prop must be one of %s" % (n, ", ".join(studio.PROPS)))
        if k in ("text", "prop", "notify") and not th.get("studio"):
            errs.append('%s: "%s" needs one of the white themes (%s)' % (n, k, ", ".join(studio.THEMES)))
        if k == "image" and s.get("path"):
            s["_path"] = os.path.join(base, s["path"])
            if not os.path.exists(s["_path"]):
                errs.append("%s: image not found: %s" % (n, s["path"]))
        for ic in [s.get("icon")] + [it.get("icon") for f in ("items",) for it in s.get(f, []) if isinstance(it, dict)]:
            if ic and ic not in ICONS:
                errs.append('%s: no icon "%s". Icons: %s' % (n, ic, " ".join(ICONS)))
        text = json.dumps({a: b for a, b in s.items() if a != "_path"}, ensure_ascii=False)
        odd = {c for c in text if ord(c) > 0x17F and not (0xD00 <= ord(c) <= 0xD7F or 0x2000 <= ord(c) <= 0x2BFF or ord(c) > 0xFFFF or c == "\ufe0f")}
        if odd:
            errs.append("%s: no font for these letters: %s  (only Latin and Malayalam scripts are included; write them in Latin letters)" % (n, " ".join(sorted(odd)[:12])))
    if errs:
        raise SystemExit("ERRORS in the storyboard:\n  - " + "\n  - ".join(errs))

    vo, more = schedule(st, base, ffmpeg)
    return st, vo, warn + more


def schedule(st, base, ffmpeg):
    """Scene and word times, from the voice if there is one. Returns the voice parts and warnings."""
    sc, warn = st["scenes"], []
    # voice: one file for everything, or one per scene
    spoken = [[(weight(w), rest(w)) for w in plain(s.get("vo", "")).split()] for s in sc]
    voices, times = [None] * len(sc), None
    if st.get("voice"):
        p = os.path.join(base, st["voice"])
        if not os.path.exists(p):
            raise SystemExit("ERROR: voice file not found: %s" % st["voice"])
        if not all(spoken):
            raise SystemExit('ERROR: with a single "voice" file every scene needs its spoken words in "vo"')
        v = audio.trim(audio.read_audio(p, ffmpeg))
        ends = list(np.cumsum([len(w) for w in spoken]))
        times = audio.align([x for w in spoken for x in w], v, ends[:-1])
        cut = [0.0] + [float(times[k - 1][1] + times[k][0]) / 2 for k in ends[:-1]] + [len(v) / audio.SR]
        voices = [v[int(a * audio.SR):int(b * audio.SR)] for a, b in zip(cut, cut[1:])]
        times = [times[k - len(w):k] - a for k, w, a in zip(ends, spoken, cut)]
    else:
        for i, s in enumerate(sc):
            if s.get("voice"):
                p = os.path.join(base, s["voice"])
                if not os.path.exists(p):
                    raise SystemExit("ERROR: scene %d: voice file not found: %s" % (i + 1, s["voice"]))
                voices[i] = audio.trim(audio.read_audio(p, ffmpeg))
    at, vo = 0.0, []
    for i, (s, w, v) in enumerate(zip(sc, spoken, voices)):
        words = plain(s.get("vo", "")).split()
        if v is not None:
            lead = 0.0 if st.get("voice") else 0.12
            dur = len(v) / audio.SR + (0 if st.get("voice") and i < len(sc) - 1 else lead + .2)
            dur = max(dur, float(s.get("min_duration", 0)))
            marks = (times[i] if times else audio.align(w, v)) + lead if w else []
            vo.append((at + lead, v))
        else:
            w = [a + .8 * b for a, b in w]
            dur = float(s.get("duration") or max(2.6, sum(w) / 5.6 + .7))
            edges = .2 + np.concatenate([[0], np.cumsum(w)]) / sum(w) * (dur - .6) if w else []
            marks = list(zip(edges, edges[1:]))
        if i == len(sc) - 1:
            dur += 1.4 if v is not None else .8                      # let the end card breathe
        dur = max(1.2, round(dur * FPS) / FPS)
        s["_start"], s["_dur"] = round(at, 4), round(dur, 4)
        s["_words"] = [(x, round(float(a), 3), round(float(b), 3)) for x, (a, b) in zip(words, marks)]
        s["_chunks"] = caption_chunks(s["_words"])
        if dur > 9:
            warn.append("scene %d lasts %.1f s. Split it: 3 to 7 s per scene looks best." % (i + 1, dur))
        at += dur
    st["_total"] = round(at, 4)
    return vo, warn


def build_audio(st, vo, path, ffmpeg, base):
    ev = []
    for i, s in enumerate(st["scenes"]):
        if i:
            ev.append((s["_start"] - .2, "whoosh", .8))
        if s["type"] == "kinetic" and i:
            ev.append((s["_start"] - .9, "riser", .8))
        if st.get("sfx", True):
            ev += [(s["_start"] + t, n, g) for t, n, g in EVENTS.get(s["type"], lambda s: [(.1, "pop", 1)])(s) if t < s["_dur"]]
    if not st.get("sfx", True):
        ev = []
    mf = os.path.join(base, st["music_file"]) if st.get("music_file") else None
    audio.write_wav(path, audio.mix(st["_total"], vo, ev, st.get("music", "tech"), mf, ffmpeg))


# ------------------------------------------------------------------ video writing
def find_ffmpeg():
    p = None if os.environ.get("NO_FFMPEG") else shutil.which("ffmpeg")
    if p:
        return p
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def has(mod):
    try:
        __import__(mod)
        return mod not in os.environ.get("NO_MODULES", "").split(",")
    except Exception:
        return False


def writer_kind(ffmpeg):
    return "ffmpeg" if ffmpeg else "av" if has("av") else "cv2" if has("cv2") else None


def encoder(ffmpeg):
    out = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], stdin=subprocess.DEVNULL, capture_output=True, text=True).stdout
    if "libx264" in out:
        return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-bf", "0"]
    if "libopenh264" in out:
        return ["-c:v", "libopenh264", "-b:v", "8M"]
    return ["-c:v", "mpeg4", "-q:v", "3"]


_E = None


def _init(story, scale):
    global _E
    _E = Engine(story, scale)


def _chunk(job):
    """Render frames [a, b) to one small video file."""
    a, b, path, kind, ffmpeg, enc = job
    e = _E
    tmp = path[:-4] + ".part.mp4"
    if kind == "ffmpeg":
        p = subprocess.Popen([ffmpeg, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (e.W, e.H), "-r", str(FPS), "-i", "-",
                              "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                              "-pix_fmt", "yuv420p"] + enc + [tmp], stdin=subprocess.PIPE)
        for f in range(a, b):
            p.stdin.write(draw_frame(e, f / FPS).tobytes())
        p.stdin.close()
        if p.wait():
            raise RuntimeError("ffmpeg failed on frames %d-%d" % (a, b))
    elif kind == "av":
        with AvWriter(tmp, e.W, e.H, crf="12") as w:
            for f in range(a, b):
                w.frame(draw_frame(e, f / FPS))
    else:
        import cv2
        w = cv2.VideoWriter(tmp, cv2.VideoWriter_fourcc(*"mp4v"), FPS, (e.W, e.H))
        for f in range(a, b):
            w.write(np.asarray(draw_frame(e, f / FPS))[:, :, ::-1])
        w.release()
    os.replace(tmp, path)
    return path


class AvWriter:
    def __init__(self, path, w, h, crf="18", sound=False):
        import av
        self.av = av
        self.c = av.open(path, "w")
        self.v = self.c.add_stream("libx264" if "libx264" in av.codecs_available else "mpeg4", rate=FPS)
        self.v.width, self.v.height, self.v.pix_fmt = w, h, "yuv420p"
        if self.v.name == "libx264" or self.v.codec_context.name == "libx264":
            self.v.options = {"crf": crf, "preset": "veryfast"}
        else:
            self.v.bit_rate = 10_000_000
        self.a = self.c.add_stream("aac", rate=audio.SR) if sound else None
        if self.a:
            self.a.layout = "stereo"

    def __enter__(self):
        return self

    def frame(self, img):
        f = img if not isinstance(img, Image.Image) else self.av.VideoFrame.from_ndarray(np.asarray(img), "rgb24")
        f.pts = None
        self.c.mux(self.v.encode(f))

    def sound(self, wav):
        with self.av.open(wav) as src:
            for f in src.decode(audio=0):
                self.c.mux(self.a.encode(f))

    def __exit__(self, *x):
        self.c.mux(self.v.encode(None))
        if self.a:
            self.c.mux(self.a.encode(None))
        self.c.close()


@contextlib.contextmanager
def frame_writer(kind, path, W, H):
    if kind == "av":
        with AvWriter(path, W, H, crf="12") as w:
            yield w.frame
    else:
        import cv2
        w = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
        yield lambda im: w.write(np.asarray(im)[:, :, ::-1])
        w.release()


def join(parts, wav, out, kind, ffmpeg, W, H, work):
    if kind == "ffmpeg":
        lst = os.path.join(work, "parts.txt")
        with open(lst, "w", encoding="utf-8") as f:
            f.writelines("file '%s'\n" % os.path.abspath(p).replace("\\", "/").replace("'", "'\\''") for p in parts)
        subprocess.run([ffmpeg, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-i", wav, "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                        "-af", "loudnorm=I=-15:TP=-1.5:LRA=7,aresample=44100", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-shortest", out],
                       stdin=subprocess.DEVNULL, check=True)
    elif kind == "av":
        import av
        with AvWriter(out, W, H, sound=True) as w:
            w.sound(wav)
            for p in parts:
                with av.open(p) as c:
                    for f in c.decode(video=0):
                        w.frame(av.VideoFrame.from_ndarray(f.to_ndarray(format="rgb24"), "rgb24"))
    else:
        import cv2
        w = cv2.VideoWriter(out, cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
        for p in parts:
            c = cv2.VideoCapture(p)
            while True:
                ok, f = c.read()
                if not ok:
                    break
                w.write(f)
        w.release()
        shutil.copy(wav, out[:-4] + "-audio.wav")
        print("NOTE: no tool here can put sound into the MP4, so the sound is saved next to it: %s-audio.wav" % out[:-4])


# ------------------------------------------------------------------ commands
def cmd_doctor():
    ff = find_ffmpeg()
    kind = writer_kind(ff)
    print("python %s | numpy %s | pillow %s | cpus %d" % (sys.version.split()[0], np.__version__, Image.__version__, os.cpu_count() or 1))
    print("video writer: %s" % {"ffmpeg": "ffmpeg (best)", "av": "PyAV (good)", "cv2": "OpenCV (picture only, sound as a separate WAV)", None: "NONE"}[kind])
    if not kind:
        print("FIX: pip install imageio-ffmpeg. If there is no internet, ask the user to turn on 'Network access for remote computer' in Gemini's task settings.")
        sys.exit(3)
    print("READY")


def cmd_check(st, warn):
    for i, s in enumerate(st["scenes"]):
        print("%2d  %-8s %6.2f s  +%.2f s  %s" % (i + 1, s["type"], s["_start"], s["_dur"], plain(s.get("headline") or s.get("title") or "")[:50]))
    print("total %.1f s, %s" % (st["_total"], st["format"]))
    for w in warn:
        print("WARNING: " + w)
    print("OK")


def cmd_sheet(st, out, at):
    e = Engine(st, 0.34)
    sc = st["scenes"]
    pics = []
    for i, s in enumerate(sc):
        for q in at:
            pics.append(("%d %s %.1fs" % (i + 1, s["type"], s["_start"] + s["_dur"] * q), draw_frame(e, s["_start"] + s["_dur"] * q).copy()))
    cols = min(len(pics), 5 if e.H > e.W else 3)
    rows = math.ceil(len(pics) / cols)
    sheet = Image.new("RGB", (cols * (e.W + 12) + 12, rows * (e.H + 40) + 12), "#333333")
    d = ImageDraw.Draw(sheet)
    for k, (name, im) in enumerate(pics):
        x, y = 12 + k % cols * (e.W + 12), 12 + k // cols * (e.H + 40)
        sheet.paste(im, (x, y + 26))
        e.F.draw(d, x, y + 18, name, "mono", 17, (255, 255, 255))
    sheet.save(out)
    print("SHEET: %s" % out)


def safe_workers(scale):
    """As many parallel workers as the processors and the free memory allow."""
    n = 2 if scale > 1 else 8
    try:
        with open("/proc/meminfo") as f:
            free = next(int(x.split()[1]) for x in f if x.startswith("MemAvailable")) / 1e6
        n = min(n, int(free / (1.6 if scale > 1 else .55)))
    except (OSError, StopIteration, ValueError):
        pass
    return max(1, min(n, os.cpu_count() or 1))


def cmd_render(st, vo, a, ffmpeg, base):
    t0 = time.time()
    kind = writer_kind(ffmpeg)
    if not kind:
        cmd_doctor()
    scale = {"4k": 2.0, "1080": 1.0, "720": 2 / 3, "540": .5}[a.quality]
    key = hashlib.sha1((json.dumps(st, sort_keys=True, ensure_ascii=False, default=str) + a.quality + kind + str(os.path.getmtime(__file__)) + str(os.path.getmtime(studio.__file__))).encode()).hexdigest()[:12]
    out = os.path.abspath(a.out)
    work = os.path.join(os.path.dirname(out), ".motion-work", key)
    os.makedirs(work, exist_ok=True)
    n = int(round(st["_total"] * FPS))
    step = 45
    enc = encoder(ffmpeg) if ffmpeg else None
    jobs = [(f, min(n, f + step), os.path.join(work, "p%05d.mp4" % f), kind, ffmpeg, enc) for f in range(0, n, step)]
    todo = [j for j in jobs if not os.path.exists(j[2])]
    cpus = max(1, min(a.workers or safe_workers(scale), max(1, len(todo))))
    print("%d of %d parts to render, %d workers" % (len(todo), len(jobs), cpus), flush=True)
    done = len(jobs) - len(todo)
    if todo and cpus == 1:
        _init(st, scale)
        for j in todo:
            if time.time() - t0 > a.max_seconds:
                break
            _chunk(j)
            done += 1
            print("part %d/%d  %.0f s" % (done, len(jobs), time.time() - t0), flush=True)
    elif todo:
        with mp.Pool(cpus, _init, (st, scale)) as pool:
            live, q = [], list(todo)
            while live or q:
                while q and len(live) < cpus and time.time() - t0 < a.max_seconds:
                    live.append(pool.apply_async(_chunk, (q.pop(0),)))
                if not live:
                    break
                for r in [r for r in live if r.ready()]:
                    r.get()
                    live.remove(r)
                    done += 1
                    print("part %d/%d  %.0f s" % (done, len(jobs), time.time() - t0), flush=True)
                time.sleep(.05)
    if done < len(jobs):
        print("NOT FINISHED: %d of %d parts are done. Run the same command again to continue." % (done, len(jobs)))
        sys.exit(4)
    wav = os.path.join(work, "mix.wav")
    build_audio(st, vo, wav, ffmpeg, base)
    W, H = int(SIZES[st["format"]][0] * scale) // 2 * 2, int(SIZES[st["format"]][1] * scale) // 2 * 2
    join([j[2] for j in jobs], wav, out, kind, ffmpeg, W, H, work)
    shutil.rmtree(work, ignore_errors=True)
    try:
        os.rmdir(os.path.dirname(work))
    except OSError:
        pass
    print("DONE: %s  (%.1f s long, %dx%d, %.1f MB, rendered in %.0f s)" % (out, st["_total"], W, H, os.path.getsize(out) / 1e6, time.time() - t0))


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cmd", choices=["doctor", "check", "sheet", "render"])
    p.add_argument("story", nargs="?")
    p.add_argument("-o", "--out")
    p.add_argument("--quality", choices=["4k", "1080", "720", "540"], default="1080")
    p.add_argument("--at", default="0.8", help="sheet: where in each scene to look, for example 0.3,0.8")
    p.add_argument("--max-seconds", type=float, default=150, help="stop cleanly after this long; run again to continue")
    p.add_argument("--workers", type=int, default=0)
    a = p.parse_args()
    if a.cmd == "doctor":
        return cmd_doctor()
    if not a.story:
        p.error("give the storyboard file")
    ff = find_ffmpeg()
    st, vo, warn = load_story(a.story, ff)
    base = os.path.dirname(os.path.abspath(a.story))
    if a.cmd == "check":
        cmd_check(st, warn)
    elif a.cmd == "sheet":
        cmd_sheet(st, a.out or "sheet.png", [float(x) for x in a.at.split(",")])
    else:
        a.out = a.out or "video.mp4"
        cmd_render(st, vo, a, ff, base)


if __name__ == "__main__":
    main()
