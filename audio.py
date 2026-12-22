"""Audio for make_video.py: music bed, sound effects, voice handling and the final mix.
Everything is synthesised with numpy, so no audio files or internet are needed."""
import os
import subprocess
import wave

import numpy as np

SR = 44100
_rng = np.random.default_rng(7)


# ---------- files ----------
def read_audio(path, ffmpeg=None):
    """Any audio file -> mono float array at 44.1 kHz."""
    if ffmpeg:
        p = subprocess.run([ffmpeg, "-v", "error", "-i", path, "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
                           stdin=subprocess.DEVNULL, capture_output=True)
        if p.returncode == 0 and p.stdout:
            return np.frombuffer(p.stdout, np.float32).astype(np.float64)
    if path.lower().endswith(".wav"):
        with wave.open(path, "rb") as w:
            ch, width, sr, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            raw = w.readframes(n)
        if width == 2:
            a = np.frombuffer(raw, "<i2") / 32768.0
        elif width == 4:
            a = np.frombuffer(raw, "<i4") / 2147483648.0
        elif width == 1:
            a = (np.frombuffer(raw, np.uint8) - 128.0) / 128.0
        else:
            b = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int32)
            v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
            a = np.where(v >= 1 << 23, v - (1 << 24), v) / 8388608.0
        return _resample(a.reshape(-1, ch).mean(1), sr)
    try:
        import av
    except ImportError:
        raise SystemExit("ERROR: cannot read %s here. Convert the voice file to .wav and try again." % path)
    out = []
    with av.open(path) as c:
        rs = av.AudioResampler(format="flt", layout="mono", rate=SR)
        for f in c.decode(audio=0):
            out += [r.to_ndarray().ravel() for r in rs.resample(f)]
    return np.concatenate(out).astype(np.float64)


def _resample(a, sr):
    if sr == SR:
        return a.astype(np.float64)
    n = int(len(a) * SR / sr)
    return np.interp(np.arange(n) * sr / SR, np.arange(len(a)), a)


def write_wav(path, x):
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


