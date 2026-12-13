"""Fits of the edit toward the AI natural reference: colour lookup (3D LUT) and area match.

Both are adjustment layers: each output pixel is a smooth function of the same input pixel
(LUT) or the pixel times a very blurred gain field (area match). Neither copies, warps or
paints reference pixels. Fits use blurred images, so AI-redrawn detail is not a target.
`fit_on` = "all" | "subject" | "background" restricts the fit to one side of an earlier
subject_mask, so a subject and its surroundings are each matched to their own colours.
"""
import numpy as np
from PIL import Image, ImageFilter
from scipy import ndimage

N = 17


def _f(img): return np.asarray(img, np.float32) / 255
def _i(a): return Image.fromarray((np.clip(a, 0, 1) * 255 + 0.5).astype(np.uint8))


def aligned(img, ref):
    """Edit and reference at reference size, blurred so detail does not count."""
    b = ImageFilter.GaussianBlur(max(2, ref.width / 200))
    e = _f(img.convert("RGB").resize(ref.size, Image.Resampling.LANCZOS).filter(b))
    return e, _f(ref.convert("RGB").filter(b))


def fit_weights(ctx, fit_on, size):
    if fit_on == "all":
        return np.ones(size[::-1], np.float32)
    m = ctx.get("mask")
    if m is None:
        raise ValueError(f"fit_on={fit_on} needs a subject_mask step before it")
    m = np.asarray(Image.fromarray(m[..., 0].astype(np.float32)).resize(size, Image.Resampling.BILINEAR))
    return m if fit_on == "subject" else 1 - m


def lut_fit(e, r, w, smooth=1.0):
    idx = np.clip(np.rint(e * (N - 1)).astype(int), 0, N - 1).reshape(-1, 3)
    flat = np.ravel_multi_index(idx.T, (N, N, N)); ww = w.reshape(-1)
    W = ndimage.gaussian_filter(np.bincount(flat, ww, minlength=N ** 3).reshape(N, N, N), smooth)
    O = np.stack([ndimage.gaussian_filter(np.bincount(flat, (r - e).reshape(-1, 3)[:, c] * ww, minlength=N ** 3)
                                          .reshape(N, N, N), smooth) for c in range(3)], -1)
    return O / np.maximum(W, 1e-3)[..., None] * (W > 1e-2)[..., None]   # colours absent from the fit: unchanged


def lut_apply_array(a, O, strength=1.0):
    co = (a * (N - 1)).reshape(-1, 3).T
    d = np.stack([ndimage.map_coordinates(O[..., c], co, order=1, mode="nearest") for c in range(3)], -1)
    return np.clip(a + strength * d.reshape(a.shape), 0, 1)


def gain_field(e, r, w, sigma_px, lim=(0.7, 1.4)):
    W = ndimage.gaussian_filter(w, sigma_px)[..., None] + 1e-4
    num = ndimage.gaussian_filter(r * w[..., None], (sigma_px, sigma_px, 0)) / W
    den = ndimage.gaussian_filter(e * w[..., None], (sigma_px, sigma_px, 0)) / W
    return np.clip((num + 0.01) / (den + 0.01), *lim)


def color_lookup(img, ctx, strength=1.0, fit_on="all"):
    """Photoshop Color Lookup fitted from the AI reference (3D LUT, 17 steps per channel)."""
    ref = ctx.get("ai")
    if ref is None:
        raise ValueError("color_lookup needs the AI reference")
    e, r = aligned(img, ref)
    O = lut_fit(e, r, fit_weights(ctx, fit_on, ref.size))
    return _i(lut_apply_array(_f(img), O, strength))


def area_match(img, ctx, strength=1.0, sigma_frac=0.04, fit_on="all", lim=(0.7, 1.4)):
    """Very blurred per-area gain toward the AI (dodge/burn + colour balance through a soft mask).
    lim caps how far any area can move, so AI-invented colour cannot be pulled in strongly."""
    ref = ctx.get("ai")
    if ref is None:
        raise ValueError("area_match needs the AI reference")
    e, r = aligned(img, ref)
    g = gain_field(e, r, fit_weights(ctx, fit_on, ref.size), ref.width * sigma_frac, tuple(lim))
    g = np.stack([np.asarray(Image.fromarray(g[..., c].astype(np.float32)).resize(img.size, Image.Resampling.BICUBIC))
                  for c in range(3)], -1)
    ctx["area_gain"] = g
    return _i(_f(img) * (1 + strength * (g - 1)))


def _chroma(a, w):
    from ..render import _lab
    L = _lab(a * 255)
    return float((np.hypot(L[..., 1], L[..., 2]) * w).sum() / max(float(w.sum()), 1e-6))


def saturation_vs_reference(img, ctx, relative=0.0, reason="", where_fit="subject"):
    """DELIBERATE DEPARTURE from the AI: set the masked area's saturation to the AI's level
    times (1 + relative), e.g. relative=0.25 -> 25% more saturated than the AI there.
    Needs a subject_mask and a written reason; recorded in ctx['departures'] for QC.
    Use with where="subject" (or "background") so only the masked area changes."""
    from .operations import saturation
    ref = ctx.get("ai")
    if ref is None:
        raise ValueError("saturation_vs_reference needs the AI reference")
    if not str(reason).strip():
        raise ValueError("saturation_vs_reference is a deliberate departure from the AI: give a reason")
    w = fit_weights(ctx, where_fit, ref.size)
    _, r = aligned(img, ref)
    target = _chroma(r, w) * (1 + relative)
    out, factor = img, 1.0
    for _ in range(3):                      # saturation is not exactly linear in chroma: refine
        e, _ = aligned(out, ref)
        now = _chroma(e, w)
        factor *= float(np.clip(target / max(now, 1e-6), 0.5, 2.0))
        out = saturation(img, ctx, factor)
    e, _ = aligned(out, ref)
    ctx.setdefault("departures", []).append({
        "op": "saturation_vs_reference", "area": where_fit, "relative_to_ai": relative,
        "ai_chroma": round(_chroma(r, w), 2), "result_chroma": round(_chroma(e, w), 2),
        "saturation_factor": round(factor, 3), "reason": reason})
    return out
