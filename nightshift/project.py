"""A project is one video, kept in one folder:

    project.json    settings (ComfyUI address, sizes, workflows, mode)
    canon.json      characters, wardrobe per framing, never-lists, worlds, defaults
    shots.json      the shot list (song-agnostic; lip-sync shots anchor to a lyric line)
    song/           caption.md, lyrics.txt, the chosen song, beatmap.json, words.json, lines.json
    refs/           reference images; approved character sheets land in refs/sheets/
    jobs/           built ComfyUI API jobs (+ .meta.json: workflow, shot, seeds)
    sheets/ stills/ clips/ songs/   what ComfyUI renders
    review/         contact sheets, A/B reels, numbered review copies
    overlay/        overlay data, frames, alpha chunks
    out/            passNN.mp4 + passNN_notes.md
    log.jsonl       every job submitted, finished or failed

Files ComfyUI reads (stills, sheets, audio) are staged into its input folder; files it writes land under its output
folder at <output_subdir>/<stills|clips|songs>/. Put the project inside ComfyUI's output folder (the default for
`nightshift init --comfy-dir`) and renders appear in the project with no copying. Anywhere else, `collect` copies
or downloads them.
"""
import glob
import hashlib
import json
import os
import shutil
import time

from . import workflows as W

DEFAULTS = {
    "name": None,
    "comfy": {"url": "http://127.0.0.1:8188", "dir": None, "output_subdir": None, "input_subdir": None},
    "fps": 24,
    "work_size": [1280, 768],       # what the video models render (LTX likes multiples of 32)
    "crop": [1280, 720],            # 16:9 cut from the work frame
    "final_size": [1920, 1080],
    "video_frames": 121,            # default clip length (8n+1)
    "mode": "director",             # director: stop for the human at checkpoints. yolo: the agent picks and carries on.
    "takes": {"default": 1, "complex": 4},
    "workflows": {
        "still": "still_flux", "edit2": "edit_flux_2image", "edit3": "edit_flux_3image",
        "ff": "vid_ltx", "fflf": "vid_ltx", "lipsync": "vid_ltx", "t2v": "vid_ltx_t2v",   # hexe's single LTX graph (Nov 17)
        "song": "song_minimax_m3", "sheet_text": "sheet_from_text", "sheet_image": "sheet_from_image", "vocals": "vocals_melband",
    },
    "sheets": {"candidates": 3, "approve": True, "yolo_source": "text", "seed": 7001},
    "timeline": {"min_seconds": 1.0, "max_seconds": 12.0, "max_fit_seconds": 15.0, "snap": 0.35},
    "grade": {"look": "A2_portra_dusk_plus", "lifts": []},
    "finish": {"chunk_seconds": 9.0, "halftone": None, "grain": 9},
    "watchdog": {"stall_minutes": 6, "progress_stall_minutes": 10, "first_step_minutes": 3, "idle_minutes": 20, "max_minutes_per_frame": 0.12,
                 "min_minutes": 4, "retries": 1, "poll_seconds": 10},
    "overlay": {},
}

