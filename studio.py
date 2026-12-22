"""White studio look for make_video.py: a 3D camera that flies between scenes, big spoken text,
animated props and notification cards. make_video.py loads this file; do not run it."""
import math
import random
import re

from PIL import Image, ImageDraw

FOCAL = 1150.0
THEMES = {
    "white-violet": ("#6D3BEB", "#E6DCFF"),
    "white-blue": ("#1268F3", "#D8E8FF"),
    "white-green": ("#0A9467", "#D3F5E6"),
    "white-red": ("#E02F44", "#FFE0E3"),
    "white-orange": ("#F26411", "#FFE6D3"),
}
THEMES = {k: dict(bg="#FFFFFF", glow=g, accent=a, ink="#15131D", dim="#8B8896", card="#FFFFFF", line="#E7E4EF",
                  light=True, shadow=True, studio=True) for k, (a, g) in THEMES.items()}
PROPS = ("phone", "laptop", "clock", "calendar", "files", "folder", "waveform", "play", "bell", "coin", "lock",
         "rocket", "search", "chart", "check", "skill")


def install(g):
    """Borrow the helpers of make_video.py and hand back the new scene types."""
    for k in ("clamp", "out_cubic", "out_back", "plain", "clean", "as_items", "item_times", "on_color", "blend_hex", "rgb", "BAD"):
        globals()[k] = g[k]
    globals()["DRAW"] = g["DRAW"]
    g["DRAW"].update(text=d_text, prop=d_prop, notify=d_notify)
    g["EVENTS"].update(text=e_text, prop=e_prop, notify=e_notify)
    g["NEED"].update(text=["lines"], prop=["prop"], notify=["items"])


def smooth(p):
    p = clamp(p)
    return p * p * p * (p * (6 * p - 15) + 10)


# ------------------------------------------------------------------ camera and frame
STEPS = ((1.22, 0.0), (0.0, 1.06), (1.22, 0.0), (0.0, -1.06))


def stations(e):
    """Where every scene sits in the world (device pixels)."""
    def make():
        x = y = 0.0
        out = []
        for i in range(len(e.story["scenes"])):
            out.append((x, y))
            dx, dy = STEPS[i % 4]
            x, y = x + dx * e.W, y + dy * e.H
        return out
    return e.memo("stations", make)


def camera(e, gt):
    """Camera position at time gt, and the scenes that can be seen."""
    sc, pos = e.story["scenes"], stations(e)
    i = max([k for k, s in enumerate(sc) if gt >= s["_start"]], default=0)
    x, y = pos[i]
    z = yaw = 0.0
    seen = [i]
    for k in (i, i + 1):
        if 0 < k < len(sc):
            a, b = sc[k]["_start"] - .30, sc[k]["_start"] + .36
            if a < gt < b:
                u = smooth((gt - a) / (b - a))
                (x0, y0), (x1, y1) = pos[k - 1], pos[k]
                x, y = x0 + (x1 - x0) * u, y0 + (y1 - y0) * u
                lift = math.sin(math.pi * u)
                z, yaw = 430 * lift, (13 if k % 2 else -13) * lift
                seen = [k - 1, k]
    x += 9 * e.S * math.sin(gt * 1.1)
    y += 7 * e.S * math.cos(gt * .9)
    return x, y, z, math.radians(yaw), seen


def project(e, cx, cy):
    """Screen position and size factor of a point of the current scene."""
    c = e.cam
    f = FOCAL * e.S
    X, Y, Z = cx - e.W / 2 + c["ox"] - c["x"], cy - e.H / 2 + c["oy"] - c["y"], e.depth * e.S
    Xr = X * math.cos(c["yaw"]) + Z * math.sin(c["yaw"])
    Zr = Z * math.cos(c["yaw"]) - X * math.sin(c["yaw"]) + c["z"] * e.S
    k = f / max(f * .25, f + Zr)
    return e.W / 2 + Xr * k, e.H / 2 + Y * k, k


