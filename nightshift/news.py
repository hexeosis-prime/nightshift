"""News segments: a local news broadcast from a script (Dec 11). The set and the anchors come from pictures (hexe's KHEXX 6 set:
close-ups, a two-shot, a wide, a profile, the newsroom, as first frames), LTX speaks the lines in each anchor's voice, the cut
keeps every shot's own sound, and the graphics (station bug, name and title bars, headline strap, tagline, ticker, clock) are
drawn in code over the finished picture (overlay/web/news.html), the same design every time.

The script (news.json; an agent writes it, e.g. hexONE over MCP: news_create):

{
  "title": "VJ packs drop",
  "assets": "C:/.../output/khexx6-news",          where relative image paths are found (default: next to the projects folder)
  "station": {"call": "KHEXX", "channel": "6", "tagline": "LIVE · LOCAL · ALWAYS ON", "label": "NEWS"},
  "anchors": {
    "dan": {"name": "Dan Mitchell", "title": "Anchor", "noun": "man",
            "look": "a male anchor in his mid 20s with short brown hair and a neatly pressed navy blue suit",
            "voice": "a cheerful, upbeat voice with a General American accent",
            "manner": "grinning a little too broadly, eyebrows raised", "sheet": "khexx-anchor-male-character-sheet.png"}
  },
  "sets": {
    "dan_cu":  {"image": "khexx-anchor-CU-2-male.png", "who": ["dan"], "framing": "close", "sides": {"dan": "right"},
                "where": "sitting at a news desk", "screen": "a 16x9 window in the left portion of the frame", "camera": "static"},
    "two":     {"image": "khexx-wide-2shot.png", "who": ["dan", "sarah"], "framing": "medium", "sides": {"dan": "left", "sarah": "right"}},
    "wide":    {"image": "khexx-wide-empty-n.png", "who": [], "framing": "wide"}
  },
  "segments": [
    {"set": "wide", "action": "The camera glides slowly toward the empty desk over the glossy floor.", "sfx": "a short news theme sting",
     "seconds": 4},
    {"set": "dan_cu", "speaker": "dan",
     "say": "This just in. Several brand new looping VJ video packs are now available from HEX-E-O-SYS. (He pauses briefly, glancing down at his notes, then back to the camera with a slight smile.) Is that right?",
     "screen": "kaleidoscopic hexagon patterns shifting through cyan, magenta and yellow",
     "lower_third": {"anchor": "dan"}},
    {"set": "sarah_cu", "speaker": "sarah", "say": "...",
     "lower_third": {"headline": "HEXEOSIS VJ LOOPS NOW AVAILABLE", "sub": "Innovative visuals for creatives", "tab": "BREAKING NEWS"}}
  ],
  "ticker": ["...", "..."], "ticker_label": "NEW RELEASES", "clock": true, "clock_time": "6:30", "live": true
}

"voice" with an accent keeps an anchor's voice the same from shot to shot ("a serious, articulate voice with an Australian
English accent"); "manner" shows who they are with the body, not a label ("grinning a little too broadly, eyebrows raised").

A lower third is a headline strap {"headline", "sub", "tab"} or an anchor's name and title {"anchor": "dan"} (names are
optional: leave lower_third out, or use headlines only). "seconds" on a lower third: how long it stays (default 6).

"say": the words in order; (parentheses) are acting beats between them, as the LTX 2.3 guide asks for speaking characters.
A segment runs as long as its words take (about 2.6 words a second, a pause per beat); one over max_shot_seconds is cut at
sentence ends into shots that move between the speaker's cameras (close-up, two-shot, close-up). "seconds" overrides.
"""
import json
import os
import re
import shutil

WPS = 2.6              # words a second, a news read
BEAT_S = 0.9           # a pause / acting beat
MAX_SHOT = 9.0         # longest single LTX shot for speech
MIN_SHOT = 2.5


def _words(text):
    return len(re.findall(r"[A-Za-z0-9'’-]+", text or ""))


def parse_say(say):
    """'Hello there. (He smiles.) More words.' -> [("say", "Hello there."), ("beat", "He smiles."), ("say", "More words.")]"""
    out = []
    for part in re.split(r"(\([^)]*\))", say or ""):
        part = part.strip()
        if not part:
            continue
        if part.startswith("(") and part.endswith(")"):
            out.append(("beat", part[1:-1].strip().rstrip(".") + "."))
        else:
            for sent in re.split(r"(?<=[.!?])\s+", part):
                if sent.strip():
                    out.append(("say", sent.strip()))
    return out