# Profiles: presets layered under project.json (project.json still wins on any key it sets).
#   profile      full = the first video's settings (a ~50-shot, ~7 hour pass); short = a ~30-40 s video in about an hour
#   aspect       16:9 or 9:16 (stills, edits, video renders, crop and delivery size all follow)
#   image_model  flux3 (the default) = FLUX 3 Image Klein through hexe's all-in-one graph; flux2 = Flux 2 Klein 9B (the first video)
#                (img_flux3: stills and identity edits, distilled model, 15-16 steps); flux3_split = the earlier per-job graphs
#   image_rewrite  {"still": false, "edit": false, "sheet": true, "place": true}: the prompt rewriter per job kind
#   place_model  krea2 (written into new projects from Dec 12): stills with no one in them use Krea 2 Turbo
#                (workflows/still_krea2); leave it out to make places with the image_model's still graph
#   frames_from_sheet  character frames made straight from the sheet (default: true when the edit graph is img_flux3)
#   face_min  {"close": 0.5, "medium": 0.45, "wide": 0.3}: below this, a frame from the sheet gets two more seeds
PROFILES = {
    "full": {},
    "short": {
        "video_frames": 97,
        "takes": {"default": 1, "complex": 1},
        "sheets": {"candidates": 2},
        "song_seeds": [101, 202, 303, 404],         # a 40 s song renders in about a minute: take the best of four
        "song_max_seconds": 40,
        "timeline": {"min_seconds": 1.5, "max_seconds": 6.0, "max_fit_seconds": 8.0},
        "yolo_variants": False,
        "identity_candidates": 2,      # two identity edits per shot, the closer face match kept
        "overlay": {"enabled": False},
        "finish": {"chunk_seconds": 12.0, "halftone": None, "grain": 7},
    },
}
ASPECTS = {
    "16:9": {"work_size": [1280, 768], "crop": [1280, 720], "final_size": [1920, 1080]},
    "9:16": {"work_size": [768, 1280], "crop": [720, 1280], "final_size": [1080, 1920]},
}
IMAGE_MODELS = {
    "flux2": {},
    # FLUX 3 through hexe's all-in-one graph: character frames made straight from the three-panel sheet (Nov 18 tests)
    "flux3": {"workflows": {"still": "img_flux3", "edit2": "img_flux3", "edit3": "img_flux3",
                            "sheet_text": "sheet_from_text_flux3", "sheet_image": "sheet_from_image_flux3"}},
    # the per-job FLUX 3 graphs used before hexe's all-in-one (Nov 18): base model, 50 steps
    "flux3_split": {"workflows": {"still": "still_flux3", "edit2": "edit_flux3_2image", "edit3": "edit_flux3_3image",
                                  "sheet_text": "sheet7_from_text_flux3", "sheet_image": "sheet7_from_image_flux3"}},
}


def presets(file_cfg, warnings=None):
    """The profile / aspect / image_model layers a project.json asks for, merged.
    An unknown value raises, or, given a warnings list, falls back to the default and notes it there (so one bad value
    can't lock a project: every later call, even the one that would fix project.json, opens the project first)."""
    out = {}
    for table, key, default in ((PROFILES, "profile", "full"), (ASPECTS, "aspect", None), (IMAGE_MODELS, "image_model", "flux3")):
        name = (file_cfg or {}).get(key) or default
        if name is not None and name not in table:
            msg = f"project.json {key} '{name}': choose one of {', '.join(table)}"
            if warnings is None:
                raise ValueError(msg)
            warnings.append(msg + (f" (using '{default}' for now)" if default else " (ignored for now)"))
            name = default
        if name is None:
            continue
        out = _merge(out, table[name])
    return out


def check_config(file_cfg):
    """Errors in a project.json about to be written: unknown profile / aspect / image_model. Empty list = fine."""
    w = []
    presets(file_cfg, w)
    return [x.split(" (using")[0].split(" (ignored")[0] for x in w]


SHOT_MODES = ("ff", "fflf", "lipsync", "t2v", "reuse")
FRAMINGS = ("close", "medium", "wide")


