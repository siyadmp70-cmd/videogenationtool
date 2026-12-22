#!/usr/bin/env python3
"""Films custom HTML scenes with a 3D camera. One HTML file in, MP4 with music and sound out.

  python reel.py doctor                    is there a browser and a video writer here?
  python reel.py check  reel.html          find mistakes, print scene times
  python reel.py sheet  reel.html          one PNG with frames from every scene  (--at 0.35,0.85)
  python reel.py render reel.html -o video.mp4      (run again to continue if it stops)

Uses any Chrome, Chromium or Edge that is installed. Only the Python standard library, numpy and Pillow are needed.
"""
import argparse
import base64
import glob
import hashlib
import io
import json
import math
import os
import queue
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

import make_video as mv
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
FPS = mv.FPS


# ------------------------------------------------------------------ browser, over the DevTools protocol
def find_browser():
    if os.environ.get("NO_BROWSER"):
        return None
    if os.environ.get("CHROME"):
        return os.environ["CHROME"]
    for n in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome", "microsoft-edge", "msedge"):
        if shutil.which(n):
            return shutil.which(n)
    home = os.path.expanduser("~")
    pats = [home + "/.cache/ms-playwright/chromium*/chrome-linux*/*chrome*", "/ms-playwright/chromium*/chrome-linux*/*chrome*", "/root/.cache/ms-playwright/chromium*/chrome-linux*/*chrome*",
            home + "/.cache/puppeteer/chrome*/*/chrome-*/chrome*", "/opt/google/chrome/chrome", "/usr/lib/chromium*/chromium*", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            home + "/Library/Caches/ms-playwright/chromium*/chrome-mac*/*.app/Contents/MacOS/*", "C:/Program Files*/Google/Chrome/Application/chrome.exe",
            home + "/AppData/Local/ms-playwright/chromium*/chrome-win*/chrome.exe", "C:/Program Files*/Microsoft/Edge/Application/msedge.exe"]
    for p in pats:
        for f in sorted(glob.glob(p), reverse=True):
            if os.path.isfile(f) and os.access(f, os.X_OK) and os.path.basename(f).split(".")[0].replace("-", "_") in ("chrome", "chromium", "Google Chrome", "msedge", "headless_shell", "chrome_headless_shell", "chromium_browser", "Chromium"):
                return f
    return None


