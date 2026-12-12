"""One pass, end to end, with the human in the loop or not.

    song -> analyze -> timeline -> stills -> sheetedits -> videos -> pick -> cut -> overlay -> finish

director mode (default): the run stops at checkpoints and leaves a review packet in review/:
    song_pick      the rendered songs, with how much of the lyric sheet each one actually sings
    stills_review  contact sheets of first frames, ranked by face match
    takes_review   contact sheets of every take; the cut already points at the best-scoring one
    pass_review    out/passNN.mp4 + a numbered review copy + passNN_notes.md
  The director answers in notes; the agent patches shots.json / cut.json (or new stills), and `nightshift run`
  again only renders what changed. If the first pass is loved, the first pass is the final pass.
yolo mode: no stops. The agent picks the song with the best lyric coverage, the identity edit and the take with the
  best face match, and delivers a finished pass.

Every step is idempotent: it skips shots whose renders already exist, so re-running after a fix is cheap.
"""
import json
import os
import time

from . import build as B
from . import comfy as C
from .project import Project

STEPS = ["sheets", "song", "analyze", "timeline", "stills", "sheetedits", "videos", "check", "pick", "cut", "overlay", "finish"]
CHECKPOINTS = {"song": "song_pick", "sheetedits": "stills_review", "pick": "takes_review", "finish": "pass_review"}
LOOKS = ("sheets_review", "outfits_review")      # character looks: approved once, kept across passes


class Stop(Exception):
    pass


class Paused(Exception):
    """run(..., seconds=N) ran out of time while ComfyUI still has jobs: run again to carry on."""


class StepError(RuntimeError):
    """A step failed: the message names the step (and the shot and field when it is about one)."""


IDLE_MINUTES = 20      # no event and no ComfyUI job for this long while a step runs = looks stalled


def _beating(project, on_event):
    """on_event that also leaves a heartbeat (heartbeat.json: time, last message, process id) for health()."""
    def ev(msg):
        try:
            project.save("heartbeat.json", {"t": time.time(), "msg": str(msg)[:300], "pid": os.getpid()})
        except OSError:
            pass
        return on_event(msg)
    return ev


def _pid_alive(pid):
    if not pid:
        return None
    try:
        if os.name == "nt":            # os.kill(pid, 0) would terminate the process on Windows
            import subprocess
            out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True).stdout
            return str(pid) in out
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def health(project, idle_minutes=None, alive=None):
    """Is the pass healthy? status: idle | running | rendering | waiting | failed | stopped | stalled | done, with
    "advice" for anything a person has to act on. alive: whether the process running the pass is alive, when the caller
    knows (the Studio's thread); otherwise the heartbeat's process id is checked."""
    st = state(project)
    if st.get("waiting"):
        return {"status": "waiting", "checkpoint": st["waiting"]["checkpoint"], "since": st["waiting"].get("since")}
    if st.get("error"):
        e = st["error"]
        return {"status": "failed", "step": e.get("step"), "error": e.get("message"), "since": e.get("t"),
                "advice": "fix what the error names, then run again: finished renders are kept"}
    step = st.get("step")
    if step in (None, "done"):
        return {"status": "done" if step == "done" else "idle"}
    hb = project.load("heartbeat.json", {}) or {}
    if alive is None:
        alive = _pid_alive(hb.get("pid"))
    marks = [hb.get("t") or 0]
    for f in ("queue.json", "state.json"):
        if os.path.exists(project.path(f)):
            marks.append(os.path.getmtime(project.path(f)))
    quiet = time.time() - max(marks)
    out = {"step": step, "quiet_minutes": round(quiet / 60, 1), "last": hb.get("msg")}
    if alive is False:
        return dict(out, status="stopped", advice="the run ended in the middle of a step (closed, crashed or the machine "
                                                   "restarted): run again to carry on, finished renders are kept")
    from . import comfy as C
    if any(j["status"] in ("queued", "running") for j in C.load_state(project)["jobs"]):
        return dict(out, status="rendering")      # ComfyUI jobs are the watchdog's to judge
    limit = (idle_minutes or project.cfg["watchdog"].get("idle_minutes") or IDLE_MINUTES) * 60
    if quiet > limit:
        return dict(out, status="stalled", advice=f"nothing has happened for {quiet / 60:.0f} min in the {step} step "
                                                  "and ComfyUI has nothing queued: stop and run again to restart the step")
    return dict(out, status="running")


_DEADLINE = {}


def _remaining(project):
    d = _DEADLINE.get(project.root)
    return None if d is None else max(1.0, d - time.time())


