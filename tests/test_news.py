"""News segments end to end against the fake ComfyUI (Dec 11): a script -> shots timed from the words, long reads cut across
cameras, hexe's prompt layout; a run to the end keeps each clip's sound and keys the news graphics over the picture."""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
from fake_comfy import serve as fake_serve
from nightshift import news as N
from nightshift import pipeline
from nightshift.project import Project

SCRIPT = {
    "title": "VJ packs drop",
    "station": {"call": "KHEXX", "channel": "6", "tagline": "LIVE · LOCAL · ALWAYS ON"},
    "anchors": {
        "dan": {"name": "Dan Mitchell", "title": "Anchor", "noun": "man", "sheet": "dan_sheet.png",
                "look": "a male anchor in his mid 20s with short brown hair and a neatly pressed navy blue suit",
                "voice": "a professional, slightly formal voice"},
        "sarah": {"name": "Sarah Carter", "title": "Anchor", "noun": "woman", "sheet": "sarah_sheet.png",
                  "look": "a female anchor in her late 30s with a shoulder-length blonde bob and a navy blazer",
                  "voice": "a warm, confident voice"}},
    "sets": {"dan_cu": {"image": "dan_cu.png", "who": ["dan"], "framing": "close", "screen": "the big screen beside him"},
             "sarah_cu": {"image": "sarah_cu.png", "who": ["sarah"], "framing": "close"},
             "two": {"image": "two.png", "who": ["dan", "sarah"], "framing": "medium", "sides": {"dan": "left", "sarah": "right"}},
             "wide": {"image": "wide.png", "who": [], "framing": "wide"}},
    "segments": [
        {"set": "wide", "seconds": 3, "action": "The camera glides slowly toward the desk.", "sfx": "a short news theme sting"},
        {"set": "dan_cu", "speaker": "dan", "lower_third": {"anchor": "dan"},
         "screen": "kaleidoscopic hexagon patterns shifting through cyan, magenta and yellow",
         "say": "This just in. Several brand new looping VJ video packs are now available from HEX-E-O-SYS. "
                "(He pauses briefly, glancing down at his notes, then back to the camera with a slight smile.) Is that right?"},
        {"set": "sarah_cu", "speaker": "sarah",
         "lower_third": {"headline": "HEXEOSIS VJ LOOPS NOW AVAILABLE", "sub": "Innovative visuals for creatives", "tab": "BREAKING NEWS"},
         "say": "It is, Dan. Ten new packs, each a seamless loop, made for live shows and big screens. Some are calm and slow, "
                "some hit hard on every beat. (She smiles.) You can preview every one of them online tonight, and the first "
                "pack is free for viewers of this station."}],
    "ticker": ["Market watch: tech sector rising", "Hexeosis loops get rave reviews"], "ticker_label": "NEW RELEASES",
    "clock_time": "6:30"}