def seconds_for(parts, lead=0.6, tail=0.6):
    return lead + tail + sum(_words(t) / WPS if k == "say" else BEAT_S for k, t in parts)


def split_parts(parts, most=MAX_SHOT):
    """Group sentences and beats into shots of at most `most` seconds (a beat stays with the sentence before it)."""
    groups, cur = [], []
    for item in parts:
        if cur and item[0] == "say" and seconds_for(cur + [item]) > most:
            groups.append(cur)
            cur = []
        cur.append(item)
    if cur:
        groups.append(cur)
    # a short last piece ("Is that right?" alone on another camera) rides with the one before when that still fits LTX
    if len(groups) > 1 and seconds_for(groups[-1]) < 3.5 and seconds_for(groups[-2] + groups[-1]) <= most + 2.5:
        groups[-2:] = [groups[-2] + groups[-1]]
    return groups


def _cameras(script, seg):
    """The sets a long segment moves between: its own set first, then other sets with the speaker in them."""
    sets = script["sets"]
    first = seg["set"]
    who = seg.get("speaker")
    others = [k for k, v in sets.items() if k != first and who and who in (v.get("who") or [])]
    return [first] + others


def plan(script):
    """The shots of a script: [{id, set, speaker, parts, seconds, segment, lower_third (first shot of a segment)}]."""
    shots, n = [], 0
    for si, seg in enumerate(script["segments"]):
        if seg.get("set") not in script["sets"]:
            raise ValueError(f"segment {si + 1}: set '{seg.get('set')}' is not one of {', '.join(script['sets'])}")
        if seg.get("speaker") and seg["speaker"] not in script.get("anchors", {}):
            raise ValueError(f"segment {si + 1}: speaker '{seg['speaker']}' is not one of {', '.join(script.get('anchors', {}))}")
        parts = parse_say(seg.get("say", ""))
        groups = split_parts(parts) if parts and not seg.get("seconds") else [parts]
        cams = _cameras(script, seg)
        for gi, g in enumerate(groups):
            n += 1
            secs = float(seg["seconds"]) if seg.get("seconds") else max(MIN_SHOT, seconds_for(g)) if g else 4.0
            shots.append({"id": f"n{n:02d}", "segment": si, "set": cams[gi % len(cams)], "speaker": seg.get("speaker"),
                          "parts": g, "seconds": round(secs, 2), "screen": seg.get("screen"), "sfx": seg.get("sfx") if gi == 0 else None,
                          "action": seg.get("action"), "camera": seg.get("camera"),
                          "lower_third": seg.get("lower_third") if gi == 0 else None})
    return shots


FRAMING = {"close": "close-up", "medium": "medium shot", "wide": "wide shot"}


def prompt(script, shot):
    """The LTX prompt in hexe's news layout (Dec 11, from his two working prompts): the style; "A static medium shot captures"
    who is where (and on which side of the frame); the 16x9 window and what it shows; the studio's sound; the newscaster
    looking into the camera with the lines in quotes and the acting beats between them; the sound effect."""
    s = script["sets"][shot["set"]]
    anchors = script.get("anchors", {})
    style = script.get("style") or "local news broadcast, realistic lighting"
    cam = shot.get("camera") or s.get("camera") or ("static" if s.get("who") else "slow gliding")
    framing = FRAMING.get(s.get("framing"), "shot")
    who = s.get("who") or []
    sides = s.get("sides") or {}
    where = s.get("where", "sitting at a news desk")
    if len(who) == 1:
        a = anchors[who[0]]
        side = sides.get(who[0])
        subj = f"{a['look']} {where}" + (f" on the {side} side of the frame" if side else "")
    elif who:
        subj = f"two anchors {where}: " + " and ".join(
            anchors[k]["look"] + (f" on the {sides[k]}" if sides.get(k) else "") for k in who)
    else:
        subj = f"the empty {script.get('station', {}).get('call', 'local')} news studio"
    out = [f"Style: {style}. A {cam} {framing} captures {subj}."]
    if shot.get("screen"):
        win = s.get("screen") or "a 16x9 window behind the desk"
        out.append(f"{win[0].upper() + win[1:]} displays {shot['screen'].rstrip('.')}, in looping sequences.")
    out.append("Ambient sounds of a television studio fill the space: humming ventilation and subtle background chatter.")
    if shot.get("action"):
        out.append(shot["action"].rstrip(".") + ".")
    sp = shot.get("speaker")
    if sp and shot["parts"]:
        a = anchors[sp]
        pron = {"man": "He", "woman": "She"}.get(a.get("noun"), "They")
        manner = (a.get("manner") or "").strip().rstrip(".")
        if sp in who:
            lead = f"The {a.get('noun', 'anchor')} on the {sides[sp]}" if len(who) > 1 and sides.get(sp) else "The newscaster"
            look = "looks directly into the camera" + (f", {manner}," if manner else "") + " speaking"
        else:
            lead, look = f"An off-screen {a.get('noun', 'anchor')}", "speaks"
        line, first = [], True
        for k, t in shot["parts"]:
            if k == "say":
                line.append(f'{lead} {look} in {a.get("voice", "a clear, professional voice")}, "{t}"' if first else f'{pron} continues, "{t}"')
                first = False
            else:
                line.append(t)
        out.append(" ".join(line))
        if [k for k in who if k != sp]:
            out.append("The other anchor listens, glancing over with a slight nod.")
    if shot.get("sfx"):
        fx = shot["sfx"].strip().rstrip(".")
        out.append(f"{fx[0].upper() + fx[1:]} plays.")
    elif shot.get("screen"):
        out.append("A subtle whooshing sound effect accompanies the transition of the graphics on the screen.")
    return " ".join(out)