def _watch(project, on_event):
    res = C.watch(project, timeout_s=_remaining(project), on_event=on_event)
    if res.get("open"):
        raise Paused(f"{len(res['open'])} job(s) still rendering")
    return res


def state(project):
    st = project.load("state.json", None) or {}
    for k, v in (("pass", 1), ("done", []), ("waiting", None), ("history", [])):
        st.setdefault(k, v)        # a state.json written by hand or by an older run may lack any of these
    return st


def save_state(project, st):
    project.save("state.json", st)


def _pass_name(st):
    return f"pass{st['pass']:02d}"


def _run_jobs(project, paths, on_event):
    if not paths:
        return
    on_event(f"rendering {len(paths)} job(s)")
    C.submit(project, paths)
    res = _watch(project, on_event)
    if res["failed"]:
        on_event(f"{len(res['failed'])} job(s) failed: " + "; ".join(f"{f['job']}: {f['error']}" for f in res["failed"][:5]))


def _shots(project):
    return project.shots("shots_resolved.json" if os.path.exists(project.path("shots_resolved.json")) else "shots.json")


def _checkpoint(project, st, step, on_event, packet, name=None, even_in_yolo=False):
    name = name or CHECKPOINTS.get(step)
    if not name or (project.cfg.get("mode") == "yolo" and not even_in_yolo):
        return
    if name in st.get("approved", []):
        return
    st["waiting"] = {"checkpoint": name, "packet": packet, "since": time.strftime("%Y-%m-%d %H:%M"), "since_ts": time.time()}
    save_state(project, st)
    on_event(f"CHECKPOINT {name}: review {', '.join(packet) if packet else '(see review/)'} then run `nightshift continue`")
    raise Stop(name)


# ---- steps -------------------------------------------------------------------------------
def step_sheets(project, st, on_event):
    """Character sheets before anything else. Stops for the director (and in yolo mode too while sheets.approve is on)."""
    if news(project):
        return []                                      # news: the anchors' sheets come with the script
    from . import sheets as SH
    k = SH.cfg(project)
    from . import director as D
    need = [(ch, ws) for ch, ws in SH.worlds(project).items() if any(not SH.sheet_path(project, ch, w) for w in ws)]
    if not need:
        D.settle_look(project, st, on_event)          # back at the look (Phase 2): another sheet chosen redoes its frames
        return []
    stop = project.cfg.get("mode") != "yolo" or k["approve"]
    for phase, name in ((0, "sheets_review"), (1, "outfits_review")):
        todo = []
        for ch, ws in need:
            if phase == 0:
                todo.append((ch, ws[0], None))
            else:
                first = SH.sheet_path(project, ch, ws[0])
                todo += [(ch, w, project.path(first)) for w in ws[1:] if first]
        todo = [(ch, w, prim) for ch, w, prim in todo if not SH.sheet_path(project, ch, w)]
        if not todo:
            continue
        jobs = []
        for ch, w, prim in todo:
            if not SH.candidates(project, ch, w):
                jobs += SH.build(project, ch, w, primary=prim)
        _run_jobs(project, jobs, on_event)
        if stop and name not in st.get("approved", []):
            packet = [g for g in (SH.sheet_grid(project, ch, w) for ch, w, _ in todo) if g]
            on_event("pick a sheet with `nightshift sheets pick <character> <world> <file>`; anything not picked gets the best-scoring one")
            _checkpoint(project, st, "sheets", on_event, packet, name=name, even_in_yolo=True)
        for ch, w, _ in todo:                         # approved (or yolo): anything still unpicked gets the best candidate
            if SH.sheet_path(project, ch, w):
                continue
            ranked = SH.rank(project, ch, w)
            if ranked:
                SH.pick(project, ch, w, ranked[0]["file"])
                on_event(f"sheet {ch} / {w}: {ranked[0]['file']} ({ranked[0]['by']} {ranked[0]['score']})")
    D.settle_look(project, st, on_event)
    return []


