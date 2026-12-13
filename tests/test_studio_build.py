"""Studio projects with one and three places build every still job for both image models (no ComfyUI needed)."""
import json, os, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
from nightshift import studio, build as B
from nightshift.project import Project


def check_places():
    """Dec 12: new projects make places (stills with no one in them) with Krea 2, worded positively, the rewriter told to keep
    the place, the light and the emptiness; a project made before (no place_model) keeps FLUX for them."""
    d = tempfile.mkdtemp(); cd = os.path.join(d, "ComfyUI")
    os.makedirs(os.path.join(cd, "input")); os.makedirs(os.path.join(cd, "output"))
    form = {"name": "t", "length": "short", "aspect": "16:9", "image_model": "flux3", "mode": "yolo", "scenes": ["desert-highway", "snow-motel", "living-room"],
            "comfy_url": "http://127.0.0.1:1", "comfy_dir": cd, "song": {"source": "generate"},
            "character": {"noun": "woman", "look": "late twenties, curly red hair", "outfit": "a denim jacket"}}
    p = Project(studio.create(os.path.join(cd, "output", "nightshift", "t"), form).root)
    assert p.cfg.get("place_model") == "krea2" and p.cfg["workflows"].get("place") == "still_krea2", p.cfg.get("workflows")
    b = B.Builder(p)
    s = dict(next(x for x in b.shots if x["mode"] in B.STILL_MODES), chars=[], id="zz", action="an empty room with no people, no text")
    job = json.load(open(b.still_job(s) if os.path.isabs(b.still_job(s)) else p.path(b.still_job(s))))
    prm = next(v["inputs"]["value"] for v in job.values() if v.get("_meta", {}).get("title") == "ns_prompt")
    sysp = next(v["inputs"]["value"] for v in job.values() if "System Prompt" in v.get("_meta", {}).get("title", ""))
    assert "no people" not in prm.lower() and "no text" not in prm.lower() and "deserted" in prm, prm
    assert "never by naming people" in sysp
    assert any(v["class_type"] == "SaveImage" for v in job.values())
    cfg = json.load(open(p.path("project.json"))); cfg.pop("place_model"); json.dump(cfg, open(p.path("project.json"), "w"))
    p2 = Project(p.root)
    assert "place" not in p2.cfg["workflows"], p2.cfg["workflows"]
    print("ok   places: Krea 2 in new projects, worded positively;", prm[:140], "...")


def main():
    check_places()
    for scenes in (["night-avenue"], ["desert-highway", "snow-motel", "living-room"]):
        for model in ("flux3", "flux2"):
            d = tempfile.mkdtemp(); cd = os.path.join(d, "ComfyUI")
            os.makedirs(os.path.join(cd, "input")); os.makedirs(os.path.join(cd, "output"))
            form = {"name": "t", "length": "short", "aspect": "9:16", "image_model": model, "mode": "yolo", "scenes": scenes,
                    "comfy_url": "http://127.0.0.1:1", "comfy_dir": cd, "song": {"source": "generate"},
                    "character": {"noun": "woman", "look": "late twenties, curly red hair", "outfit": "a denim jacket"},
                    "overlay": {"lyrics": True, "hud": False, "color": "contrast"}}
            p = Project(studio.create(os.path.join(cd, "output", "nightshift", "t"), form).root)
            r = B.Builder(p).run("stills")
            assert r["written"] and not r["skipped"], (scenes, model, r)
            print(f"ok {model} {'+'.join(scenes)}: {len(r['written'])} stills")
            if model == "flux3" and len(scenes) == 3:
                # Dec 11: the LTX prompt as the LTX 2.3 guide lays it out; each place's own light in its shots' frames
                b = B.Builder(p)
                s = next(x for x in b.shots if x["mode"] == "lipsync")
                txt = b.ltx_text(s, 169)
                assert txt.startswith("A vertical ") and "The light comes from" in txt and txt.rstrip().endswith("close and clear."), txt
                assert "phrase after phrase" in txt                     # a 7 s clip gets a further beat
                for x in b.shots:
                    if x.get("chars") and x.get("light") and x["mode"] in ("lipsync", "ff"):
                        assert b.light_for(x) == x["light"]
                print("ok   structured LTX prompt:", txt[:160], "...")
                from nightshift import workflows as W
                for on in (False, True):
                    w = W.Workflow.load("vid_ltx"); w.set("use_prompt_rewrite", on)
                    has = any(v["class_type"] == "TextGenerateLTX2Prompt" for v in w.resolved().values())
                    assert has == on, (on, has)
                print("ok   LTX rewriter: in the job only when ltx_rewrite is on")
                assert b.still_size() == (1152, 1920) and tuple(p.cfg["work_size"]) == (768, 1280)
                still = json.load(open(p.path(r["written"][0]))) if not os.path.isabs(r["written"][0]) else json.load(open(r["written"][0]))
                dims = {v["inputs"].get("value") for v in still.values() if v.get("_meta", {}).get("title", "").startswith(("ns_width", "ns_height"))}
                assert dims == {1152, 1920}, dims
                print("ok   stills at 1152x1920, video at 768x1280")
    print("studio build ok")


if __name__ == "__main__":
    main()