def _find(script, base, rel):
    if not rel:
        return None
    if os.path.isabs(rel) and os.path.exists(rel):
        return rel
    for d in [script.get("assets"), base]:
        if d and os.path.exists(os.path.join(d, rel)):
            return os.path.join(d, rel)
    raise FileNotFoundError(f"news asset not found: {rel} (looked in {script.get('assets') or base})")


def create(root, script, comfy_url=None, comfy_dir=None, mode="yolo", assets=None):
    """A news project from a script: the pictures copied into refs/news/, the anchors as characters (their sheets score the
    takes), one ff shot per planned shot with its set picture as the first frame, the news graphics on, LTX's own sound."""
    from . import project as P
    if isinstance(script, str):
        script = json.load(open(script, encoding="utf-8"))
    base = assets or script.get("assets") or os.path.dirname(os.path.abspath(root))
    p = P.init(root, os.path.basename(root), comfy_url, comfy_dir, mode=mode, skip=("refs/README.md", "README.md"))
    os.makedirs(p.path("refs", "news"), exist_ok=True)

    def take(rel):
        src = _find(script, base, rel)
        dst = p.path("refs", "news", os.path.basename(src).replace(" ", "_"))
        if not os.path.exists(dst):
            shutil.copyfile(src, dst)
        return p.rel(dst)

    for s in script["sets"].values():
        s["file"] = take(s["image"])
    chars = {}
    for k, a in script.get("anchors", {}).items():
        a["sheet_file"] = take(a["sheet"]) if a.get("sheet") else None
        chars[k] = {"name": a.get("name", k), "noun": a.get("noun", "person"),
                    "pronoun": {"man": "he", "woman": "she"}.get(a.get("noun"), "they"),
                    "possessive": {"man": "his", "woman": "her"}.get(a.get("noun"), "their"),
                    "person": a.get("look", ""), "outfit": {}, "video_name": a.get("look", f"the {a.get('noun', 'anchor')}"),
                    **({"sheet": {"real": a["sheet_file"]}} if a.get("sheet_file") else {})}
    canon = p.load("canon.json")
    canon["characters"] = chars
    canon["worlds"] = {"real": {"style": script.get("style") or "local news broadcast, realistic lighting"}}
    p.save("canon.json", canon)
    planned = plan(script)
    shots = []
    for sh in planned:
        s = script["sets"][sh["set"]]
        shots.append({"id": sh["id"], "mode": "ff", "framing": s.get("framing", "medium"), "world": "real",
                      "chars": _scored(sh, s, chars),
                      "first_frame": s["file"], "seed": 4000 + len(shots) * 7, "news": sh, "video": prompt(script, sh),
                      "seconds_plan": sh["seconds"], "takes": int(script.get("takes", 1))})
    p.save("shots.json", {"_readme": "Written by nightshift.news from news.json; edit news.json and run news_create again, "
                                     "or patch a shot's \"video\" here.", "shots": shots})
    p.save("news.json", script)
    cfg = p.load("project.json")
    cfg.update({"kind": "news", "profile": "16:9", "aspect": "16:9", "mode": mode, "display_name": script.get("title"),
                "ltx_prompt": "plain", "ltx_rewrite": False,      # the lines must reach LTX word for word
                "grade": {"look": "none", "lifts": []}, "finish": {"chunk_seconds": 9.0, "halftone": None, "grain": 0},
                "qc": {"text": False},                            # the set has words on it (KHEXX, LIVE NEWS): not burned-in text
                "overlay": {"enabled": True, "kind": "news"}, "sheets": {"approve": False}})
    p.save("project.json", cfg)
    p.log("news_create", shots=len(shots), seconds=round(sum(x["seconds"] for x in planned), 1))
    return P.Project(p.root)