def step_song(project, st, on_event):
    if news(project):
        return []                                      # news: LTX speaks the lines; there is no song
    from . import director as D
    from . import lyrics, song
    try:
        song.song_path(project)
        D.settle_song(project, st, on_event)       # back at the song (Phase 2): another song re-times the video
        return []
    except FileNotFoundError:
        pass
    rendered = project.renders("songs", "*.mp3") + project.renders("songs", "*.wav") + project.renders("songs", "*.flac")
    if not rendered:
        seeds = project.cfg.get("song_seeds", [101, 202, 303, 404])
        _run_jobs(project, song.build_jobs(project, seeds, max_seconds=project.cfg.get("song_max_seconds")), on_event)
        rendered = project.renders("songs", "*.mp3") + project.renders("songs", "*.wav") + project.renders("songs", "*.flac")
    if not rendered:
        raise RuntimeError("no songs rendered; check ComfyUI and the song workflow")
    if lyrics.instrumental(project):         # nothing sung to check: the songs are offered in render order
        rows = [{"file": project.rel(f), "lyric_coverage": None} for f in rendered]
        project.save("review/songs.json", {"songs": rows, "instrumental": True})
        if project.cfg.get("mode") == "yolo":
            song.choose(project, rows[0]["file"])
            on_event(f"picked {rows[0]['file']} (instrumental)")
            return []
        _checkpoint(project, st, "song", on_event, ["review/songs.json"] + [r["file"] for r in rows])
        _default_song(project, rows, on_event)
        return []
    rows = rank_songs(project, on_event, rendered)
    if project.cfg.get("mode") == "yolo":
        song.choose(project, rows[0]["file"])
        on_event(f"picked {rows[0]['file']}")
        return []
    _checkpoint(project, st, "song", on_event, ["review/songs.json"] + [r["file"] for r in rows])
    _default_song(project, rows, on_event)
    D.settle_song(project, st, on_event)
    return []


def _seconds(f):
    from .assemble import duration
    try:
        return round(duration(f), 2)
    except Exception:
        return None


def song_rank(target=None, full=0.95, long_enough=0.8):
    """Sort key for song takes: (sings the sheet and long enough), coverage, clarity."""
    def key(r):
        cov, sec = r.get("lyric_coverage") or 0, r.get("seconds")
        ok_len = not target or sec is None or sec >= long_enough * target
        return (-(cov >= full and ok_len), -cov, -(r.get("clarity") or 0))
    return key


def rank_songs(project, on_event=print, rendered=None):
    """Every rendered take, transcribed once and ranked -> review/songs.json. Takes that sing (nearly) the whole sheet AND
    run at least 80% of the asked length come first, then by coverage, then clarity. Nov 21 upbeat run: at 120 BPM the
    takes ran 34, 26.5 and 23.7 s for a 40 s brief, and the clearest one (26.5 s) made a 26-second video."""
    from . import lyrics
    rendered = rendered or (project.renders("songs", "*.mp3") + project.renders("songs", "*.wav") + project.renders("songs", "*.flac"))
    sheet = lyrics.sheet_lines(open(project.path("song", "lyrics.txt"), encoding="utf-8").read())
    rows = []
    for f in rendered:
        wj = project.path("review", os.path.basename(f) + ".words.json")
        if not os.path.exists(wj):
            lyrics.transcribe(f, wj, lines=sheet)
            heard = json.load(open(wj))["words"]
            on_event(f"song {os.path.basename(f)}: sings {lyrics.coverage(sheet, heard):.0%} of the lyric sheet "
                     f"(clarity {lyrics.clarity(sheet, heard):.2f})")
        heard = json.load(open(wj))["words"]
        rows.append({"file": project.rel(f), "lyric_coverage": lyrics.coverage(sheet, heard), "clarity": lyrics.clarity(sheet, heard),
                     "seconds": _seconds(f)})
    rows.sort(key=song_rank(project.cfg.get("song_max_seconds")))
    project.save("review/songs.json", {"songs": rows})
    return rows


def _default_song(project, rows, on_event):
    """Approved without picking a song (Nov 19 walkthrough: the run stopped with "no song chosen yet"): take the top one."""
    from . import song
    try:
        song.song_path(project)
    except FileNotFoundError:
        song.choose(project, rows[0]["file"])
        on_event(f"no song picked: using the top-ranked take, {rows[0]['file']}")


def _vocal_stem(project, on_event):
    """The song's vocals alone (MelBand RoFormer in ComfyUI, a few seconds), so Whisper times the words on the voice: on the
    full mix the drums pull word times off by up to a second. None if it can't be made; the mix is used then."""
    from .song import song_path
    have = [p for p in project.renders("song", "vocals_*") if p.lower().endswith((".mp3", ".flac", ".wav"))]
    if have:
        return have[-1]
    try:
        import librosa
        src = song_path(project)
        wf = project.workflow("vocals")
        wf.apply_defaults()
        wf.set("audio", project.stage_input(src, "song_for_vocals" + os.path.splitext(src)[1]))
        wf.try_set("duration", round(librosa.get_duration(path=src) + 1, 1))
        wf.output(project.prefix("song", "vocals"))
        job = wf.save(project.path("jobs", "song_vocals.json"), {"kind": "vocals"})
        on_event("separating the vocals so the lyric timing is measured on the voice alone")
        _run_jobs(project, [project.rel(job)], on_event)
        have = [p for p in project.renders("song", "vocals_*") if p.lower().endswith((".mp3", ".flac", ".wav"))]
        return have[-1] if have else None
    except Exception as e:                                    # no separator node / model: time the words on the mix
        on_event(f"WARN vocal stem skipped ({str(e)[:160]}); timing the lyrics on the full mix")
        return None


