# workflows/

ComfyUI graphs in API format (`<name>.json`) and their maps (`<name>.map.json`). Load a `.json` here into ComfyUI by dragging
it onto the canvas to inspect it; run `nightshift workflows` to list roles and `nightshift doctor` to check them against your
ComfyUI. Full reference: [../docs/workflows.md](../docs/workflows.md).

A project can override any of these with its own `workflows/` folder (same file names win) or by naming other graphs in
`project.json` `"workflows"`.

## still_krea2 (Dec 12): places

hexe's Krea 2 Turbo graph (CyberRealistic Krea2 V4 fp8, RealisticSnapshot and igstyle LoRAs, 8 steps, cfg 1, its own prompt rewriter). Text to image only. Projects made from Dec 12 on have `"place_model": "krea2"` in project.json, so their stills with no one in them (the empty place at the end of a Studio video) come from it; older projects keep FLUX. The negative is zeroed at cfg 1, so the builder words places positively (`place_caption`: the place, the time and the light first, "deserted" instead of "no people", no "no text" lists) and adds a line to the rewriter's system prompt to keep the place, the light and the emptiness. Turn the rewriter off with `"image_rewrite": {"place": false}`. Remove `place_model` to go back to FLUX for places.
