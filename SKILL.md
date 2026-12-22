---
name: motion-graphics-video
description: Designs a new motion graphics reel for every script or voiceover and delivers an MP4. The AI invents custom animated 3D scenes that match each spoken line, a 3D camera flies between them, and Malayalam or English words appear exactly when they are spoken, with music and sound effects. Use when the user asks for a motion graphics video, reel, short, explainer, animated video or promo, or pastes a video script. Works offline.
---

# Motion Graphics Video

You are the motion designer. For every script you invent new scenes and write them as HTML, CSS and SVG.
`reel.py` films them with a 3D camera, times them to the voice, adds music and sound effects, and makes the MP4.
Do not use an AI video generator and do not load anything from the internet.

## Steps

1. **Set up.** This file is either an installed skill or part of a ZIP that the user attached to the chat. Unzip or copy all its files into
   one working folder, next to the user's script or voice recording. Run `python reel.py doctor`.
   - `use custom scenes`: follow this file.
   - `use the storyboard way`: there is no browser here. Follow `STORYBOARD.md` instead.
   - Something is missing: run the command it prints. If there is no internet, ask the user to turn on "Network access for
     remote computer" in Gemini's task settings (if they have it).
2. **Colour.** If the user did not name colours, ask this one question first: "Which colour? Violet, blue, green, red, orange,
   or your brand colour?" Ask nothing else. Without an answer use violet `#6D3BEB`.
3. **Script.** Use the user's words exactly. If they gave only a topic, write a 25 to 40 second script. Do not invent
   numbers, prices, reviews or claims.
4. **Plan the scenes.** Split the script into 6 to 13 scenes, one idea each, 2 to 5 seconds. For every scene write down:
   the line, **one object that shows its meaning**, and **what that object does on the key word**. See Designing.
5. **Write `reel.html`.** Open `example_reel.html` first to see the technique.
6. **Check:** `python reel.py check reel.html`. Fix everything it reports.
7. **Look:** `python reel.py sheet reel.html` makes `sheet.png` with two frames per scene. Open it and judge it like a strict
   art director: is the object recognisable, big enough, centred, not overlapping the text? Does anything look cut? Improve
   it and look again. Do this at least once.
8. **Render:** `python reel.py render reel.html -o video.mp4`. If it prints `NOT FINISHED` or times out, run the same command
   again until it prints `DONE`. Slow computer: `--quality 720`. If the user wants 4K: `--quality 4k`.
9. **Deliver** the MP4 as a file. Offer one line of changes: a scene, the colours, or their own voice recording.

## Designing

- **Never reuse objects** from the example, from an earlier video, or twice in one video. Design them for this script.
- **Show the meaning, not a symbol.** "Subscription not needed": a bank card is cut in two. "Upload the file": the file drops into
  a tray that counts to 100%. "It makes the video for you": the video comes apart into floating layers. Avoid a plain icon in a circle.
- **The key action happens on the key word.** That timing is what makes it feel professional.
- Build real objects: 4 to 15 shapes, two or three tones of the colour, a soft shadow, rounded corners. Size 450 to 750 px.
- Use depth in at least a third of the scenes: cubes from six faces, rings of cards, tilted layers, pages that turn.
- Screen text is short: 2 to 5 words from the line, the key word in `<em>`. Never the whole sentence.
- Change the rhythm: different backgrounds, camera moves and entrances. One `dark` and one `accent` scene per video is enough.
- First scene: something moves in the first half second, and the strongest words are on screen by one second.
- Last scene: the call to action with the user's keyword or handle.

## The file

```html
<script type="application/json" id="reel">
{"format": "9:16", "accent": "#6D3BEB", "accent2": "#FF7AB6", "bg": "glow", "music": "tech", "voice": "voice.mp3"}
</script>
<style> #price .tag { ... } </style>
<section id="price" data-vo="The spoken words of this scene" data-bg="dots" data-move="right" data-cue="hit@words">
  <div class="stage" data-in="drop" data-at="0" data-loop="swing"> your object </div>
  <div class="big" data-words>Short <em>text</em></div>
</section>
<script> onFrame("price", (s) => { ... }); </script>
```