def step_analyze(project, st, on_event):
    if news(project):
        return []
    from . import lyrics
    if os.path.exists(project.path("song", "lines.json")) and os.path.exists(project.path("song", "beatmap.json")):
        return []
    if lyrics.instrumental(project):
        r = lyrics.analyze(project)
        on_event(f"song: {r['duration_s']} s, {r['bpm']} bpm, instrumental: cuts follow the beats")
        return []
    stem = _vocal_stem(project, on_event) if project.cfg.get("lyrics_stem", True) else None
    r = lyrics.analyze(project, stem=stem)
    on_event(f"song: {r['duration_s']} s, {r['bpm']} bpm, {r['lines_timed']}/{r['lines_on_sheet']} lyric lines timed, coverage {r['coverage']:.0%}")
    return []


def step_timeline(project, st, on_event):
    if news(project):
        from . import news as N
        if os.path.exists(project.path("shots_resolved.json")) and os.path.getmtime(project.path("shots_resolved.json")) >= os.path.getmtime(project.path("shots.json")):
            return []
        on_event(N.resolve(project))
        return []
    from . import timeline
    if os.path.exists(project.path("shots_resolved.json")) and os.path.getmtime(project.path("shots_resolved.json")) >= os.path.getmtime(project.path("shots.json")):
        return []
    on_event(timeline.resolve(project))
    return []


def _has_still(project, s, label):
    return bool(project.renders("stills", f"{s['id']}_{label}_*"))


def step_stills(project, st, on_event):
    b = B.Builder(project)
    need = []
    for s in b.shots:
        if s.get("dropped") or s["mode"] not in B.STILL_MODES or s.get("still_from") or s.get("first_frame") or b.from_sheet(s):
            continue
        base = s.get("edit_base") if s.get("still") == "edit" else b.still_label(s)
        if not _has_still(project, s, base or b.default_model(s)) and not _has_still(project, s, b.still_label(s)):
            need.append(s["id"])
    res = b.run("stills", need) if need else {"written": [], "skipped": []}
    _run_jobs(project, res["written"], on_event)
    return res["written"]


