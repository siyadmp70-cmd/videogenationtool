# The storyboard way (no browser needed)

Use this only when `python reel.py doctor` says there is no browser. You fill in ready-made scenes in a JSON file and
`make_video.py` draws them.

1. Write `story.json`. A full example of each look is at the end of this file.
2. `python make_video.py check story.json`: fix every error.
3. `python make_video.py sheet story.json`: open `sheet.png` and look at every scene.
4. `python make_video.py render story.json -o video.mp4`. If it says `NOT FINISHED`, run the same command again.

## Two looks

**White studio (default).** Themes `white-violet`, `white-blue`, `white-green`, `white-red`, `white-orange`.
A 3D camera flies from scene to scene. The text on screen is big and carries the message, so captions are off.
Build it mostly from `prop` and `text` scenes, with one or two of `prompt`, `notify`, `flow`, `list`, `counter`, `bars`, `phone`.

**Dark neon.** Themes `lime`, `ocean`, `violet`, `sunset`, `rose`, and `paper` (light). Cards and icons with word-by-word
captions. `text`, `prop` and `notify` do not exist here. Scene 1 is `hook`.

## Rules for a good video

- 7 to 13 scenes, 2 to 5 seconds each. One idea per scene.
- White look: scene 1 is `text` with the strongest line of the script. Never show the same prop twice.
  Choose the prop that means what the voice says (time: `clock`, free or price: `coin`, safe: `lock`, fast or start: `rocket`).
- Screen text is 2 to 5 words per line, 1 or 2 lines with a prop, up to 3 without. Take the key words from the `vo` of that
  scene, spelled the same way: then each word appears exactly when it is spoken.
- Put the one key word or phrase in `{curly braces}`. It gets the colour. One per scene.
- The last scene is `cta`.
- `vo` holds the spoken words of that scene. All the `vo` texts together are the full script, in order.
- Only Latin and Malayalam letters have fonts. Emoji are removed. Use props and icons instead.

## storyboard

```json
{
  "title": "short label shown at the top",
  "format": "9:16",
  "theme": "white-violet",
  "accent": "#6D3BEB",
  "music": "tech",
  "watermark": "@handle",
  "scenes": [ ... ]
}
```

- `format`: `9:16` (reels, shorts), `4:5`, `1:1`, `16:9` (YouTube)
- `theme`: see Two looks. `accent` is optional: the user's brand colour as hex. Leave it out to use the theme's own colour.
- `music`: `tech`, `chill`, `upbeat`, `dramatic`, `none`. Or `"music_file": "song.mp3"` if the user sent a track.
- Optional switches: `"captions"` and `"hud"` (top bar), on in the dark look and off in the white look, and `"sfx": false`

### Scene types

Every scene takes `type`, `headline`, `vo`, and optionally `duration` (seconds, only without a voice file).

| type | use it for | fields |
|---|---|---|
| `text` (white) | big spoken words | `lines` (1 to 4): text, or `{"text","small":true}`. No headline |
| `prop` (white) | a 3D object with text under it | `prop` (see below), `lines` (1 or 2), and for some: `label`, `value`, `labels`, `icon` |
| `notify` (white) | notifications dropping in | `items` (2 to 4): `{"text","sub","icon","cue"}` |
| `hook` | first scene, dark look | `icon`, `tags` (up to 4 short labels) |
| `kinetic` | big words, full screen | `lines` (2 to 4, use `{}` on a key word). No headline |
| `list` | features, tips, mistakes | `items` (2 to 5): text, or `{"text","sub","icon","mark","cue"}`. `mark`: `check`, `cross`, `number` |
| `step` | one step of a how-to | `number`, `icon`, `title`, `sub` |
| `prompt` | typing into an AI or a search box | `text`, `button`, `progress`, `result`, `label` |
| `counter` | one number | `value` (a number), `prefix`, `suffix`, `label`, `percent` (ring, 0 to 100), `note` |
| `compare` | before and after, A or B | `left` and `right`: `{"title","points":[up to 4],"icon","cue"}`. Left is the bad one |
| `bars` | compare numbers | `items`: `{"label","value","highlight":true}`, plus `prefix`, `suffix` |
| `phone` | a chat | `name`, `messages`: `{"from":"me" or "them","text"}` (up to 5) |
| `flow` | how it works | `items` (2 to 4): `{"text","icon"}` |
| `image` | a picture from the user | `path` |
| `cta` | last scene | `keyword` (word to comment) or `button` (text), `handle`, `note` |

Props: `phone` (`icon`), `laptop`, `clock`, `calendar` (`value` = the number it flips to, `label`), `files` (`labels`: up to 3 short
names), `folder`, `waveform` (voice, audio), `play` (video), `bell` (`value`), `coin` (`label`, default the rupee sign), `lock`, `rocket`, `search`,
`chart`, `check`, `skill` (`label`).

`cue`: a word from this scene's `vo`. The item appears exactly when that word is spoken. Use it in
`list`, `flow`, `bars`, `kinetic` and `compare`.