def check_shots(doc, canon=None):
    """Problems in a shots.json, each naming the shot and the field: ["shot s04, field 'mode': 'ffl' is not a mode
    (ff, fflf, lipsync, t2v, reuse)", ...]. Empty list = fine. canon (canon.json) also checks character and world keys."""
    shots = doc.get("shots") if isinstance(doc, dict) else doc
    if not isinstance(shots, list):
        return ["shots.json needs a \"shots\" list"]
    canon = canon or {}
    chars = canon.get("characters")          # None: no canon to check against; {}: a cast-less (abstract) project
    worlds = canon.get("worlds") or {}
    out, ids = [], [s.get("id") for s in shots if isinstance(s, dict)]
    for i, s in enumerate(shots):
        if not isinstance(s, dict):
            out.append(f"shot #{i + 1}: not an object")
            continue
        sid = s.get("id")
        who = f"shot {sid}" if sid else f"shot #{i + 1}"
        bad = lambda field, why: out.append(f"{who}, field '{field}': {why}")
        if not sid:
            bad("id", "missing")
        elif ids.count(sid) > 1 and ids.index(sid) == i:
            bad("id", f"used by {ids.count(sid)} shots")
        mode = s.get("mode")
        if mode not in SHOT_MODES:
            bad("mode", (f"'{mode}' is not a mode" if mode else "missing") + f" ({', '.join(SHOT_MODES)})")
        if s.get("dropped"):
            continue
        if mode == "reuse":
            if not s.get("src"):
                bad("src", "a reuse shot needs the take to reuse")
        elif mode in SHOT_MODES and not (s.get("video") or "").strip():
            bad("video", "missing: every rendered shot needs a motion prompt")
        if s.get("framing") is not None and s.get("framing") not in FRAMINGS:
            bad("framing", f"'{s['framing']}' ({', '.join(FRAMINGS)})")
        if "chars" in s and not isinstance(s["chars"], list):
            bad("chars", "must be a list of character keys")
        elif chars is not None:
            for c in s.get("chars") or []:
                if c not in chars:
                    bad("chars", f"'{c}' is not a character in canon.json ({', '.join(chars) or 'it has none'})")
        if s.get("add") and chars is not None and (s["add"] or {}).get("char") not in chars:
            bad("add.char", f"'{(s['add'] or {}).get('char')}' is not a character in canon.json")
        if s.get("world") and worlds and s["world"] not in worlds:
            bad("world", f"'{s['world']}' is not a world in canon.json ({', '.join(worlds)})")
        for f in ("start_shot", "end_shot", "still_from"):
            if s.get(f) and s[f] not in ids:
                bad(f, f"'{s[f]}' is not a shot id")
        if "seed" in s and not isinstance(s["seed"], int):
            bad("seed", f"{s['seed']!r} is not a whole number")
        if bool(s.get("edit_ref")) != bool(s.get("edit_prompt")):
            bad("edit_ref" if not s.get("edit_ref") else "edit_prompt", "edit_ref and edit_prompt go together")
    return out


def _same_bytes(a, b):
    if os.path.getsize(a) != os.path.getsize(b):
        return False
    with open(a, "rb") as fa, open(b, "rb") as fb:
        while True:
            x, y = fa.read(1 << 20), fb.read(1 << 20)
            if x != y:
                return False
            if not x:
                return True


def _merge(a, b):
    out = dict(a)
    for k, v in (b or {}).items():
        out[k] = _merge(a[k], v) if isinstance(v, dict) and isinstance(a.get(k), dict) else v
    return out