def step_sheetedits(project, st, on_event):
    if news(project):
        return []                                      # news: the set pictures are the first frames
    from . import score
    b = B.Builder(project)
    todo = [s for s in b.shots if s.get("chars") and s.get("still") == "edit" and s["mode"] in B.STILL_MODES and not s.get("dropped")
            and not _has_still(project, s, "edit") and not project.renders("stills", f"{s['id']}_v*_*")]
    # (a shot that already has candidate frames keeps them: a new pass, or a run carried on past the checkpoint, used to
    # render every frame again)
    yolo = project.cfg.get("mode") == "yolo"
    # identity_candidates: edits per shot, the best face match is kept (the director can still pick another at the checkpoint).
    # Unset: the first video's behaviour (yolo: a 2 x 2 wording/seed grid, director: one edit).
    n = project.cfg.get("identity_candidates")
    grid = ("AC", 2) if n is None and yolo and project.cfg.get("yolo_variants", True) else (("C", int(n)) if n and int(n) > 1 else None)
    written = []
    for s in todo:
        if grid:
            written += B.variants(project, [s["id"]], grid[0], grid[1], tag="v")
        else:
            written.append(project.rel(b.sheet_job(s)))
    _run_jobs(project, written, on_event)
    packet = []
    if grid:
        picked = project.load("review/still_picks.json", {}) or {}     # the director's picks at the checkpoint
        fresh = {s["id"] for s in todo}
        # every shot still pointing at "edit" gets its frame's label: the ones just rendered, and the ones whose candidates
        # were already there (a new pass, or a re-planned timeline that brought "edit" back)
        label_these = [s for s in b.shots if s.get("chars") and s.get("still") == "edit" and s["mode"] in B.STILL_MODES
                       and not s.get("dropped")]
        for s in label_these:
            cands = project.renders("stills", f"{s['id']}_v*_*")
            if not cands:
                continue
            mine = picked.get(s["id"])
            if mine and any(os.path.basename(c).startswith(f"{s['id']}_{mine}_") for c in cands):
                project.patch_shot(s["id"], {"still": mine}, "shots_resolved.json")
                continue
            ranked = score.rank(project, cands, s["chars"][0], s.get("world", "real"))
            floor = {"close": 0.5, "medium": 0.45, "wide": 0.3, **(project.cfg.get("face_min") or {})}.get(s.get("framing", "medium"), 0.45)
            if s["id"] in fresh and b.from_sheet(s) and (ranked[0].get("face") or 0) < floor:   # a weak face: two more seeds, once
                on_event(f"{s['id']}: best face {ranked[0].get('face')} under {floor}, two more seeds")
                more = [project.rel(b.sheet_job(s, seed=s["seed"] + 7000 + 1000 * k, tag=f"vR{k}")) for k in range(2)]
                _run_jobs(project, more, on_event)
                ranked = score.rank(project, project.renders("stills", f"{s['id']}_v*_*"), s["chars"][0], s.get("world", "real"))
            best = ranked[0]["file"]
            label = os.path.basename(best)[len(s["id"]) + 1:].split("_")[0]
            project.patch_shot(s["id"], {"still": label}, "shots_resolved.json")
            on_event(f"{s['id']}: identity edit {label} (face {ranked[0]['face']})")
    if not yolo:
        b = B.Builder(project)                 # re-read: the picks above changed each shot's still label
        os.makedirs(project.path("review"), exist_ok=True)
        people = [s for s in b.shots if s.get("chars") and s["mode"] in B.STILL_MODES and not s.get("dropped")]
        for ch in sorted({s["chars"][0] for s in people}):
            rows = []
            for s in people:
                if s["chars"][0] != ch:
                    continue
                files = project.renders("stills", f"{s['id']}_{b.still_label(s)}_*")
                if files:
                    rows += score.rank(project, files[-1:], ch, s.get("world", "real"))
            if rows:
                out = project.path("review", f"stills_{ch}.jpg")
                score.grid(out, [{"path": project.path(r["file"]), "face": r["face"]} for r in rows])
                packet.append(project.rel(out))
        _checkpoint(project, st, "sheetedits", on_event, packet)
    return written


def step_videos(project, st, on_event):
    from . import takes as T
    b = B.Builder(project)
    need = [s["id"] for s in b.shots if not s.get("dropped") and s["mode"] in ("ff", "fflf", "lipsync", "t2v")
            and not project.renders("clips", f"{s['id']}_*.mp4")]
    res = b.run("videos", need) if need else {"written": [], "skipped": []}
    for sk in res["skipped"]:
        on_event("skipped " + sk)
    jobs = []
    for jp in res["written"]:
        meta = json.load(open(project.path(jp[:-5] + ".meta.json")))
        s = b.by_id[meta["shot"]]
        n = int(s.get("takes", project.cfg["takes"]["complex"] if s.get("complex") else project.cfg["takes"]["default"]))
        jobs += T.takes(project, jp, n, tag="t") if n > 1 else [jp]
    _run_jobs(project, jobs, on_event)
    return jobs