def decor(e, i, gt):
    """Small shapes at different depths around a scene. They make the camera moves feel deep."""
    T = e.T
    rnd = random.Random(i * 77 + 5)
    for n in range(9):
        side = n % 2 * 2 - 1
        e.depth = rnd.choice((-260, 160, 420, 760))
        x = e.W0 / 2 + side * rnd.uniform(.425, .53) * e.W0 * (1 + e.depth / FOCAL)      # along the edges, clear of the text
        y = e.H0 / 2 + rnd.uniform(-.44, .44) * e.H0 * (1 + e.depth / FOCAL)
        kind, size, sp = rnd.choice(("ring", "plus", "dot", "pill", "dot")), rnd.uniform(26, 62), rnd.uniform(.5, 1.3)
        a = .16 if e.depth < 0 else .42
        col = T["accent"] if n % 3 else blend_hex(T["accent"], "#FFFFFF", .45)
        y += 16 * math.sin(gt * sp + n)
        rot = 0
        if kind == "ring":
            im = e.arc(round(size), 6, .72, col)
            rot = (gt * 40 * sp) % 360 or .01
        elif kind == "plus":
            im = vec(e, "plus%s%d" % (col, size), size, size, lambda d, k, w, h: (
                d.rounded_rectangle((w * .4, 0, w * .6, h), w * .1, fill=rgb(col) + (255,)), d.rounded_rectangle((0, h * .4, w, h * .6), w * .1, fill=rgb(col) + (255,))))
            rot = (gt * 30 * sp) % 360 or .01
        elif kind == "pill":
            im = e.rect(round(size * 1.9), round(size * .42), 14, col)
            rot = 35 + 8 * math.sin(gt * sp)
        else:
            im = e.rect(round(size * .42), round(size * .42), 30, col)
        e.put(im, x * e.S, y * e.S, 1, a, 0, rot)
    e.depth = 0


def frame(e, gt):
    st = e.story
    sc = st["scenes"]
    S, T = e.S, e.T
    x, y, z, yaw, seen = camera(e, gt)
    e.frame = e.bg.copy()
    e.alpha, e.dx, e.depth, e.cam = 1.0, 0.0, 0, None
    px, py = x / e.W, y / e.H
    for n, (bx, by, size) in enumerate(((.2, .18, 1000), (.86, .78, 1150))):      # soft colour clouds, slower than the scenes
        cx = (bx + .10 * math.sin(gt * .35 + n * 2) - px * .22 + 1.4) % 1.8 - .4
        cy = (by + .05 * math.cos(gt * .3 + n) - py * .18 + 1.4) % 1.8 - .4
        e.put(e.halo(size, T["glow"], 1.0), cx * e.W, cy * e.H)
    pos = stations(e)
    for i in seen:
        e.cam = dict(x=x, y=y, z=z, yaw=yaw, ox=pos[i][0], oy=pos[i][1])
        s = sc[i]
        t = gt - s["_start"]
        if len(seen) == 2 and i == seen[1]:
            t += .16                                               # the next scene starts while the camera is flying
        elif t < .36 and i:
            t = max(t, 0) + .16 * (1 - clamp(t / .36)) if t < .16 else t
        if i == 0:
            t += .3
        decor(e, i, gt)
        if s.get("headline") and s["type"] not in ("kinetic", "text"):
            e.headline(clean(s["headline"]), e.head, (118 if s["type"] == "hook" else 96) * (1 if e.W0 == 1080 else .9), t)
        DRAW[s["type"]](e, s, t)
        e.depth = 0
    e.cam = None
    return e.frame


# ------------------------------------------------------------------ vector sprites
def vec(e, key, w, h, fn):
    """Draw with PIL at 3x size and shrink: smooth shapes. fn(draw, k, W, H), sizes in pixels."""
    def make():
        W, H = max(2, int(w * e.S)), max(2, int(h * e.S))
        im = Image.new("RGBA", (W * 3, H * 3), (255, 255, 255, 0))
        fn(ImageDraw.Draw(im), 3 * e.S, W * 3, H * 3)
        return im.convert("RGBa").resize((W, H), Image.LANCZOS).convert("RGBA")
    return e.memo(("vec", key, round(w), round(h)), make)


def C(h, a=255):
    return rgb(h) + (a,)


# ------------------------------------------------------------------ big spoken text
def norm(w):
    return re.sub(r"[^\w]", "", w.lower())


