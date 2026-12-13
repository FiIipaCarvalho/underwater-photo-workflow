"""Does this photo need a mask (separate processing of one area) to get closer to the AI reference?

1. Fit the whole edit to the AI without a mask (colour lookup + area match); what remains is
   the error that unmasked adjustments cannot remove.
2. Cluster that remaining error (blurred, so AI-redrawn detail is ignored) into two groups and
   keep the smaller one if it forms one coherent area of the frame.
3. Real-object check: the ORIGINAL must show an edge along the candidate's outline.
   Otherwise the difference probably comes from colour the AI invented, and a mask would
   chase it. (Different colour alone is not needed: the colour lookup already treats
   different colours separately, so masks matter when a subject shares colours with its
   surroundings but needs a different correction.)
4. Benefit test: fit inside and outside the candidate separately and measure the gain in
   closeness to the AI. Recommend a mask only if the gain is worthwhile.
An existing subject_mask from the recipe is put through the same benefit test.
Output: a recommendation, the numbers behind it, and a starting Lasso polygon on the 900-px grid.
Automated: a person or image-capable agent confirms the mask on the grid and at 100%.
"""
import numpy as np
from PIL import Image
from scipy import ndimage
from scipy.spatial import ConvexHull

from .ops.reference_fit import aligned, gain_field, lut_apply_array, lut_fit
from .render import _lab

MIN_GAIN_DE = 1.0        # whole frame: absolute improvement in mean delta E
MIN_GAIN_REL = 0.10      # and relative improvement
MIN_GAIN_INSIDE = 3.0    # or, inside the masked area: absolute improvement
MIN_GAIN_INSIDE_REL = 0.25
MIN_AREA, MAX_AREA = 0.005, 0.60
MIN_EDGE_RATIO = 1.3     # original is sharper along the candidate outline than typical


def _de(a, b):
    return np.sqrt(((_lab(a * 255) - _lab(b * 255)) ** 2).sum(-1))


def _soft(m, px):
    return np.clip(ndimage.gaussian_filter(m.astype(np.float32), px), 0, 1)


def _fit(e, r, w):
    """What the toolbox can do without a mask: colour lookup, then area match (both fitted on w)."""
    a = lut_apply_array(e, lut_fit(e, r, w))
    return np.clip(a * gain_field(a, r, w, r.shape[1] * 0.04), 0, 1)


def separate_gain(e, r, m):
    """delta E with one fit for the whole frame vs separate fits inside/outside soft mask m:
    returns whole-frame (one, two), inside-the-mask (one, two) and the unmasked fit."""
    one = _fit(e, r, np.ones(m.shape, np.float32))
    two = _fit(e, r, m) * m[..., None] + _fit(e, r, 1 - m) * (1 - m[..., None])
    d1, d2 = _de(one, r), _de(two, r)
    ws = max(float(m.sum()), 1e-6)
    return (float(d1.mean()), float(d2.mean()), float((d1 * m).sum() / ws), float((d2 * m).sum() / ws)), one


def _edge_ratio(o, m):
    """Mean edge strength of the original along the outline of m, relative to the whole frame."""
    y = ndimage.gaussian_filter(o @ np.array([0.299, 0.587, 0.114], np.float32), 1.0)
    g = np.hypot(ndimage.sobel(y, 0), ndimage.sobel(y, 1))
    ring = ndimage.binary_dilation(m, iterations=3) & ~ndimage.binary_erosion(m, iterations=3)
    return float(g[ring].mean() / max(g.mean(), 1e-6)) if ring.any() else 0.0


def _kmeans2(x, iters=20, seed=0):
    rng = np.random.default_rng(seed)
    c = x[rng.choice(len(x), 2, replace=False)]
    for _ in range(iters):
        lab = ((x[:, None] - c[None]) ** 2).sum(-1).argmin(1)
        c = np.array([x[lab == k].mean(0) if (lab == k).any() else c[k] for k in range(2)])
    return lab, c


