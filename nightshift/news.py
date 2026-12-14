"""Recurring shows: put what stays the same (station, anchors, sets, style, ticker_label, clock_time, live, open) in a show file
next to the pictures, e.g. khexx6_show.json, and write each episode as {"show": "khexx6", "title": ..., "segments": [...],
"ticker": [...]}: with_show() lays the episode over the show (an episode can change or add one anchor or set).

News segments: a local news broadcast from a script (Dec 11). The set and the anchors come from pictures (hexe's KHEXX 6 set:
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
  "open": true,                                    the animated open (default on): the logo sequence and its sting, drawn in code
  "segments": [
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

The open (overlay/web/news_open.html, about 5 s) is the show's first shot: the hexagon logo draws itself, the channel number
lands, the call letters and tagline come in, and it rushes into a white flash that cuts to the studio. Its sting is made
by ffmpeg (no samples). The studio graphics start after it.

No music from LTX: the prompt says so several ways and the negative prompt lists it. After the pick, faster-whisper finds
where each clip's talking starts and ends, and the cut keeps the clip's sound only there, over one steady room tone.
The same span tightens the edit: a shot ends 0.45 s after its last word, 1.6 s when it ends on a reaction "( )", and the
last shot gets 0.6 s more (never longer than planned).
"sfx" is for sounds that are not music (a paper shuffle, a whoosh); a theme, sting or jingle there is dropped, since the
open carries the theme.

"say": the words in order; (parentheses) are acting beats between them, as the LTX 2.3 guide asks for speaking characters.
A segment runs as long as its words take (about 2.6 words a second, a pause per beat); one over max_shot_seconds is cut at
sentence ends into shots that move between the speaker's cameras (close-up, two-shot, close-up). "seconds" overrides.
A talking shot planned on a wide set with people moves to a tighter set with the same people when the script has one
(a "medium" two-shot: faces in the wide are too small for LTX to keep the eyes right); the wide stays for the
establishing shot and shots without lines. A line longer than 4.5 s still on a wide set moves to the speaker's own
close-up (in a wide, LTX cut to a close-up it made up), and the check step looks for cuts inside every clip and renders a new take when it finds one.
"""
import json
import os
import re
import shutil
import subprocess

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


WIDE_MAX = 4.5         # longest line kept on a wide set (Dec 12: a 6.3 s line in the two-shot made LTX cut to a close-up)


def _closer(script, who, avoid=None):
    """The tightest set with only this anchor in it (close, then medium), not the set just used if there is another."""
    for fr in ("close", "medium"):
        for k, v in script["sets"].items():
            if v.get("framing") == fr and (v.get("who") or []) == [who] and k != avoid:
                return k
    return None


def _tighter(script, cam):
    """A medium (or close) set with exactly the same people as this wide one. Dec 12: in the wide two-shot a face is about
    60 px across in LTX's 1280 frame (30 px in its half-size first pass), and the eyes came out wrong when Dan grinned."""
    who = sorted(script["sets"][cam].get("who") or [])
    for fr in ("medium", "close"):
        for k, v in script["sets"].items():
            if v.get("framing") == fr and sorted(v.get("who") or []) == who:
                return k
    return None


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
            cam = cams[gi % len(cams)]
            prev = shots[-1]["set"] if shots else None
            wide = lambda c: script["sets"][c].get("framing") == "wide"
            if g and cam == seg.get("set") and wide(cam) and script["sets"][cam].get("who"):
                cam = _tighter(script, cam) or cam         # a scripted two-shot stays a two-shot, the tighter one (Dec 14)
            if seg.get("speaker") and g and secs > WIDE_MAX and wide(cam):
                cam = _closer(script, seg["speaker"], avoid=prev) or cam   # long lines in a wide: LTX cuts to a close-up of its own
            if g and wide(cam) and script["sets"][cam].get("who"):
                cam = _tighter(script, cam) or cam         # talking: a tighter set with the same people (faces get pixels)
            if gi and cam == prev:                         # the same picture twice in a row inside one segment is a jump cut
                cam = next((c for c in cams if c != prev and not (secs > WIDE_MAX and script["sets"][c].get("framing") == "wide")), cam)
            shots.append({"id": f"n{n:02d}", "segment": si, "set": cam, "speaker": seg.get("speaker"),
                          "parts": g, "seconds": round(secs, 2), "screen": seg.get("screen"), "sfx": seg.get("sfx") if gi == 0 else None,
                          "action": seg.get("action"), "camera": seg.get("camera"),
                          "lower_third": seg.get("lower_third") if gi == 0 else None})
    return shots