def step_check(project, st, on_event):
    """Burned-in text, and cuts inside a clip (project.json qc.cuts; on for news): every take is checked before the cut;
    a shot with no clean take gets a new take with a new seed (qc.retakes, default 2). Flagged takes are never cut in
    while a clean one exists."""
    from . import qc
    from . import takes as T
    qcfg = project.cfg.get("qc", {})
    do_text, do_cuts = qcfg.get("text", True), qcfg.get("cuts", False)
    if do_text and not qc.available():
        on_event("WARN text check skipped: models/text_det.onnx missing (python scripts/get_models.py)")
        do_text = False
    if not (do_text or do_cuts):
        return []
    res = project.load("review/qc.json", {}) or {}
    retakes = int(qcfg.get("retakes", 2))
    b = B.Builder(project)
    for rnd in range(retakes + 1):
        bad = []
        for s in b.shots:
            if s.get("dropped") or s["mode"] not in ("ff", "fflf", "lipsync", "t2v"):
                continue
            clips = project.renders("clips", f"{s['id']}_*.mp4")
            for c in clips:
                k = os.path.basename(c)
                r = res.get(k) or {}
                if do_text and "text" not in r:
                    r.update(qc.burned_text(c))
                    if r["text"]:
                        on_event(f"text check: burned-in text in {k}")
                if do_cuts and "cut" not in r:
                    cut = qc.inner_cut(c)
                    r.update(cut=cut["cut"], cut_frame=cut["frame"], jump=cut["jump"])
                    if cut["cut"]:
                        on_event(f"cut check: LTX cut to another shot inside {k} (frame {cut['frame']})")
                r.setdefault("text", False)
                res[k] = r
            if clips and all(res[os.path.basename(c)].get("text") or res[os.path.basename(c)].get("cut") for c in clips):
                bad.append(s)
        project.save("review/qc.json", res)
        if not bad or rnd == retakes:
            break
        on_event(f"check: new take for {', '.join(s['id'] for s in bad)}")
        jobs = []
        for s in bad:
            jp = project.path("jobs", f"{s['id']}_video.json")
            if os.path.exists(jp):
                jobs += T.takes(project, jp, 1, base_seed=int(s["seed"]) + 7000 + 1000 * rnd, tag=f"q{rnd}")
        _run_jobs(project, jobs, on_event)
    if bad:
        on_event(f"WARN still burned-in text or a cut in {', '.join(s['id'] for s in bad)} after {retakes} new take(s): look at them in the takes review")
    return []
    if not qc.available():
        on_event("WARN text check skipped: models/text_det.onnx missing (python scripts/get_models.py)")
        return []
    res = project.load("review/qc.json", {}) or {}
    retakes = int(project.cfg.get("qc", {}).get("retakes", 2))
    b = B.Builder(project)
    for rnd in range(retakes + 1):
        bad = []
        for s in b.shots:
            if s.get("dropped") or s["mode"] not in ("ff", "fflf", "lipsync", "t2v"):
                continue
            clips = project.renders("clips", f"{s['id']}_*.mp4")
            for c in clips:
                k = os.path.basename(c)
                if k not in res:
                    res[k] = qc.burned_text(c)
                    if res[k]["text"]:
                        on_event(f"text check: burned-in text in {k}")
            if clips and all(res[os.path.basename(c)]["text"] for c in clips):
                bad.append(s)
        project.save("review/qc.json", res)
        if not bad or rnd == retakes:
            break
        on_event(f"text check: new take for {', '.join(s['id'] for s in bad)}")
        jobs = []
        for s in bad:
            jp = project.path("jobs", f"{s['id']}_video.json")
            if os.path.exists(jp):
                jobs += T.takes(project, jp, 1, base_seed=int(s["seed"]) + 7000 + 1000 * rnd, tag=f"q{rnd}")
        _run_jobs(project, jobs, on_event)
    if bad:
        on_event(f"WARN text still burned into {', '.join(s['id'] for s in bad)} after {retakes} new take(s): look at them in the takes review")
    return []


def step_pick(project, st, on_event):
    from . import review, score, timeline
    if not os.path.exists(project.path("cut.json")):
        raise RuntimeError("no cut.json: run the timeline step")
    cut = project.load("cut.json")
    before = json.dumps(cut, sort_keys=True)
    b = B.Builder(project)
    packet = []
    for c in cut["shots"]:
        if c.get("src") and c.get("picked"):
            continue
        s = b.by_id.get(c["id"], {})
        if s.get("mode") == "reuse" and s.get("src"):
            c["src"] = s["src"]
            continue
        clips = project.renders("clips", f"{c['id']}_*.mp4")
        if not clips:
            continue
        from .qc import flagged
        bad = flagged(project)
        clean = [f for f in clips if os.path.basename(f) not in bad] or clips
        seen = f"{len(clips)}:{os.path.basename(clips[-1])}"
        if c.get("src") and c.get("takes_seen") == seen and os.path.exists(project.path(c["src"])):
            continue                     # same takes as last time: keep the pick
        c["takes_seen"] = seen
        if s.get("chars") and len(clean) > 1:
            keep = {project.rel(f) for f in clean}
            ranked = [r for r in score.rank_takes(project, c["id"]) if r["file"] in keep]
            c["src"] = ranked[0]["file"]
            c["score"] = ranked[0]["face"]
        else:
            c["src"] = project.rel(clean[-1])
        if len(clips) > 1 and project.cfg.get("mode") != "yolo":
            packet.append(project.rel(review.takes_sheet(project, c["id"])))
    if project.cfg.get("kind") == "news":
        from . import news as N
        N.mark_speech(project, cut)                   # each clip's sound only where the anchor talks (no LTX music)
    if json.dumps(cut, sort_keys=True) != before:     # untouched cut keeps its mtime, so cut/finish can skip
        project.save("cut.json", cut)
    missing = [c["id"] for c in cut["shots"] if not c.get("src")]
    if missing:
        on_event(f"no clip yet for: {', '.join(missing)}")
    if cut["shots"]:                             # Checkpoint Mode always shows the clips before the cut (Nov 19): with one take
        _checkpoint(project, st, "pick", on_event, packet)   # per shot it was skipped, so the first video seen was the pass
    return []


