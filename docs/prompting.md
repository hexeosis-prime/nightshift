# Prompting the three models

The short version. The full guides, built from hexe's Nov 18 prompting guides and component banks and this month's tests:

- [FLUX 3 images](guides/flux3-images.md): settings, the five prompt slots, character sheets, frames made from the sheet,
  the lighting test
- [LTX 2.3 video](guides/ltx-2.3-video.md): screenplay order, frame conditioning, lip-sync, NAG negatives, what LTX
  invents, runtime
- [MiniMax Music 3](guides/minimax-music-3.md): the caption's three paragraphs, lyrics and ghost timelines, background
  beds, ranking takes
- [Component banks](guides/component-banks.md): ready-made lines for every slot, the 36-location backlot, negatives by
  use

## FLUX 3 (character sheets, first frames, stills, edits)

- **Distilled model, 15-16 steps, cfg 1.** At cfg 1 the negative prompt is skipped, so say what you want instead of what
  you don't: "a plain unprinted white tee", "her hands are empty".
- **Frames come straight from the character sheet** (the sheet as the first reference, the prompt describing the new
  shot). The default layout puts the place and where its light comes from first, then the person in that light, then
  hexe's identity block, ending "as if it were another photograph of the exact same person in a different situation".
- **Light gets its own sentence**: the sources, which side, their color, how much shadow. Light in the action words is
  ignored; a style image copies its light into every shot.
- **Keep the original three-panel sheet.** Sheets made from sheets lose the face.

## LTX 2.3 (video)

- **The LTX 2.3 guide's six parts, one flowing present-tense paragraph** (ltx.io prompt guide, Dec 11): the shot (scale
  and genre), the scene (light, palette, texture, atmosphere), the action as a sequence, the character (age, hair,
  clothes, emotion shown by the body, never named), the camera (how and when it moves, and how the subject looks after),
  the audio last. With a first frame, describe the motion and leave out what the frame already shows. Longer clips need
  longer prompts, about one action per 2-3 seconds, or LTX rushes the action. Studio projects lay prompts out this way
  (`"ltx_prompt": "structured"`, `build.ltx_text`): shot, the setup's motion prompt, the light, a further beat for clips
  over 6 s, the audio.
- **hexe's LTX rewriter** (vid_ltx, Dec 11, `ns_use_prompt_rewrite`): the LTX text encoder reads the first frame and the
  prompt and writes the caption, with a system prompt from the same guide. On in Studio projects (`"ltx_rewrite": true`;
  per shot `"rewrite"`); what it wrote is kept in log.jsonl (`texts`). Dec 11 A/B (scripts/ltx_ab.py, 3 shots, same
  frames and seeds): structured + rewriter did the whole action (the turn, the clap, the look back) and kept the light;
  the rewriter given only the short November prompt invented the rest ("as the sun sets... golden light... seagulls" in a
  dawn scene) and let a singer turn away from the camera. So the rewriter gets the structured prompt, plus one line of
  ours: keep the shot scale, the time of day, the light and the place it was given.
- **Always say the shot size and what the camera does**, including "locked off". A real lock-off needs the same image as
  first and last frame.
- **LTX invents whatever enters the frame later**: a hand coming into view holds a microphone, a pan finds a wall that
  wasn't there. Say what enters, show it in the first frame, or pin the end with a last frame.
- **A singer's closed hand becomes a microphone**, even with "Nothing in her hands" in the prompt and "microphone" in the
  negatives (Nov 20: empty fists in the first frame, a microphone by the third second). Say what the hands are: "hands
  relaxed and open" in the still, "her hands stay empty, fingers relaxed" in the video. Don't overdo it: "palms visible
  when they move" turned every shot into the same open-palms gesture (Nov 21).
- **Moving light is a reveal too**: "a band of light sweeps across her face" became a flare blob floating over her hair.
  Keep the light as the first frame has it.
- **Negatives are live** (the graph runs NAG): keep them short and aimed at defects you've seen.
- **Sound words can become pictures**: "birdsong" puts birds in wide shots.

## MiniMax Music 3 (the song)

- **Caption = three paragraphs and a timeline**: global metadata (specific genre, BPM and key, mood, studio sound),
  vocal details (who sings and how it's treated), arrangement (drums, low end, melodic bed), then tagged sections with
  (cues) and lyrics.
- **Ask for treatment positively**: "lush hall reverb, nothing distorted" rather than "erosion" or "granular".
- **Two singers need a casting note in capitals** at the top and the singer named in each section tag.
- **Instrumentals still get a ghost timeline**; beds under voice get the flat-dynamic-profile sentence.
- **Render four seeds and read the lyric coverage** before listening.
