# News segments

A local news broadcast from a script (Dec 11): your pictures of the set are the first frames, LTX 2.3 speaks the lines in each
anchor's voice, the cut keeps every shot's own sound, and the station graphics are drawn in code over the finished picture,
the same design every time. 16:9, from a 10-second bulletin to a few minutes.

    nightshift news <project dir> news.json --assets <folder with the pictures>
    nightshift -p <project dir> run

or over MCP (an agent such as hexONE): `news_format` (the script format), `news_create(script)`, `pipeline_run`.

## The script

The full format is in `nightshift/news.py` (and `news_format` over MCP). In short:

- **station**: call letters, channel, label, tagline ("LIVE · LOCAL · ALWAYS ON").
- **anchors**: name and title (for name bars; optional), `noun`, `look` (the words LTX gets for them), `voice` with an accent
  (it keeps the voice the same shot to shot: "a serious, articulate voice with an Australian English accent"), `manner`
  (personality shown with the body: "grinning a little too broadly, eyebrows raised"), `sheet`
  (their character sheet, one face on it: the takes are scored against it).
- **sets**: the camera setups, each a picture that becomes the first frame: who is in it, the framing, which side each
  anchor sits on, where the 16x9 window is ("a 16x9 window in the left portion of the frame"), the camera ("static").
- **segments**: in order: the set, the speaker, `say` (the lines, with acting beats in parentheses: "(He pauses, glances
  down at his notes, then back to the camera with a slight smile.)"), what the window shows, a sound effect, the lower third.
- **lower thirds**: a headline strap `{"headline", "sub", "tab": "BREAKING NEWS"}` or an anchor's name and title
  `{"anchor": "dan"}`. Names are optional.
- **ticker**, `ticker_label`, `clock_time`, `live`.

## How a segment becomes shots

- Length comes from the words: about 2.6 words a second, plus a pause per acting beat, plus a breath at each end.
- A segment longer than 9 seconds is cut at sentence ends into shots that move between the speaker's cameras (their
  close-up, the two-shot, back); a short last sentence stays with the shot before it.
- Each shot's prompt follows hexe's working layout: `Style: local news broadcast, realistic lighting. A static medium shot
  captures <who> sitting at a news desk on the left side of the frame. <The window> displays <...>. Ambient sounds of a
  television studio fill the space... The newscaster looks directly into the camera, speaking in <voice>, "<line>" <beat>
  <...>. A subtle whooshing sound effect accompanies the transition of the graphics on the screen.`
- The LTX rewriter is off for news, so the lines reach LTX word for word. The burned-in text check is off too (the set has
  words on it).

## The graphics

`nightshift/overlay/web/news.html`, styled after hexe's references: a logo box (the hexagon channel number and the call
letters), the headline on a deep blue bar with a thin rainbow rule, the second line on a light band, an optional red and
white BREAKING NEWS tab, a ticker with its own label under the logo box, and the bug top right (channel, LIVE, clock). It is
rendered frame by frame in headless Chromium (as the lyric HUD is) and keyed over the cut in finish.

## The open, locked cameras, no music (Dec 11, after the geometry test)

- **Animated open.** The first shot is a 5 s title sequence drawn in code (`overlay/web/news_open.html`): a turning hexagon field, the rainbow hexagon drawing itself, the channel number landing, the call letters and tagline, two shock rings on the sting hits, then a rush into a white flash that cuts to the studio. The sting is made by ffmpeg (a rising tone, two chord hits, sub booms, a noise rush), with no samples. The studio graphics start after it. `"open": false` in the script turns it off.
- **Locked cameras.** Static sets with people use the set picture as first and last frame, like hexe does by hand, and the prompt says "The camera does not move: one continuous shot from the same position." The graphics whoosh no longer uses the word "transition", which seemed to make LTX cut away.
- **No music.** The prompt says it several ways and the negative prompt lists music words. After the pick, faster-whisper finds where each clip's talking starts and ends (cached in `news_speech.json`), and the cut keeps the clip's sound only there (`"speech"` in cut.json, 0.15 s before and 0.3 s after, short fades), over one steady room tone for the whole cut (`"room_tone": -52` dB). A musical `sfx` (theme, sting, jingle) is dropped from the prompt, since the open carries the theme.

## Cuts inside a clip (Dec 12, geometry test 2)