def word_times(s, lines):
    """Every word of the lines appears when it is spoken, if it is also in the voice text."""
    spoken = [(norm(w), a) for w, a, _ in s["_words"]]
    starts = item_times(s, lines, .06, .62)
    out, p, last = [], 0, 0.0
    for ln, t0 in zip(lines, starts):
        row = []
        for n, w in enumerate(plain(ln["text"]).split()):
            j = next((k for k in range(p, len(spoken)) if spoken[k][0] == norm(w)), None)
            if j is not None and (row or not ln.get("cue") or spoken[j][1] >= t0 - .05):
                t, p = spoken[j][1], j + 1
            else:
                t = max(last + .10, t0 if not row and p == 0 else last + .10)
            last = max(last, min(t, s["_dur"] - .35))
            row.append(last)
        out.append(row)
    return out


def big_text(e, s, t, zone, size=150):
    lines = as_items(s["lines"])[:4]
    T, S = e.T, e.S
    times = e.memo(("wt", id(s)), lambda: word_times(s, lines))

    def make():
        rows = []
        for li, ln in enumerate(lines):
            toks = []
            for m in re.finditer(r"\{([^{}]+)\}[.,!?…]*|[^{}]+", clean(ln["text"])):
                toks += [(w, bool(m.group(1))) for w in m.group(0).replace("{", "").replace("}", "").split()]
            small = bool(ln.get("small"))
            hot = any(h for _, h in toks)
            sz = size * (.46 if small else 1 if hot or len(lines) == 1 else .72)
            cap = e.W0 - 150
            words = [w for w, _ in toks]
            while True:                                           # wrap inside the line if it is long
                wrapped, cur, x = [], [], 0
                for (w, h), tm in zip(toks, times[li]):
                    ww = e.F.width(w, "bold", sz)
                    if cur and x + ww > cap:
                        wrapped.append((cur, x - sz * .24))
                        cur, x = [], 0
                    cur.append((w, h, x, ww, tm))
                    x += ww + sz * .24
                wrapped.append((cur, x - sz * .24))
                if sz < 34 or (len(wrapped) <= (1 if len(words) < 3 else 2) and max(r[1] for r in wrapped) <= cap):
                    break
                sz *= .95
            rows += [(r, rw, sz, li) for r, rw in wrapped]
        tot = sum(r[2] * 1.32 for r in rows)
        k = min(1.0, (zone[1] - zone[0]) / tot)
        y = (zone[0] + zone[1]) / 2 - tot * k / 2
        out = []
        for r, rw, sz, li in rows:
            y += sz * k * .66
            out += [(w, h, e.W0 / 2 + (-rw / 2 + x + ww / 2) * k, y, sz * k, tm, li) for w, h, x, ww, tm in r]
            y += sz * k * .66
        return out
    words = e.memo(("bt", id(s), zone), make)
    cur = max([w[6] for w in words if t >= w[5]], default=0)
    for w, hot, x, y, sz, tm, li in words:
        p = (t - tm + .04) / .42
        if p <= 0:
            continue
        im = e.text(w, sz, T["accent"] if hot else T["ink"], "bold")
        q = out_cubic(p)
        fade = 1.0
        if li < cur and not hot:                                   # earlier lines step back
            nxt = min(v[5] for v in words if v[6] == cur)
            fade = 1 - .5 * clamp((t - nxt) / .3)
        e.depth = 620 * (1 - q) + (0 if not hot else -26)
        e.put(im, x * S, (y + 34 * (1 - out_back(p, 1.6))) * S, 1, clamp(p * 2.2) * fade, 9 * (1 - clamp(p * 1.3)))
        if hot and p > .5:                                         # marker line drawn under the key word
            u = out_cubic((t - tm - .2) / .4)
            ww = im.width / S - sz * .24
            L = round(ww * u / 6) * 6
            if L > 10:
                e.put(e.rect(L, max(6, sz * .06), 8, blend_hex(T["accent"], "#FFFFFF", .35)), (x - ww / 2 + L / 2) * S, (y + sz * .60) * S)
    e.depth = 0


