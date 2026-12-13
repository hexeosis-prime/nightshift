# workflows/

ComfyUI graphs in API format (`<name>.json`) and their maps (`<name>.map.json`). Load a `.json` here into ComfyUI by dragging
it onto the canvas to inspect it; run `nightshift workflows` to list roles and `nightshift doctor` to check them against your
ComfyUI. Full reference: [../docs/workflows.md](../docs/workflows.md).

A project can override any of these with its own `workflows/` folder (same file names win) or by naming other graphs in
`project.json` `"workflows"`.

## still_krea2 (Dec 12): places

hexe's Krea 2 Turbo graph (CyberRealistic Krea2 V4 fp8, RealisticSnapshot and igstyle LoRAs, 8 steps, cfg 1, its own prompt rewriter). Text to image only. Projects made from Dec 12 on have `"place_model": "krea2"` in project.json, so their stills with no one in them (the empty place at the end of a Studio video) come from it; older projects keep FLUX. The negative is zeroed at cfg 1, so the builder words places positively (`place_caption`: the place, the time and the light first, "deserted" instead of "no people", no "no text" lists) and adds a line to the rewriter's system prompt to keep the place, the light and the emptiness. Turn the rewriter off with `"image_rewrite": {"place": false}`. Remove `place_model` to go back to FLUX for places.

### Krea looks (Dec 12)

A project's `"place_look"` (Studio: "Place look"; a place or a shot can carry its own) picks how places look. Each look swaps the checkpoint and the LoRAs in the Krea graph and adds its LoRA trigger as the very last words, after the rewriter (`build.KREA_LOOKS`):

| look | checkpoint | LoRAs | trigger | rewriter |
|---|---|---|---|---|
| snapshot (default) | CyberRealistic Krea2 V4 | RealisticSnapshot 1.0, igstyle 1.0 | none | on |
| lomo | gonzaLomo Krea2 v50 | sunsetblur 1.0 | ethereal motion blur style | on |
| inkwash | CyberRealistic Krea2 V4 | darkbrush 1.0 | monochrome ink wash style | off |

From the Dec 12 grids: the trigger has to come after the rewriter (its long photographic paragraph drowned a trigger before it), and ink wash only came through with the rewriter off. dotmatrix did nothing on the two photoreal fine-tunes, even with its trigger; the official Krea 2 style LoRAs probably want base Krea 2 (not installed yet).