The wide two-shot with Sarah's 6.3 s line came back as: the wide for 2 frames, a close-up of her that LTX made up, the wide again for the last frame (the locked camera keeps the first and last frames, not the middle). Three fixes:
- **Planning:** a line longer than 4.5 s planned on a wide set moves to the speaker's own close-up.
- **Prompt:** wide sets with people say "The shot stays wide from start to end: no close-up and no cut to another angle", and their negative prompt adds close-up, cut to close-up, different camera angle, camera cut, zoom in (a shot's `"negative"` in shots.json is added to the graph's negative).
- **Check:** `qc.inner_cut()` looks at every news clip before the cut (`project.json qc.cuts`, on for news). A cut is a change between two frames that stays (mean change of a small grey copy about 55 on the cut, under 5 for talking and moving screens); a flash that comes and goes is not one. A clip with a cut gets a new take with a new seed, as burned-in text does.

## Sizes, and why talking moved off the wide (Dec 12)

LTX makes 1280x768 (a half-size first pass, 640x384, then its latent upsampler doubles it); the cut takes the middle 1280x720 and the finish scales it 1.5x to 1920x1080. The crop loses nothing and the scale only magnifies what is there. In the wide two-shot a face is about 60 px across in LTX's frame (30 px in the first pass), so expressions and eyes are improvised at that size: Dan's grin in the last shot of geometry test 3 came out with odd eyes. A talking shot on a wide set now moves to a tighter set with the same people (`"framing": "medium"`, same `"who"`) when the script has one; the wide is for the establishing shot and shots without lines.

The finish now re-makes any chunk older than the cut or its overlay chunk: a re-run after the edit was tightened had joined the old picture to the new sound.

## Recurring shows (Dec 12)

KHEXX 6 is a recurring show with Dan Mitchell and Sarah Carter. What stays the same lives in a show file next to the pictures (`khexx6-news/khexx6_show.json` on hexe's PC): station, anchors (look, voice and accent, manner, sheet), sets (every camera picture with who is in it and its framing), style, ticker label, clock, live, open, and `"assets": "."` (the show file's own folder). An episode is just:

```json
{"show": "khexx6", "title": "...", "segments": [...], "ticker": ["...", "..."]}
```

An episode can change one field of an anchor (`"anchors": {"dan": {"manner": "..."}}`) or add a set for itself; any other key it gives wins. By name, a show is found as `<name>_show.json` in the assets folder, or in ComfyUI's output folder and its subfolders. Over MCP, `news_shows()` lists the shows with their anchors and sets, and `news_create` takes an episode.

## Screens and two-shot voices (Dec 14, Zero's fog episode)

Zero's "Fog Confirmed" episode (made with the Dec 11 code) talked six times in the wide two-shot. There LTX drew its own orange news strap with garbled words, turned both side screens into giant "FOG" signs (the screen line said "a system labeled FOG"), replaced the KHEXX desk lettering, and the anchors' voices drifted from their close-up voices. The current code already moves talking to the tighter two-shot and splits long reads. Added now: screen lines lose any words for LTX to draw ("labeled ...", "that reads ...", quoted words) and say "moving pictures only"; the negative adds news banner, chyron, caption bar, subtitles, scrolling text, words on the screens; a two-shot says "Only he speaks; the other anchor stays silent".

## Vertical episodes (Dec 16)

`"aspect": "9:16"` in an episode (or a script) makes a 1080x1920 phone version, built from hexONE's research on vertical newsrooms (Dec 14): a different layout, not a rotated landscape; readable with the sound off; punchline first; one story, about 25-40 s.

- **Pictures:** every set picture is cropped to 9:16 at full height, centered on the anchor's face (YuNet, `models/yunet.onnx`). A two-anchor medium or close set gives each anchor a solo camera (`two_med_dan`, `two_med_sarah`); a two-anchor wide is left out (faces too small); an empty set is cropped at the center for an establishing shot. A set can name `image_v` for a picture made vertical, used as it is; a two-anchor set gives one per anchor, `"image_v": {"dan": "...", "sarah": "..."}`. The KHEXX show has saved vertical pictures in `khexx6-news/vertical/` (Dec 16: the face-centered crops, saved so they can be retouched or replaced).
- **Planning:** solo cameras only. A segment scripted on a two-anchor set goes to the speaker's solo crop of it (the tighter two-shot's, when it was the wide two-shot); long reads move between the speaker's cameras as usual (Dan: dan_cu and two_med_dan; Sarah: sarah_cu, sarah_cu2, two_med_sarah).
- **Open:** the same animation played in 2.5 s, laid out for portrait (logo above, call letters under it), with the sting sped up to match.
- **Graphics:** the same strap, tab, bug and ticker, smaller, moved inside the phone apps' safe area (clear of the top bar, the right-hand buttons and the bottom caption area). Big sound-off captions: the script's words (not Whisper's) a few at a time, timed across each shot's talking. `"captions": false` turns them off; `"captions": true` adds them to a 16:9 episode.