def _scored(shot, s, chars):
    """The anchor whose face the takes are scored on: the speaker if on screen, else the first anchor in the picture."""
    who = [c for c in (s.get("who") or []) if c in chars]
    if shot.get("speaker") in who:
        return [shot["speaker"]]
    return who[:1]


def frames_for(seconds, fps):
    """LTX frame counts are 8k+1: the first such count that covers the slot."""
    n = int(-(-seconds * fps // 1))
    return ((n - 1 + 7) // 8) * 8 + 1


def resolve(project):
    """The news timeline: shots_resolved.json with frame counts, cut.json with each shot's own sound."""
    from .build import Builder
    fps = project.cfg["fps"]
    shots = project.shots("shots.json")
    t = 0.0
    for s in shots:
        secs = float(s.get("seconds_plan") or 4.0)
        s["start"], s["seconds"] = round(t, 3), secs
        s["frames"] = frames_for(secs, fps)
        t += secs
    project.save("shots_resolved.json", {"note": "resolved from shots.json (news)", "shots": shots})
    old = {c["id"]: c for c in project.load("cut.json", {"shots": []}).get("shots", [])}
    cut = {"note": "news: every shot keeps its own sound", "audio": "clips", "fps": fps,
           "work_size": project.cfg["work_size"], "crop": project.cfg["crop"], "crop_y": None, "final_size": project.cfg["final_size"],
           "start": 0.0, "shots": [dict({"id": s["id"], "seconds": s["seconds"]},
                                        **{k: v for k, v in (old.get(s["id"]) or {}).items() if k in ("src", "picked", "takes_seen", "score")})
                                   for s in shots]}
    project.save("cut.json", cut)
    return f"news: {len(shots)} shots, {round(t, 1)} s"


def _clock(hhmm=None):
    """Seconds into the day the on-screen clock starts at: "6:30" from the script, else now (fixed when the data is made)."""
    import time
    if hhmm:
        h, m = (int(x) for x in str(hhmm).split(":")[:2])
        return h * 3600 + m * 60
    t = time.localtime()
    return t.tm_hour * 3600 + t.tm_min * 60


def overlay_data(project, edl):
    """Everything news.html needs: the station, when each lower third shows, the ticker, the length."""
    import csv
    script = project.load("news.json")
    fps = project.cfg["fps"]
    rows = list(csv.DictReader(open(edl, encoding="utf-8")))
    shots = {s["id"]: s for s in project.shots("shots_resolved.json")}
    anchors = script.get("anchors", {})
    thirds = []
    for r in rows:
        s = shots.get(r["shot"], {})
        lt = (s.get("news") or {}).get("lower_third")
        if not lt:
            continue
        f0 = sum(int(x) * m for x, m in zip(r["record_in"].split(":"), (3600 * fps, 60 * fps, fps, 1)))
        f1 = sum(int(x) * m for x, m in zip(r["record_out"].split(":"), (3600 * fps, 60 * fps, fps, 1)))
        if lt.get("anchor") in anchors:
            a = anchors[lt["anchor"]]
            item = {"kind": "name", "name": a.get("name", lt["anchor"]).upper(), "title": (lt.get("title") or a.get("title") or "").upper()}
        else:
            item = {"kind": "headline", "headline": (lt.get("headline") or "").upper(), "sub": lt.get("sub") or ""}
        if lt.get("tab"):
            item["tab"] = lt["tab"]                       # "BREAKING NEWS": a red and white tab above the strap
        thirds.append(dict(item, f0=f0 + round(0.4 * fps), f1=min(f1, f0 + round(float(lt.get("seconds", 6)) * fps))))
    total = sum(int(x) for x in [r["frames"] for r in rows])
    st = script.get("station", {})
    return {"width": project.cfg["final_size"][0], "height": project.cfg["final_size"][1], "fps": fps, "frames": total,
            "station": {"call": st.get("call", "NEWS"), "channel": st.get("channel", ""), "label": st.get("label", "NEWS"),
                        "tagline": st.get("tagline", "")},
            "thirds": thirds, "ticker": script.get("ticker") or [], "clock": bool(script.get("clock", True)),
            "clock_start": _clock(script.get("clock_time")), "ticker_label": script.get("ticker_label") or "HEADLINES",
            "live": script.get("live", True)}