def d_text(e, s, t):
    big_text(e, s, t, (e.H0 * .26, e.H0 * .66), 170 if e.W0 == 1080 else 150)


def e_text(s):
    return [(r[0], "whoosh" if i else "hit", .4 if i else .5) for i, r in enumerate(word_times(s, as_items(s["lines"])[:4])) if r]


# ------------------------------------------------------------------ props
def d_prop(e, s, t):
    T = e.T
    has = bool(s.get("lines"))
    mid = e.H0 * (.345 if has else .46)
    k = (1.22 if e.H0 > 1200 else .68) * (1.0 if has else 1.15)
    box = Prop(e, mid, k, t)
    p = clamp((t - .06) / .5)
    e.depth = 700 * (1 - out_cubic(p))
    box.a = clamp(p * 2)
    box.halo(620, .9)
    PROP[s["prop"]](box, s, t)
    e.depth = 0
    if has:
        big_text(e, s, t, (e.H0 * .55, e.H0 * .74), 128)


def e_prop(s):
    extra = {"clock": [(.5 + i * .25, "tick", .7) for i in range(5)], "bell": [(.5, "ding", 1)], "coin": [(.45, "ding", .7)], "lock": [(.9, "click", 1.3)],
             "calendar": [(.6 + i * .22, "tick", 1) for i in range(4)], "check": [(.5, "ding", .7)], "play": [(.5, "click", 1)], "rocket": [(.3, "riser", .8)]}
    return [(.1, "pop", 1)] + extra.get(s["prop"], [(.45, "click", .7)])


class Prop:
    """Places the parts of a prop around its middle. Sizes in design pixels."""

    def __init__(self, e, mid, k, t):
        self.e, self.mid, self.k, self.t, self.a = e, mid, k, t, 1.0

    def at(self, im, x=0, y=0, scale=1.0, rot=0.0, sx=1.0, alpha=1.0, z=0):
        e = self.e
        d = e.depth
        e.depth = d + z
        bob = 9 * math.sin(self.t * 1.7)
        e.put(im, (e.W0 / 2 + x * self.k) * e.S, (self.mid + (y + bob) * self.k) * e.S, scale, self.a * alpha, 0, rot or 0, sx)
        e.depth = d

    def box(self, w, h, r, fill, line=None, lw=2, glow=None, strength=.5):
        k = self.k
        return self.e.rect(w * k, h * k, r * k, fill, line, lw, glow, strength)

    def vec(self, key, w, h, fn):
        return vec(self.e, (key, self.e.T["accent"]), w * self.k, h * self.k, fn)

    def halo(self, d, a):
        self.at(self.e.halo(int(d * self.k), self.e.T["glow"], 1.0), 0, 0, alpha=a)

    def icon(self, n, size, col):
        return self.e.icon(n, size * self.k, col)

    def text(self, s, size, col=None, kind="black"):
        return self.e.text(s, size * self.k, col, kind)


def p_phone(b, s, t):
    T = b.e.T
    tilt = 5 * math.sin(t * .9)
    b.at(b.box(300, 590, 54, "#17151F", glow="#2A2150", strength=.28), rot=tilt or .01)
    b.at(b.box(272, 562, 42, T["accent"]), rot=tilt or .01, z=-14)
    b.at(b.box(84, 20, 10, "#17151F"), -258 * math.sin(math.radians(tilt)), -258 * math.cos(math.radians(tilt)), rot=tilt or .01, z=-14)
    p = out_back(clamp((t - .4) / .4), 2)
    b.at(b.box(150, 150, 44, "#FFFFFF"), 0, 0, max(.02, p), z=-70)
    b.at(b.icon(s.get("icon", "play"), 88, T["accent"]), 0, 0, max(.02, p), z=-74)


def p_laptop(b, s, t):
    T = b.e.T
    b.at(b.box(620, 400, 30, "#17151F", glow="#2A2150", strength=.28), 0, -40)
    b.at(b.box(586, 366, 18, "#FFFFFF"), 0, -40, z=-8)
    b.at(b.vec("base", 760, 46, lambda d, k, w, h: d.polygon([(0, 0), (w, 0), (w * .94, h), (w * .06, h)], fill=C("#C9C6D4"))), 0, 182, z=-40)
    for i, w in enumerate((330, 440, 260, 390, 300)):
        p = out_cubic((t - .4 - i * .16) / .3)
        L = round(w * p / 8) * 8
        if L > 10:
            b.at(b.box(L, 26, 13, T["accent"] if i % 2 == 0 else blend_hex(T["accent"], "#FFFFFF", .6)), -245 + L / 2, -165 + i * 62, z=-24)


