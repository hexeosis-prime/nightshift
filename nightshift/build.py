"""Shot builder: canon + shot list -> ComfyUI jobs.

Stages (run in this order, each after the previous renders are in):
  stills      one text-to-image job per shot that needs a first frame (modes ff, lipsync, fflf)
  sheetedits  identity edits: the shot's still + the character sheet -> the same frame with the right face,
              hair and wardrobe (shots with "still": "edit"); "add" puts a second character in with a third image
  edits       free two-image edits (shots with "edit_ref" + "edit_prompt")
  videos      one video job per shot, by mode: ff (first frame), fflf (first + last frame, song audio),
              lipsync (first frame + song section), t2v (text only). "reuse" shots are skipped.

Rules applied here so nobody has to remember them:
  - wardrobe text follows framing (shoes only in a wide shot) and world (outfit_<world> if the canon has one)
  - each character's never-list goes to the negative prompt, plus a per-mode negative list
  - every seed is fixed and written next to the job (jobs/<name>.meta.json)
  - {lead}-style placeholders in video prompts become the character's video_name, so identity words are identical
    in every shot
Which still a video uses: "still" on the shot (a model output name like "flux", "edit", or any label you gave a
file: drop stills/<id>_<label>_00001_.png and set "still": "<label>"), overridable per run with picks {id: label}.
"""
import json
import math
import os
import re

from .project import Project

NEG = {
    "lipsync": ", microphone, mic stand, holding a microphone, subtitles, captions, text on clothing, letters, logo, extra people, "
               "crowd, bystanders, spinning, turning around, scene cut, words, writing, title card, lower third, watermark",
    "ff": ", scene cut, jump cut, spinning, turning around, extra people, crowd, text, subtitles, microphone",
    "t2v": ", text, letters, subtitles, captions, scene cut",
    "fflf_people": ", microphone, captions, text on clothing, extra people, crowd, bystanders, duplicate person, spinning, turning around, morphing face",
}
BIRDS = ", birds, flock of birds, birds chirping"   # LTX adds birds (and their sound) to about a third of wide outdoor shots
NEG = {k: v + BIRDS for k, v in NEG.items()}
# added to the FLUX 3 upsampler's edit instructions for frames made from a character sheet (sheet_rewriter_light)
REWRITER_LIGHT = ("When a person is taken from a reference image into a new scene, carry over who they are (face, hair, body and "
                  "clothing) but never that image's lighting, backdrop or pose: light the person only with the light sources "
                  "of the new scene, in their color, direction and contrast, so the person sits in the scene like everything "
                  "else in it.")
VOICES = {"woman": ("sings", "singing", "warm, expressive singing style"), "man": ("sings", "singing", "warm, expressive singing style")}
STILL_MODES = ("ff", "lipsync", "fflf")


class ShotError(ValueError):
    """A shot that can't be built, named: shot, stage and the field at fault."""


def _why(e):
    if isinstance(e, KeyError):
        k = e.args[0] if e.args else "?"
        return f"field '{k}' is missing" if isinstance(k, str) and " " not in k else str(k).strip("'\"")
    return str(e)


LTX_REWRITE_KEEP = ("Keep the shot scale the request names (close-up, medium shot or wide shot) for the whole clip and never "
                    "describe another. Keep the time of day, the light and the place the request names; never add a sunset, "
                    "golden light, animals or people it doesn't mention.")


PLACE_REWRITE_KEEP = ("\n\nKeep exactly what the user gives for the place, the time of day, the color and direction of the light, "
                      "and whether the place is empty. Describe an empty place by what is there (bare floor, empty stools, a closed "
                      "room), never by naming people or saying 'no people'. Do not add text, signs with words, or lists of things "
                      "to avoid.")
# Krea 2 looks for places (Dec 12 grid: five looks on the same three places, then the LoRA trigger words). A look swaps the
# checkpoint and the LoRAs in hexe's Krea graph and adds its trigger as the very last words, after the rewriter (the
# rewriter's long photographic paragraph drowned a trigger given before it). Style looks turn the rewriter off: ink wash
# only came through with a short prompt. "rewrite" in a look loses to an explicit image_rewrite.place in project.json.
_CYBER, _LOMO = "CyberRealistic_Krea2_V4.0_fp8_e4m3.safetensors", "gonzaLomoKrea2_v50_fp8.safetensors"
KREA_LOOKS = {
    "snapshot": {"label": "Snapshot", "blurb": "clean, warm, true to life", "unet": _CYBER,
                 "loras": [["RealisticSnapshotKrea2V2.safetensors", 1.0], ["igstyle-krea2-v1_000002000.safetensors", 1.0]],
                 "trigger": "", "rewrite": True},
    "lomo": {"label": "Lomo blur", "blurb": "film photo: dark edges, contrast, soft dreamy blur", "unet": _LOMO,
             "loras": [["krea2_sunsetblur.safetensors", 1.0]], "trigger": "ethereal motion blur style", "rewrite": True},
    "inkwash": {"label": "Ink wash", "blurb": "black ink wash painting, haunted and burnt, only the lights in color",
                "unet": _CYBER, "loras": [["krea2_darkbrush.safetensors", 1.0]], "trigger": "monochrome ink wash style",
                "rewrite": False},
}
DEFAULT_LOOK = "snapshot"

_NOBODY = re.compile(r"(,?\s*(with\s+)?(no|without)\s+(people|one|person|persons|humans|crowd|figures)\b|\bempty of people\b|\bnobody(\s+(around|here|present|in sight))?\b)", re.I)
_NO_TEXT = re.compile(r"(,?\s*(no|without)\s+(text|letters|logos?|watermarks?|signs?|writing)(\s*(,|or|and)\s*(no\s+)?(text|letters|logos?|watermarks?|signs?|writing))*)", re.I)


