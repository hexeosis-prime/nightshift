# Troubleshooting

**ComfyUI "stalls": the job shows as running, the GPU fans go quiet, nothing happens.** It happened on long LTX jobs,
especially a 225-frame first/last-frame shot (three times in a row). The watchdog listens to ComfyUI's own progress messages
(its websocket: a tick per sampler step, a message per node, decode progress) and interrupts a running job after
`watchdog.progress_stall_minutes` (10) with no sign of life and no line in the log, or when it runs past its time limit;
then it re-queues it once. Without the websocket (an old ComfyUI, a proxy in the way) it falls back to log silence alone
(needs `comfy.dir`). If the same shot stalls again: shorten it (fflf at 185 frames or under on 24 GB), or render it with the
lip-sync graph, which handled the same length.

**The run went quiet between steps.** `nightshift status` (MCP: `pipeline_status`, Studio: the project view) reports
`health`: running, rendering, waiting at a checkpoint, failed (the step, and the shot and field when it is about one),
stopped (the process ended mid-step: run again, finished renders are kept) or stalled (nothing for
`watchdog.idle_minutes`, 20, with nothing queued on ComfyUI: stop and run again).

**"shots.json has N problem(s)".** The shot list is checked before anything renders, and when an agent writes it
(`write_doc`, `patch_shot` refuse a bad value). Each problem names the shot and the field: fix those and run again.

**CUDA out of memory.** Usually something else is on the GPU: another app, a second ComfyUI job you started by hand, a local
LLM. The watchdog frees ComfyUI's memory and retries once. If it keeps happening, restart ComfyUI and keep the GPU to itself
while a pass renders.

**"Fault failed: 2" / "VRAM Allocation failed (non OOM)" / "device not ready".** ComfyUI's dynamic VRAM loader couldn't
map memory at that moment (seen once in an LTX text encoder, Nov 18; the next jobs rendered fine). The watchdog treats it like
an out-of-memory: frees memory and queues the job again once. If a shot still has no clip, `run` stops at the cut with
"shot sNN has no src in the cut"; run it again and only that shot is rendered.

**A job sits at "Model Initializing", 0 steps, for minutes.** It happens often on the 3090: the sampler starts, loads its
model and never takes a step. A healthy first step (model loading included) takes under two minutes, so a sampler with no
step after `watchdog.first_step_minutes` (3) and no other sign of life is stopped, ComfyUI's memory is freed and the job is
queued again; this hang gets one extra try. Every watchdog stop is written to `_stalls.jsonl` in the projects folder (the
job, its kind and length, what rendered just before, free RAM and VRAM at that moment): when a few have gathered, read it
for what they share. By Dec 11, 17 stops, 12 of them on one project's first/last-frame shots, some needing 3-4 tries;
every one with 4-7 GB of the PC's 64 GB of RAM free and 1-3 GB of VRAM. Something holds most of the RAM between jobs (most
likely ComfyUI keeping models in memory): a ComfyUI restart before a long run, or its memory options, are the next thing to
try.

**A colored stripe down the right edge of a vertical video.** Every 9:16 finish before Nov 21 had its last 8 pixel columns
(1072-1079) filled with one flat wrong color: teal, yellow or black, changing with the shot. The cut (`out/passNN_cut.mp4`)
is clean; the Windows ffmpeg build garbled the tail of a 1080-wide row in the grade. The finish now widens the frame to 1088
with its own edge pixels and crops back. To fix an older pass, move its `out/passNN_parts/` aside and run the finish again.

**Jobs "lost" after a ComfyUI restart.** Queued jobs don't survive a restart. `nightshift watch` notices they're gone and
re-queues them; `nightshift status` shows what is open.

**A file you replaced comes back old.** Sync tools and remote file bridges can hand back a cached copy when a file is written
to the same path twice. Write fixes under a new name (`_v2`) instead of overwriting, and check (size, checksum) before you
trust a copy.

**Text, subtitles, logos in a take.** Quoted lyrics in the prompt can burn in as subtitles: `"no_lyric": true`. Logos on
clothing: "plain, no lettering or print" in the outfit, and `logo, text on clothing` in `negative_extra`.

**The end of an fflf take pops (hair snaps, the face morphs in the last frames).** The last frame differs from where the
motion was going. Take the last frame from the take itself (techniques.md: self-consistent last frames).

**A 720p still won't go into a 768-high render.** `nightshift.takes.pad_mirror` pads it to 1280x768 by mirroring the edges.

**Face scores of `--` / None.** No face found (profile, small, dark). Score a different frame, or ignore the score for that shot.

**Every take in clips/ shows up twice.** LTX's save node can write a separate `-audio.mp4`; Nightshift ignores those.

**`nightshift doctor` says a node type is missing.** Install the pack (docs/workflows.md) or point that job at your own graph.

**The overlay renders without fonts.** Run `npm install` in `nightshift/overlay/web`. Chromium not found: `npx playwright
install chromium`, or set `NIGHTSHIFT_CHROME` to a Chrome/Chromium executable.

**Windows paths.** ComfyUI reports subfolders with backslashes; Nightshift normalises them. Keep project names free of
spaces to keep ffmpeg concat lists simple.

**`comfy validate` says the fflf graph's image and audio loaders "feed no output node".** They feed rgthree Any Switch
nodes, which validators can't trace through. The graph runs fine.