class Browser:
    accurate = False

    def __init__(self, exe, w, h, scale):
        self.dir = tempfile.mkdtemp(prefix="reel-")
        args = [exe, "--headless=new", "--remote-debugging-port=0", "--user-data-dir=" + self.dir, "--hide-scrollbars", "--mute-audio", "--no-first-run", "--no-default-browser-check",
                "--disable-dev-shm-usage", "--disable-extensions", "--disable-background-networking", "--allow-file-access-from-files", "--force-color-profile=srgb", "--window-size=%d,%d" % (w, h)]
        if Browser.accurate:                                                 # exact 3D, about 3 times slower
            args += ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
        else:                                                                # fast; can cut objects whose planes cross inside one .stage
            args += ["--disable-gpu", "--disable-software-rasterizer"]
        if sys.platform.startswith("linux") and os.geteuid() == 0:
            args.append("--no-sandbox")                                      # Chrome refuses to start as root without this
        self.p = subprocess.Popen(args + ["about:blank"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        port = None
        for _ in range(300):
            try:
                with open(os.path.join(self.dir, "DevToolsActivePort")) as f:
                    port = int(f.readline())
                break
            except (OSError, ValueError):
                if self.p.poll() is not None:
                    raise SystemExit("ERROR: the browser did not start (%s)" % exe)
                time.sleep(.05)
        if not port:
            self.close()
            raise SystemExit("ERROR: the browser did not answer")
        url = None
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for _ in range(100):
            pages = [x for x in json.load(opener.open("http://127.0.0.1:%d/json/list" % port, timeout=10)) if x["type"] == "page"]
            if pages:
                url = pages[0]["webSocketDebuggerUrl"]
                break
            time.sleep(.05)
        self.s = socket.create_connection(("127.0.0.1", port), timeout=120)
        self.buf = b""
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall(("GET %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n" % (url[url.index("/devtools"):], port, key)).encode())
        while b"\r\n\r\n" not in self.buf:
            self.buf += self.s.recv(4096)
        head, self.buf = self.buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise SystemExit("ERROR: the browser refused the connection")
        self.n, self.errors = 0, []
        self.call("Page.enable")
        self.call("Runtime.enable")
        self.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=scale, mobile=False)

    def _read(self, n):
        parts, have = [self.buf], len(self.buf)
        while have < n:
            d = self.s.recv(1 << 20)
            if not d:
                raise RuntimeError("the browser closed")
            parts.append(d)
            have += len(d)
        b = b"".join(parts)
        self.buf = b[n:]
        return b[:n]

    def _recv(self):
        msg = b""
        while True:
            a, b = self._read(2)
            n = b & 127
            if n == 126:
                n, = struct.unpack(">H", self._read(2))
            elif n == 127:
                n, = struct.unpack(">Q", self._read(8))
            d = self._read(n)
            if a & 15 in (0, 1, 2):
                msg += d
                if a & 128:
                    return json.loads(msg)

    def call(self, method, **params):
        self.n += 1
        d = json.dumps({"id": self.n, "method": method, "params": params}).encode()
        m = os.urandom(4)
        head = bytes([0x81]) + (bytes([128 | len(d)]) if len(d) < 126 else bytes([128 | 126]) + struct.pack(">H", len(d)) if len(d) < 65536 else bytes([128 | 127]) + struct.pack(">Q", len(d)))
        key = (m * (len(d) // 4 + 1))[:len(d)]
        self.s.sendall(head + m + (int.from_bytes(d, "big") ^ int.from_bytes(key, "big")).to_bytes(len(d), "big"))
        while True:
            r = self._recv()
            if r.get("method") == "Runtime.exceptionThrown":
                self.errors.append(trouble(r["params"]["exceptionDetails"]))
            if r.get("id") == self.n:
                if "error" in r:
                    raise RuntimeError("%s: %s" % (method, r["error"].get("message")))
                return r["result"]

    def js(self, code):
        r = self.call("Runtime.evaluate", expression=code, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in r:
            raise RuntimeError(trouble(r["exceptionDetails"]))
        return r["result"].get("value")

    def open(self, path):
        self.call("Page.navigate", url=Path(path).as_uri())
        for _ in range(600):
            if self.js("document.readyState") == "complete" and self.js("!!window.__kit && location.href.startsWith('file')"):
                break
            time.sleep(.05)
        self.js("Promise.all([...document.fonts].map(f=>f.load())).then(()=>1)")
        self.js("__kit.fit()")
        self.js("Promise.all([...document.images].map(m=>m.decode().catch(()=>0))).then(()=>1)")

    def shot(self, t, quality=94):
        self.js("__kit.seek(%.5f)" % t)
        return base64.b64decode(self.call("Page.captureScreenshot", format="jpeg", quality=quality, optimizeForSpeed=True)["data"])

    def close(self):
        try:
            self.p.terminate()
            self.p.wait(10)
        except Exception:
            self.p.kill()
        shutil.rmtree(self.dir, ignore_errors=True)


def trouble(d):
    e = d.get("exception", {})
    return (e.get("description") or d.get("text", "error")).split("\n")[0] + " (line %s)" % (d.get("lineNumber", 0) + 1)


# ------------------------------------------------------------------ the author's file
class Scenes(HTMLParser):
    def __init__(self):
        super().__init__()
        self.sec, self.depth = [], 0

    def handle_starttag(self, tag, attrs):
        if tag == "section":
            if self.depth:
                raise SystemExit("ERROR: a <section> is inside another <section>. Every scene is one top-level <section>.")
            self.depth = 1
            a = dict(attrs)
            s = {"vo": a.get("data-vo") or "", "id": a.get("id"), "line": self.getpos()[0]}
            if a.get("data-duration"):
                s["duration"] = float(a["data-duration"])
            if a.get("data-voice"):
                s["voice"] = a["data-voice"]
            self.sec.append(s)

    def handle_endtag(self, tag):
        if tag == "section":
            self.depth = 0


def load(path, ffmpeg):
    try:
        with open(path, encoding="utf-8-sig") as f:
            src = f.read()
    except OSError as e:
        raise SystemExit("ERROR: cannot read %s: %s" % (path, e))
    m = re.search(r'<script[^>]*id="reel"[^>]*>(.*?)</script>', src, re.S)
    if not m:
        raise SystemExit('ERROR: the file needs its settings: <script type="application/json" id="reel">{ ... }</script>')
    try:
        cfg = json.loads(m.group(1))
    except ValueError as e:
        raise SystemExit("ERROR in the settings JSON: %s" % e)
    body = src[:m.start()] + src[m.end():]
    body = re.sub(r"(?is)<!doctype[^>]*>|</?(html|head|body)[^>]*>|<meta[^>]*>|<title>.*?</title>", "", body)
    p = Scenes()
    p.feed(body)
    errs = []
    if not p.sec:
        errs.append("there is no <section>. Every scene is one <section>.")
    ids = [s["id"] for s in p.sec]
    for i, s in enumerate(p.sec):
        if not s["id"]:
            errs.append("section %d needs an id" % (i + 1))
        elif ids.count(s["id"]) > 1:
            errs.append('the id "%s" is used twice' % s["id"])
        if not s["vo"] and "duration" not in s:
            errs.append('section "%s" needs data-vo (its spoken words) or data-duration' % s["id"])
    out = sorted(set(re.findall(r"""(?:src|href)\s*=\s*["']?(https?://[^"'\s>]+)|url\(["']?(https?://[^"')]+)|@import\s+(\S+)""", body)))
    if out:
        errs.append("nothing may be loaded from the internet: " + ", ".join("".join(x) for x in out[:4]))
    for bad in ("Math.random", "Date.now", "setTimeout", "setInterval", "requestAnimationFrame", "performance.now"):
        if bad in body:
            errs.append("%s is not allowed. Every frame must depend only on the time t." % bad)
    cfg.setdefault("format", "9:16")
    if cfg["format"] not in mv.SIZES:
        errs.append("format must be one of " + ", ".join(mv.SIZES))
    for k in ("accent", "accent2", "ink", "background"):
        if cfg.get(k) and not re.fullmatch(r"#[0-9a-fA-F]{6}", str(cfg[k])):
            errs.append('%s must look like "#6D3BEB"' % k)
    if errs:
        raise SystemExit("ERRORS:\n  - " + "\n  - ".join(errs))
    st = dict(cfg, scenes=p.sec)
    base = os.path.dirname(os.path.abspath(path))
    vo, warn = mv.schedule(st, base, ffmpeg)
    return st, vo, warn, body, base


CSS = """
*{box-sizing:border-box;margin:0;padding:0}
html,body{width:%(w)dpx;height:%(h)dpx;overflow:hidden;background:%(bg)s}
:root{--w:%(w)dpx;--h:%(h)dpx;--bg:%(bg)s;--ink:%(ink)s;--accent:%(accent)s;--accent2:%(accent2)s;--on:%(on)s;--soft:color-mix(in srgb,var(--accent) 14%%,var(--bg));--dim:color-mix(in srgb,var(--ink) 52%%,var(--bg));--line:color-mix(in srgb,var(--ink) 12%%,var(--bg));--card:color-mix(in srgb,#fff 60%%,var(--bg));--shadow:0 30px 70px color-mix(in srgb,var(--accent) 22%%,transparent),0 6px 18px rgba(20,16,50,.10)}
#view{position:relative;width:%(w)dpx;height:%(h)dpx;overflow:hidden;perspective:1200px;font-family:Reel,sans-serif;color:var(--ink);-webkit-font-smoothing:antialiased}
#bg{z-index:0;isolation:isolate}
#bg,#bg>div{position:absolute;inset:0}
#world{position:absolute;inset:0;z-index:1;transform-style:preserve-3d}
#world>section{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:44px;padding:%(pad)s;text-align:center;perspective:1200px;color:var(--ink)}
[data-words]{perspective:1200px}
#world>section[data-bg=dark]{--bg:%(ink)s;--ink:#fff;--card:color-mix(in srgb,#fff 9%%,%(ink)s);--line:color-mix(in srgb,#fff 18%%,%(ink)s);--dim:color-mix(in srgb,#fff 60%%,%(ink)s);--soft:color-mix(in srgb,var(--accent) 35%%,%(ink)s)}
#world>section[data-bg=accent]{--bg:%(accent)s;--ink:%(on)s;--accent:%(on)s;--on:%(accent)s;--card:color-mix(in srgb,#fff 16%%,%(accent)s);--line:color-mix(in srgb,#fff 30%%,%(accent)s);--dim:color-mix(in srgb,%(on)s 70%%,%(accent)s);--soft:color-mix(in srgb,#fff 20%%,%(accent)s)}
.huge{font-weight:900;font-size:%(f1)dpx;line-height:1.14;letter-spacing:-.02em}
.big{font-weight:900;font-size:%(f2)dpx;line-height:1.2;letter-spacing:-.015em}
.mid{font-weight:700;font-size:%(f3)dpx;line-height:1.3}
.small{font-weight:700;font-size:%(f4)dpx;line-height:1.35;color:var(--dim)}
em,.hl{font-style:normal;color:var(--accent)}
.card{background:var(--card);border:2px solid var(--line);border-radius:40px;box-shadow:var(--shadow)}
.pill{display:inline-flex;align-items:center;gap:.5em;background:var(--accent);color:var(--on);font-weight:900;border-radius:999px;padding:.5em 1.1em}
.stage{position:relative;transform-style:preserve-3d}
.abs{position:absolute}
.row{display:flex;align-items:center;justify-content:center;gap:28px}
.w{display:inline-block}
svg{overflow:visible}
"""
BG = """<div id="bg">
<div data-name="clean"></div>
<div data-name="glow" style="background:radial-gradient(60%% 38%% at 18%% 12%%,color-mix(in srgb,%(accent)s 26%%,transparent),transparent),radial-gradient(70%% 40%% at 88%% 88%%,color-mix(in srgb,%(accent2)s 24%%,transparent),transparent)"></div>
<div data-name="dots" style="background-image:radial-gradient(color-mix(in srgb,%(accent)s 42%%,transparent) 2.6px,transparent 3.4px);background-size:49px 49px;background-position:var(--sx) var(--sy);-webkit-mask-image:radial-gradient(60%% 46%% at 50%% 46%%,#000,transparent)"></div>
<div data-name="grid" style="background-image:linear-gradient(color-mix(in srgb,%(accent)s 16%%,transparent) 2px,transparent 2px),linear-gradient(90deg,color-mix(in srgb,%(accent)s 16%%,transparent) 2px,transparent 2px);background-size:98px 98px;background-position:var(--sx) var(--sy);-webkit-mask-image:radial-gradient(64%% 48%% at 50%% 46%%,#000,transparent)"></div>
<div data-name="dark" style="background:radial-gradient(70%% 45%% at 50%% 30%%,color-mix(in srgb,%(accent)s 45%%,%(ink)s),%(ink)s)"></div>
<div data-name="accent" style="background:radial-gradient(90%% 60%% at 30%% 10%%,color-mix(in srgb,#fff 22%%,%(accent)s),%(accent)s)"></div>
</div>"""


def page(st, body, base):
    """The complete page: fonts, base styles, the author's scenes, and the kit."""
    W, H = mv.SIZES[st["format"]]
    tall = H > W
    v = dict(w=W, h=H, bg=st.get("background", "#FFFFFF"), ink=st.get("ink", "#15131D"), accent=st.get("accent", "#6D3BEB"))
    v["accent2"] = st.get("accent2", v["accent"])
    v["on"] = mv.on_color(v["accent"])
    v["pad"] = "%dpx 84px %dpx" % ((230, 420) if H == 1920 else (90, 110))
    k = 1 if tall else .86
    v.update(f1=int(150 * k), f2=int(104 * k), f3=int(60 * k), f4=int(42 * k))
    with open(os.path.join(HERE, "fonts.json"), encoding="utf-8") as f:
        fonts = json.load(f)
    face = "".join("@font-face{font-family:%s;font-weight:%s;src:url(data:font/ttf;base64,%s)%s}" % (fam, w, fonts[n], ";unicode-range:" + r if r else "") for fam, w, n, r in (
        ("Reel", "100 799", "sans_bold", "U+0-CFF,U+2000-200B,U+200E-FFFF"), ("Reel", "800 1000", "sans_black", "U+0-CFF,U+2000-200B,U+200E-FFFF"),
        ("Reel", "100 799", "web_ml_bold", "U+D00-D7F,U+200C,U+200D"), ("Reel", "800 1000", "web_ml_black", "U+D00-D7F,U+200C,U+200D"), ("Mono", "100 900", "mono", "")))
    with open(os.path.join(HERE, "kit.js"), encoding="utf-8") as f:
        kit = f.read()
    data = dict(w=W, h=H, total=st["_total"], bg=st.get("bg", "glow"), scenes=[dict(start=s["_start"], dur=s["_dur"], words=s["_words"]) for s in st["scenes"]])
    return ('<!doctype html><html lang="ml"><head><meta charset="utf-8"><base href="%s/"><style>%s%s</style><script>%s</script></head><body><div id="view">%s<div id="world">%s</div></div>'
            "<script>__kit.start(%s)</script></body></html>") % (Path(base).as_uri(), face, CSS % v, kit, BG % v, body, json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))


# ------------------------------------------------------------------ commands
def open_page(exe, st, html, scale, folder):
    W, H = mv.SIZES[st["format"]]
    p = os.path.join(folder, "page.html")
    if not os.path.exists(p):
        with open(p, "w", encoding="utf-8") as f:
            f.write(html)
    b = Browser(exe, W, H, scale)
    try:
        b.open(p)
        if b.errors:
            rows = html.split("\n")
            raise SystemExit("ERROR in the page script:\n" + "\n".join("  - %s\n    in: %s" % (x, rows[min(len(rows), int(re.search(r"\(line (\d+)\)$", x).group(1))) - 1].strip()[:160]) for x in b.errors[:3]))
        return b
    except BaseException:
        b.close()
        raise


def need_browser():
    exe = find_browser()
    if not exe:
        print("NO BROWSER: custom scenes need Chrome or Chromium. Use the storyboard way (make_video.py) instead.")
        sys.exit(3)
    return exe


def doctor():
    exe = find_browser()
    ff = mv.find_ffmpeg()
    kind = mv.writer_kind(ff)
    print("browser: %s" % (exe or "NONE"))
    print("video writer: %s" % (kind or "NONE"))
    if exe:
        try:
            b = Browser(exe, 400, 400, 1)
            print("browser test: %s" % ("OK" if b.js("1+1") == 2 and len(base64.b64decode(b.call("Page.captureScreenshot")["data"])) > 100 else "FAILED"))
            b.close()
        except (SystemExit, Exception) as e:
            print("browser test: FAILED, %s" % e)
            exe = None
    if exe and kind:
        print("READY: use custom scenes (reel.py)")
    elif kind:
        print("READY: use the storyboard way (make_video.py)")
    else:
        mv.cmd_doctor()


def check(st, warn, exe, html, folder):
    for s in st["scenes"]:
        print("%-12s %6.2f s  +%.2f s  %s" % (s["id"], s["_start"], s["_dur"], s["vo"][:56]))
    print("total %.1f s, %s" % (st["_total"], st["format"]))
    b = open_page(exe, st, html, 1, folder)
    try:
        found = b.js("__kit.inspect()") + b.errors
    finally:
        b.close()
    for w in warn + found:
        print("WARNING: " + w)
    print("OK" if not found else "%d things to look at" % len(found))


def sheet(st, exe, html, folder, out, at):
    b = open_page(exe, st, html, .34, folder)
    pics = []
    try:
        for s in st["scenes"]:
            for q in at:
                t = s["_start"] + s["_dur"] * q
                pics.append(("%s %.1fs" % (s["id"], t), Image.open(io.BytesIO(b.shot(t, 90))).convert("RGB")))
        if b.errors:
            print("WARNING: " + "; ".join(sorted(set(b.errors))[:4]))
    finally:
        b.close()
    w, h = pics[0][1].size
    cols = min(len(pics), 6 if h > w else 3)
    im = Image.new("RGB", (cols * (w + 12) + 12, math.ceil(len(pics) / cols) * (h + 40) + 12), "#333333")
    d = ImageDraw.Draw(im)
    F = mv.Fonts()
    for k, (name, p) in enumerate(pics):
        x, y = 12 + k % cols * (w + 12), 12 + k // cols * (h + 40)
        im.paste(p, (x, y + 26))
        F.draw(d, x, y + 18, name, "mono", 17, (255, 255, 255))
    im.save(out)
    print("SHEET: %s" % out)


def render(st, vo, a, exe, html, base, ffmpeg):
    t0 = time.time()
    kind = mv.writer_kind(ffmpeg)
    if not kind:
        mv.cmd_doctor()
    scale = {"4k": 2.0, "1080": 1.0, "720": 2 / 3, "540": .5}[a.quality]
    W, H = [int(x * scale) // 2 * 2 for x in mv.SIZES[st["format"]]]
    out = os.path.abspath(a.out or "video.mp4")
    key = hashlib.sha1((html + a.quality + kind + str(a.accurate)).encode()).hexdigest()[:12]
    work = os.path.join(os.path.dirname(out), ".motion-work", key)
    os.makedirs(work, exist_ok=True)
    n, step = int(round(st["_total"] * FPS)), 60
    jobs = [(f, min(n, f + step), os.path.join(work, "p%05d.mp4" % f)) for f in range(0, n, step)]
    todo = queue.Queue()
    left = [j for j in jobs if not os.path.exists(j[2])]
    for j in left:
        todo.put(j)
    workers = max(1, min(a.workers or min(4, mv.safe_workers(scale)), max(1, len(left))))
    print("%d of %d parts to render, %d browsers" % (len(left), len(jobs), workers), flush=True)
    enc = mv.encoder(ffmpeg) if ffmpeg else None
    lock, state, cues = threading.Lock(), {"done": len(jobs) - len(left), "err": None}, []

    def work_on():
        b = None
        try:
            b = open_page(exe, st, html, scale, work)
            while state["err"] is None and time.time() - t0 < a.max_seconds:
                try:
                    f0, f1, path = todo.get_nowait()
                except queue.Empty:
                    break
                tmp = path[:-4] + ".part.mp4"
                if kind == "ffmpeg":
                    p = subprocess.Popen([ffmpeg, "-y", "-v", "error", "-f", "image2pipe", "-c:v", "mjpeg", "-framerate", str(FPS), "-i", "-", "-vf",
                                          "scale=%d:%d:in_range=pc:in_color_matrix=bt601:out_range=tv:out_color_matrix=bt709,noise=alls=2:allf=t" % (W, H), "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-pix_fmt", "yuv420p"]
                                         + enc + [tmp], stdin=subprocess.PIPE)
                    for f in range(f0, f1):
                        p.stdin.write(b.shot(f / FPS))
                    p.stdin.close()
                    if p.wait():
                        raise RuntimeError("ffmpeg failed")
                else:
                    with mv.frame_writer(kind, tmp, W, H) as w:
                        for f in range(f0, f1):
                            w(Image.open(io.BytesIO(b.shot(f / FPS))).convert("RGB").resize((W, H)))
                os.replace(tmp, path)
                with lock:
                    state["done"] += 1
                    print("part %d/%d  %.0f s" % (state["done"], len(jobs), time.time() - t0), flush=True)
            if b.errors:
                raise RuntimeError("page script: " + b.errors[0])
        except (Exception, SystemExit) as e:
            state["err"] = state["err"] or e
        finally:
            if b:
                b.close()
    if left:
        ts = [threading.Thread(target=work_on) for _ in range(workers)]
        [t.start() for t in ts]
        [t.join() for t in ts]
    if state["err"]:
        raise SystemExit("ERROR: %s. Try again with --workers 1." % state["err"])
    if state["done"] < len(jobs):
        print("NOT FINISHED: %d of %d parts are done. Run the same command again to continue." % (state["done"], len(jobs)))
        sys.exit(4)
    b = open_page(exe, st, html, .25, work)
    try:
        cues = b.js("__kit.cues()")
    finally:
        b.close()
    known = mv.audio.make_sfx()
    bad = sorted({c[1] for c in cues if c[1] not in known})
    if bad:
        print("WARNING: no sound called %s. Sounds: %s" % (", ".join(bad), " ".join(known)))
    ev = [(t, name, g) for t, name, g in cues if name in known and 0 <= t < st["_total"]] if st.get("sfx", True) else []
    wav = os.path.join(work, "mix.wav")
    mf = os.path.join(base, st["music_file"]) if st.get("music_file") else None
    mv.audio.write_wav(wav, mv.audio.mix(st["_total"], vo, ev, st.get("music", "tech"), mf, ffmpeg))
    mv.join([j[2] for j in jobs], wav, out, kind, ffmpeg, W, H, work)
    shutil.rmtree(work, ignore_errors=True)
    try:
        os.rmdir(os.path.dirname(work))
    except OSError:
        pass
    print("DONE: %s  (%.1f s long, %dx%d, %.1f MB, rendered in %.0f s)" % (out, st["_total"], W, H, os.path.getsize(out) / 1e6, time.time() - t0))


def main():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:
            pass
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("cmd", choices=["doctor", "check", "sheet", "render"])
    p.add_argument("file", nargs="?")
    p.add_argument("-o", "--out")
    p.add_argument("--quality", choices=["4k", "1080", "720", "540"], default="1080")
    p.add_argument("--at", default="0.35,0.85")
    p.add_argument("--max-seconds", type=float, default=150)
    p.add_argument("--workers", type=int, default=0)
    p.add_argument("--accurate", action="store_true", help="exact 3D for objects that cross each other, about 3 times slower")
    a = p.parse_args()
    if a.cmd == "doctor":
        return doctor()
    if not a.file:
        p.error("give the HTML file")
    exe = need_browser()
    Browser.accurate = a.accurate
    ff = mv.find_ffmpeg()
    st, vo, warn, body, base = load(a.file, ff)
    html = page(st, body, base)
    if a.cmd == "render":
        return render(st, vo, a, exe, html, base, ff)
    folder = tempfile.mkdtemp(prefix="reel-page-")
    try:
        if a.cmd == "check":
            check(st, warn, exe, html, folder)
        else:
            sheet(st, exe, html, folder, a.out or "sheet.png", [float(x) for x in a.at.split(",")])
    finally:
        shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    main()