def step_cut(project, st, on_event):
    from .assemble import assemble
    out = project.path("out", f"{_pass_name(st)}_cut.mp4")
    os.makedirs(project.path("out"), exist_ok=True)
    if os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(project.path("cut.json")):
        return [project.rel(out)]
    r = assemble(project.path("cut.json"), out, on_event=on_event)
    for w in r["warnings"]:
        on_event("WARN " + w)
    return [project.rel(out)]


def step_overlay(project, st, on_event):
    from . import overlay as O
    if not project.cfg.get("overlay", {}).get("enabled"):
        return []
    if project.cfg.get("overlay", {}).get("kind") == "news":
        return _news_overlay(project, st, on_event)
    import shutil
    if not (shutil.which("node") and shutil.which("npm")):
        on_event("WARN lyric HUD skipped: Node.js (node + npm) not found; install it from nodejs.org to get the overlay")
        return []
    pn = _pass_name(st)
    edl = project.path("out", f"{pn}_cut_edl.csv")
    O.track(project, on_event=on_event)
    faces = O.mapfaces(project, edl)
    r = O.prep(project, edl, faces)
    on_event(f"overlay data: {r['lines']} lines, sections {r['sections']}")
    frames = project.path("overlay", "frames")
    O.render(r["out"], frames)
    fps = project.cfg["fps"]                                  # overlay pieces must match the finish pieces exactly, or the
    chunk = round(project.cfg["finish"]["chunk_seconds"] * fps)  # lyrics drift later with every piece
    O.encode(frames, project.path("overlay", pn), chunk_frames=chunk, fps=fps)
    return []


def news(project):
    return project.cfg.get("kind") == "news"


def _news_overlay(project, st, on_event):
    """The news graphics (overlay/web/news.html): bug, name and title bars, headline straps, tagline, ticker, clock."""
    import shutil
    from . import news as N
    from . import overlay as O
    if not (shutil.which("node") and shutil.which("npm")):
        on_event("WARN news graphics skipped: Node.js (node + npm) not found; install it from nodejs.org")
        return []
    pn = _pass_name(st)
    data = N.overlay_data(project, project.path("out", f"{pn}_cut_edl.csv"))
    data["page"] = "news.html"
    os.makedirs(project.path("overlay"), exist_ok=True)
    dj = project.path("overlay", "news_data.json")
    project.save("overlay/news_data.json", data)
    on_event(f"news graphics: {len(data['thirds'])} lower thirds, {data['frames']} frames")
    frames = project.path("overlay", "news_frames")
    O.render(dj, frames)
    fps = project.cfg["fps"]
    O.encode(frames, project.path("overlay", pn), chunk_frames=round(project.cfg["finish"]["chunk_seconds"] * fps), fps=fps)
    return []


def step_finish(project, st, on_event):
    from . import finish as F
    from . import review
    pn = _pass_name(st)
    cut_mp4 = project.path("out", f"{pn}_cut.mp4")
    out = project.path("out", f"{pn}.mp4")
    fcfg, gcfg = project.cfg["finish"], project.cfg["grade"]
    ov = project.path("overlay", pn, "ov_%02d.webm") if project.cfg.get("overlay", {}).get("enabled") else None
    if ov and not os.path.exists(ov % 0):
        ov = None                                   # the HUD was skipped or failed: finish without it
    ht = fcfg.get("halftone")
    if ht == "auto":
        ht = project.path("overlay", "halftone.png")
        if not os.path.exists(ht):
            F.make_halftone(ht, tuple(project.cfg["final_size"]))
    rv = project.path("review", f"{pn}_review_numbered.mp4")
    fresh = lambda p: os.path.exists(p) and os.path.getmtime(p) >= os.path.getmtime(cut_mp4)
    if not (fresh(out) and fresh(rv)):         # already finished from this cut: nothing to redo
        F.finish(cut_mp4, out, gcfg["look"], gcfg.get("lifts", []), ov, ht, fcfg.get("grain", 9), fcfg["chunk_seconds"], on_event=on_event)
        review.numbered(out, project.path("out", f"{pn}_cut_edl.csv"), rv, on_event=on_event)
    notes = project.path("out", f"{pn}_notes.md")
    if not os.path.exists(notes):
        with open(notes, "w", encoding="utf-8") as f:
            f.write(f"# {pn}\n\nFiles: out/{pn}.mp4 (master) · review/{pn}_review_numbered.mp4\nCut: cut.json\n\n"
                    "Shot notes (numbers as burned into the review copy):\n\n")
    packet = [project.rel(out), project.rel(rv), project.rel(notes)]
    on_event(f"pass ready: {project.rel(out)}")
    _checkpoint(project, st, "finish", on_event, packet)
    return packet