def check_cuts():
    """qc.inner_cut finds a cut that stays and ignores a 2-frame flash; a long line planned on a wide set moves to a close-up."""
    from nightshift import qc
    d = tempfile.mkdtemp(prefix="ns_cut_")
    try:
        a = os.path.join(d, "cut.mp4"); b = os.path.join(d, "flash.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x192:r=24:d=1", "-f", "lavfi", "-i",
                        "mandelbrot=s=320x192:r=24", "-filter_complex", "[1]trim=duration=1,setpts=PTS-STARTPTS[m];[0][m]concat=n=2",
                        "-pix_fmt", "yuv420p", a], check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x192:r=24:d=2", "-vf",
                        "drawbox=c=white:t=fill:enable='between(n,20,21)'", "-pix_fmt", "yuv420p", b], check=True)
        ca, cb = qc.inner_cut(a), qc.inner_cut(b)
        assert ca["cut"] and 22 <= ca["frame"] <= 26, ca
        assert not cb["cut"], cb
    finally:
        shutil.rmtree(d, ignore_errors=True)
    sets = dict(SCRIPT["sets"], two=dict(SCRIPT["sets"]["two"], framing="wide"))
    long = dict(SCRIPT, sets=sets, segments=[{"set": "two", "speaker": "sarah", "say": " ".join(["word"] * 16)}])
    assert N.plan(long)[0]["set"] == "sarah_cu", N.plan(long)[0]["set"]
    # Dec 12: close-up, then a long line planned on the wide two-shot, then a third line: the long line goes to her other
    # close camera, and the third does not repeat that picture
    sets2 = dict(sets, sarah_cu2={"image": "sarah_cu.png", "who": ["sarah"], "framing": "medium"})
    seg = {"set": "sarah_cu", "speaker": "sarah", "say": "Bees have been saying it for millions of years, Dan. Six sides, no wasted "
           "space, and it tiles the plane perfectly. (She pauses and gives the camera a long, flat look.) The circle has already demanded a recount."}
    got = [x["set"] for x in N.plan(dict(SCRIPT, sets=sets2, segments=[seg]))]
    assert got == ["sarah_cu", "sarah_cu2", "sarah_cu"], got
    # a tighter two-shot takes the talking two-shot lines; the wide keeps the line-less establishing shot
    sets3 = dict(sets2, two_med={"image": "two.png", "who": ["sarah", "dan"], "framing": "medium"})
    segs = [{"set": "two", "action": "They shuffle their papers."}, {"set": "two", "speaker": "dan", "say": "So the circle is pointless?"}]
    got = [x["set"] for x in N.plan(dict(SCRIPT, sets=sets3, segments=segs))]
    assert got == ["two", "two_med"], got
    # the KHEXX geometry script with the tighter two-shot: the long line still goes to her second close-up, and the two
    # scripted two-shot beats at the end both use the tighter two-shot
    segs = [{"set": "sarah_cu", "speaker": "sarah", "say": seg["say"]},
            {"set": "two", "speaker": "dan", "say": "So the circle is... pointless? (He grins proudly at his own joke.)"},
            {"set": "two", "speaker": "sarah", "say": "We'll be right back. (She looks down and straightens her notes.)"}]
    got = [x["set"] for x in N.plan(dict(SCRIPT, sets=sets3, segments=segs))]
    assert got == ["sarah_cu", "sarah_cu2", "sarah_cu", "two_med", "two_med"], got
    # Dec 14 (Zero's fog episode): a long line scripted on the two-shot stays on the (tighter) two-shot, so the other
    # anchor's written reaction stays in frame
    segs = [{"set": "two", "speaker": "dan", "say": "Fifteen percent? So we should prepare. The Sky Desk is calling it the "
             "Mistpocalypse. (He turns to the camera, grave.)"}]
    got = [x["set"] for x in N.plan(dict(SCRIPT, sets=sets3, segments=segs))]
    assert got == ["two_med"], got
    print("ok   cuts: a cut inside a clip is found, a flash is not; a long line leaves the wide for a close-up")


def check_tighten():
    """mark_speech trims dead air: 0.45 s after the last word, 1.6 s after it when the shot ends on a reaction."""
    from unittest import mock
    from nightshift import project as P
    d = tempfile.mkdtemp(prefix="ns_tight_")
    try:
        p = P.init(os.path.join(d, "p"))
        p.save("shots.json", {"shots": [
            {"id": "a", "mode": "ff", "news": {"parts": [["say", "Hello."]]}},
            {"id": "b", "mode": "ff", "news": {"parts": [["say", "Hi."], ["beat", "He grins."]]}},
            {"id": "c", "mode": "ff", "news": {"parts": [["say", "Bye."]]}}]})
        cut = {"shots": [{"id": k, "src": f"clips/{k}.mp4", "seconds": 5.0} for k in "abc"]}
        with mock.patch.object(N, "speech_span", lambda project, src: [0.0, 2.0]):
            N.mark_speech(p, cut)
        got = [x["seconds"] for x in cut["shots"]]
        assert got == [2.45, 3.6, 3.05], got
        assert all(x["seconds_plan"] == 5.0 for x in cut["shots"])
        with mock.patch.object(N, "speech_span", lambda project, src: [0.0, 2.0]):
            N.mark_speech(p, cut)                                   # again (a later pass): same result, plan kept
        assert [x["seconds"] for x in cut["shots"]] == got
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print("ok   tighten: shots end just after the last word, reactions keep their beat")


