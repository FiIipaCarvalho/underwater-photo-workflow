"""Render a recipe from the untouched original, then write review sheets and QC.

The steps are deterministic: the same original, recipe and reference give identical pixels.
The AI reference is used only by match_color (a global colour/tone fit) and for review
sheets. No reference pixels are copied into the output.
"""
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from .ops import operations as ops

LW = np.array([0.2126, 0.7152, 0.0722], np.float32)
WARNING = "Automated values do not replace full-frame and 100% visual inspection."


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


class MissingReference(ValueError):
    pass


NEEDS_REFERENCE = ("no AI natural reference for {name}. Every photo gets one before it is edited: "
                   "create {stem}-natural.png from the original with prompts/natural-reference.txt, "
                   "check it, then pass it with --reference.")


def require_reference(reference_path, source_path):
    src = Path(source_path)
    if not reference_path:
        raise MissingReference(NEEDS_REFERENCE.format(name=src.name, stem=src.stem))
    if not Path(reference_path).is_file():
        raise MissingReference(f"AI reference not found: {reference_path}")


def save_fit(ctx, path):
    if "fit" in ctx:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        np.savez(path, M=ctx["fit"][0], luts=ctx["fit"][1])
        return True
    return False


# ---- core render ----

def render(source_path, steps, reference_path, preview_width=None):
    """Return (edit, ctx, info). Never writes to source_path.

    An AI natural reference is required for every photo (project rule): there is no
    median-fit or skip fallback for Match Color.
    """
    require_reference(reference_path, source_path)
    source_file = Image.open(source_path)
    info = {"size": source_file.size, "exif": source_file.info.get("exif", b"")}
    source = source_file.convert("RGB")
    reference = Image.open(reference_path).convert("RGB")
    if preview_width and source.width > preview_width:
        source = source.resize((preview_width, round(source.height * preview_width / source.width)),
                               Image.Resampling.LANCZOS)
    ctx = {"ai": reference, "median": None}
    edit = ops.run(source, steps, ctx)
    info["source"] = source
    return edit, ctx, info


# ---- review sheets (from the portable run_edit.py) ----