def p_clock(b, s, t):
    T = b.e.T
    b.at(b.box(470, 470, 235, "#FFFFFF", T["accent"], 14, T["accent"], .3))

    def ticks(d, k, w, h):
        for i in range(12):
            a = math.radians(i * 30)
            r0, r1 = w * (.40 if i % 3 else .37), w * .44
            d.line([(w / 2 + r0 * math.sin(a), h / 2 - r0 * math.cos(a)), (w / 2 + r1 * math.sin(a), h / 2 - r1 * math.cos(a))], fill=C(T["ink"]), width=int((4 if i % 3 else 9) * k))
    b.at(b.vec("ticks", 440, 440, ticks))

    def hand(n, L, w0, col):
        return b.vec(n, 400, 400, lambda d, k, w, h: d.rounded_rectangle((w / 2 - w0 * k / 2, h / 2 - L * k, w / 2 + w0 * k / 2, h / 2 + 24 * k), w0 * k / 2, fill=C(col)))
    u = out_cubic(t / 2.2) * 1.0 + t * .05
    b.at(hand("hh", 100, 16, T["ink"]), rot=-(u * 60 + 300) % 360 or .01, z=-16)
    b.at(hand("mh", 150, 11, T["ink"]), rot=-(u * 720) % 360 or .01, z=-28)
    b.at(hand("sh", 165, 5, T["accent"]), rot=-(math.floor(t * 4) * 6) % 360 or .01, z=-38)
    b.at(b.box(30, 30, 15, T["accent"]), z=-44)


def p_calendar(b, s, t):
    T = b.e.T
    b.at(b.box(440, 460, 46, "#FFFFFF", T["line"], 2, "#2A2150", .2))
    b.at(b.vec("chead", 440, 124, lambda d, k, w, h: (d.rounded_rectangle((0, 0, w, h * 1.6), 46 * k, fill=C(T["accent"])))), 0, -168, z=-4)
    for x in (-110, 110):
        b.at(b.box(22, 74, 11, T["ink"]), x, -232, z=-30)
    b.at(b.text(plain(s.get("label", "DAY"))[:12], 46, on_color(T["accent"])), 0, -166, z=-14)
    end = int(s.get("value", 7))
    n = min(4, max(1, end))
    u = (t - .5) / .22
    i = int(clamp(math.floor(u) + 1, 0, n))
    f = clamp(u - math.floor(u)) if 0 <= u < n else 1
    flip = abs(math.cos(math.pi * min(1, f))) if 0 <= u < n else 1
    num = end - n + i if f > .5 or i == 0 else end - n + i - 1
    b.at(b.text(str(max(0, num)), 220, T["ink"]), 0, 66, scale=.6 + .4 * max(.2, flip), z=-22)


def doc(b, key, badge=None):
    T = b.e.T

    def fn(d, k, w, h):
        d.rounded_rectangle((0, 0, w - 1, h - 1), 26 * k, fill=C("#FFFFFF"), outline=C(blend_hex(T["accent"], "#FFFFFF", .55)), width=int(4 * k))
        for i, q in enumerate((.6, .72, .5, .68)):
            d.rounded_rectangle((w * .14, h * (.40 + i * .13), w * (.14 + q), h * (.40 + i * .13) + 14 * k), 7 * k, fill=C(blend_hex(T["accent"], "#FFFFFF", .72)))
        d.rounded_rectangle((w * .14, h * .12, w * .60, h * .12 + 52 * k), 12 * k, fill=C(T["accent"]))
        if badge:
            sz = 34 * k
            sz *= min(1, w * .40 / b.e.F.width(badge, "black", sz))
            b.e.F.draw(d, w * .37 - b.e.F.width(badge, "black", sz) / 2, h * .12 + 26 * k + sz * .36, badge, "black", sz, C(on_color(T["accent"])))
    return b.vec("doc%s%s" % (key, badge), 250, 320, fn)