def check_show():
    """An episode on top of a show file: same plan as the whole script; an episode can change one anchor field or add a set."""
    d = tempfile.mkdtemp(prefix="ns_show_")
    try:
        show = {k: v for k, v in SCRIPT.items() if k not in ("title", "segments", "ticker")}
        show["assets"] = "."
        json.dump(show, open(os.path.join(d, "khexx6_show.json"), "w"))
        ep = {"show": "khexx6", "title": "Episode 2", "segments": SCRIPT["segments"], "ticker": ["Pi refuses to end"],
              "anchors": {"dan": {"manner": "sleepy"}}, "sets": {"extra": {"image": "x.png", "who": [], "framing": "wide"}}}
        m = N.with_show(ep, assets=d)
        assert m["title"] == "Episode 2" and m["assets"] == d and m["show_file"].endswith("khexx6_show.json")
        assert m["anchors"]["dan"]["manner"] == "sleepy" and m["anchors"]["dan"]["look"] == SCRIPT["anchors"]["dan"]["look"]
        assert "extra" in m["sets"] and set(SCRIPT["sets"]) <= set(m["sets"])
        same = dict(ep); same.pop("anchors"); same.pop("sets")
        assert [x["set"] for x in N.plan(N.with_show(same, assets=d))] == [x["set"] for x in N.plan(SCRIPT)]
        assert N.with_show(SCRIPT) is SCRIPT
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print("ok   show: an episode script on top of its show file")


def check_screen_and_silence():
    """Dec 14: no words on the screens ('labeled FOG' became giant FOG signs), and a two-shot says who stays silent."""
    sc = dict(SCRIPT, sets=dict(SCRIPT["sets"], two=dict(SCRIPT["sets"]["two"], framing="medium")),
              segments=[{"set": "two", "speaker": "dan", "screen": "a radar map, a big soft system labeled FOG", "say": "So, fog."}])
    sh = N.plan(sc)[0]
    txt = N.prompt(N.with_show(sc), sh)
    assert "FOG" not in txt and "labeled" not in txt and "moving pictures only" in txt, txt
    assert "Only he speaks; the other anchor stays silent" in txt, txt
    assert "chyron" in N.NEG_BUG and "words on the screens" in N.NEG_BUG
    caps = lambda t: [c["text"] for c in N.caption_chunks(t, 0, 100)]
    assert caps("A local man has saved daylight. He is keeping it in his garage.") == ["A local man", "has saved daylight", "He is keeping", "it in his garage"]
    assert caps("No, Dan.") == ["No, Dan"]
    print("ok   screens: pictures only, no words; two-shots say who stays silent")


def check_span_head():
    """Dec 14: an unsure first word ('Sarah,' p 0.27) no longer moves the start of the kept sound past it."""
    w = lambda t, a, b, p: {"word": t, "start": a, "end": b, "p": p}
    assert N._span([w("Sarah,", 0.0, 0.4, 0.27), w("you", 0.98, 1.1, 0.98), w("desk.", 1.5, 1.9, 0.9), w("um", 6.5, 6.7, 0.1)]) == [0.0, 1.9]
    assert N._span([w("15", 0.0, 0.5, 0.54), w("%", 1.18, 1.3, 0.46), w("so", 1.64, 1.8, 0.41), w("prepare.", 3.0, 3.4, 1.0)]) == [0.0, 3.4]
    assert N._span([w("la", 2.0, 2.3, 0.2)]) is None
    assert N._span([w("Hello", 2.2, 2.5, 0.9), w("there.", 2.6, 3.0, 0.9)]) == [2.2, 3.0]     # late start: music before it is cut
    print("ok   speech span: the head is kept when the first word is early, even if Whisper is unsure of it")