FUNCS = {"sheets": step_sheets, "song": step_song, "analyze": step_analyze, "timeline": step_timeline, "stills": step_stills,
         "sheetedits": step_sheetedits, "videos": step_videos, "check": step_check, "pick": step_pick, "cut": step_cut,
         "overlay": step_overlay, "finish": step_finish}


def run(project: Project, start=None, until=None, on_event=print, seconds=None):
    """seconds: stop (cleanly, nothing lost) after about this long while ComfyUI is still rendering; run again to carry on."""
    st = state(project)
    if st.get("waiting"):
        on_event(f"waiting at checkpoint {st['waiting']['checkpoint']}: run `nightshift continue` (or approve) first")
        return st
    if seconds:
        _DEADLINE[project.root] = time.time() + seconds
    on_event = _beating(project, on_event)
    if st.pop("error", None):
        save_state(project, st)
    try:
        return _run(project, st, start, until, on_event)
    except Paused as e:
        on_event(f"paused: {e}; run again to carry on")
        return state(project)
    except Exception as e:
        if type(e).__name__ == "Cancelled":      # the Studio's stop button
            raise
        step = state(project).get("step") or "start"
        msg = str(e) or type(e).__name__
        if not isinstance(e, StepError) and step not in msg:
            msg = f"{step} step: {msg}"
        st = state(project)
        st["error"] = {"step": step, "message": msg, "type": type(e).__name__, "t": time.strftime("%Y-%m-%d %H:%M")}
        save_state(project, st)
        project.log("step_failed", step=step, error=msg)
        on_event(f"FAILED {msg}")
        raise StepError(msg) from e
    finally:
        _DEADLINE.pop(project.root, None)


def check_plan(project):
    """The shot list's problems, each naming the shot and the field (empty = fine)."""
    from .project import check_shots
    if not os.path.exists(project.path("shots.json")):
        return []
    return check_shots(project.load("shots.json"), project.canon)


def _run(project, st, start, until, on_event):
    if any(j["status"] in ("queued", "running") for j in C.load_state(project)["jobs"]):
        on_event("picking up jobs already queued on ComfyUI")       # a restarted run never queues the same work twice
        _watch(project, on_event)
    steps = STEPS[STEPS.index(start):] if start else STEPS
    if until:
        steps = steps[:steps.index(until) + 1]
    if any(x in steps for x in ("stills", "sheetedits", "videos")):
        bad = check_plan(project)                 # before an hour of rendering, not halfway through it
        if bad:
            st["step"] = "plan check"
            save_state(project, st)
            raise StepError(f"shots.json has {len(bad)} problem(s): " + "; ".join(bad[:8]) + (" ..." if len(bad) > 8 else ""))
    for name in steps:
        on_event(f"== {name}")
        st["step"] = name
        save_state(project, st)
        try:
            FUNCS[name](project, st, on_event)
        except Stop:
            return state(project)
        st.setdefault("history", []).append({"step": name, "t": time.strftime("%Y-%m-%d %H:%M:%S")})
        save_state(project, st)
    if until and until != STEPS[-1]:
        on_event(f"stopped after {until}")
        return st
    st["step"] = "done"
    save_state(project, st)
    on_event(f"{_pass_name(st)} done")
    return st


def approve(project, notes=None):
    """Clear the current checkpoint so the next run carries on past it."""
    st = state(project)
    w = st.get("waiting")
    if not w:
        return st
    st.setdefault("approved", []).append(w["checkpoint"])
    st["waiting"] = None
    if notes:
        st.setdefault("notes", []).append({"checkpoint": w["checkpoint"], "notes": notes, "t": time.strftime("%Y-%m-%d %H:%M")})
    save_state(project, st)
    return st


def new_pass(project):
    """Start the next pass: checkpoints come back, pass number goes up. Renders and picks are kept."""
    st = state(project)
    st["pass"] = st.get("pass", 1) + 1
    st["approved"] = [c for c in st.get("approved", []) if c in ("song_pick",) + LOOKS]
    st["waiting"] = None
    st["step"] = None
    save_state(project, st)
    return st