def p_files(b, s, t):
    T = b.e.T
    p = out_back(clamp((t - .35) / .5), 1.4)
    labs = [plain(x["text"])[:8] for x in as_items(s.get("labels"))]
    for i, (x, r) in enumerate(((-170, 13), (170, -13), (0, 0))):
        y, z = 26 if i < 2 else 0, 60 - i * 50
        lab = (labs[2:3] if i == 1 else labs[:1] if i == 0 else labs[1:2] or labs[:1]) or [None]
        b.at(b.box(250, 320, 26, "#FFFFFF", glow="#2A2150", strength=.16), x * p, y, rot=(r * p) or .01, z=z)
        b.at(doc(b, str(i), lab[0]), x * p, y, rot=(r * p) or .01, z=z)


def p_folder(b, s, t):
    T = b.e.T
    b.at(b.vec("fb", 520, 380, lambda d, k, w, h: (d.rounded_rectangle((0, 0, w * .42, h * .4), 30 * k, fill=C(blend_hex(T["accent"], "#000000", .22))),
                                                    d.rounded_rectangle((0, h * .12, w, h), 36 * k, fill=C(blend_hex(T["accent"], "#000000", .22))))), 0, 20)
    for i, (x, r) in enumerate(((-110, 8), (110, -8), (0, 0))):
        p = out_back(clamp((t - .4 - i * .14) / .42), 1.3)
        if p > 0:
            b.at(doc(b, "f"), x, 60 - 190 * p, rot=r or .01, z=-6 - i * 6)
    b.at(b.vec("ff", 540, 290, lambda d, k, w, h: d.rounded_rectangle((0, 0, w - 1, h - 1), 38 * k, fill=C(T["accent"]))), 0, 80, z=-34)
    b.at(b.icon(s.get("icon", "spark"), 110, on_color(T["accent"])), 0, 84, z=-50)


def p_waveform(b, s, t):
    T = b.e.T
    for i in range(13):
        h = 60 + 270 * abs(math.sin(i * 1.3 + t * 5.2) * math.cos(i * .55 + t * 2.1)) * (1 - abs(i - 6) / 9)
        b.at(b.box(26, round(h / 8) * 8, 13, T["accent"] if i % 3 else blend_hex(T["accent"], "#FFFFFF", .5)), (i - 6) * 44, 0, z=-12 * (i % 3))


def p_play(b, s, t):
    T = b.e.T
    for i in range(3):
        q = ((t - .4) / 1.6 + i / 3) % 1 if t > .4 else 0
        if q:
            b.at(b.e.arc(round(300 * b.k), 5, 1, T["accent"]), scale=1 + q * .9, alpha=(1 - q) * .5, z=30)
    press = 1 - .12 * math.sin(clamp((t - .5) / .25) * math.pi)
    b.at(b.box(290, 290, 145, T["accent"], glow=T["accent"], strength=.45), scale=press, z=-20)
    b.at(b.icon("play", 140, on_color(T["accent"])), 10, 0, press, z=-60)


def p_bell(b, s, t):
    T = b.e.T

    def bell(d, k, w, h):
        d.ellipse((w * .42, h * .80, w * .58, h * .96), fill=C(T["ink"]))
        d.pieslice((w * .2, h * .08, w * .8, h * .68), 180, 360, fill=C(T["accent"]))
        d.polygon([(w * .2, h * .37), (w * .8, h * .37), (w * .84, h * .72), (w * .16, h * .72)], fill=C(T["accent"]))
        d.rounded_rectangle((w * .08, h * .70, w * .92, h * .82), h * .06, fill=C(T["accent"]))
        d.rounded_rectangle((w * .46, 0, w * .54, h * .14), w * .03, fill=C(T["accent"]))
    swing = 17 * math.sin((t - .4) * 15) * math.exp(-max(0, t - .4) * 1.5) if t > .4 else 0
    b.at(b.vec("bell", 400, 400, bell), rot=swing or .01)
    p = out_back(clamp((t - .65) / .3), 3)
    if p > 0:
        b.at(b.box(112, 112, 56, "#F0384B"), 130, -140, p, z=-60)
        b.at(b.text(str(s.get("value", 1))[:3], 62, "#FFFFFF"), 130, -142, p, z=-64)


