# Recipe guide

How to build a per-photo recipe: an ordered list of non-generative steps that brings the untouched original close to its AI natural reference in colour, tone and contrast.

## Rules

- Every photo gets an AI natural reference first (`prompts/natural-reference.txt`). Check it for redrawn content before using it.
- The reference is a colour/tone target only. Never copy, blend or warp its pixels into the edit, and never chase detail it invented.
- Every output pixel comes from the same original pixel, or from a smooth neighbourhood statistic (blur, local contrast, noise reduction, a very soft gain field). No painting, cloning, healing, inpainting or generative fill.
- There is no universal preset. Tune each photo, and look at it full frame and at 100%.
- Departing from the reference on purpose is allowed, but it is recorded (`saturation_vs_reference` with a `reason`).
- Use the original, not the reference, for species identification.

## Steps

Run `uwphoto ops` for the full parameter list. Every step except the two mask steps accepts `"where"`, which works like a layer mask on an adjustment layer: `"all"` (default), `"subject"` / `"background"` after a `subject_mask`, `"water"` / `"not_water"` after a `water_mask`.

| Step | Photoshop equivalent | Use when | Watch out for |
|---|---|---|---|
| `red_denoise` | Reduce Noise, red channel | Always before stretching a weak red channel | Colour bleed at red edges if too strong |
| `colour_noise` | Reduce Noise, colour | Colour blotches after a strong red stretch | Bleeds across small subjects |
| `luma_noise` | Reduce Noise, luminance | Grainy frames | Plastic look; sharpening brings grain back |
| `backscatter` | Dust & Scratches on bright specks | Flash-lit particles | Can eat fine bright texture; check its mask at 100% |
| `dehaze` | Dehaze | Distant, hazy scenes | Darkens close-ups |
| `channel_mixer` | Channel Mixer, red output | Red almost absent | Purple cast if overdone |
| `auto_levels` | Levels per channel + midtone snap | Strong green/blue cast | Neutralises blue water; purple shadows |
| `levels` | Levels, all channels | Flat or washed out | Clipping |
| `neutral_shadows` | Black-point eyedropper | Purple/navy/teal shadows | Kills blue in dark water |
| `color_balance` | Color Balance, shadows/highlights | Tinted shadows; pink pale areas | Use small values |
| `color_balance_mids` | Color Balance, midtones | Too yellow/brown or too cool | Greys the scene |
| `exposure` | Curves midpoint, brighten | Darker than the reference | Washed out |
| `curves_gamma` | Curves midpoint, both ways | Brighter than the reference | Muddy shadows |
| `shadows_highlights` | Shadows/Highlights | Blocked shadows | Halos, flat look |
| `s_curve` | Curves, S shape | Less contrast than the reference | HDR look |
| `clarity` | Clarity | Soft local contrast | Crunchy texture |
| `vibrance`, `saturation` | Vibrance, Hue/Saturation master | Muted colours | Fluorescent reds |
| `hue_saturation` | Hue/Saturation, one range | One colour family off | Spreads to the whole family |
| `selective_color` | Selective Color (relative) | Browns that should be orange/red | Warms everything; mask it |
| `photo_filter` | Photo Filter | Uniformly too cool | Yellow cast |
| `graduated` | Graduated filter | One edge too bright or tinted | Visible band |
| `match_color` | Match Color to the reference | Main step toward the reference | Flattens contrast if early; run it after the tone steps |
| `color_lookup` | Color Lookup (3D LUT) fitted from the reference | Hue-specific differences Match Color cannot do | Colours absent from the photo are left alone |
| `area_match` | Dodge/burn + colour balance through a very soft mask, fitted from the reference | Area-by-area differences after the global steps | Can pull in colour the reference invented; `lim` caps it |
| `saturation_vs_reference` | Hue/Saturation on a masked area, relative to the reference | A recorded, deliberate departure from the reference | Needs a mask and a `reason`; listed in QC |
| `unsharp` | Unsharp Mask | One final sharpening pass | Repeated sharpening |
| `subject_mask` | Lasso + Color Range | Subject needs different treatment | Check the outline and edge at 100% |
| `water_mask` | Color Range on open water | Water turning grey or black | Misfires on smooth blue subjects |

## A typical order

1. `red_denoise`, then any noise or backscatter steps.
2. Cast: `channel_mixer`, `auto_levels`, `neutral_shadows`, `color_balance`.
3. Tone: `exposure`, `shadows_highlights`, `clarity`, `vibrance`.
4. Toward the reference: `match_color` (strength 1.0), `color_lookup`, `area_match`. Running these after the tone steps stops later steps undoing them.
5. Masked work only if needed (see below), including any recorded departures.
6. One final `unsharp`.

## Masks

A mask is a soft 0 to 1 layer mask; steps with `where` are blended as `original x (1 - mask) + adjusted x mask`.

- `uwphoto render` reports in QC (`mask_assessment`) whether separate processing of one area would bring the edit closer to the reference than unmasked steps can, and proposes a starting polygon. Once `color_lookup` and `area_match` are used, a mask is rarely needed just to match.
- Masks remain useful for deliberate departures (e.g. a subject more saturated than the reference) and to stop an adjustment spreading across a sharp subject edge.
- `subject_mask` polygons use the coordinates of a 900-px-wide preview: run `uwphoto grid photo.JPG`, use 12 to 25 points just outside the outline, `feather` 12 to 40. Inside the lasso, Color Range keeps only coloured pixels from `sat_lo`; set `sat_lo` to 0 for grey, silver or pale subjects.
- A later `subject_mask` replaces the earlier one.

## Checking a result

`uwphoto render` writes, beside the output:

- `-review.jpg`: original | edit without the reference-fitted steps | edit | reference;
- `-ref_diff.jpg`: where the edit still differs from the reference;
- `-100pct.jpg`: a 100% crop (`--subject-box` to choose it);
- `-mask_assessment.jpg` and mask previews;
- `-qc.json`: source checksum before/after, sizes, clipping, luminance percentiles, distance to the reference (`reference_match`), recorded departures, mask assessment, steps.

Do not optimise the mean colour alone: matching averages can still produce a dark, flat image. Compare lightness percentiles and contrast too (`reference_match`). Keep channel clipping under about 1%. Automated numbers never replace looking at the image.