def _fit_panel(im, width=500, height=375):
    x = im.convert("RGB").copy()
    x.thumbnail((width, height), Image.Resampling.LANCZOS)
    panel = Image.new("RGB", (width, height), "#111111")
    panel.paste(x, ((width - x.width) // 2, (height - x.height) // 2))
    return panel


def review_sheet(items, path):
    width, height = 500, 375
    out = Image.new("RGB", (width * len(items), height + 32), "#111111")
    draw = ImageDraw.Draw(out)
    for i, (label, im) in enumerate(items):
        out.paste(_fit_panel(im, width, height), (i * width, 32))
        draw.text((i * width + 8, 9), label, fill="white")
    out.save(path, quality=93)


def crop_sheet(items, box, path):
    crops = [(label, im.convert("RGB").crop(box)) for label, im in items]
    height = max(x.height for _, x in crops)
    width = sum(x.width for _, x in crops)
    out = Image.new("RGB", (width, height + 30), "#111111")
    draw = ImageDraw.Draw(out)
    x = 0
    for label, crop in crops:
        out.paste(crop, (x, 30))
        draw.text((x + 8, 8), label, fill="white")
        x += crop.width
    out.save(path, quality=93)


def mask_sheet(edit, mask, path, tint):
    m = np.clip(mask[..., 0], 0, 1)
    a = np.asarray(edit.convert("RGB"), np.float32) / 255
    colour = np.array(tint, np.float32)
    overlay = np.clip(a * (1 - 0.55 * m[..., None]) + colour * 0.55 * m[..., None], 0, 1)
    left = Image.fromarray((overlay * 255).astype(np.uint8))
    right = Image.fromarray((m * 255).astype(np.uint8)).convert("RGB")
    out = Image.new("RGB", (left.width * 2, left.height), "#111111")
    out.paste(left, (0, 0)); out.paste(right, (left.width, 0))
    out.thumbnail((1800, 900), Image.Resampling.LANCZOS)
    out.save(path, quality=92)


# ---- closeness to the AI reference (the editing target) ----

def _lab(a):
    """sRGB uint8/float(0-255) array -> CIE Lab (D65)."""
    c = np.asarray(a, np.float64) / 255
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    xyz = c @ np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]]).T
    xyz /= np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 216 / 24389, np.cbrt(xyz), (24389 / 27 * xyz + 16) / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def reference_match(edit, reference, tiles=(8, 6)):
    """How close the edit is to the AI reference in colour, tone and contrast.

    Both images are brought to the reference size and blurred so fine detail (which the AI
    may have redrawn) does not count. Lower delta E = closer. Returns (metrics, per-tile dE map).
    """
    from PIL import ImageFilter
    blur = ImageFilter.GaussianBlur(max(2, reference.width / 200))
    e = np.asarray(edit.convert("RGB").resize(reference.size, Image.Resampling.LANCZOS).filter(blur), np.float64)
    r = np.asarray(reference.convert("RGB").filter(blur), np.float64)
    le, lr = _lab(e), _lab(r)
    de = np.sqrt(((le - lr) ** 2).sum(-1))
    pe, pr = np.percentile(le[..., 0], [1, 50, 99]), np.percentile(lr[..., 0], [1, 50, 99])
    ce, cr = np.hypot(le[..., 1], le[..., 2]), np.hypot(lr[..., 1], lr[..., 2])
    h, w = de.shape; tx, ty = tiles
    grid = np.array([[de[j * h // ty:(j + 1) * h // ty, i * w // tx:(i + 1) * w // tx].mean() for i in range(tx)]
                     for j in range(ty)])
    worst = np.dstack(np.unravel_index(np.argsort(grid, None)[::-1][:3], grid.shape))[0]
    metrics = {
        "delta_e_mean": round(float(de.mean()), 2),
        "delta_e_p90": round(float(np.percentile(de, 90)), 2),
        "rgb_mean_edit_minus_ref": [round(float(x), 2) for x in (e.mean((0, 1)) - r.mean((0, 1)))],
        "lightness_p1_50_99_edit": [round(float(x), 1) for x in pe],
        "lightness_p1_50_99_ref": [round(float(x), 1) for x in pr],
        "contrast_ratio_edit_to_ref": round(float(le[..., 0].std() / max(lr[..., 0].std(), 1e-6)), 3),
        "chroma_mean_edit_minus_ref": round(float(ce.mean() - cr.mean()), 2),
        "worst_tiles_col_row_dE": [[int(c), int(rw), round(float(grid[rw, c]), 1)] for rw, c in worst],
        "note": ("Colour/tone/contrast only, on blurred images: AI-redrawn detail is not a target. "
                 "Match lightness percentiles and contrast, not just the mean (matching averages alone can give a dark, flat image)."),
    }
    return metrics, de


def ref_diff_sheet(edit, reference, de, path):
    """Edit | AI reference | where they differ (brighter = further from the reference, dE 0-30)."""
    heat = np.clip(de / 30, 0, 1)
    hm = Image.fromarray((np.stack([heat, heat * 0.6, 1 - heat], -1) * 255).astype(np.uint8))
    review_sheet([("EDIT", edit), ("AI REFERENCE (target)", reference), ("DIFFERENCE (dE, brighter = further)", hm)], path)


REFERENCE_OPS = ("match_color", "color_lookup", "area_match", "saturation_vs_reference")

MASKS = (("mask", "subject_mask", (1, 0, 0)), ("water", "water_mask", (0, 0.4, 1)),
         ("backscatter", "backscatter_mask", (1, 0.2, 0)))


def measure(edit):
    a = np.asarray(edit.convert("RGB"))
    lum = a @ LW
    return {
        "clip_percent_rgb": [round(float((a[..., c] >= 254).mean() * 100), 4) for c in range(3)],
        "luminance_percentiles_1_50_99": [round(float(x), 3) for x in np.percentile(lum, [1, 50, 99])],
    }


def render_to_files(source_path, recipe, output, reference_path,
                    preview_width=None, subject_box=None, stem=None, fit_out=None):
    """Render, save the edit and its review/crop/mask/QC files beside it. Returns the QC dict."""
    source_path, output = Path(source_path), Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    stem = stem or source_path.stem
    before = sha256(source_path)
    steps = recipe["steps"]
    edit, ctx, info = render(source_path, steps, reference_path, preview_width)
    source, reference = info["source"], ctx["ai"]
    save_args = {"exif": info["exif"]} if info["exif"] and not preview_width else {}
    edit.save(output, **save_args)
    fit_saved = save_fit(ctx, fit_out) if fit_out else False

    # Same recipe without the steps fitted to the AI: shows what aligning to the AI changes.
    unaligned_steps = [st for st in steps if st.get("op") not in REFERENCE_OPS]
    has_mc = len(unaligned_steps) != len(steps)
    unaligned = ops.run(source, unaligned_steps, {"ai": None, "median": None}) if has_mc else edit
    match, de = reference_match(edit, reference)
    match_unaligned, _ = reference_match(unaligned, reference)
    items = [("ORIGINAL", source), ("PHOTOSHOP-STYLE EDIT", edit)]
    items.append(("AI NATURAL REFERENCE (generative)", reference))
    review = [("1 ORIGINAL", source),
              (f"2 EDIT, NOT ALIGNED TO AI  (dE {match_unaligned['delta_e_mean']})" if has_mc
               else "2 EDIT (recipe has no match_color step)", unaligned),
              (f"3 EDIT, ALIGNED TO AI  (dE {match['delta_e_mean']})" if has_mc
               else f"3 SAME EDIT  (dE {match['delta_e_mean']})", edit),
              ("4 AI REFERENCE (generative, target only)", reference)]
    review_sheet(review, output.with_name(stem + "-review.jpg"))

    if subject_box:
        if len(subject_box) != 4:
            raise ValueError("subject box needs x1,y1,x2,y2")
        scale = source.width / info["size"][0]
        box = tuple(round(x * scale) for x in subject_box)
    else:
        side = min(900, source.width, source.height)
        box = ((source.width - side) // 2, (source.height - side) // 2,
               (source.width + side) // 2, (source.height + side) // 2)
    crop_items = [(label, im.resize(source.size, Image.Resampling.LANCZOS) if im.size != source.size else im)
                  for label, im in items]
    crop_sheet(crop_items, box, output.with_name(stem + "-100pct.jpg"))

    ref_diff_sheet(edit, reference, de, output.with_name(stem + "-ref_diff.jpg"))

    from .assess import assess_mask, assessment_sheet
    mask_check = assess_mask(source, edit, reference,
                             ctx["mask"][..., 0] if ctx.get("mask") is not None else None)
    assessment_sheet(source, reference, mask_check, output.with_name(stem + "-mask_assessment.jpg"))
    if mask_check.get("candidate"):
        mask_check["candidate"].pop("_mask", None)

    written_masks = {}
    for key, name, tint in MASKS:
        if ctx.get(key) is not None:
            p = output.with_name(f"{stem}-{name}.jpg")
            mask_sheet(edit, ctx[key], p, tint)
            written_masks[name] = {"preview": str(p), "coverage_percent": round(float(ctx[key].mean() * 100), 3)}

    after = sha256(source_path)
    warnings = [WARNING]
    mc = ctx.get("match_color_source")
    if before != after:
        warnings.append("SOURCE CHECKSUM CHANGED: the original was modified. Stop and investigate.")
    qc = {
        "source": str(source_path),
        "source_sha256_before": before,
        "source_sha256_after": after,
        "source_unchanged": before == after,
        "source_size": list(info["size"]),
        "output": str(output),
        "output_size": list(edit.size),
        "preview_width": preview_width,
        "reference": str(reference_path),
        "reference_size": list(reference.size),
        "reference_note": "AI natural reference: generative, colour/tone target only; never a pixel source or evidence.",
        "match_color_source": mc,
        "match_fit_saved": str(fit_out) if fit_saved else None,
        "recipe_provenance": recipe.get("provenance"),
        "reference_match": match,
        "departures_from_ai": ctx.get("departures", []),
        "mask_assessment": mask_check,
        "reference_match_without_match_color": match_unaligned if has_mc else None,
        **measure(edit),
        "masks": written_masks,
        "steps": steps,
        "warnings": warnings,
    }
    output.with_name(stem + "-qc.json").write_text(json.dumps(qc, indent=2) + "\n")
    return qc