def p_coin(b, s, t):
    T = b.e.T
    a = (1 - out_cubic(t / 1.5)) * math.pi * 5
    sx = math.cos(a)
    face = b.vec("coin", 400, 400, lambda d, k, w, h: (d.ellipse((0, 0, w - 1, h - 1), fill=C(blend_hex(T["accent"], "#000000", .12))), d.ellipse((w * .03, h * .02, w * .97, h * .94), fill=C(T["accent"])),
                                                       d.ellipse((w * .1, h * .09, w * .9, h * .87), outline=C(blend_hex(T["accent"], "#FFFFFF", .55)), width=int(7 * k))))
    b.at(face, sx=max(.06, abs(sx)))
    if abs(sx) > .2:
        b.at(b.text(plain(s.get("label", "₹"))[:4], 190, on_color(T["accent"])), 0, -6, sx=abs(sx), z=-20)


def p_lock(b, s, t):
    T = b.e.T
    p = out_back(clamp((t - .7) / .3), 2)
    b.at(b.vec("shackle", 240, 260, lambda d, k, w, h: (d.arc((w * .08, h * .05, w * .92, h * .90), 180, 360, fill=C(T["ink"]), width=int(38 * k)),
                                                        d.rectangle((w * .08, h * .47, w * .08 + 38 * k, h), fill=C(T["ink"])), d.rectangle((w * .92 - 38 * k, h * .47, w * .92, h), fill=C(T["ink"])))), 0, -170 - 62 * (1 - p), z=20)
    b.at(b.box(390, 310, 58, T["accent"], glow=T["accent"], strength=.35), 0, 70)
    b.at(b.box(66, 66, 33, on_color(T["accent"])), 0, 40, z=-26)
    b.at(b.box(26, 96, 13, on_color(T["accent"])), 0, 92, z=-26)


def p_rocket(b, s, t):
    T = b.e.T
    rise = 60 * (1 - out_cubic((t - .2) / .9))
    fl = .8 + .3 * abs(math.sin(t * 22))

    def body(d, k, w, h):
        d.polygon([(w * .28, h * .56), (w * .02, h * .86), (w * .30, h * .84)], fill=C(blend_hex(T["accent"], "#000000", .2)))
        d.polygon([(w * .72, h * .56), (w * .98, h * .86), (w * .70, h * .84)], fill=C(blend_hex(T["accent"], "#000000", .2)))
        d.ellipse((w * .22, h * .0, w * .78, h * 1.1), fill=C("#F6F4FC"), outline=C(T["line"]), width=int(4 * k))
        d.rectangle((0, h * .9, w, h), fill=(255, 255, 255, 0))
        nose = [(w * (.5 + .28 * math.sin(q)), h * (.55 - .55 * math.cos(q))) for q in [math.radians(x) for x in range(-62, 63, 4)]]
        d.polygon(nose, fill=C(T["accent"]))
        d.ellipse((w * .37, h * .36, w * .63, h * .55), fill=C(T["accent"]))
        d.ellipse((w * .41, h * .39, w * .59, h * .52), fill=C(blend_hex(T["accent"], "#FFFFFF", .72)))
    b.at(b.vec("flame", 120, 190, lambda d, k, w, h: (d.ellipse((0, -h * .5, w, h * .98), fill=C("#FFA62B")), d.ellipse((w * .26, -h * .4, w * .74, h * .6), fill=C("#FFE28A")))), 0, 215 + rise + 20 * fl, fl, z=20)
    b.at(b.vec("rocket", 320, 440, body), 0, rise)