FRAMING = {"close": "close-up", "medium": "medium shot", "wide": "wide shot"}
# Dec 11 geometry test: LTX put a few seconds of music (a different track every time) at the head or tail of some clips.
# Said several ways in the prompt, and in the negative prompt; speech_span() trims what still gets through.
NO_MUSIC = ("There is no music anywhere in the shot: no theme, no jingle, no soundtrack, no background score, "
            "only the voices and the quiet room tone of the studio.")
# Dec 12, geometry test 4: LTX drew a made-up channel logo with jumbled letters in the bottom-right corner of a two-shot
NEG_BUG = (", corner logo, channel logo bug, station watermark, watermark, on-screen text overlay, jumbled letters, news banner,"
           " chyron, caption bar, subtitles, scrolling text, words on the screens")
# Dec 14 (Zero's fog episode): a screen "labeled FOG" became two giant FOG signs, and LTX drew its own orange news strap
# with garbled words. Screens show pictures only; our lower thirds and ticker are drawn in code.
_SCREEN_WORDS = re.compile(r"""\s*,?\s*(?:labell?ed|marked|reading|that reads|which reads|titled|captioned|with the words?|saying|spelling out)"""
                           r"""\s+(?:"[^"]*"|'[^']*'|[^,.;]+)""", re.I)


def _screen_clean(text):
    """A screen description without words for LTX to draw: 'labeled FOG', 'that reads ...' and quoted words go."""
    t = _SCREEN_WORDS.sub("", text or "")
    t = re.sub(r"""\s*["“][^"”]*["”]""", "", t)
    return re.sub(r"\s{2,}", " ", t).strip(" ,.;")
NEG_CUT = "close-up, cut to close-up, different camera angle, camera cut, zoom in"
MUSICAL = re.compile(r"\b(music|musical|theme|sting|jingle|song|tune|melody|score|soundtrack|chord|fanfare)\b", re.I)
NEG_MUSIC = ", music, background music, soundtrack, theme music, news jingle, song, singing, instrumental, drums, piano, synth"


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
        out.append(f"{win[0].upper() + win[1:]} displays {_screen_clean(shot['screen'])}, moving pictures only, in looping sequences.")
    out.append("Ambient sounds of a television studio fill the space: humming ventilation and subtle background chatter.")
    out.append(NO_MUSIC)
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
        if [k for k in who if k != sp]:     # Dec 14: in two-shots the other anchor's voice bled in; say who is silent
            out.append(f"Only {pron.lower()} speaks; the other anchor stays silent, listening and glancing over with a slight nod.")
    if shot.get("sfx") and not MUSICAL.search(shot["sfx"]):
        fx = shot["sfx"].strip().rstrip(".")
        out.append(f"{fx[0].upper() + fx[1:]} plays.")
    elif shot.get("screen"):    # not "transition": that word made LTX cut away to a shot of its own (Dec 11 test)
        out.append("A subtle whoosh plays as the picture on the screen changes.")
    if s.get("who") and cam == "static":
        out.append("The camera does not move: one continuous shot from the same position.")
    if s.get("who") and s.get("framing") == "wide":
        out.append("The shot stays wide from start to end: no close-up and no cut to another angle.")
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


SHOW_MERGE = ("station", "anchors", "sets")        # dicts an episode can add to or change one entry of


def _show_file(name, dirs):
    if os.path.isabs(name) and os.path.exists(name):
        return name
    names = [name] if name.endswith(".json") else [f"{name}_show.json", f"{name}.json"]
    for d in dirs:
        for n in names:
            if d and os.path.exists(os.path.join(d, n)):
                return os.path.join(d, n)
    raise FileNotFoundError(f"news show '{name}' not found in {', '.join(d for d in dirs if d)}")


def show_dirs(projects_root):
    """Where shows are looked for by name: the folder holding the projects folder and its subfolders (ComfyUI's output
    folder on hexe's PC, where khexx6-news/ sits next to nightshift/)."""
    top = os.path.dirname(os.path.abspath(projects_root))
    return [top] + sorted(os.path.join(top, d) for d in os.listdir(top) if os.path.isdir(os.path.join(top, d)))