def _load(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _dump(data, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    for i in range(20):              # Windows: a reader (the Studio page, antivirus) can hold the file for a moment (Dec 12)
        try:
            os.replace(tmp, path)
            break
        except PermissionError:
            if i == 19:
                raise
            time.sleep(0.1 * (i + 1))
    return path


class Project:
    def __init__(self, root):
        self.root = os.path.abspath(root)
        if not os.path.exists(self.path("project.json")):
            raise FileNotFoundError(f"{self.root} has no project.json (nightshift init <folder> makes one)")
        file_cfg = _load(self.path("project.json"), {})
        self.warnings = []
        self.cfg = _merge(_merge(DEFAULTS, presets(file_cfg, self.warnings)), file_cfg)
        for k, (table, default) in {"profile": (PROFILES, "full"), "aspect": (ASPECTS, None), "image_model": (IMAGE_MODELS, "flux3")}.items():
            if file_cfg.get(k) is not None and file_cfg[k] not in table:   # the bad value must not leak into cfg either
                self.cfg.pop(k, None) if default is None else self.cfg.update({k: default})
        if self.cfg.get("place_model") == "krea2" and "place" not in (file_cfg.get("workflows") or {}):
            self.cfg["workflows"] = dict(self.cfg["workflows"], place="still_krea2")   # places (no one in frame) from Krea 2
        if file_cfg.get("aspect") in ASPECTS:   # the aspect owns the sizes: an old project.json's 16:9 sizes must not win over "aspect": "9:16"
            self.cfg.update(ASPECTS[file_cfg["aspect"]])
        self.name = self.cfg.get("name") or os.path.basename(self.root)
        self._client = None

    # ---- paths -------------------------------------------------------------------------------
    def path(self, *p):
        return os.path.join(self.root, *p)

    def rel(self, p):
        return os.path.relpath(os.path.abspath(p), self.root).replace(os.sep, "/")

    @property
    def comfy_dir(self):
        d = self.cfg["comfy"].get("dir")
        if d and os.name != "nt" and len(d) > 2 and d[1] == ":" and d[0].isalpha():
            return None     # a Windows path read on Linux/macOS (a copied project): upload instead of making a "C:\..." folder
        return os.path.abspath(os.path.expanduser(d)) if d else None

    @property
    def output_subdir(self):
        """Where ComfyUI writes this project's renders, relative to its output folder."""
        sub = self.cfg["comfy"].get("output_subdir")
        if sub:
            return sub.strip("/")
        if self.comfy_dir:
            out = os.path.join(self.comfy_dir, "output")
            if os.path.commonpath([out, self.root]) == out:
                return os.path.relpath(self.root, out).replace(os.sep, "/")
        return f"nightshift/{self.name}"

    @property
    def input_subdir(self):
        return (self.cfg["comfy"].get("input_subdir") or f"nightshift/{self.name}").strip("/")

    @property
    def renders_in_place(self):
        """True when ComfyUI's output folder for this project IS the project folder."""
        if not self.comfy_dir:
            return False
        return os.path.abspath(os.path.join(self.comfy_dir, "output", self.output_subdir)) == self.root

    def prefix(self, kind, name):
        """filename_prefix for a ComfyUI save node: <output_subdir>/<kind>/<name>"""
        return f"{self.output_subdir}/{kind}/{name}"

    def workflow_dirs(self):
        return [self.path("workflows")]

    def workflow(self, role):
        name = self.cfg["workflows"].get(role, role)
        return W.Workflow.load(name, self.workflow_dirs())

    # ---- documents -------------------------------------------------------------------------------
    def load(self, name, default=None):
        return _load(self.path(name), default)

    def save(self, name, data):
        return _dump(data, self.path(name))

    @property
    def canon(self):
        return self.load("canon.json", {})

    def shots(self, name="shots.json"):
        return self.load(name, {"shots": []})["shots"]

    def shot(self, sid, name=None):
        for n in ([name] if name else ["shots_resolved.json", "shots.json"]):
            for s in self.load(n, {"shots": []})["shots"]:
                if s["id"] == sid:
                    return s
        return None

    def patch_shot(self, sid, fields, name="shots.json"):
        doc = self.load(name, {"shots": []})
        for s in doc["shots"]:
            if s["id"] == sid:
                for k, v in fields.items():
                    if v is None:
                        s.pop(k, None)
                    else:
                        s[k] = v
                if name == "shots.json":
                    bad = [b for b in check_shots(doc, self.canon) if b.startswith(f"shot {sid},")]
                    if bad:
                        raise ValueError(f"shot {sid} not patched: " + "; ".join(bad))
                self.save(name, doc)
                return s
        raise KeyError(f"no shot {sid} in {name}")

    def log(self, event, **kw):
        rec = {"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": event, **kw}
        with open(self.path("log.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
        return rec

    # ---- ComfyUI -------------------------------------------------------------------------------
    @property
    def client(self):
        if self._client is None:
            from .comfy import Comfy
            # one client id per project, the same in every run: ComfyUI sends progress messages only to the client id
            # that queued the prompt, so a run that picks up jobs queued by an earlier run still hears them
            cid = "nightshift-" + hashlib.sha1(self.root.encode("utf-8")).hexdigest()[:10]
            self._client = Comfy(self.cfg["comfy"]["url"], self.comfy_dir, client_id=cid)
        return self._client

    def stage_input(self, src, name=None):
        """Make a local file readable by ComfyUI's LoadImage / LoadAudio nodes. Returns the name to put in the node."""
        src = src if os.path.isabs(src) else self.path(src)
        if not os.path.exists(src):
            raise FileNotFoundError(src)
        name = name or os.path.basename(src)
        if self.comfy_dir:
            dst_dir = os.path.join(self.comfy_dir, "input", *self.input_subdir.split("/"))
            os.makedirs(dst_dir, exist_ok=True)
            dst = os.path.join(dst_dir, name)
            if os.path.exists(dst) and (os.path.samefile(src, dst) or _same_bytes(src, dst)):
                pass        # already there: don't rewrite a file a queued job may be reading right now
            else:           # write beside it and swap in, so ComfyUI never loads a half-written file
                tmp = dst + ".part"
                shutil.copyfile(src, tmp)
                os.replace(tmp, dst)
        else:
            self.client.upload(src, self.input_subdir, name)
        return f"{self.input_subdir}/{name}"

    def collect(self, files):
        """Bring rendered files (ComfyUI history entries) into the project folder; returns local paths."""
        out = []
        for f in files:
            sub = (f.get("subfolder") or "").replace("\\", "/")
            if f.get("type", "output") != "output" or not (sub == self.output_subdir or sub.startswith(self.output_subdir + "/")):
                continue
            rel = sub[len(self.output_subdir):].strip("/")
            dst = self.path(*([p for p in rel.split("/") if p] + [f["filename"]]))
            if not os.path.exists(dst):
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                src = os.path.join(self.comfy_dir, "output", *sub.split("/"), f["filename"]) if self.comfy_dir else None
                if src and os.path.exists(src):
                    shutil.copyfile(src, dst)
                else:
                    self.client.download(f, dst)
            out.append(dst)
        return out

    # ---- renders on disk -------------------------------------------------------------------------------
    def renders(self, kind, pattern="*"):
        """Rendered files in stills/, clips/ or songs/, oldest first. VideoHelperSuite may save a clip twice (x.mp4 and
        x-audio.mp4): the -audio copy is used only when it is the only one (newer VHS builds save just that)."""
        found = glob.glob(self.path(kind, pattern))
        names = set(found)
        hits = [p for p in found if not (p.endswith("-audio.mp4") and p[:-10] + ".mp4" in names)]
        return sorted(hits, key=os.path.getmtime)

    def latest_still(self, sid, model):
        hits = [p for p in self.renders("stills", f"{sid}_{model}_*") if p.lower().endswith((".png", ".jpg", ".webp"))]
        if not hits:
            raise FileNotFoundError(f"no '{model}' still for shot {sid} yet (stills/{sid}_{model}_*.png)")
        return hits[-1]


def init(root, name=None, comfy_url=None, comfy_dir=None, template=None, mode="director", skip=(), image_model="flux3"):
    """Create a project folder from the starter template."""
    root = os.path.abspath(root)
    starter = template or os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "projects", "starter"))
    if os.path.exists(os.path.join(root, "project.json")):
        raise FileExistsError(f"{root} already has a project.json")
    os.makedirs(root, exist_ok=True)
    for dirpath, _, files in os.walk(starter):
        rel = os.path.relpath(dirpath, starter)
        os.makedirs(os.path.join(root, rel), exist_ok=True)
        for f in files:
            if os.path.normpath(os.path.join(rel, f)).replace(os.sep, "/") in skip:
                continue
            dst = os.path.join(root, rel, f)
            if not os.path.exists(dst):
                shutil.copyfile(os.path.join(dirpath, f), dst)
    for d in ("jobs", "sheets", "stills", "clips", "songs", "review", "overlay", "out", "workflows"):
        os.makedirs(os.path.join(root, d), exist_ok=True)
    cfg = _load(os.path.join(root, "project.json"), {})
    cfg["name"] = name or os.path.basename(root)
    cfg.setdefault("comfy", {})
    if comfy_url:
        cfg["comfy"]["url"] = comfy_url
    if comfy_dir:
        cfg["comfy"]["dir"] = comfy_dir
    cfg["mode"] = mode
    cfg.setdefault("image_model", image_model)      # written down, so a later change of the default can't switch it
    cfg.setdefault("place_model", "krea2")          # Dec 12: new projects make places with Krea 2 (older ones stay on FLUX)
    _dump(cfg, os.path.join(root, "project.json"))
    return Project(root)
