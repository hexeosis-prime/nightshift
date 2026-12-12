"""Which LTX prompt makes the better clip? The same shots from a finished project, same first frame, same seed (Dec 11).

    python3 scripts/ltx_ab.py setup <project> <test dir>             copy a finished project (frames, song, canon, shots)
    python3 scripts/ltx_ab.py queue <test dir> s02,s04,s05 [B,C,D]   render the shots once per variant, one after another
    python3 scripts/ltx_ab.py report <test dir>                       a sheet of frames per shot and variant + the prompts

Variants (the project's own clips are "A": the prompt as Studio wrote it in November):
  B  structured: the LTX 2.3 guide's layout (build.ltx_text: shot, motion, light, a further beat, audio)
  C  B through hexe's LTX rewriter in the graph (it reads the first frame and the prompt and writes the caption)
  D  the plain November prompt through the rewriter
"""
import json, os, shutil, subprocess, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

VARIANTS = {"B": dict(ltx_prompt="structured", ltx_rewrite=False), "C": dict(ltx_prompt="structured", ltx_rewrite=True),
            "D": dict(ltx_prompt="plain", ltx_rewrite=True)}


def setup(src, dst):
    os.makedirs(dst, exist_ok=True)
    for f in ("canon.json", "shots.json", "shots_resolved.json", "cut.json"):
        if os.path.exists(os.path.join(src, f)):
            shutil.copyfile(os.path.join(src, f), os.path.join(dst, f))
    for d in ("refs", "stills", "song"):
        shutil.copytree(os.path.join(src, d), os.path.join(dst, d), dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("_aside", "clips"))
    os.makedirs(os.path.join(dst, "clips_A"), exist_ok=True)
    for f in os.listdir(os.path.join(src, "clips")):
        if f.endswith(".mp4"):
            shutil.copyfile(os.path.join(src, "clips", f), os.path.join(dst, "clips_A", f))
    cfg = json.load(open(os.path.join(src, "project.json")))
    cfg["name"] = os.path.basename(dst.rstrip("/"))
    cfg["comfy"] = dict(cfg.get("comfy") or {}, url=os.environ.get("COMFY_URL", "http://10.0.1.171:8188"))
    for k in ("input_subdir", "output_subdir"):
        cfg["comfy"].pop(k, None)
    json.dump(cfg, open(os.path.join(dst, "project.json"), "w"), indent=1)
    print("test project at", dst)


def queue(dst, ids, variants="B,C,D"):
    from nightshift import comfy as C
    from nightshift.build import Builder
    from nightshift.project import Project
    p = Project(dst)
    jobs, prompts = [], {}
    for v in variants.split(","):
        p.cfg.update(VARIANTS[v])
        b = Builder(p)
        for sid in ids.split(","):
            s = b.by_id[sid]
            jp = b.video_job(s)
            job = json.load(open(p.path(jp) if not os.path.isabs(jp) else jp))
            for node in job.values():           # the variant in the file name
                if "filename_prefix" in node.get("inputs", {}):
                    node["inputs"]["filename_prefix"] = p.prefix("clips", f"{sid}_{v}")
                if node.get("_meta", {}).get("title", "").startswith("ns_prompt"):
                    prompts[f"{sid}_{v}"] = node["inputs"].get("value") or node["inputs"].get("text")
            out = p.path("jobs", f"ab_{sid}_{v}.json")
            json.dump(job, open(out, "w"), indent=1)
            meta = p.path("jobs", os.path.basename(jp)[:-5] + ".meta.json")
            if os.path.exists(meta):
                shutil.copyfile(meta, out[:-5] + ".meta.json")
            jobs.append(out)
    json.dump(prompts, open(os.path.join(dst, "ab_prompts.json"), "w"), indent=1)
    print(f"{len(jobs)} jobs")
    C.run(p, jobs, on_event=print)
    texts = [json.loads(l) for l in open(p.path("log.jsonl")) if '"texts"' in l]
    json.dump({os.path.basename(t["job"]): t["texts"] for t in texts}, open(os.path.join(dst, "ab_rewritten.json"), "w"), indent=1)


def report(dst):
    clips = {}
    for d in ("clips_A", "clips"):
        for f in sorted(os.listdir(os.path.join(dst, d))) if os.path.isdir(os.path.join(dst, d)) else []:
            if not f.endswith(".mp4") or f.endswith("-audio.mp4"):
                continue
            sid = f.split("_")[0]
            v = "A" if d == "clips_A" else f.split("_")[1]
            clips.setdefault(sid, {})[v] = os.path.join(dst, d, f)
    tiles = []
    for sid, vs in sorted(clips.items()):
        if len(vs) < 2:
            continue
        for v, f in sorted(vs.items()):
            out = os.path.join(dst, f"ab_{sid}_{v}.jpg")
            dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", f],
                                       capture_output=True, text=True).stdout or 2)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", f, "-vf",
                            f"fps=5/{dur:.2f},scale=180:-2,tile=5x1:padding=3,drawtext=text='{sid} {v}':x=6:y=6:fontsize=18:"
                            "fontcolor=white:box=1:boxcolor=black@0.6", "-frames:v", "1", out], check=True)
            tiles.append(out)
    if tiles:
        subprocess.run(["ffmpeg", "-v", "error", "-y", *sum((["-i", t] for t in tiles), []), "-filter_complex",
                        f"vstack=inputs={len(tiles)}", os.path.join(dst, "ab_sheet.jpg")], check=True)
        print("sheet:", os.path.join(dst, "ab_sheet.jpg"))


if __name__ == "__main__":
    cmd = sys.argv[1]
    {"setup": lambda: setup(sys.argv[2], sys.argv[3]), "queue": lambda: queue(sys.argv[2], sys.argv[3], *sys.argv[4:5]),
     "report": lambda: report(sys.argv[2])}[cmd]()