def list_shows(dirs):
    out = []
    for d in dirs:
        for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            if f.endswith("_show.json"):
                try:
                    sh = json.load(open(os.path.join(d, f), encoding="utf-8"))
                except ValueError:
                    continue
                out.append({"show": f[:-len("_show.json")], "file": os.path.join(d, f),
                            "station": " ".join(str(sh.get("station", {}).get(k, "")) for k in ("call", "channel", "label")).strip(),
                            "anchors": {k: a.get("name", k) for k, a in sh.get("anchors", {}).items()},
                            "sets": {k: {"who": v.get("who", []), "framing": v.get("framing")} for k, v in sh.get("sets", {}).items()}})
    return out


def with_show(script, assets=None, search=()):
    """An episode script on top of its show (Dec 12, KHEXX 6 as a recurring show): "show": a show file (a path, or a
    name looked up as <name>_show.json in the assets folder). The show holds what stays the same from episode to episode:
    station, anchors (look, voice, manner, sheet), sets (the pictures), style, ticker_label, clock_time, live, open,
    assets ("." = the show file's own folder). The episode gives the title, segments and ticker, and can change or add
    one station field, anchor or set; any other key it gives wins. Returns a new dict; a script without "show" comes back
    as it is."""
    if not script.get("show"):
        return script
    path = _show_file(script["show"], [assets, script.get("assets"), *search, os.getcwd()])
    show = json.load(open(path, encoding="utf-8"))
    out = json.loads(json.dumps(show))
    if out.get("assets") in (None, "", "."):
        out["assets"] = os.path.dirname(os.path.abspath(path))
    elif not os.path.isabs(out["assets"]):
        out["assets"] = os.path.join(os.path.dirname(os.path.abspath(path)), out["assets"])
    for k, v in script.items():
        if k in SHOW_MERGE and isinstance(v, dict):
            merged = dict(out.get(k) or {})
            for kk, vv in v.items():
                merged[kk] = dict(merged.get(kk) or {}, **vv) if isinstance(vv, dict) and isinstance(merged.get(kk), dict) else vv
            out[k] = merged
        elif k != "show":
            out[k] = v
    out["show_file"] = path
    return out


def create(root, script, comfy_url=None, comfy_dir=None, mode="yolo", assets=None):
    """A news project from a script: the pictures copied into refs/news/, the anchors as characters (their sheets score the
    takes), one ff shot per planned shot with its set picture as the first frame, the news graphics on, LTX's own sound."""
    from . import project as P
    if isinstance(script, str):
        script = json.load(open(script, encoding="utf-8"))
    script = with_show(script, assets, search=show_dirs(os.path.dirname(os.path.abspath(root))))
    base = (assets if not script.get("show_file") else None) or script.get("assets") or os.path.dirname(os.path.abspath(root))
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
    from .build import NEG
    canon["negatives"] = {k: NEG[k] + NEG_MUSIC + NEG_BUG for k in ("ff", "fflf_people")}
    p.save("canon.json", canon)
    planned = plan(script)
    shots = []
    if script.get("open", True):          # the animated open: drawn in code, rendered by the timeline step
        shots.append({"id": "n00", "mode": "reuse", "src": "clips/open_00001_.mp4", "news": {"open": True, "parts": []},
                      "seconds_plan": OPEN_SECONDS, "chars": []})
    for sh in planned:
        s = script["sets"][sh["set"]]
        shots.append({"id": sh["id"], "mode": "ff", "framing": s.get("framing", "medium"), "world": "real",
                      "chars": _scored(sh, s, chars),
                      "first_frame": s["file"], "seed": 4000 + len(shots) * 7, "news": sh, "video": prompt(script, sh),
                      # a static camera is locked: the set picture as first AND last frame (hexe's way; Dec 11 test: an
                      # unlocked two-shot pushed in and redrew both anchors)
                      **({"locked": True} if s.get("who") and (sh.get("camera") or s.get("camera") or "static") == "static" else {}),
                      **({"negative": NEG_CUT} if s.get("who") and s.get("framing") == "wide" else {}),
                      "seconds_plan": sh["seconds"], "takes": int(script.get("takes", 1))})
    p.save("shots.json", {"_readme": "Written by nightshift.news from news.json; edit news.json and run news_create again, "
                                     "or patch a shot's \"video\" here.", "shots": shots})
    p.save("news.json", script)
    cfg = p.load("project.json")
    cfg.update({"kind": "news", "profile": "16:9", "aspect": "16:9", "mode": mode, "display_name": script.get("title"),
                "ltx_prompt": "plain", "ltx_rewrite": False,      # the lines must reach LTX word for word
                "grade": {"look": "none", "lifts": []}, "finish": {"chunk_seconds": 9.0, "halftone": None, "grain": 0},
                "qc": {"text": False, "cuts": True},                            # the set has words on it (KHEXX, LIVE NEWS): not burned-in text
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


OPEN_SECONDS = 5.0


def sting(out, seconds=OPEN_SECONDS, rate=48000):
    """The open's sound, synthesized: a rising whoosh, a bright chord hit as the number lands, a low boom, a second hit and a
    rush into the flash. No samples, so nothing to license."""
    chord = [261.63, 329.63, 392.0, 493.88, 587.33, 783.99]
    hit = lambda t0, dec: f"gt(t,{t0})*exp(-(t-{t0})*{dec})"
    tone = "+".join(f"0.07*sin(2*PI*{f}*t)" for f in chord)
    expr = (f"({tone})*({hit(1.35, 2.2)}+0.8*{hit(3.0, 2.8)})"                     # chord hits
            f"+0.5*sin(2*PI*48*t)*{hit(1.35, 5)}+0.35*sin(2*PI*44*t)*{hit(3.0, 6)}"     # sub booms
            f"+0.06*sin(2*PI*(900+2600*t)*t)*lt(t,1.35)*t/1.35")                         # a rising tone into the first hit
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"aevalsrc='{expr}':s={rate}:d={seconds}",
                    "-f", "lavfi", "-i", f"anoisesrc=d={seconds}:c=pink:r={rate}:a=0.5",
                    "-filter_complex",
                    "[1]highpass=f=900,lowpass=f=7000,volume='0.05+0.5*between(t,0.6,1.35)*(t-0.6)/0.75+0.9*between(t,4.3,5.0)*(t-4.3)/0.7':eval=frame[w];"
                    "[0][w]amix=inputs=2:normalize=0,afade=t=out:st=4.85:d=0.15,alimiter=limit=0.9,aformat=channel_layouts=stereo[a]",
                    "-map", "[a]", "-c:a", "pcm_s16le", out], check=True)
    return out