# ---------- voice analysis ----------
def activity(v, hop=0.01):
    """True for every 10 ms frame that contains speech."""
    n = int(SR * hop)
    m = max(1, len(v) // n)
    e = np.sqrt((v[:m * n].reshape(m, n) ** 2).mean(1) + 1e-12)
    e = np.convolve(e, np.ones(3) / 3, "same")
    return e > max(np.percentile(e, 95) * 0.07, 1e-4)


def trim(v, pad=0.06):
    on = np.flatnonzero(activity(v))
    if not len(on):
        return v
    a = max(0, int((on[0] * 0.01 - pad) * SR))
    return v[a:int((on[-1] * 0.01 + 0.01 + pad) * SR)]


def align(words, v, ends=()):
    """Start and end time of every word in a recording.
    words: [(weight, pause_strength)], pause_strength 0 none, 1 comma, 2 sentence end.
    ends: word counts where a scene ends. Pauses in the recording are matched to punctuation
    with dynamic programming, then words share each stretch of speech by weight."""
    on = activity(v)
    segs, i, n = [], 0, len(on)                                  # stretches of speech
    while i < n:
        if on[i]:
            j = i
            while j < n and on[j]:
                j += 1
            if segs and i - segs[-1][1] < 9:
                segs[-1][1] = j
            else:
                segs.append([i, j])
            i = j
        else:
            i += 1
    if not segs:
        segs = [[0, n]]
    W = np.concatenate([[0], np.cumsum([w for w, _ in words])])
    m = len(words)
    rate = sum(b - a for a, b in segs) / 100.0 / W[-1]           # seconds per weight unit
    ends = set(ends)
    # cost of putting the pause after segment k at word boundary j
    best = np.full(m + 1, np.inf)
    best[0] = 0
    back = []
    for k, (a, b) in enumerate(segs):
        dur = (b - a) / 100.0
        gap = (segs[k + 1][0] - b) / 100.0 if k + 1 < len(segs) else 0
        new, frm = np.full(m + 1, np.inf), np.zeros(m + 1, int)
        for j in range(m + 1):
            pred = (W[j] - W[:j + 1]) * rate
            c = best[:j + 1] + (pred - dur) ** 2 / (0.05 + 0.12 * dur)
            x = int(np.argmin(c))
            strength = 2 if j == m else words[j - 1][1] if j else 0
            new[j] = c[x] + (0 if k + 1 == len(segs) else (max(0.0, gap - 0.10) * 5 + .25) * (2 - strength) / 2)
            skipped = sum(1 for e in ends if x < e < j)
            new[j] += skipped * 3.0 + 0.5 * sum(1 for q in range(x, j - 1) if words[q][1] == 2)
            frm[j] = x
        best = new
        back.append(frm)
    cuts, j = [m], m
    for frm in reversed(back):
        j = int(frm[j])
        cuts.append(j)
    cuts = cuts[::-1]
    out = np.zeros((m, 2))
    for (a, b), x, y in zip(segs, cuts, cuts[1:]):
        if y > x:
            e = a / 100.0 + (W[x:y + 1] - W[x]) / (W[y] - W[x]) * (b - a) / 100.0
            out[x:y, 0], out[x:y, 1] = e[:-1], e[1:]
    return out


# ---------- sound effects ----------
def _t(d):
    return np.arange(int(d * SR)) / SR


def _sweep_noise(d, f0, f1, width=0.5, shape=None):
    """Noise through a moving band, built frame by frame with an overlap-add FFT."""
    n, win, hop = int(d * SR), 1024, 256
    x = _rng.standard_normal(n + win)
    out = np.zeros(n + win)
    w = np.hanning(win)
    fr = np.fft.rfftfreq(win, 1 / SR) + 1
    for i in range(0, n, hop):
        c = f0 * (f1 / f0) ** (i / n)
        band = np.exp(-(np.log2(fr / c) / width) ** 2)
        out[i:i + win] += np.fft.irfft(np.fft.rfft(x[i:i + win] * w) * band) * w
    out = out[:n]
    out /= np.abs(out).max() + 1e-9
    p = np.linspace(0, 1, n)
    return out * (shape(p) if shape else np.sin(np.pi * p) ** 2)


def make_sfx():
    s = {}
    s["whoosh"] = _sweep_noise(0.5, 350, 3800, 0.9, lambda p: np.sin(np.pi * p ** 0.7) ** 2) * 0.5
    t = _t(0.12)
    s["pop"] = np.sin(2 * np.pi * (420 * t + 1900 * t ** 2)) * np.exp(-t * 34) * 0.5
    t = _t(0.05)
    s["tick"] = np.sin(2 * np.pi * 2300 * t) * np.exp(-t * 130) * 0.35
    t = _t(0.035)
    s["key"] = (_rng.standard_normal(len(t)) * 0.5 + np.sin(2 * np.pi * 1500 * t)) * np.exp(-t * 190) * 0.22
    t = _t(0.09)
    s["click"] = (np.sin(2 * np.pi * 900 * t) * np.exp(-t * 90) + np.sin(2 * np.pi * 180 * t) * np.exp(-t * 60)) * 0.45
    t = _t(0.9)
    s["hit"] = (np.sin(2 * np.pi * (48 * t + 9 * (1 - np.exp(-t * 14)))) * np.exp(-t * 4.5)
                + _rng.standard_normal(len(t)) * np.exp(-t * 45) * 0.25) * 0.8
    s["riser"] = _sweep_noise(0.9, 300, 6500, 0.7, lambda p: p ** 2.4 * np.minimum(1, (1 - p) * 30)) * 0.45
    t = _t(1.0)
    s["ding"] = sum(np.sin(2 * np.pi * f * t) * np.exp(-t * k) * g
                    for f, k, g in ((1046.5, 5, .30), (1568, 6, .22), (2093, 9, .10)))
    s["ding"][int(.09 * SR):] += s["ding"][:-int(.09 * SR)] * 0.6
    s["wrong"] = np.sign(np.sin(2 * np.pi * 130 * _t(0.22))) * np.exp(-_t(0.22) * 12) * 0.2
    return s


# ---------- music ----------
MOODS = {
    # bpm, chords (semitones from A2 = 110 Hz), kick on/off, brightness
    "tech": (104, [[0, 7, 12, 15], [-4, 3, 8, 12], [3, 7, 10, 15], [-2, 5, 10, 14]], True, 0.75),
    "chill": (82, [[0, 7, 10, 15], [5, 8, 12, 15], [-4, 3, 7, 12], [-2, 5, 8, 14]], False, 0.45),
    "upbeat": (120, [[3, 7, 10, 15], [-2, 5, 10, 14], [0, 7, 12, 15], [-4, 3, 8, 12]], True, 1.0),
    "dramatic": (76, [[0, 7, 12, 15], [0, 8, 12, 15], [-4, 3, 8, 12], [-5, 2, 7, 11]], True, 0.5),
}


def make_music(dur, mood="tech"):
    bpm, chords, kick_on, bright = MOODS.get(mood, MOODS["tech"])
    n = int(dur * SR)
    beat = 60.0 / bpm
    bar = beat * 4
    L, R, pump = np.zeros(n + SR * 4), np.zeros(n + SR * 4), np.ones(n + SR * 4)

    def hz(s):
        return 110.0 * 2 ** (s / 12.0)

    def add(at, sig, pan=0.0):
        i = int(at * SR)
        if 0 <= i < n:
            sig = sig[:len(L) - i]
            L[i:i + len(sig)] += sig * (1 - max(0, pan))
            R[i:i + len(sig)] += sig * (1 + min(0, pan))

    tp = _t(bar + 0.6)
    env = np.minimum(1, tp / 0.5) * np.minimum(1, (bar + 0.6 - tp) / 0.6)
    tk, th, tb = _t(0.28), _t(0.05), _t(beat * 0.9)
    kick = np.sin(2 * np.pi * (46 * tk + 5.5 * (1 - np.exp(-tk * 28)))) * np.exp(-tk * 11) * 0.5
    hat = np.diff(_rng.standard_normal(len(th) + 1)) * np.exp(-th * 95) * 0.05 * bright
    pads, plucks = {}, {}
    tl = _t(0.5)
    b, at = 0, 0.0
    while at < dur:
        ch = chords[b % 4]
        if b % 4 not in pads:
            pads[b % 4] = [sum(np.sin(2 * np.pi * hz(s) * (1 + d) * tp + s) + 0.25 * np.sin(4 * np.pi * hz(s) * (1 + d) * tp)
                               for s in ch) * env * 0.045 for d in (-0.0022, 0.0022)]
        add(at, pads[b % 4][0], -0.8)
        add(at, pads[b % 4][1], 0.8)
        intro = b == 0
        for k in range(8):                                   # arpeggio
            s = ch[(k * 3 + b) % 4] + (24 if k % 3 == 0 else 12)
            if s not in plucks:
                plucks[s] = (np.sin(2 * np.pi * hz(s) * tl) + 0.3 * bright * np.sin(4 * np.pi * hz(s) * tl)) * np.exp(-tl * 9) * 0.07
            add(at + k * beat / 2, plucks[s], 0.5 if k % 2 else -0.5)
        for k in range(4):
            if not intro:
                add(at + k * beat, np.sin(2 * np.pi * hz(ch[0] - 12) * tb) * np.exp(-tb * 4) * 0.16)
                add(at + (k + .5) * beat, hat)
            if kick_on and (not intro) and (k % 2 == 0 or mood == "upbeat"):
                add(at + k * beat, kick)
                i = int((at + k * beat) * SR)
                m = int(beat * 0.8 * SR)
                if i < n:
                    pump[i:i + m] = np.minimum(pump[i:i + m], np.linspace(0.55, 1, m)[:len(pump) - i])
        at += bar
        b += 1
    x = np.stack([L[:n], R[:n]], 1) * pump[:n, None]
    fade = np.minimum(1, np.arange(n) / (0.3 * SR)) * np.minimum(1, (n - np.arange(n)) / (1.4 * SR))
    return x * fade[:, None]


def _rms(x):
    return float(np.sqrt((x ** 2).mean() + 1e-12))


def mix(dur, voices, events, music="tech", music_file=None, ffmpeg=None):
    """voices: [(start_seconds, mono array)], events: [(t, name, gain)] -> stereo master."""
    n = int(dur * SR)
    vo = np.zeros(n)
    for at, v in voices:
        i = int(at * SR)
        on = np.repeat(activity(v), int(SR * .01))
        r = _rms(v[:len(on)][on]) if on.any() else _rms(v)
        v = np.tanh(v * (0.17 / max(r, 1e-5)) * 1.25) / 1.1
        v = v[:max(0, n - i)]
        vo[i:i + len(v)] += v
    out = np.repeat(vo[:, None], 2, 1)
    if music and music != "none":
        if music_file:
            m = read_audio(music_file, ffmpeg)
            m = np.tile(m, int(np.ceil(n / max(1, len(m)))))[:n]
            m = np.repeat(m[:, None], 2, 1)
            m *= np.minimum(1, (n - np.arange(n)) / (1.4 * SR))[:, None]
        else:
            m = make_music(dur, music)
        m *= (0.030 if voices else 0.11) / _rms(m)
        if voices:                                          # let the bed breathe between sentences
            k = int(.01 * SR)
            on = np.abs(vo[:n // k * k].reshape(-1, k)).max(1) > 0.02
            g = 1.7 - 0.7 * np.convolve(on.astype(float), np.ones(45) / 45, "same")
            m *= np.interp(np.arange(n), np.arange(len(g)) * k, g)[:, None]
        out += m
    bank = make_sfx()
    for at, name, gain in events:
        s = bank[name] * gain * (0.30 if voices else 0.55)
        i = max(0, int(at * SR))
        s = s[:max(0, n - i)]
        out[i:i + len(s)] += s[:, None]
    out *= 0.155 / _rms(out)                                # about -15 to -16 LUFS for this kind of mix
    lim = 0.84
    a = np.abs(out)
    over = a > 0.6
    out[over] = np.sign(out[over]) * (0.6 + (lim - 0.6) * np.tanh((a[over] - 0.6) / (lim - 0.6)))
    return out
