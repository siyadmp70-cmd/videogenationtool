/* Motion kit: every frame is a pure function of time. reel.py loads this file into the page.
   The page author writes <section> scenes and uses data- attributes, CSS @keyframes or onFrame(). */
(function () {
  "use strict";
  const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
  const lerp = (a, b, p) => a + (b - a) * p;
  const E = {
    out: (p) => 1 - Math.pow(1 - clamp(p), 3),
    inOut: (p) => { p = clamp(p); return p * p * p * (p * (6 * p - 15) + 10); },
    back: (p) => { p = clamp(p) - 1; return p * p * (2.7 * p + 1.7) + 1; },
    spring: (p) => { p = clamp(p); return p === 1 ? 1 : 1 - Math.exp(-6.5 * p) * Math.cos(9.5 * p); },
    linear: (p) => clamp(p),
  };
  const norm = (w) => w.toLowerCase().replace(/[^\p{L}\p{M}\p{N}]/gu, "");
  const letters = (s) => [...new Intl.Segmenter("ml").segment(s)].map((x) => x.segment);
  const hooks = {}, problems = [], cues = [];
  let D, scenes = [], W, H, view, world, bgs = {};

  // ---------- times: "1.2", "word", "word+0.3", "word#2"
  function when(spec, sc, fallback) {
    if (spec == null || spec === "") return fallback;
    const s = String(spec).trim();
    if (/^-?[\d.]+$/.test(s)) return parseFloat(s);
    const m = s.match(/^(.*?)(?:#(\d+))?(?:([+-][\d.]+))?$/);
    const want = m[1].split(/\s+/).map(norm).filter(Boolean), nth = parseInt(m[2] || "1");
    let seen = 0;
    for (let i = 0; i + want.length <= sc.words.length; i++)
      if (want.length && want.every((w, k) => norm(sc.words[i + k][0]) === w) && ++seen === nth) return sc.words[i][1] + parseFloat(m[3] || "0");
    problems.push(`scene "${sc.id}": the word "${m[1]}" is not in its data-vo`);
    return fallback;
  }

  // ---------- entrances: p goes 0 to 1
  const IN = {
    fade: (n, p) => set(n, p, {}),
    pop: (n, p) => set(n, p * 2.5, { s: lerp(0.55, 1, E.back(p)) }),
    spring: (n, p) => set(n, p * 3, { s: lerp(0.4, 1, E.spring(p)) }),
    rise: (n, p) => set(n, p * 1.8, { y: 90 * (1 - E.out(p)), b: 10 * (1 - clamp(p * 1.4)) }),
    drop: (n, p) => set(n, p * 2, { y: -260 * (1 - E.back(p)) }),
    left: (n, p) => set(n, p * 2, { x: -320 * (1 - E.out(p)) }),
    right: (n, p) => set(n, p * 2, { x: 320 * (1 - E.out(p)) }),
    depth: (n, p) => set(n, p * 2, { z: -1100 * (1 - E.out(p)), b: 8 * (1 - clamp(p * 1.4)) }),
    near: (n, p) => set(n, p * 1.6, { z: 520 * (1 - E.out(p)), b: 16 * (1 - clamp(p * 1.3)) }),
    flip: (n, p) => set(n, p * 3, { r: `y ${lerp(-100, 0, E.back(p))}deg` }),
    flipx: (n, p) => set(n, p * 3, { r: `x ${lerp(95, 0, E.back(p))}deg` }),
    grow: (n, p) => { n.el.style.transformOrigin = "left center"; set(n, p > 0 ? 1 : 0, { sx: Math.max(0.001, E.out(p)) }); },
    growy: (n, p) => { n.el.style.transformOrigin = "center bottom"; set(n, p > 0 ? 1 : 0, { sy: Math.max(0.001, E.out(p)) }); },
    wipe: (n, p) => { set(n, p > 0 ? 1 : 0, {}); n.el.style.clipPath = p >= 1 ? "" : `inset(-10% ${100 - 105 * E.inOut(p)}% -10% -5%)`; },
    draw: (n, p) => { set(n, p > 0 ? 1 : 0, {}); for (const q of n.paths) q.style.strokeDashoffset = 1 - E.inOut(p); },
    type: (n, p) => { set(n, p > 0 ? 1 : 0, {}); n.el.textContent = n.text.slice(0, Math.round(n.text.length * clamp(p))).join(""); },
    count: (n, p) => { set(n, p * 4, {}); n.el.textContent = n.pre + lerp(n.from, n.to, E.out(p)).toLocaleString("en-IN", { minimumFractionDigits: n.dec, maximumFractionDigits: n.dec }) + n.post; },
  };
  const LONG = { draw: 0.8, type: 1.2, count: 1.2, grow: 0.6, growy: 0.6, wipe: 0.5, fade: 0.35, spring: 0.8 };
  const LOOP = {
    float: (t, k) => ({ y: 14 * Math.sin(t * 1.7 * k) }), spin: (t, k) => ({ rot: t * 60 * k }), pulse: (t, k) => ({ s: 1 + 0.05 * Math.sin(t * 5 * k) }),
    swing: (t, k) => ({ rot: 8 * Math.sin(t * 3 * k) }), blink: (t, k) => ({ o: Math.sin(t * 7 * k) > -0.2 ? 1 : 0 }), sway: (t, k) => ({ ry: 16 * Math.sin(t * 1.1 * k) }),
  };
  // translate, scale and rotate are separate CSS properties, so the author's own transform stays untouched
  function set(n, o, { x = 0, y = 0, z = 0, s = 1, sx = 1, sy = 1, r = null, b = 0 }) { Object.assign(n.v, { o: clamp(o), x, y, z, s, sx, sy, r, b }); }
  function write(n, t) {
    const v = n.v, st = n.el.style, l = n.loop ? LOOP[n.loop](t - (n.t0 > 0 ? n.t0 : 0), n.speed) : {};
    st.opacity = (v.o * (l.o ?? 1) * (v.fade ?? 1)).toFixed(3);
    st.translate = `${v.x.toFixed(2)}px ${(v.y + (l.y || 0)).toFixed(2)}px ${(v.z + n.z).toFixed(2)}px`;
    st.scale = `${(v.s * v.sx * (l.s || 1)).toFixed(4)} ${(v.s * v.sy * (l.s || 1)).toFixed(4)}`;
    st.rotate = v.r && v.r !== "y 0deg" && v.r !== "x 0deg" ? v.r : l.ry != null ? `y ${l.ry.toFixed(2)}deg` : l.rot != null ? `${l.rot.toFixed(2)}deg` : "none";
    const blur = v.b + (v.blurOut || 0);
    st.filter = blur > 0.2 ? `blur(${blur.toFixed(1)}px)` : "";
  }

  // ---------- read one scene
  function build(sc) {
    const sec = sc.el;
    sc.nodes = [];
    let ptr = 0, last = 0.05;
    sec.querySelectorAll("[data-words]").forEach((el) => {                   // text that appears word by word, with the voice
      const start = el.dataset.at ? when(el.dataset.at, sc, last) : null;
      if (start != null) { const j = sc.words.findIndex((w) => w[1] >= start - 0.02); if (j >= 0) ptr = j; last = start - 0.1; }
      const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), texts = [];
      while (walk.nextNode()) texts.push(walk.currentNode);
      const kind = IN[el.dataset.words] ? el.dataset.words : "rise";
      texts.forEach((tn) => {
        const f = document.createDocumentFragment();
        tn.textContent.split(/(\s+)/).forEach((w) => {
          if (!w.trim()) { f.append(w ? " " : ""); return; }
          const s = document.createElement("span"); s.className = "w"; s.textContent = w; f.append(s);
          let j = -1;
          for (let k = ptr; k < sc.words.length; k++) if (norm(sc.words[k][0]) === norm(w)) { j = k; break; }
          if (j >= 0) { last = sc.words[j][1]; ptr = j + 1; } else last += 0.1;
          const t0 = Math.min(last, sc.dur - 0.35);
          sc.nodes.push({ el: s, kind, t0, d: 0.42, v: {}, z: 0 });
        });
        tn.replaceWith(f);
      });
    });
    let auto = 0;
    sec.querySelectorAll("[data-in],[data-loop],[data-z],[data-out],[data-dim]").forEach((el) => {
      const d = el.dataset, kind = d.in;
      if (kind && !IN[kind]) problems.push(`scene "${sc.id}": no entrance called "${kind}"`);
      const n = { el, kind: IN[kind] ? kind : null, v: { o: 1, x: 0, y: 0, z: 0, s: 1, sx: 1, sy: 1, b: 0 }, z: parseFloat(d.z || 0), loop: LOOP[d.loop] ? d.loop : null, speed: parseFloat(d.speed || 1) };
      n.t0 = kind ? when(d.at, sc, 0.12 + 0.14 * auto++) : 0;
      n.d = parseFloat(d.dur || LONG[kind] || 0.5);
      if (d.out != null) n.out = when(d.out, sc, sc.dur);
      if (d.dim != null) n.dim = when(d.dim, sc, sc.dur);
      if (kind === "draw") { n.paths = el.matches("path,line,circle,polyline,rect,ellipse,polygon") ? [el] : [...el.querySelectorAll("path,line,circle,polyline,rect,ellipse,polygon")]; n.paths.forEach((q) => { q.setAttribute("pathLength", 1); q.style.strokeDasharray = 1; }); }
      if (kind === "type") n.text = letters(el.textContent.trim());
      if (kind === "count") {
        const m = el.textContent.trim().match(/^([^\d-]*)(-?[\d,.]+)(.*)$/s);
        if (!m) problems.push(`scene "${sc.id}": data-in="count" needs a number as its text`);
        const num = m ? m[2].replace(/,/g, "") : "0";
        Object.assign(n, { pre: m ? m[1] : "", post: m ? m[3] : "", to: parseFloat(num), from: parseFloat(d.from || 0), dec: (num.split(".")[1] || "").length });
      }
      sc.nodes.push(n);
      const sfx = d.sfx ?? ({ pop: "pop", spring: "pop", drop: "hit", flip: "tick", flipx: "tick", near: "whoosh" })[kind];
      if (kind && sfx && sfx !== "none") {
        if (kind === "type" || sfx === "key") for (let q = 0; q < n.d; q += 0.085) cues.push([sc.start + n.t0 + q, "key", 0.8]);
        else cues.push([sc.start + n.t0, sfx, d.sfx ? 1 : 0.6]);
      } else if (kind === "type") for (let q = 0; q < n.d; q += 0.085) cues.push([sc.start + n.t0 + q, "key", 0.8]);
    });
    sec.querySelectorAll("[data-cue]").forEach((el) => el.dataset.cue.split(",").forEach((c) => {             // data-cue="hit@word, ding@1.4"
      const [name, at] = c.trim().split("@"); cues.push([sc.start + when(at, sc, 0.1), name.trim(), 1]);
    }));
  }

  // ---------- camera: every scene has a place and a direction in one 3D world
  const PATH = { right: [1.25, 0, 0, 0], left: [-1.25, 0, 0, 0], down: [0, 1.12, 0, 0], up: [0, -1.12, 0, 0], through: [0, 0, -2.2, 0], turn: [1.15, 0, -0.5, -48], back: [-1.15, 0, -0.5, 48] };
  function place() {
    let x = 0, y = 0, z = 0;
    const auto = ["right", "down", "turn", "up", "through", "right", "up", "back", "down"];
    scenes.forEach((sc, i) => {
      const mv = sc.el.dataset.move || auto[i % auto.length];
      if (sc.el.dataset.move && !PATH[mv]) problems.push(`scene "${sc.id}": no camera move called "${mv}"`);
      const p = PATH[mv] || PATH.right;
      if (i) { x += p[0] * W; y += p[1] * H; z += p[2] * 1000; }
      sc.pos = [x, y, z, i ? p[3] : 0]; sc.mv = mv;
      sc.el.style.transform = `translate3d(${x}px,${y}px,${z}px) rotateY(${sc.pos[3]}deg)`;
    });
  }
  const IDLE = { drift: (u, t) => [10 * Math.sin(t * 1.1), 8 * Math.cos(t * 0.9), 0, 0, 0], push: (u) => [0, 0, 150 * E.inOut(u), 0, 0], pull: (u) => [0, 0, 170 * (1 - E.inOut(u)), 0, 0],
    orbit: (u) => [0, 0, 0, lerp(-11, 11, E.inOut(u)), 0], tilt: (u) => [0, 0, 0, 0, lerp(9, -4, E.inOut(u))], still: () => [0, 0, 0, 0, 0] };
  function camera(t) {
    let i = 0;
    scenes.forEach((s, k) => { if (t >= s.start) i = k; });
    const at = (k) => { const s = scenes[k], f = IDLE[s.el.dataset.cam] || IDLE.drift, q = f(clamp((t - s.start) / s.dur), t); return [s.pos[0] + q[0], s.pos[1] + q[1], s.pos[2] + q[2], s.pos[3] + q[3], q[4]]; };
    let c = at(i), seen = [i], lift = 0;
    for (const k of [i, i + 1]) if (k > 0 && k < scenes.length) {
      const a = scenes[k].start - 0.32, b = scenes[k].start + 0.4;
      if (t > a && t < b) {
        const u = E.inOut((t - a) / (b - a)), p = at(k - 1), q = at(k);
        c = p.map((v, n) => lerp(v, q[n], u)); lift = scenes[k].mv === "through" ? 0 : Math.sin(Math.PI * u) * 520; seen = [k - 1, k];
        if (scenes[k].mv === "through") scenes[k - 1].el.style.opacity = clamp(1 - (u - 0.35) * 3.2); else scenes[k - 1].el.style.opacity = 1;
        scenes[k].el.style.opacity = scenes[k].mv === "through" ? clamp((u - 0.1) * 2.4) : 1;
      }
    }
    return { c, seen, lift, i };
  }

  function seek(t) {
    const { c, seen, lift, i } = camera(t);
    scenes.forEach((s, k) => { const on = seen.includes(k); s.el.style.visibility = on ? "visible" : "hidden"; if (seen.length === 1) s.el.style.opacity = 1; });
    world.style.transform = `translateZ(${(-lift).toFixed(2)}px) rotateX(${c[4].toFixed(3)}deg) rotateY(${(-c[3]).toFixed(3)}deg) translate3d(${(-c[0]).toFixed(2)}px,${(-c[1]).toFixed(2)}px,${(-c[2]).toFixed(2)}px)`;
    // backgrounds fade with the scenes and slide a little with the camera
    const now = scenes[i], nxt = scenes[i + 1], mix = nxt ? clamp((t - nxt.start + 0.3) / 0.3) : 0;
    for (const k in bgs) {
      const o = k === now.bg ? 1 : nxt && k === nxt.bg ? mix : 0, st = bgs[k].style;
      st.display = o > 0 ? "block" : "none"; st.opacity = o; st.zIndex = nxt && k === nxt.bg && k !== now.bg ? 2 : 1;
      st.setProperty("--sx", `${((-c[0] * 0.05) % 98).toFixed(2)}px`); st.setProperty("--sy", `${((-c[1] * 0.05) % 98).toFixed(2)}px`);
    }
    for (const k of seen) {
      const s = scenes[k];
      let lt = t - s.start;
      if (k && lt < 0.4) lt += 0.2 * (1 - E.inOut((lt + 0.32) / 0.72));      // the next scene wakes up while the camera is flying
      for (const n of s.nodes) {
        if (n.kind) { n.v.b = 0; IN[n.kind](n, (lt - n.t0) / n.d); }
        n.v.fade = 1; n.v.blurOut = 0;
        if (n.out != null && lt > n.out) { const p = clamp((lt - n.out) / 0.25); n.v.fade = 1 - p; n.v.blurOut = 10 * p; }
        if (n.dim != null && lt > n.dim) n.v.fade *= lerp(1, 0.32, clamp((lt - n.dim) / 0.3));
        write(n, lt);
      }
      s.anims = s.anims || s.el.getAnimations({ subtree: true });              // CSS @keyframes follow the video clock too
      for (const a of s.anims) { a.pause(); a.currentTime = Math.max(0, lt * 1000); }
      const ctx = { t: lt, dur: s.dur, k: clamp(lt / s.dur), p: (at, d = 0.5, ease = "out") => E[ease]((lt - (typeof at === "number" ? at : s.times[at] ?? (s.times[at] = when(at, s, 0.2)))) / d), at: (w) => s.times[w] ?? (s.times[w] = when(w, s, 0.2)), el: (q) => s.el.querySelector(q), all: (q) => [...s.el.querySelectorAll(q)] };
      for (const f of hooks[s.id] || []) f(ctx);
    }
    for (const f of hooks["*"] || []) f({ t, dur: D.total, k: t / D.total });
  }

  function start(data) {
    D = data; W = D.w; H = D.h; view = document.getElementById("view"); world = document.getElementById("world");
    document.querySelectorAll("#bg > div").forEach((d) => (bgs[d.dataset.name] = d));
    scenes = [...world.querySelectorAll("section")].map((el, i) => ({ el, id: el.id, ...D.scenes[i], times: {}, bg: bgs[el.dataset.bg] ? el.dataset.bg : D.bg }));
    place(); scenes.forEach(build);
    scenes.forEach((s, i) => { if (i) cues.push([s.start - 0.22, s.mv === "through" ? "riser" : "whoosh", s.mv === "through" ? 0.6 : 0.85]); });
    seek(0);
  }

  // long Malayalam words: make the line smaller until its widest word fits
  function fit() {
    world.querySelectorAll("[data-words],.huge,.big,.mid").forEach((el) => {
      const room = Math.min(W * 0.86, el.closest(".stage") ? W : W * 0.86);
      for (let k = 0; k < 40; k++) {
        const ws = el.querySelectorAll(".w"), wide = ws.length ? Math.max(...[...ws].map((w) => w.offsetWidth)) : 0;
        if (wide <= room) break;
        el.style.fontSize = parseFloat(getComputedStyle(el).fontSize) * 0.96 + "px";
      }
    });
    return 1;
  }

  // ---------- what reel.py asks about
  function inspect() {                                                        // layout problems near the end of every scene
    const out = [...new Set(problems)];
    scenes.forEach((s) => {
      seek(s.start + s.dur * 0.72);
      let n = 0;
      s.el.querySelectorAll("*").forEach((el) => {
        const own = [...el.childNodes].some((c) => c.nodeType === 3 && c.textContent.trim());
        if (/^(svg|img|canvas|path|rect|circle)$/i.test(el.tagName)) n++;
        if (!own || el.closest("[data-bleed]") || el.closest("svg") ) { if (own) n++; return; }
        const r = el.getBoundingClientRect(), o = parseFloat(getComputedStyle(el).opacity);
        if (o < 0.05 || r.width < 2) return;
        n++;
        const label = el.textContent.trim().slice(0, 24);
        if (r.left < W * 0.03 || r.right > W * 0.97 || r.top < 0 || r.bottom > H) out.push(`scene "${s.id}": "${label}" runs off the screen (x ${Math.round(r.left)} to ${Math.round(r.right)}, y ${Math.round(r.top)} to ${Math.round(r.bottom)})`);
        else if (H > W * 1.5 && (r.bottom > H * 0.84 || r.top < H * 0.08)) out.push(`scene "${s.id}": "${label}" sits under Instagram's buttons, keep it between y ${Math.round(H * 0.1)} and ${Math.round(H * 0.82)}`);
        if (parseFloat(getComputedStyle(el).fontSize) < 26 * (W / 1080) && !el.closest("[data-tiny]")) out.push(`scene "${s.id}": "${label}" is too small to read (${getComputedStyle(el).fontSize})`);
      });
      if (!n) out.push(`scene "${s.id}" looks empty`);
    });
    document.querySelectorAll("img").forEach((m) => { if (!m.naturalWidth) out.push(`image did not load: ${m.getAttribute("src")}`); });
    return [...new Set(out)];
  }
  Object.assign(window, { onFrame: (id, f) => (hooks[id] = hooks[id] || []).push(f), clamp, lerp, ease: E, letters, __kit: { start, seek, fit, inspect, cues: () => cues, ids: () => scenes.map((s) => s.id) } });
})();