def main():
    check_show()
    check_span_head()
    check_screen_and_silence()
    check_cuts()
    check_tighten()
    # planning: words to seconds, long reads cut at sentence ends across the speaker's cameras, hexe's layout
    shots = N.plan(json.loads(json.dumps(SCRIPT)))
    assert [s["set"] for s in shots] == ["wide", "dan_cu", "sarah_cu", "two", "sarah_cu"], [s["set"] for s in shots]
    assert all(s["seconds"] <= N.MAX_SHOT + 2.5 for s in shots)
    txt = N.prompt(SCRIPT, shots[1])
    assert txt.startswith("Style: local news broadcast, realistic lighting. A static close-up captures a male anchor") and \
        '"This just in."' in txt and "glancing down at his notes" in txt and "whoosh plays" in txt and "no music" in txt, txt
    assert "Is that right?" in txt                       # a 3-word tail rides with the shot before it
    assert '"Some are calm and slow, some hit hard on every beat."' in N.prompt(SCRIPT, shots[3])
    assert "The woman on the right" in N.prompt(SCRIPT, shots[3]) and "the other anchor stays silent" in N.prompt(SCRIPT, shots[3])
    print("ok   plan: 5 shots from 3 segments, timed from the words; prompts in hexe's news layout")

    tmp = tempfile.mkdtemp(prefix="ns_news_")
    try:
        comfy = os.path.join(tmp, "ComfyUI")
        for d in ("input", "output"):
            os.makedirs(os.path.join(comfy, d))
        assets = os.path.join(tmp, "assets")
        os.makedirs(assets)
        for f in ("dan_sheet.png", "sarah_sheet.png", "dan_cu.png", "sarah_cu.png", "two.png", "wide.png"):
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=1920x1152", "-frames:v", "1",
                            os.path.join(assets, f)], check=True)
        fsrv, _ = fake_serve(comfy, 18488, render_seconds=0.05)
        script = dict(SCRIPT, assets=assets)
        p = N.create(os.path.join(comfy, "output", "nightshift", "news-test"), script, "http://127.0.0.1:18488", comfy, mode="yolo")
        assert p.cfg["kind"] == "news" and not p.cfg["ltx_rewrite"] and p.cfg["qc"]["text"] is False
        shots = p.shots("shots.json")
        assert shots[0]["id"] == "n00" and shots[0]["mode"] == "reuse" and shots[0]["news"]["open"], "the animated open comes first"
        assert all(s["first_frame"].startswith("refs/news/") for s in shots[1:])
        st = pipeline.run(Project(p.root), on_event=lambda m: None)
        assert st["step"] == "done", st
        out = p.path("out", "pass01.mp4")
        streams = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", out],
                                 capture_output=True, text=True).stdout.split()
        assert streams.count("video") == 1 and streams.count("audio") == 1, streams
        cut = p.load("cut.json")
        assert cut["audio"] == "clips" and all(c.get("src") for c in cut["shots"])
        assert os.path.exists(p.path("overlay", "pass01", "ov_00.webm")), "news graphics keyed over the cut"
        data = p.load("overlay/news_data.json")
        assert [t["kind"] for t in data["thirds"]] == ["name", "headline"] and data["thirds"][1]["tab"] == "BREAKING NEWS"
        assert data["start_frame"] == round(N.OPEN_SECONDS * p.cfg["fps"]), "studio graphics start after the open"
        assert os.path.exists(p.path("clips", "open_00001_.mp4")) and cut["shots"][0]["src"] == "clips/open_00001_.mp4"
        assert cut.get("room_tone") is not None
        job = json.load(open(p.path("jobs", "n02_video.json")))
        prm = next(v["inputs"]["value"] for v in job.values() if v.get("_meta", {}).get("title", "").startswith("ns_prompt"))
        assert '"This just in."' in prm and not any(v["class_type"] == "TextGenerateLTX2Prompt" for v in job.values())
        neg = " ".join(str(v["inputs"].get("text", v["inputs"].get("value", ""))) for v in job.values()
                       if "negative" in v.get("_meta", {}).get("title", ""))
        assert "background music" in neg and "corner logo" in neg, neg[:300]
        print("ok   run: the open + 5 clips cut with their own sound, the news graphics keyed in, the lines reach LTX word for word")

        # vertical (Dec 16): 9:16 crops of the pictures, solo cameras only, a 2.5 s open, sound-off captions, 1080x1920
        from unittest import mock
        real_faces = N._faces
        def faces(img):        # the test pictures have no faces: give the two-shot two, the close-ups one
            h, w = img.shape[:2]
            return [(w * 0.25, h * 0.3, 200, 200), (w * 0.7, h * 0.3, 190, 190)]
        with mock.patch.object(N, "_faces", faces):
            pv = N.create(os.path.join(comfy, "output", "nightshift", "news-vert"), dict(script, aspect="9:16"),
                          "http://127.0.0.1:18488", comfy, mode="yolo")
        assert real_faces is N._faces
        assert pv.cfg["aspect"] == "9:16" and pv.cfg["final_size"] == [1080, 1920], pv.cfg["final_size"]
        nv = pv.load("news.json")
        assert all(len(v.get("who") or []) <= 1 for v in nv["sets"].values()) and {"two_dan", "two_sarah"} <= set(nv["sets"])
        vshots = pv.shots("shots.json")
        assert vshots[0]["seconds_plan"] == N.VERTICAL_OPEN_SECONDS
        import cv2
        for sh in vshots[1:]:
            im = cv2.imread(pv.path(sh["first_frame"])); h, w = im.shape[:2]
            assert os.path.basename(sh["first_frame"]).startswith("v_") and abs(w / h - 9 / 16) < 0.01, (sh["first_frame"], w, h)
        assert [sh["news"]["set"] for sh in vshots[1:]] == ["wide", "dan_cu", "sarah_cu", "two_sarah", "sarah_cu"], [sh["news"]["set"] for sh in vshots[1:]]
        st = pipeline.run(Project(pv.root), on_event=lambda m: None)
        assert st["step"] == "done", st
        dims = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0",
                               pv.path("out", "pass01.mp4")], capture_output=True, text=True).stdout.strip()
        assert dims == "1080,1920", dims
        dv = pv.load("overlay/news_data.json")
        assert dv["height"] == 1920 and dv["captions"] and dv["captions"][0]["text"] == "This just in", dv["captions"][:3]
        assert all(c["f1"] > c["f0"] for c in dv["captions"])
        # saved vertical pictures (image_v): one per set, and one per anchor for a two-anchor set
        v = os.path.join(assets, "v.png")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=648x1152", "-frames:v", "1", v], check=True)
        sv = json.loads(json.dumps(dict(script, aspect="9:16")))
        sv["sets"]["dan_cu"]["image_v"] = "v.png"; sv["sets"]["two"]["image_v"] = {"dan": "v.png", "sarah": "v.png"}
        with mock.patch.object(N, "_faces", lambda img: []):
            pv2 = N.create(os.path.join(comfy, "output", "nightshift", "news-vert2"), sv, "http://127.0.0.1:18488", comfy, mode="yolo")
        n2 = pv2.load("news.json")["sets"]
        assert {"two_dan", "two_sarah"} <= set(n2) and n2["two_dan"]["who"] == ["dan"] and not n2["dan_cu"]["file"].endswith("v_dan_cu.png")
        print("ok   vertical: 9:16 crops, solo cameras, short open, captions, 1080x1920; saved vertical pictures used as given")
        fsrv.shutdown()
        print("news ok")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
