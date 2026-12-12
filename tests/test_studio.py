"""Studio's non-agent shot plan (Nov 19): tone picks setups by energy and sets the pace; vertical character shots stop at
medium; hands are named empty; the HUD title is the title field, never the folder name."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nightshift import studio as S


def energy(s):
    return next((b[4] for b in S.BANK.get((s["mode"], s["framing"]), []) if b[0] == s.get("setup")), None)


def main():
    ch = S.character({"noun": "woman", "look": "late twenties, auburn hair", "outfit": "a denim jacket"})
    for seed in range(5):
        mellow = S.shots(["night-avenue"], S.DEFAULT_LYRICS, 6, ch, shot_seed=seed, tone="mellow")["shots"]
        assert all(energy(s) in (None, "calm") for s in mellow), [(s.get("setup"), energy(s)) for s in mellow]
        up = S.shots(["night-avenue"], S.DEFAULT_LYRICS, 10, ch, shot_seed=seed, tone="upbeat")["shots"]
        assert all(energy(s) in (None, "medium", "high") for s in up), [(s.get("setup"), energy(s)) for s in up]
        assert any(energy(s) == "high" for s in up)
        vert = S.shots(["night-avenue"], S.DEFAULT_LYRICS, 8, ch, shot_seed=seed, vertical=True)["shots"]
        assert not [s for s in vert if s.get("chars") and s["framing"] == "wide"], "full-body character wide in 9:16"
    assert all("Her hands stay empty, fingers relaxed." in s["video"] for s in mellow if s.get("chars") and s["framing"] != "wide")
    assert all("slowly and gently" in s["video"] for s in mellow if s.get("chars"))
    print("ok   tone: mellow draws calm setups, upbeat medium/high; vertical has no full-body character wides")
    import re
    for tone, bpm in (("mellow", 72), ("upbeat", 120)):
        cap = S.caption("seaside-dawn", "", "woman", 40, tone=tone)
        assert re.findall(r"\d+ BPM", cap) == [f"{bpm} BPM"], re.findall(r"\d+ BPM", cap)
    up = S.caption("seaside-dawn", "", "woman", 40, tone="upbeat")
    assert "bright, driving and joyful" in up and "tender and hopeful" not in up, up[:400]
    assert "tender and hopeful" in S.caption("seaside-dawn", "", "woman", 40, tone="builds")
    assert not any(b[0] == "light sweep" for k in S.BANK for b in S.BANK[k])
    print("ok   tone words in the song brief: its tempo and mood replace the scene's")
    assert S.overlay_cfg(S.DEFAULT_LYRICS, None, True)["style"]["title"] == ""
    assert S.overlay_cfg(S.DEFAULT_LYRICS, "Night knows", True)["style"]["title"] == "NIGHT KNOWS"
    print("ok   HUD title: empty unless given")
    # Dec 11 (anti-prog-01): a duet's female lines go to the woman ("male" is inside "female")
    w, m = S.character({"noun": "woman", "look": "a"}), S.character({"noun": "man", "look": "b"})
    _, own = S.tag_duet("[Chorus - Female Singer]\nA\n[Verse 1 - Male Rapper]\nB\n[Bridge - Male Singer]\nC\n[Outro]\nD", w, m)
    assert own == {0: "lead", 1: "partner", 2: "partner", 3: "partner"}, own      # untagged sections alternate
    print("ok   duet: the female singer's lines are the woman's")
    # headwear stays on in close-ups
    c = S.character({"noun": "man", "look": "x", "outfit": "faded black tee, black jeans, silver chain necklace, black knit beanie"})
    assert "beanie" in c["outfit"]["close"] and "chain" in c["outfit"]["close"] and "jeans" not in c["outfit"]["close"], c["outfit"]
    assert S.character({"noun": "woman", "look": "x", "outfit": "a grey hoodie, jeans"})["outfit"]["close"] == "a grey hoodie"
    print("ok   close-up outfit keeps what is worn on the head and face")
    # each place its own light; cutaways; composition; the long opening splits into place, detail, arrival
    three = S.shots(["golden-warehouse", "neon-stage", "rain-tavern"], S.DEFAULT_LYRICS, 24, ch, shot_seed=4, tone="upbeat",
                    vertical=True)["shots"]
    lights = {s["light"] for s in three if s.get("light")}
    assert len(lights) == 3 and all("magenta" in s["light"] for s in three if (s.get("style") or "").startswith("cinematic concert"))
    cuts = [s for s in three if s.get("setup") == "cutaway"]
    assert cuts and all(s["mode"] == "t2v" and not s["chars"] for s in cuts), [s["id"] for s in cuts]
    assert all(a.get("setup") != b.get("setup") for a, b in zip(three, three[1:]) if a.get("setup"))
    run = 0
    for s in three:
        if not s.get("chars"):
            continue
        run = run + 1 if s.get("setup") in S.FACING and not s.get("compose") else 0
        assert run <= 2, s["id"]
    assert any(s.get("compose") for s in three)
    assert [x["mode"] for x in three[0]["split"]] == ["t2v", "ff"] and three[0]["split"][1]["chars"] == ["lead"]
    print("ok   variety: a light per place, cutaways, no repeats, at most two plain centered shots in a row, a split opening")
    print("studio ok")


if __name__ == "__main__":
    main()