def _positive(text):
    """Negations Krea can't use: 'no people' becomes 'deserted', 'no text, no logos' goes."""
    t = _NOBODY.sub(", deserted", text or "")
    t = _NO_TEXT.sub("", t)
    return re.sub(r"\s*,\s*,", ",", re.sub(r"^\s*,\s*", "", t)).strip()


class Builder:
    def __init__(self, project: Project, shots_name="shots_resolved.json", picks=None):
        self.p = project
        self.canon = project.canon
        name = shots_name if os.path.exists(project.path(shots_name)) else "shots.json"
        self.shots_name = name
        self.shots = project.shots(name)
        self.by_id = {s["id"]: s for s in self.shots}
        self.picks = picks or {}
        self.neg = dict(NEG, **self.canon.get("negatives", {}))
        self.fps = project.cfg["fps"]

    # ---- helpers -------------------------------------------------------------------------------
    def char(self, key):
        c = dict(self.canon.get("characters", {}).get(key) or {})
        male = (c.get("count") or {}).get("male", 0) and not (c.get("count") or {}).get("female", 0)
        c.setdefault("noun", "man" if male else "woman")
        c.setdefault("pronoun", "he" if c["noun"] == "man" else "she")
        c.setdefault("possessive", "his" if c["noun"] == "man" else "her")
        c.setdefault("signature", "")
        return c

    def ref(self, s, field):
        """The shot another shot points at (start_shot, end_shot, still_from), or a ShotError naming the field."""
        target = self.by_id.get(s.get(field))
        if target is None:
            raise ShotError(f"shot {s['id']}, field '{field}': '{s.get(field)}' is not a shot id")
        return target

    def world(self, s):
        return s.get("world") or self.canon.get("default_world", "real")

    def world_cfg(self, s):
        return (self.canon.get("worlds") or {}).get(self.world(s), {})

    def default_model(self, s):
        if not s.get("chars") and "place" in self.p.cfg["workflows"] and not s.get("still"):
            return "krea"                                   # places come from Krea 2 (still_krea2's one output)
        return self.world_cfg(s).get("still_model") or self.canon.get("still_model", "flux")

    def names(self, text, s):
        """{lead} -> the character's video_name (world-specific video_name_<world> if present)."""
        def rep(m):
            c = self.canon.get("characters", {}).get(m.group(1))
            if not c:
                return m.group(0)
            return c.get(f"video_name_{self.world(s)}") or c.get("video_name") or c.get("person", m.group(1))
        return re.sub(r"\{([A-Za-z0-9_]+)\}", rep, text or "")

    def input_file(self, path, name=None):
        """A project file (refs/x.png) is staged into ComfyUI's input; anything else is assumed to be there already."""
        if not path:
            return path
        local = path if os.path.isabs(path) else self.p.path(path)
        return self.p.stage_input(local, name) if os.path.exists(local) else path

    def frames(self, s):
        return int(s.get("frames", self.p.cfg["video_frames"]))

    def still_label(self, s):
        return self.picks.get(s["id"]) or s.get("still") or self.default_model(s)

    def stage_still(self, s, label=None):
        label = label or self.still_label(s)
        src = self.p.latest_still(s["id"], label)
        return self.p.stage_input(src, f"{s['id']}_{label}.png"), label

    def sheet(self, ch_key, world, override=None):
        c = self.char(ch_key)
        p = override or (c.get("sheet") or {}).get(world) or (c.get("sheet") or {}).get("real")
        if not p:
            raise ValueError(f"character '{ch_key}' has no sheet for world '{world}' in canon.json (run the sheets step, or set sheet_ref)")
        return self.input_file(p)

    def save(self, wf, name, meta):
        return wf.save(self.p.path("jobs", name), meta)

    def still_size(self):
        """Stills render at the work size times still_scale (Dec 11: Ideogram 4.6 and Krea 2 smudge faces under about 1k a
        side; Studio uses 1.5: 1920x1152 for 16:9, 1152x1920 for 9:16, the work size's own shape so nothing is cropped).
        The LTX graph resizes the first frame to the work size, so the video still renders at 1280."""
        w, h = self.p.cfg["work_size"]
        k = float(self.p.cfg.get("still_scale") or 1)
        if k == 1:
            return w, h
        return int(round(w * k / 64) * 64), int(round(h * k / 64) * 64)

    def size(self, wf, still=False):
        """Graphs that render at a fixed size get the project's work size (16:9 or 9:16); image graphs the still size."""
        w, h = self.still_size() if still else self.p.cfg["work_size"]
        wf.try_set("width", w)
        wf.try_set("height", h)
        wf.try_set("long_edge", max(w, h))

    def caption(self, s, person, outfit, action, loc, framing, people):
        """One full caption for caption-style graphs (FLUX 3 Klein): what the switch-built Flux 2 prompt says, in prose."""
        sw = {**self.canon.get("image_switches_default", {}), **self.world_cfg(s).get("switches", {}), **s.get("switches", {})}   # later wins
        shot = {"close": "Close-up", "medium": "Medium shot", "wide": "Wide shot"}.get(framing, "Shot")
        parts = []
        if person:
            subject = f"{shot} of a {person}" + (f", wearing {outfit}" if outfit else "")
            parts.append(subject + (f", {action}" if action else "") + ".")
        else:
            parts.append(f"{shot}" + (f": {action}" if action else "") + ".")
        if loc:
            parts.append(f"Setting: {loc}.")
        look = s.get("style") or self.world_cfg(s).get("style") or self.canon.get("style")   # a shot can carry its own place's look
        if not look:
            look = ("professional cinematic photograph" if sw.get("pro_photo") else "candid handheld film photograph, natural imperfections")
            look += ", " + ("daylight" if sw.get("daytime") else "night") + ", " + ("indoors" if sw.get("indoor") else "outdoors")
            if sw.get("atmosphere"):
                look += ", atmospheric haze and depth"
        parts.append(f"Style: {look}, photorealistic film still, natural clear healthy skin.")
        if person:
            parts.append("Only one person in the frame." if people <= 1 else "")
        parts.append("No text, no letters, no logos, no watermark.")
        return " ".join(p for p in parts if p)

    # ---- stills -------------------------------------------------------------------------------
    def flux3_mode(self, wf, kind, refs=0):
        """hexe's all-in-one FLUX 3 graph: text to image or an edit with this many references, the upsampler per job kind."""
        if not wf.has("text_to_image"):
            return
        wf.set("text_to_image", refs == 0)
        if refs:
            wf.use_refs(refs)
        wf.try_set("prompt_enhancer", bool((self.p.cfg.get("image_rewrite") or {}).get(kind, kind == "sheet")))

    def place_look(self, s):
        """The Krea look for this place: the shot's, its world's (place's), then the project's place_look; snapshot if none."""
        name = s.get("place_look") or self.world_cfg(s).get("place_look") or self.p.cfg.get("place_look") or DEFAULT_LOOK
        return dict(KREA_LOOKS.get(name) or KREA_LOOKS[DEFAULT_LOOK], name=name if name in KREA_LOOKS else DEFAULT_LOOK)

    def apply_look(self, wf, look):
        if wf.has("model"):
            wf.set("model", look["unet"])
        if wf.has("lora_loader"):
            node = wf.graph[wf.spec["roles"]["lora_loader"]["node"]]["inputs"]
            for k in [k for k in node if k.startswith("lora_")]:
                node.pop(k)
            for i, (name, strength) in enumerate(look["loras"], 1):
                node[f"lora_{i}"] = {"on": True, "lora": name, "strength": float(strength)}
        if look.get("trigger") and wf.has("encode_text"):     # last words, after the rewriter
            t = wf.spec["roles"]["encode_text"]
            enc = wf.graph[t["node"]]["inputs"]
            wf.graph["ns_trigger"] = {"class_type": "StringConcatenate", "_meta": {"title": f"nightshift: look trigger ({look['name']})"},
                                      "inputs": {"string_a": enc[t["input"]], "string_b": look["trigger"], "delimiter": ", "}}
            enc[t["input"]] = ["ns_trigger", 0]

    def place_caption(self, s, action, loc, framing):
        """Krea 2 places (Dec 12 tests): the place, the time and the light first, the details after, emptiness said by what is
        there. Krea runs at cfg 1 with the negative zeroed, so 'no people' only puts people in the picture."""
        shot = {"close": "Close-up", "medium": "Medium shot", "wide": "Wide shot"}.get(framing, "Shot")
        light = s.get("light") or self.world_cfg(s).get("light") or ""
        look = s.get("style") or self.world_cfg(s).get("style") or self.canon.get("style") or "documentary photograph, natural film grain"
        parts = [f"{shot} of {_positive(loc)}" if loc else f"{shot}.", _positive(light), _positive(action),
                 "The place is deserted and quiet, only the light and the room.", f"{look}."]
        parts = [p.strip().rstrip(".") for p in parts if p and p.strip()]
        return " ".join(p[0].upper() + p[1:] + "." for p in parts)

    def still_job(self, s):
        place = not s.get("chars") and "place" in self.p.cfg["workflows"]
        wf = self.p.workflow("place" if place else "still")
        wf.apply_defaults()
        self.flux3_mode(wf, "still")
        if place:
            look = self.place_look(s)
            rewrite = bool((self.p.cfg.get("image_rewrite") or {}).get("place", look.get("rewrite", True)))
            wf.try_set("prompt_enhancer", rewrite)
            if rewrite:
                wf.append("rewrite_system", PLACE_REWRITE_KEEP)
            self.apply_look(wf, look)
        chars = [self.char(c) for c in s.get("chars", [])]
        loc = (s.get("location") or self.world_cfg(s).get("location") or self.canon.get("location", "")) + \
              (", " + s["location_extra"] if s.get("location_extra") else "")
        framing = s.get("framing", "medium")
        person = outfit = action = ""
        fem = male = 0
        if chars:
            ch = chars[0]   # the structured prompt is built for one person; add a second with a 3-image sheet edit
            outfits = ch.get(f"outfit_{self.world(s)}") or ch.get("outfit") or {}
            person, outfit, action = ch.get("person", ""), outfits.get(framing, ""), s.get("action", "")
            fem, male = (ch.get("count") or {}).get("female", 0), (ch.get("count") or {}).get("male", 0)
        else:
            action = s.get("action", "")
        if wf.spec.get("prompt_style") == "place":
            wf.set("prompt", self.place_caption(s, action, loc, framing))
        elif wf.has("person"):
            wf.set("person", person)
            wf.set("outfit", outfit)
            wf.set("action", action)
            wf.set("location", loc)
            wf.try_set("female_count", fem)
            wf.try_set("male_count", male)
        elif wf.spec.get("prompt_style") == "caption":
            wf.set("prompt", self.caption(s, person, outfit, action, loc, framing, fem + male))
        else:
            wf.set("prompt", ", ".join(x for x in (person, ("wearing " + outfit) if outfit else "", action, loc) if x))
        sw = {**self.canon.get("image_switches_default", {}), **self.world_cfg(s).get("switches", {}), **s.get("switches", {})}   # later wins
        for k, v in sw.items():
            wf.try_set(f"switch.{k}", bool(v))
        wf.try_set("switch.closeup", framing == "close" and bool(chars))
        w, h = self.still_size()                        # the video size's shape, at still_scale
        wf.try_set("long_edge", max(w, h))
        wf.try_set("short_edge", min(w, h))
        wf.try_set("vertical", h > w)
        wf.try_set("width", w)
        wf.try_set("height", h)
        wf.seed(s["seed"])
        never = ", ".join([c.get("never", "") for c in chars if c.get("never")] + ([self.canon["never_common"]] if self.canon.get("never_common") else []))
        if never:
            wf.append("negative", ", " + never)      # (a graph with no negative, like Krea's, skips this)
        label = self.still_label(s)
        keep = label if label in wf.outputs() else (s.get("edit_base") if s.get("edit_base") in wf.outputs() else self.default_model(s))
        if keep not in wf.outputs():
            keep = wf.outputs()[0]
        for o in wf.outputs():
            wf.output(self.p.prefix("stills", f"{s['id']}_{o}"), which=o)
        if s.get("prune", True) and len(wf.outputs()) > 1:
            wf.prune_outputs(keep)
        return self.save(wf, f"{s['id']}_still.json", {"kind": "still", "shot": s["id"], "seed": s["seed"], "model": keep})

    # ---- identity edits -------------------------------------------------------------------------------
    def sheet_text(self, s, wording):
        ch_key = s["chars"][0]
        c = self.char(ch_key)
        who, pos = c["noun"], c["possessive"]
        expr = s.get("expr") or "natural"
        extra = c.get("edit_extra", "")
        if wording == "C":    # BFL "image N" naming + exhaustive preservation, skin tone not carried from the sheet
            sig = (c["signature"] + ", ") if c["signature"] else ""
            return (f"Modify image 1 using image 2 for reference. Replace the {who} in image 1 with the {who} from the film character sheet in image 2, "
                    f"carrying over {pos} exact face, facial structure, eyes, nose, mouth, jawline, {sig}body proportions and clothing from image 2. "
                    f"The {who}'s facial expression is {expr}. {extra} "
                    f"Preserve image 1 exactly: the pose, body position, hand positions, camera angle, framing, lens, lighting direction and color, background and composition stay unchanged. "
                    f"Only one {who} in the image. Style: photorealistic cinematic film still, natural clear healthy skin, flattering soft light on the face.")
        return (f"using [reference_image1] as the base, update the appearance of the {who} to match the film character sheet from [reference_image2] "
                f"using accurate face, hair, body proportions and clothing carried over exactly from [reference_image2]. keep the exact same pose, "
                f"body position, camera angle, framing, lens, lighting, colors and background as [reference_image1]. "
                f"the {who}'s facial expression is {expr}. {extra} "
                f"photorealistic, clear healthy even skin, flattering soft light on the face, plain clothing with no lettering or print, only one {who} in the image.")

    def people_in(self, s, label):
        """How many people the base still shows (faces at least 3% of the frame width). 1 if it can't tell."""
        try:
            from . import score
            import cv2
            img = cv2.imread(self.p.latest_still(s["id"], label))
            small, fs = score.faces(img)
            return max(1, sum(1 for f in fs if f[2] >= 0.03 * small.shape[1]))
        except Exception:
            return 1

    # ---- frames made straight from the character sheet (hexe, Nov 18) ------------------------------------------
    FRAMING_WORDS = {"close": "close-up", "medium": "medium shot", "wide": "wide full-body shot"}

    def from_sheet(self, s):
        """Character frames made straight from the sheet (no text still, no face edit): FLUX 3 all-in-one graph only.
        project.json "frames_from_sheet" (default true when the edit graph can do it); a shot can opt out with
        "from_sheet": false."""
        if not (s.get("chars") and s.get("still") == "edit" and s.get("from_sheet", True)):
            return False
        on = self.p.cfg.get("frames_from_sheet")
        if on is None:
            on = self.p.workflow("edit2").has("text_to_image")
        return bool(on)

    def sheet_frame_job(self, s, seed=None, tag="edit", style=None, rewriter_light=None):
        """One frame from the character sheet(s) plus any location plates: the sheet is <ref_image_0> (a second
        character's sheet next), location plates after them. The prompt says who, how they look, what they do, the
        framing, the place and the light; the face comes from the sheet. 16 steps cfg 1 (image_rewrite "sheet": true).
        project.json "sheet_prompt": "scene_id" (default since Nov 19: the place and its light first, the person lit by it,
        hexe's identity block), "scene" (the same with "use the sheet only for who she is") or "v1" (who first, light last); "sheet_rewriter_light": true adds REWRITER_LIGHT to the upsampler's edit instructions."""
        world = self.world(s)
        keys = list(s["chars"][:2]) + ([s["add"]["char"]] if s.get("add") and len(s["chars"]) < 2 else [])
        refs = [self.sheet(k, (s["add"].get("world", world) if s.get("add") and k == s["add"]["char"] else world),
                           s.get("sheet_ref") if i == 0 else None) for i, k in enumerate(keys)]
        plates = list(s.get("location_refs") or self.world_cfg(s).get("location_refs") or [])[:4 - len(refs)]
        refs += [self.input_file(x) for x in plates]
        ordinal = ["first", "second", "third", "fourth"]
        framing = self.FRAMING_WORDS.get(s.get("framing", "medium"), s.get("framing", "medium shot"))
        people = []
        for i, k in enumerate(keys):
            c = self.char(k)
            outfit = (c.get(f"outfit_{world}") or c.get("outfit") or {}).get(s.get("framing", "medium"), "")
            sent = (f"the {c['noun']} from the character sheet in the {ordinal[i]} reference image. Preserve {c['possessive']} "
                    f"exact identity: {c.get('person', '')}.")
            if outfit:
                sent += f" {c['pronoun'].capitalize()} wears {outfit}."
            people.append(sent)
        style_name = style or self.p.cfg.get("sheet_prompt") or "scene_id"
        if style_name != "v1":
            text = self._scene_first_text(s, keys, refs, plates, framing, ordinal, style_name)
        else:
            text = self._sheet_v1_text(s, keys, plates, framing, ordinal, people)
        wf = self.p.workflow("edit2")
        wf.apply_defaults()
        self.flux3_mode(wf, "sheet", len(refs))
        if (self.p.cfg.get("sheet_rewriter_light") if rewriter_light is None else rewriter_light) and wf.has("edit_system"):
            wf.set("edit_system", wf.get("edit_system").rstrip() + "\n\n" + REWRITER_LIGHT)
        self.size(wf, still=True)
        for i, r in enumerate(refs):
            wf.set(f"image{i + 1}", r)
        wf.set("prompt", text)
        never = ", ".join(self.char(k).get("never", "") for k in keys if self.char(k).get("never"))
        if never:
            wf.append("negative", ", " + never)
        seed = s["seed"] if seed is None else seed
        wf.seed(seed)
        wf.output(self.p.prefix("stills", f"{s['id']}_{tag}"))
        return self.save(wf, f"{s['id']}_{tag}.json", {"kind": "edit", "shot": s["id"], "seed": seed, "label": tag,
                                                     "from_sheet": True, "refs": len(refs), "sheet_prompt": style_name})

    # how the light lands, when the shot has no "light" of its own: from the world (night/day, indoors/outdoors)
    WORLD_LIGHT = {(False, False): "the street lamps, signs and lit windows of the place, coming from the side, with deep shadows",
                   (False, True): "the lamps and practical lights in the room, warm pools of light with dark corners",
                   (True, False): "natural daylight from the sky, the sun low and to one side",
                   (True, True): "daylight through the windows from one side, falling off softly into the room"}

    def light_for(self, s):
        """Where the light in this shot comes from: the shot's "light", the world's "light", or one made from the world."""
        if s.get("light"):
            return s["light"]
        w = self.world_cfg(s)
        if w.get("light"):
            return w["light"]
        sw = w.get("switches") or {}
        return self.WORLD_LIGHT[(bool(sw.get("daytime", w.get("daytime"))), bool(sw.get("indoor", w.get("indoor"))))]

    def _action_sentence(self, s, lead):
        act, expr = s.get("action", ""), s.get("expr")
        if not (act or expr):
            return ""
        pron = lead["pronoun"].capitalize()
        first = act.split(" ", 1)[0] if act else ""
        if act and (first[:1].isupper() or first.lower() in ("she", "he", "they", "her", "his", "the")):
            said = act.rstrip(".")                        # already a sentence ("She laughs ...")
        elif first.endswith("ing"):
            said = f"{pron} {'are' if lead['pronoun'] == 'they' else 'is'} {act}"   # "walking slowly ..." -> "She is walking slowly ..."
        else:
            said = f"{pron} {act}" if act else ""
        if expr:
            said = (said + f", looking {expr}") if said else f"{pron} looks {expr}"
        return f"{said}."

    def _scene_first_text(self, s, keys, refs, plates, framing, ordinal, style_name):
        """Scene first, then the person placed into its light (Nov 18 lighting test).
        "scene": the sheet is used only for who they are.  "scene_id": hexe's identity block instead."""
        world_style = self.world_cfg(s).get("style", "")
        loc = (s.get("location") or self.world_cfg(s).get("location") or self.canon.get("location", "")) + \
              (", " + s["location_extra"] if s.get("location_extra") else "")
        light = self.light_for(s).rstrip(".")
        n0 = len(keys)
        if plates:
            which = " and ".join(f"the {ordinal[n0 + j]} reference image" for j in range(len(plates)))
            place = f"the place shown in {which}" + (f", {loc}" if loc else "")
        else:
            place = loc or "the scene"
        text = f"Create a cinematic film still, a {framing}, in {place}. The light here comes from {light}."
        who = []
        for i, k in enumerate(keys):
            c = self.char(k)
            outfit = (c.get(f"outfit_{self.world(s)}") or c.get("outfit") or {}).get(s.get("framing", "medium"), "")
            sent = f"the {c['noun']} from the character sheet in the {ordinal[i]} reference image ({c.get('person', '')})"
            if outfit:
                sent += f", wearing {outfit}"
            who.append(sent)
        text += " In this scene is " + ", and ".join(who) + "."
        if s.get("add") and len(keys) > 1:
            text += f" The {self.char(keys[1])['noun']} is {s['add'].get('where', 'in the shot with them')}."
        lead = self.char(keys[0])
        act = self._action_sentence(s, lead)
        if act:
            text += " " + act
        pron, poss = lead["pronoun"], lead["possessive"]
        obj = {"she": "her", "he": "him", "they": "them"}.get(pron, "them")
        are = "are" if pron == "they" else "is"
        text += (f" {pron.capitalize()} {are} lit only by the light of this place, in its color, direction and contrast: "
                 f"part of {poss} face falls into shadow, and {poss} skin, hair and clothes pick up the color of the light "
                 f"around {obj}, exposed the same as the rest of the scene, with no extra light on {poss} face.")
        if style_name == "scene_id":
            marks = "freckles, " if "freckle" in " ".join(self.char(k).get("person", "") for k in keys) else ""
            text += (" The exact same person must remain recognizable regardless of pose, expression, camera angle, "
                     "perspective, lighting, environment or composition. Preserve facial identity above all other elements: "
                     f"same eyes, eye spacing, face shape, nose, mouth, {marks}hair color, hairline and overall facial "
                     "proportions. Photorealistic, realistic skin texture, natural asymmetry, realistic hair, realistic "
                     "anatomy. Do not redesign or reinterpret the character. Generate the image as if it were another "
                     "photograph of the exact same person in a different situation.")
        else:
            text += (f" Use the character sheet only for who {pron} {are}: {poss} face, hair and build, and {poss} clothes. "
                     "Its plain backdrop, even lighting and straight-on pose are not part of this picture.")
        if world_style:
            text += f" {world_style[0].upper() + world_style[1:]}."
        return text

    def _sheet_v1_text(self, s, keys, plates, framing, ordinal, people):
        text = f"Create a photograph, a {framing}, of " + " And ".join(people)
        if s.get("add") and len(keys) > 1:
            text += f" The {self.char(keys[1])['noun']} is {s['add'].get('where', 'in the shot with them')}."
        act = self._action_sentence(s, self.char(keys[0]))
        if act:
            text += " " + act
        loc = (s.get("location") or self.world_cfg(s).get("location") or self.canon.get("location", "")) + \
              (", " + s["location_extra"] if s.get("location_extra") else "")
        if plates:
            n0 = len(keys)
            which = " and ".join(f"the {ordinal[n0 + j]} reference image" for j in range(len(plates)))
            text += f" The location is the place shown in {which}" + (f": {loc}." if loc else ".")
        elif loc:
            text += f" The location is {loc}."
        if s.get("light"):
            text += f" Lighting: {s['light']}."
        style = self.world_cfg(s).get("style")
        if style:
            text += f" {style[0].upper() + style[1:]}."
        return text

    def sheet_job(self, s, wording=None, seed=None, tag="edit"):
        if self.from_sheet(s):
            return self.sheet_frame_job(s, seed=seed, tag=tag)
        ch_key = s["chars"][0]
        world = self.world(s)
        base_label = s.get("edit_base") or self.default_model(s)
        img, _ = self.stage_still(s, base_label)
        add = s.get("add")
        if add:
            wf = self.p.workflow("edit3")
            a, c = self.char(add["char"]), self.char(ch_key)
            wf.set("image3", self.sheet(add["char"], add.get("world", world)))
            keep = (f"keep the outfits clothing and costumes exactly the same as the reference images. keep the camera angle, framing, lighting and background of [reference_image1]. "
                    f"make the {c['noun']}'s facial expression {s.get('expr') or 'natural'} and the {a['noun']}'s expression {add.get('expr', 'natural')}. "
                    f"exactly two people in the image, each appears only once, nobody is duplicated. "
                    f"both people have clear healthy even skin. {c.get('edit_extra', '')} {a.get('edit_extra', '')}")
            if self.people_in(s, base_label) >= 2:
                # the base still already has two people (the plan described a two-shot): replace both instead of adding a third,
                # which is how one character ended up in the shot twice
                if c["noun"] != a["noun"]:
                    who = (f"replace the {c['noun']} in [reference_image1] with the {c['noun']} from the film character sheet in [reference_image2], "
                           f"and replace the {a['noun']} in [reference_image1] with the {a['noun']} from the film character sheet in [reference_image3]")
                else:
                    who = (f"replace the {c['noun']} nearest the camera in [reference_image1] with the {c['noun']} from the film character sheet in [reference_image2], "
                           f"and replace the other {a['noun']} in [reference_image1] with the {a['noun']} from the film character sheet in [reference_image3]")
                text = (f"using [reference_image1] as the base, {who}, carrying over accurate face, body proportions and clothing from each sheet. "
                        f"keep both people's poses and positions from [reference_image1]. " + keep)
            else:
                text = (f"using [reference_image1] as the base, update the appearance of the {c['noun']} to match the film character sheet from [reference_image2] "
                        f"using accurate face, body proportions and clothing carried over exactly from the [reference_image2] and then add in the {a['noun']} character "
                        f"from [reference_image3] so that {a['pronoun']} appears naturally and realistically added into the shot, {add.get('where', '')}. " + keep)
        else:
            wf = self.p.workflow("edit2")
            text = self.sheet_text(s, wording or s.get("wording", "A"))
        wf.apply_defaults()
        self.flux3_mode(wf, "edit", 3 if add else 2)
        self.size(wf, still=True)
        wf.set("image1", img)
        wf.set("image2", self.sheet(ch_key, world, s.get("sheet_ref")))
        if s.get("edit_light"):
            text += " " + s["edit_light"]
        wf.set("prompt", text)
        seed = s["seed"] if seed is None else seed
        wf.seed(seed)
        wf.output(self.p.prefix("stills", f"{s['id']}_{tag}"))
        return self.save(wf, f"{s['id']}_{tag}.json", {"kind": "edit", "shot": s["id"], "seed": seed, "label": tag, "wording": wording or s.get("wording", "A")})

    def edit_job(self, s):
        wf = self.p.workflow("edit2")
        wf.apply_defaults()
        self.flux3_mode(wf, "edit", 2)
        self.size(wf, still=True)
        img, _ = self.stage_still(s, s.get("edit_base") or self.default_model(s))
        wf.set("image1", img)
        wf.set("image2", self.input_file(s["edit_ref"]))
        wf.set("prompt", s["edit_prompt"])
        wf.seed(s["seed"])
        wf.output(self.p.prefix("stills", f"{s['id']}_edit"))
        return self.save(wf, f"{s['id']}_edit.json", {"kind": "edit", "shot": s["id"], "seed": s["seed"], "label": "edit"})

    # ---- videos -------------------------------------------------------------------------------
    def sung(self, s, n=None):
        if not s.get("lyric") or s.get("no_lyric"):   # quoting the words burned subtitles into some shots: no_lyric turns it off
            return self.ltx_text(s, n or self.frames(s))
        c = self.char(s["chars"][0]) if s.get("chars") else {"noun": "woman"}
        verb, gerund, style = (c.get("voice") or {}).get("verb"), (c.get("voice") or {}).get("gerund"), (c.get("voice") or {}).get("style")
        dv, dg, ds = VOICES.get(c["noun"], VOICES["woman"])
        verb, gerund, style = verb or dv, gerund or dg, style or ds
        who = c["noun"]
        return f'{self.names(s["video"], s)} The {who} {verb} the lyric words "{s["lyric"]}"\n\n([{who}], [{gerund}]): "{s["lyric"]}", {style}\n'

    SHOT_NAME = {"close": "close-up", "medium": "medium shot", "wide": "wide shot"}

    def ltx_text(self, s, n):
        """The LTX prompt laid out as the LTX 2.3 guide asks (Dec 11): one flowing present-tense paragraph with the shot,
        the action with the character and the camera (the shot's own motion prompt), the light, a further beat when the
        clip runs long (a short prompt for a long clip makes LTX rush the action), and the audio last. The first frame
        already shows the place and the person, so the place is not described again."""
        base = self.names(s["video"], s).strip()
        if self.p.cfg.get("ltx_prompt") != "structured":
            return base
        aspect = "vertical " if self.p.cfg.get("aspect") == "9:16" else ""
        shot = self.SHOT_NAME.get(s.get("framing"), "shot")
        parts = [f"A {aspect}{shot} from a cinematic music video.", base.rstrip(".") + "."]
        light = self.light_for(s).rstrip(".") if s.get("chars") or s["mode"] != "t2v" else ""   # an establishing shot has no
        if light:                                                                           # frame: its prompt sets the light
            parts.append(f"The light comes from {light}, and it stays that way through the shot.")
        c = self.char(s["chars"][0]) if s.get("chars") else None
        secs = (n - 1) / self.fps
        if c and secs > 6:
            pron = c["pronoun"].capitalize()
            parts.append(f"{pron} sings phrase after phrase, breathing between the lines, head and eyes moving with each phrase."
                         if s["mode"] == "lipsync" else
                         f"{pron} keeps moving at the same easy pace as the camera carries on with the same move.")
        if s["mode"] == "lipsync" and c:
            parts.append(f"The audio is {c['possessive']} voice singing over the song, warm, close and clear.")
        else:
            parts.append("The audio is the quiet ambient sound of the place under the music.")
        return " ".join(parts)

    def audio_clip(self, s, seconds):
        """The song cut to this shot (start .. start + seconds), staged for ComfyUI's core Load Audio (no start time)."""
        from .song import song_path
        src = song_path(self.p)
        start = float(s.get("audio_start", s.get("start", 0.0)))
        dst = self.p.path("song", "clips", f"{s['id']}_{start:.3f}_{seconds:.3f}.wav")
        if not os.path.exists(dst):
            import subprocess
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.3f}", "-t", f"{seconds:.3f}", "-i", src,
                            "-map_metadata", "-1", "-ac", "2", "-ar", "48000", dst], check=True)
        return self.p.stage_input(dst, os.path.basename(dst))

    def ltx_job(self, s, wf, n):
        """ff, fflf and lip-sync through hexe's single LTX graph (vid_ltx): toggles pick the path, Nightshift resolves the
        switches, so a first-frame-only job needs no last frame and a silent one no audio file."""
        mode = s["mode"]
        wf.apply_defaults()
        self.size(wf)
        wf.try_set("toggle_api_inputs", True)
        wf.try_set("fps", float(self.fps))
        if mode == "fflf":
            src_id = s.get("start_shot") or s.get("still_from")
            src = self.ref(s, "start_shot" if s.get("start_shot") else "still_from") if src_id else s
            if s.get("still_from") and src.get("dropped"):   # loop seam: end on the first live shot's still
                src = next(x for x in self.shots if not x.get("dropped") and x["mode"] in STILL_MODES and not x.get("still_from"))
            img, label = (self.input_file(s["first_frame"]), "file") if s.get("first_frame") else self.stage_still(src)
            end = img
            if s.get("last_frame"):
                end = self.input_file(s["last_frame"])
            elif s.get("end_shot"):
                end, _ = self.stage_still(self.ref(s, "end_shot"), s.get("end_still"))
        else:
            img, label = (self.input_file(s["first_frame"]), "file") if s.get("first_frame") else self.stage_still(s)
            end = img if s.get("locked") else None          # locked: the same still first and last = a locked-off camera
        wf.set("image", img)
        wf.set("toggle_use_lf", end is not None)
        if end is not None:
            wf.set("last_image", end)
        audio_in = mode == "lipsync" or (mode == "fflf" and bool(s.get("audio")) and s.get("audio_in", True))
        wf.set("toggle_use_audio_in", audio_in)
        wf.set("toggle_isolate_vocals", mode == "lipsync")
        if audio_in:
            wf.set("audio", self.audio_clip(s, (n - 1) / self.fps + 0.05))
        wf.set("frames", n)
        wf.set("prompt", self.sung(s, n) if mode == "lipsync" else self.ltx_text(s, n))
        # hexe's LTX rewriter (Dec 11): reads the first frame and the prompt, writes LTX's caption. project.json
        # "ltx_rewrite": true turns it on (per shot: "rewrite"); the rewritten text is kept in log.jsonl ("texts")
        rewrite = bool(s.get("rewrite", self.p.cfg.get("ltx_rewrite", False)))
        wf.try_set("use_prompt_rewrite", rewrite)
        if rewrite and wf.has("rewrite_system"):        # Dec 11 A/B: it turned a medium shot partly wide, and with a short
            wf.set("rewrite_system", wf.get("rewrite_system").rstrip() + "\n\n" + LTX_REWRITE_KEEP)   # prompt set dawn at sunset
        neg = {"ff": self.neg["ff"], "lipsync": self.neg["lipsync"]}.get(mode) or (self.neg["fflf_people"] if s.get("chars") else BIRDS)
        wf.append("negative", neg + (", " + s["negative"] if s.get("negative") else ""))
        if s.get("arrive_frame") is not None:   # the end guide lands mid-shot (multiple of 8); free performance after
            wf.try_set("end_frame_idx", int(s["arrive_frame"]))
        if s.get("arrive_strength"):
            wf.try_set("lf_strength", float(s["arrive_strength"]))
        if s.get("first_strength"):
            wf.try_set("ff_strength", float(s["first_strength"]))
        return wf, f"{s['id']}_{mode}_{label}"

    def video_job(self, s):
        mode, sid = s["mode"], s["id"]
        n = self.frames(s)
        meta = {"kind": mode, "shot": sid, "seed": s["seed"], "frames": n}
        one = self.p.workflow(mode) if mode in ("ff", "fflf", "lipsync") else None
        if one is not None and one.kind == "ltx":
            wf, name = self.ltx_job(s, one, n)
            label = name.rsplit("_", 1)[1]
        elif mode == "ff":
            wf = self.p.workflow("ff")
            wf.apply_defaults()
            self.size(wf)
            img, label = (self.input_file(s["first_frame"]), "file") if s.get("first_frame") else self.stage_still(s)
            wf.set("image", img)
            wf.set("prompt", self.names(s["video"], s))
            wf.append("negative", self.neg["ff"])
            wf.set("frames", n)
            name = f"{sid}_ff_{label}"
        elif mode == "t2v":
            wf = self.p.workflow("t2v")
            wf.apply_defaults()
            wf.set("prompt", self.ltx_text(s, n))
            wf.append("negative", self.neg["t2v"])
            wf.set("frames", n)
            w, h = self.p.cfg["work_size"]
            wf.try_set("width", w)
            wf.try_set("height", h)
            label, name = "t2v", f"{sid}_t2v"
        elif mode == "fflf":
            wf = self.p.workflow("fflf")
            wf.apply_defaults()
            self.size(wf)
            src_id = s.get("start_shot") or s.get("still_from")
            src = self.ref(s, "start_shot" if s.get("start_shot") else "still_from") if src_id else s
            if s.get("still_from") and src.get("dropped"):   # loop seam: end on the first live shot's still
                src = next(x for x in self.shots if not x.get("dropped") and x["mode"] in STILL_MODES and not x.get("still_from"))
            if s.get("first_frame"):
                img, label = self.input_file(s["first_frame"]), "file"
            else:
                img, label = self.stage_still(src)
            end = img
            if s.get("last_frame"):
                end = self.input_file(s["last_frame"])
            elif s.get("end_shot"):
                end, _ = self.stage_still(self.ref(s, "end_shot"), s.get("end_still"))
            wf.set("image", img)
            wf.set("last_image", end)
            wf.set("prompt", self.names(s["video"], s))
            secs = math.ceil((n - 1) / self.fps - 1e-6) if "frames" in s else int(s.get("seconds", 5))
            wf.set("seconds", secs)
            if s.get("audio"):
                wf.set("audio", s["audio"])
                wf.try_set("audio_start", s["audio_start"])
                wf.try_set("audio_end", s["audio_start"] + secs)
                wf.try_set("audio_seconds", secs)
            if s.get("arrive_frame") is not None:   # the end guide lands mid-shot (multiple of 8); free performance after
                wf.set("arrive_frame", int(s["arrive_frame"]))
            if s.get("arrive_strength"):
                wf.set("last_strength", float(s["arrive_strength"]))
            wf.append("negative", self.neg["fflf_people"] if s.get("chars") else BIRDS)
            meta["frames"] = secs * self.fps + 1
            name = f"{sid}_fflf_{label}"
        elif mode == "lipsync":
            wf = self.p.workflow("lipsync")
            wf.apply_defaults()
            self.size(wf)
            img, label = (self.input_file(s["first_frame"]), "file") if s.get("first_frame") else self.stage_still(s)
            wf.set("image", img)
            wf.set("prompt", self.sung(s))
            wf.append("negative", self.neg["lipsync"])
            dur = (n - 1) / self.fps + 0.001 if "frames" in s else s["audio_seconds"]
            wf.set("audio", s["audio"])
            wf.set("audio_start", s["audio_start"])
            wf.set("audio_seconds", dur)
            name = f"{sid}_lipsync_{label}"
        else:
            return None
        if s.get("negative_extra"):
            wf.append("negative", ", " + s["negative_extra"])
        wf.seed(s["seed"])
        wf.output(self.p.prefix("clips", name))
        meta["still"] = label
        return self.save(wf, f"{sid}_video.json", meta)

    # ---- driver -------------------------------------------------------------------------------
    def run(self, stage, ids=None):
        written, skipped = [], []
        for s in self.shots:
            if ids and s["id"] not in ids:
                continue
            if s.get("dropped") or s["mode"] == "reuse":
                continue
            try:
                if stage == "stills" and s["mode"] in STILL_MODES and not s.get("still_from") and not s.get("first_frame") \
                        and not self.from_sheet(s):      # frames from the sheet are made in the sheetedits stage
                    written.append(self.still_job(s))
                elif stage == "sheetedits" and s.get("chars") and s.get("still") == "edit" and s["mode"] in STILL_MODES:
                    written.append(self.sheet_job(s))
                elif stage == "edits" and s.get("edit_ref"):
                    written.append(self.edit_job(s))
                elif stage == "videos":
                    p = self.video_job(s)
                    if p:
                        written.append(p)
            except FileNotFoundError as e:
                skipped.append(f"{s['id']}: {e}")
            except ShotError:
                raise
            except (KeyError, ValueError, TypeError, StopIteration) as e:
                raise ShotError(f"shot {s.get('id')}, {stage} step: {_why(e) or type(e).__name__} (in {self.shots_name})") from e
            except Exception as e:
                if type(e).__name__ != "WorkflowError":
                    raise
                raise ShotError(f"shot {s.get('id')}, {stage} step: {e}") from e
        return {"written": [self.p.rel(w) for w in written], "skipped": skipped}


def build(project, stage, ids=None, picks=None, shots_name="shots_resolved.json"):
    return Builder(project, shots_name, picks).run(stage, ids)


def variants(project, ids, wordings="AC", per_wording=3, tag="v", seed_offset=30000, shots_name="shots_resolved.json"):
    """Seed x wording grid of the identity edit, for picking the best face: stills/<id>_<tag><W><k>_*.png"""
    b = Builder(project, shots_name)
    out = []
    for sid in ids:
        s = b.by_id[sid]
        for w in wordings:
            for k in range(per_wording):
                out.append(b.sheet_job(s, wording=w, seed=s["seed"] + seed_offset + 1000 * k, tag=f"{tag}{w}{k}"))
    return [project.rel(p) for p in out]