Settings: `format` (`9:16`, `4:5`, `1:1`, `16:9`), `accent`, `accent2`, `ink` (text), `background` (default white), `bg` (default background),
`music` (`tech`, `chill`, `upbeat`, `dramatic`, `none`) or `music_file`, `voice` (optional), `"sfx": false`.

### Scenes

Each scene is one `<section>` with an `id`. Its content is centred in a column; the frame is 1080 x 1920 for 9:16.

- `data-vo`: the words spoken in this scene. All scenes together are the full script, in order. Scene lengths follow from it.
  For a scene without words use `data-duration="2"`.
- `data-bg`: `clean`, `glow`, `dots`, `grid`, `dark`, `accent`. In `dark` and `accent` the colour variables switch by themselves.
- `data-move`: how the camera flies here: `right`, `left`, `up`, `down`, `turn`, `back`, `through` (dives into the next scene; once or twice).
- `data-cam`: what it does during the scene: `drift` (default), `push`, `pull`, `orbit`, `tilt`, `still`.
- `data-cue`: sounds at moments: `"click@word, ding@1.4"`. Sounds: whoosh pop tick key click hit riser ding wrong.

### Times

Every time can be seconds from the start of the scene (`1.2`) or a word of its `data-vo` (`Upload`, `Upload+0.3`, `Upload-0.1`,
second time: `Upload#2`). Use words: then the animation stays in sync with the voice.

### Animation without code

- `data-in`: `fade pop spring rise drop left right depth near flip flipx grow growy wipe draw type count`. With `data-at` and `data-dur`.
  `draw` draws SVG lines, `type` types text, `count` counts up to the number in the element (`data-from`).
- `data-loop`: `float spin pulse swing sway blink`, with `data-speed`. `data-out`: when it leaves. `data-dim`: when it fades back.
- `data-words` on text: every word appears when it is spoken. `data-words="near"` or `"depth"` changes the entrance.
- `data-z="120"`: closer to the camera. CSS `@keyframes` also work: their time starts with the scene.

### Animation with code

`onFrame("id", (s) => { })` runs for every frame and must set styles only from the time:
`s.t` (seconds in the scene), `s.k` (0 to 1 over the scene), `s.dur`, `s.at("word")` (its time), `s.p(when, length, "out")` (progress 0 to 1; easings
`out inOut back spring linear`), `s.el(css)`, `s.all(css)`. Also `clamp(v)`, `lerp(a, b, p)`.
No `Math.random`, `Date.now`, timers or CSS transitions: each frame is drawn on its own, in any order.

### Ready styles

Text: `.huge .big .mid .small`, `<em>` for the accent colour. Boxes: `.card .pill .row`. `.stage` holds a 3D object (children keep their depth),
`.abs` is position absolute. Colours: `var(--accent) --accent2 --ink --bg --on (text on accent) --soft --card --line --dim --shadow`.
Fonts for Latin and Malayalam are built in, `Mono` for code. Emoji and other scripts have no font: draw with SVG instead.
An element with `data-in`, `data-loop` or `data-z` uses the CSS properties translate, rotate, scale, opacity and filter; put your own movement in `transform`.

### Keep in mind

- Text stays between y 200 and y 1560 and 60 px from the sides: Instagram's buttons cover the rest.
- Set a fixed width and height on every `.stage`, and place its parts with `.abs`.
- If tilted parts inside one `.stage` look cut in `sheet.png`, add `--accurate` to `sheet` and `render` (exact 3D, slower).

## Voice

- The user's recording: put it next to `reel.html` and set `"voice": "voice.mp3"`. The script finds every word by itself. The `data-vo` texts
  must match what is said. Or one file per scene: `data-voice="scene1.mp3"`.
- If you have a tool that makes speech files, you may use it. Never imitate a real person.
- Without a voice the video has music, sounds and text. Say so when you deliver, and offer to add a recording.

## If something goes wrong

- `ERRORS` and `WARNING` lines name the scene. Fix them in `reel.html`.
- The page script fails: the message shows the faulty line. Run `check` after every change.
- Memory or browser errors: run again with `--workers 1`.

Made by @rinskuruvila.ai. Fonts: Inter, Noto Sans Malayalam and JetBrains Mono (SIL Open Font License 1.1, full text under `license` in `fonts.json`).