def render_open(project):
    """The animated open (overlay/web/news_open.html) as clips/open_00001_.mp4 with its sting."""
    import time
    from . import overlay as O
    out = project.path("clips", "open_00001_.mp4")
    if os.path.exists(out):
        return out
    st = (project.load("news.json") or {}).get("station", {})
    fps = project.cfg["fps"]
    data = {"page": "news_open.html", "width": project.cfg["final_size"][0], "height": project.cfg["final_size"][1], "fps": fps,
            "frames": int(OPEN_SECONDS * fps), "station": st, "date": time.strftime("%A, %B %-d" if os.name != "nt" else "%A, %B %d")}
    os.makedirs(project.path("overlay"), exist_ok=True)
    project.save("overlay/open_data.json", data)
    frames = project.path("overlay", "open_frames")
    O.render(project.path("overlay", "open_data.json"), frames)
    wav = sting(project.path("overlay", "open_sting.wav"))
    os.makedirs(project.path("clips"), exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", str(fps), "-i", os.path.join(frames, "f%05d.png"), "-i", wav,
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "14", "-c:a", "aac", "-b:a", "256k", "-shortest", out], check=True)
    return out


# Dec 12: each shot ends this long after its last word (no dead air); a shot that ends on a scripted reaction keeps longer
# so the joke lands, and the last shot of the piece gets a little more before the end.
TAIL_S, TAIL_BEAT, TAIL_LAST, MIN_CUT = 0.45, 1.6, 0.6, 1.2
HEAD_FREE = 1.5        # a first word this early keeps the clip's head untrimmed


def _span(words):
    """[start, end] of the talking from Whisper's words. Dec 14: Whisper was unsure of the first word ("Sarah," at 0.27)
    and the trim cut it off. LTX starts talking at the top of a clip, so the head is kept whole when the first word (any
    confidence) comes early; the music was at the tails, and the end still needs words Whisper is fairly sure of."""
    words = [w for w in words if w["word"].strip(".,!?-%")]
    sure = [w for w in words if w["p"] >= 0.3]
    if not sure:
        return None
    start = words[0]["start"]
    start = 0.0 if start < HEAD_FREE else start
    end = max([w["end"] for w in words if w["p"] >= 0.15 and w["start"] <= sure[-1]["end"] + 1.0] + [sure[-1]["end"]])
    return [round(start, 3), round(end, 3)]