def p_search(b, s, t):
    T = b.e.T
    b.at(b.box(560, 380, 40, "#FFFFFF", T["line"], 2, "#2A2150", .18))
    for i, w in enumerate((400, 320, 440, 260)):
        on = abs((t * 1.1) % 4 - i) < .55
        b.at(b.box(w, 30, 15, T["accent"] if on else blend_hex(T["accent"], "#FFFFFF", .78)), -220 + w / 2, -110 + i * 74, z=-6)
    y = -110 + 74 * ((t * 1.1) % 4)
    b.at(b.vec("glass", 260, 260, lambda d, k, w, h: (d.line([(w * .62, h * .62), (w * .94, h * .94)], fill=C(T["ink"]), width=int(34 * k)), d.ellipse((w * .04, h * .04, w * .72, h * .72), fill=C("#FFFFFF", 150), outline=C(T["ink"]), width=int(20 * k)))),
         130 + 40 * math.sin(t * 1.6), min(140, y + 40), z=-90)


def p_chart(b, s, t):
    T = b.e.T
    b.at(b.box(580, 430, 44, "#FFFFFF", T["line"], 2, "#2A2150", .18))
    for i, h in enumerate((110, 170, 150, 240, 320)):
        p = out_cubic((t - .35 - i * .12) / .5)
        H = round(h * p / 6) * 6
        if H > 12:
            b.at(b.box(64, H, 18, T["accent"] if i == 4 else blend_hex(T["accent"], "#FFFFFF", .62)), -204 + i * 102, 170 - H / 2, z=-12 - i * 8)


def p_check(b, s, t):
    T = b.e.T
    b.at(b.box(400, 400, 200, T["accent"], glow=T["accent"], strength=.4), scale=max(.02, .7 + .3 * out_back(clamp((t - .1) / .45), 2)))
    b.at(b.icon("check", 250, on_color(T["accent"])), scale=max(.02, out_back(clamp((t - .4) / .35), 2.4)), z=-50)


def p_skill(b, s, t):
    T = b.e.T
    b.at(b.vec("skill", 340, 420, lambda d, k, w, h: (d.rounded_rectangle((0, 0, w - 1, h - 1), 44 * k, fill=C(T["accent"])), d.polygon([(w * .70, -2), (w + 2, -2), (w + 2, h * .25)], fill=(255, 255, 255, 0)),
                                                      d.polygon([(w * .70, 0), (w * .70, h * .25), (w, h * .25)], fill=C(blend_hex(T["accent"], "#000000", .28))))))
    b.at(b.icon("spark", 170, on_color(T["accent"])), 0, -10, 1 + .07 * math.sin(t * 5), z=-46)
    b.at(b.text(plain(s.get("label", "SKILL"))[:8], 58, on_color(T["accent"]), "mono"), 0, 130, z=-30)


PROP = {k[2:]: v for k, v in globals().items() if k.startswith("p_") and callable(v)}


# ------------------------------------------------------------------ notification cards
def d_notify(e, s, t):
    T = e.T
    items = as_items(s["items"])[:4]
    ts = item_times(s, items, .1, .62)
    for i, it in enumerate(items):
        if t < ts[i]:
            continue
        y = -210.0
        for j in range(i + 1, len(items)):                         # newer cards push this one down
            y += 158 * out_back(clamp((t - ts[j]) / .4), 1.1)
        p = (t - ts[i]) / .45
        e.depth = -420 * (1 - out_cubic(p))
        a = clamp(p * 2)
        e.b(e.br(900, 138, 38, "#FFFFFF", T["line"], 2, "#2A2150", .2), 0, y, alpha=a)
        e.b(e.br(88, 88, 26, T["accent"]), -378, y, alpha=a)
        e.b(e.icon(it.get("icon", "chat"), 54 * e.u, on_color(T["accent"])), -378, y, alpha=a)
        sub = plain(it.get("sub", ""))
        im = e.bt(plain(it["text"]), 42, T["ink"], "bold", 640)
        e.b(im, e.bl(im, -316), y - (22 if sub else 0), alpha=a)
        if sub:
            im = e.bt(sub, 31, T["dim"], "bold", 640)
            e.b(im, e.bl(im, -314), y + 30, alpha=a)
        im = e.bt("now", 26, T["dim"], "bold", 90)
        e.b(im, 392, y - 24, alpha=a)
    e.depth = 0


def e_notify(s):
    return [(x, "ding", .45) for x in item_times(s, as_items(s["items"])[:4], .1, .62)]