def _polygon_900(m, ref_size, max_points=20):
    ys, xs = np.nonzero(ndimage.binary_dilation(m, iterations=2) & ~ndimage.binary_erosion(m))
    if len(xs) < 3:
        return None
    pts = np.c_[xs, ys].astype(float)
    hull = pts[ConvexHull(pts).vertices]
    step = max(1, len(hull) // max_points)
    hull = hull[::step] * (900 / ref_size[0])
    return [[int(round(x)), int(round(y))] for x, y in hull]


def assess_mask(source, edit, reference, existing_mask=None):
    """source/edit/reference: PIL images. existing_mask: HxW float array at edit size, or None."""
    e, r = aligned(edit, reference)
    o, _ = aligned(source, reference)
    h, w = r.shape[:2]
    out = {"method": __doc__.strip().splitlines()[0]}

    one = _fit(e, r, np.ones((h, w), np.float32))
    base = float(_de(one, r).mean())
    resid = _lab(r * 255) - _lab(one * 255)
    s = max(2, w / 60)
    resid = np.stack([ndimage.gaussian_filter(resid[..., c], s) for c in range(3)], -1)
    out["delta_e_after_unmasked_fit"] = round(base, 2)

    # candidate area from the clustered residual
    small = resid[::4, ::4].reshape(-1, 3)
    lab, cent = _kmeans2(small)
    sep = float(np.linalg.norm(cent[0] - cent[1]))
    full = ((resid[..., None, :] - cent[None, None]) ** 2).sum(-1).argmin(-1)
    minority = int(np.bincount(full.ravel(), minlength=2).argmin())
    m = ndimage.binary_opening(full == minority, iterations=3)
    lbl, n = ndimage.label(m)
    cand = None
    if n:
        sizes = ndimage.sum(m, lbl, range(1, n + 1))
        m = ndimage.binary_fill_holes(lbl == 1 + int(np.argmax(sizes)))
        cov = float(m.mean())
        if MIN_AREA <= cov <= MAX_AREA:
            soft = _soft(m, s)
            real = _edge_ratio(o, m)
            (g1, g2, i1, i2), _ = separate_gain(e, r, soft)
            cand = {"coverage_percent": round(cov * 100, 1),
                    "residual_cluster_separation": round(sep, 1),
                    "original_edge_ratio_on_outline": round(real, 2),
                    "real_object": real >= MIN_EDGE_RATIO,
                    "delta_e_global": round(g1, 2), "delta_e_separate": round(g2, 2),
                    "gain": round(g1 - g2, 2),
                    "inside_delta_e_global": round(i1, 2), "inside_delta_e_separate": round(i2, 2),
                    "inside_gain": round(i1 - i2, 2),
                    "polygon_900": _polygon_900(m, reference.size),
                    "_mask": soft}
    out["candidate"] = cand

    if existing_mask is not None:
        em = np.asarray(Image.fromarray(existing_mask.astype(np.float32)).resize((w, h), Image.Resampling.BILINEAR))
        (g1, g2, i1, i2), _ = separate_gain(e, r, em)
        out["existing_mask"] = {"delta_e_global": round(g1, 2), "delta_e_separate": round(g2, 2), "gain": round(g1 - g2, 2),
                                "inside_delta_e_global": round(i1, 2), "inside_delta_e_separate": round(i2, 2),
                                "inside_gain": round(i1 - i2, 2)}

    def worth(d):
        if not d:
            return False
        frame = d["gain"] >= MIN_GAIN_DE and d["gain"] >= MIN_GAIN_REL * d["delta_e_global"]
        inside = (d["inside_gain"] >= MIN_GAIN_INSIDE
                  and d["inside_gain"] >= MIN_GAIN_INSIDE_REL * d["inside_delta_e_global"])
        return frame or inside

    ex, ca = out.get("existing_mask"), cand
    if worth(ex):
        rec = "use the existing subject mask with separate fits (fit_on subject/background)"
    elif worth(ca) and ca["real_object"]:
        rec = "mask recommended: refine the candidate polygon on the 900-px grid, check edges at 100%"
    elif worth(ca):
        rec = "not recommended: the area differs only in the AI version (probably invented colour)"
    elif ex:
        rec = ("existing mask gives little gain toward the AI; keep it only for deliberate departures "
               "(e.g. subject saturation above the AI) or edge protection")
    else:
        rec = "no mask needed: unmasked colour lookup + area match get about as close to the AI"
    out["recommendation"] = rec
    out["recommended"] = bool(worth(ex) or (worth(ca) and ca["real_object"]))
    out["thresholds"] = {"min_gain_dE": MIN_GAIN_DE, "min_gain_relative": MIN_GAIN_REL,
                         "min_inside_gain_dE": MIN_GAIN_INSIDE, "min_inside_gain_relative": MIN_GAIN_INSIDE_REL,
                         "area_fraction": [MIN_AREA, MAX_AREA], "min_edge_ratio": MIN_EDGE_RATIO}
    return out


def assessment_sheet(source, reference, result, path):
    """original with candidate outline | AI | residual-error area"""
    from .render import review_sheet
    o = source.convert("RGB").resize(reference.size, Image.Resampling.LANCZOS)
    items = [("ORIGINAL", o), ("AI REFERENCE", reference)]
    c = result.get("candidate")
    if c is not None:
        m = c["_mask"][..., None]
        a = np.asarray(o, np.float32) / 255
        tint = np.clip(a * (1 - 0.5 * m) + np.array([1, 0.3, 0]) * 0.5 * m, 0, 1)
        items.append((f"CANDIDATE AREA ({c['coverage_percent']}%, gain {c['gain']} dE)",
                      Image.fromarray((tint * 255).astype(np.uint8))))
    review_sheet(items, path)