Icons: check cross play spark mic file search bolt heart chat clock user video music code upload
download star lock money chart phone gear globe

## Voice

- One recording of the whole script: `"voice": "voice.mp3"` at the top level. The script finds the pauses
  and sets scene times and captions itself. The `vo` texts must match what is said, in the same order.
- One file per scene: `"voice": "scene1.mp3"` inside each scene.
- Scene lengths then follow the voice, so leave `duration` out.
- Only use the user's own recording or a normal synthetic voice. Do not imitate a real person.

## Example, white look

```json
{
  "title": "Gemini motion video",
  "format": "9:16",
  "theme": "white-violet",
  "music": "tech",
  "scenes": [
    {"type": "text", "lines": [{"text": "വീഡിയോ എഡിറ്റിങ്", "small": false}, {"text": "{അറിയില്ലേ?}"}], "vo": "വീഡിയോ എഡിറ്റിങ് അറിയില്ലേ?"},
    {"type": "prop", "prop": "laptop", "lines": ["Software {വേണ്ട!}"], "vo": "ഇനി Software വേണ്ട!"},
    {"type": "prop", "prop": "skill", "lines": ["ഒരു {Free Skill} മതി"], "vo": "ഒരു Free Skill മതി."},
    {"type": "prompt", "headline": "നിങ്ങളുടെ {Script} നൽകൂ", "label": "GEMINI TASKS", "text": "Make a reel from this script", "button": "Send", "progress": "Rendering", "result": "video.mp4", "vo": "Gemini-ക്ക് നിങ്ങളുടെ Script നൽകൂ. ബാക്കി Gemini ചെയ്തോളും!"},
    {"type": "prop", "prop": "clock", "lines": ["{മിനിറ്റുകൾക്കുള്ളിൽ}", "Video റെഡി"], "vo": "മിനിറ്റുകൾക്കുള്ളിൽ Video റെഡി!"},
    {"type": "notify", "headline": "എല്ലാം {ഉണ്ട്}", "items": [{"text": "3D Camera", "sub": "Scenes fly past", "icon": "video"}, {"text": "Music", "sub": "Made for your video", "icon": "music"}, {"text": "Sound effects", "sub": "On every move", "icon": "bolt"}], "vo": "3D Camera, Music, Sound effects എല്ലാം ഉണ്ട്."},
    {"type": "cta", "headline": "Skill {വേണോ?}", "keyword": "VIDEO", "handle": "@yourname", "note": "Here is your skill link", "vo": "ഈ Skill വേണോ? VIDEO എന്ന് Comment ചെയ്യൂ. ഞാൻ DM ചെയ്യാം!"}
  ]
}
```

## Example, dark look

```json
{
  "title": "Gemini motion video",
  "format": "9:16",
  "theme": "lime",
  "music": "tech",
  "scenes": [
    {"type": "hook", "headline": "Motion graphics with {Gemini Free}", "icon": "video", "tags": ["No editor", "Free plan", "Script to video"],
     "vo": "Gemini Free Plan മാത്രം മതി! ഇനി Motion Graphics Videos Create ചെയ്യാം!"},
    {"type": "flow", "headline": "How it {works}", "items": [{"text": "Script", "icon": "file"}, {"text": "Gemini", "icon": "spark"}, {"text": "Video", "icon": "play"}],
     "vo": "നിങ്ങളുടെ Script Gemini ഒരു Video ആക്കി മാറ്റും."},
    {"type": "step", "number": 1, "icon": "upload", "headline": "Upload the {skill}", "title": "Skills → Upload", "sub": "Choose the zip file you received",
     "vo": "ആദ്യം ഈ Skill Upload ചെയ്യുക."},
    {"type": "prompt", "headline": "Paste your {script}", "text": "Make a 30 second motion graphics video from this script", "button": "Run", "progress": "Rendering", "result": "video.mp4 is ready",
     "vo": "ഇനി നിങ്ങളുടെ Script നൽകുക. ബാക്കി Gemini ചെയ്തോളും!"},
    {"type": "kinetic", "lines": ["Visuals", "Music", "{Sound} effects"], "vo": "Visuals, Music, Sound effects!"},
    {"type": "compare", "headline": "Old way or {new way}?", "left": {"title": "Manual", "points": ["Hours of editing", "Paid software", "Keyframes"]}, "right": {"title": "Gemini", "points": ["One prompt", "Free plan", "MP4 file"]},
     "vo": "മണിക്കൂറുകൾ നീളുന്ന Editing ഇനി വേണ്ട. ഒരു Prompt മതി."},
    {"type": "cta", "headline": "Want the {free skill}?", "keyword": "VIDEO", "handle": "@yourname", "note": "Here is your skill link",
     "vo": "Follow ചെയ്ത് VIDEO എന്ന് Comment ചെയ്യൂ. ഞാൻ DM ചെയ്യാം!"}
  ]
}
```