def speech_span(project, src):
    """Where the talking is in a clip, [first word start, last word end] in seconds, from faster-whisper (cached in
    news_speech.json by file and size). None when nothing is heard. The cut keeps the clip's sound only inside this span
    (assemble.py "speech"), so music LTX adds before or after the lines is dropped."""
    import tempfile
    from . import lyrics
    path = project.path(src)
    key = f"v2:{src}:{os.path.getsize(path)}"           # v2 (Dec 14): spans from before the head fix are not reused
    cache = project.load("news_speech.json", {})
    if key in cache:
        return cache[key]
    with tempfile.TemporaryDirectory() as d:
        wav = os.path.join(d, "a.wav")
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", path, "-vn", "-ac", "1", "-ar", "16000", wav], capture_output=True)
        words = lyrics.clean(lyrics._run(wav)) if r.returncode == 0 and os.path.exists(wav) else []
    span = _span(words)
    cache[key] = span
    project.save("news_speech.json", cache)
    return span


def mark_speech(project, cut):
    """After the pick: each talking shot's speech span into cut.json (shots with a sound effect keep their head)."""
    by_id = {s["id"]: s for s in project.shots("shots.json")}
    for c in cut["shots"]:
        s = by_id.get(c["id"], {})
        if not c.get("src") or s.get("mode") == "reuse" or not (s.get("news") or {}).get("parts"):
            c.pop("speech", None)
            continue
        try:
            span = speech_span(project, c["src"])
        except Exception as e:                       # no whisper: keep the clip's sound as it is
            project.log("news_speech_failed", shot=c["id"], error=str(e)[:200])
            span = None
        if span:
            c["speech"] = [0.0 if (s.get("news") or {}).get("sfx") else span[0], span[1]]
            plan_s = float(c.get("seconds_plan") or c["seconds"])
            c["seconds_plan"] = plan_s
            parts = (s.get("news") or {}).get("parts") or []
            tail = TAIL_BEAT if parts and parts[-1][0] == "beat" else TAIL_S
            if c is cut["shots"][-1]:
                tail += TAIL_LAST
            c["seconds"] = round(max(MIN_CUT, min(plan_s, span[1] - float(c.get("in", 0.0)) + tail)), 3)
        else:
            c.pop("speech", None)
    return cut


def resolve(project):
    """The news timeline: shots_resolved.json with frame counts, cut.json with each shot's own sound."""
    from .build import Builder
    fps = project.cfg["fps"]
    shots = project.shots("shots.json")
    if any(s.get("mode") == "reuse" and s.get("news", {}).get("open") for s in shots):
        render_open(project)
    t = 0.0
    for s in shots:
        secs = float(s.get("seconds_plan") or 4.0)
        s["start"], s["seconds"] = round(t, 3), secs
        s["frames"] = frames_for(secs, fps)
        t += secs
    project.save("shots_resolved.json", {"note": "resolved from shots.json (news)", "shots": shots})
    old = {c["id"]: c for c in project.load("cut.json", {"shots": []}).get("shots", [])}
    cut = {"note": "news: every shot keeps its own sound", "audio": "clips", "room_tone": -52, "fps": fps,
           "work_size": project.cfg["work_size"], "crop": project.cfg["crop"], "crop_y": None, "final_size": project.cfg["final_size"],
           "start": 0.0, "shots": [dict({"id": s["id"], "seconds": s["seconds"]},
                                        **{k: v for k, v in (old.get(s["id"]) or {}).items() if k in ("src", "picked", "takes_seen", "score", "speech")})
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
    start = sum(int(r["frames"]) for r in rows if (shots.get(r["shot"], {}).get("news") or {}).get("open"))
    st = script.get("station", {})
    return {"width": project.cfg["final_size"][0], "height": project.cfg["final_size"][1], "fps": fps, "frames": total,
            "station": {"call": st.get("call", "NEWS"), "channel": st.get("channel", ""), "label": st.get("label", "NEWS"),
                        "tagline": st.get("tagline", "")},
            "thirds": thirds, "ticker": script.get("ticker") or [], "clock": bool(script.get("clock", True)),
            "clock_start": _clock(script.get("clock_time")), "ticker_label": script.get("ticker_label") or "HEADLINES",
            "live": script.get("live", True), "start_frame": start}
