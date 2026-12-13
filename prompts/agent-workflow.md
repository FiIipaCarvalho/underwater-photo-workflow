# Master prompt for a coding AI

Copy everything below into the coding AI and replace the angle-bracket placeholders.

---

Process the underwater photograph at:

`<INPUT_JPG>`

This task uses the portable workflow folder at:

`<WORKFLOW_FOLDER>`

Read these files in full before acting:

- `<WORKFLOW_FOLDER>/README.md`
- `<WORKFLOW_FOLDER>/docs/recipe-guide.md`
- `<WORKFLOW_FOLDER>/prompts/natural-reference.txt`
- `<WORKFLOW_FOLDER>/src/uwphoto/ops/operations.py`

Create two clearly labelled products:

1. **AI natural reference** — generative and potentially content-changing.
2. **Photoshop-style edit** — the publication candidate, created from the untouched original with conventional operations only.

First output a concise provisional plan. Then continue without waiting unless a required tool or input is unavailable.

## Non-negotiable rules

- Never overwrite or modify the original JPG.
- Create both products independently from the original; never transform the AI PNG into the Photoshop-style edit.
- Never copy, blend or warp AI-reference pixels into the Photoshop-style output.
- For the Photoshop-style output, never paint, clone, heal, inpaint, reconstruct, use content-aware fill, generate pixels or use AI enhancement/upscaling.
- Every output pixel must derive from the same original pixel or a conventional smooth-neighbourhood operation.
- Preserve framing, dimensions, geometry, organisms, anatomy, markings, particles and background.
- Use the untouched original for identification.
- AI Match Color is colour/tone guidance only. Never chase AI-invented detail.
- Do not use a fixed preset without per-photo inspection and tuning.

## Inspect the original

Record its size and SHA-256 checksum. Inspect the full frame and subject at 100%. Note cast, exposure, haze, backscatter, noise, blur, clipping, depth, subject distance and whether useful red-channel information exists.

## AI natural reference

Send exactly one original photograph per image-generation request. Use the exact template in `AI-NATURAL-PROMPT.txt`, replacing only `<SUBJECT AND SETTING>` with a short factual description. Use no transparency and default service size/quality unless the service requires explicit settings.

Compare the result with the original. Check anatomy, markings, positions, structures, framing and aspect ratio. If materially changed, reject it and make one stricter retry using the follow-up text in the prompt file. Document remaining changes. Save the selected output as:

`<original-stem>-natural.png`

Record the exact prompt, follow-up, application/API, model label, settings and observed output size.

## Photoshop-style edit

Return to the untouched JPG. Copy `templates/recipe.example.json` beside it, rename it `<original-stem>-photoshop_style.json`, and tune the ordered `steps` array.

Use the operations listed by `uwphoto ops`. There is no universal recipe. Typical ordering guidance:

1. `water_mask`, only if open water needs protection;
2. `red_denoise` before any red stretch;
3. `colour_noise`, `luma_noise` or `backscatter` only when justified;
4. restrained `channel_mixer`, `auto_levels` and Color Balance operations for the cast;
5. tone correction;
6. `match_color` below full strength initially;
7. restore contrast after Match Color;
8. subject/background masks and local adjustments only when necessary;
9. one final `unsharp` pass.

### Match Color safeguard

Do not select a result merely because mean RGB matches the AI. Match Color often compresses the tonal distribution, making an edit dark, flat and grey-blue. Measure the 1st, 50th and 99th luminance percentiles before and after it. Start around strength 0.4–0.8. Restore contrast carefully with an S-curve or restrained clarity. Do not force a heavily populated cyan/blue channel to white with aggressive Levels.

### Masks

Use `uwphoto grid` to create the 900-pixel coordinate grid. Draw 12–25 Lasso points slightly outside the real subject. Use adequate feathering. Use `sat_lo: 0` for grey, silver or pale subjects. Inspect the mask overlay and its edge at 100%. Masks control adjustments only and never alter pixels by themselves.

### Iteration

Iterate first at approximately 1200 pixels wide with `uwphoto render ... --preview-width 1200`. Compare original | edit | AI at full frame and at a 100% subject crop. Measure representative subject, water, substrate, highlight and shadow areas. Reject edits that are darker/flatter than intended, clipped, colour-cast, haloed, over-sharpened or waxy.

Render the accepted full-resolution recipe with `uwphoto render`; the AI reference is always required.

Save:

- `<original-stem>-photoshop_style.png`
- `<original-stem>-photoshop_style.json`
- `<original-stem>-review.jpg`
- `<original-stem>-100pct.jpg`
- mask previews when masks are used
- `<original-stem>-qc.json`

## Final checks

- Original checksum unchanged.
- Photoshop-style output dimensions equal original dimensions.
- Geometry and contents exactly match the original.
- No generated/painted pixels in the Photoshop-style output.
- Believable blue water and depth cues.
- No pink/magenta whites, orange sand, purple/navy shadows or fluorescent reds.
- Under roughly 1% clipped pixels per channel.
- No mask halo, hard line, HDR glow, repeated sharpening or plastic denoising.
- Full frame, subject at 100% and every mask edge viewed.
- Unrecoverable colour, blur, turbidity and AI-redrawn content documented.

Deliver clickable paths and report the exact ordered operations, AI tool/model/prompt, dimensions, clipping, limitations and any judgement calls. Do not publish, commit or push unless explicitly asked.

---
