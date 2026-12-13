"""Non-generative one-shot underwater correction (earlier approach); its open-water detector backs `water_mask`.

Only global and smoothly varying photographic adjustments; every output pixel is computed from the
same input pixel (plus a light unsharp mask). Nothing is drawn, removed or synthesised.

1. Red (and, in green water, blue) channel compensation after Ancuti et al. (2018, IEEE TIP,
   "Color balance and fusion for underwater image enhancement"):
       R' = R + a * (mean(G) - mean(R)) * (1 - R) * G
   Red is added only where green signal was recorded and less where red is already high, so it
   recovers attenuated warm tones without painting colour onto empty areas or creating hot reds.
2. Water mask: smooth, low-texture, blue/green-dominant regions (open water, distant haze).
3. White balance: grey-world gains measured on reef/subject pixels only, applied fully on the reef/subject and only partly on water,
   so open water stays recognisably blue rather than grey or magenta.
4. Tone: levels (black point 0.5th percentile of luminance, white point 99.8th percentile of the
   brightest channel so no channel clips; same mapping on all channels so hue is kept),
   then a gamma lift only if the result would be darker than the original.
5. Mild chroma lift and light unsharp mask.
6. QC metrics returned with each image: water hue, red clipping, brightness change.
"""
import numpy as np
from PIL import Image, ImageFilter
from scipy import ndimage


def _water_mask(rgb):
    small = rgb[::4, ::4]
    y = small.mean(-1)
    m = ndimage.uniform_filter(y, 9)
    tex = np.sqrt(np.maximum(ndimage.uniform_filter(y * y, 9) - m * m, 0))
    smooth = np.clip((0.045 - tex) / 0.03, 0, 1)
    bg = np.clip((np.maximum(small[..., 1], small[..., 2]) - small[..., 0] - 0.12) / 0.15, 0, 1)
    w = ndimage.gaussian_filter(smooth * bg, 6)
    w = np.asarray(Image.fromarray((w * 255).astype(np.uint8)).resize(rgb.shape[1::-1], Image.BILINEAR), np.float32) / 255
    return w


def correct(im, a_red=0.6, red_cap=0.92, gain_max=1.5, wb_subject=0.85, wb_water=0.35, chroma=1.1, sharpen=True, max_side=None):
    im = im.convert("RGB")
    if max_side:
        im.thumbnail((max_side, max_side))
    rgb = np.asarray(im, np.float32) / 255
    R, G, B = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mR, mG, mB = R.mean(), G.mean(), B.mean()
    # 1. channel compensation
    R2 = R + a_red * (mG - mR) * (1 - R) * G
    # cap: recovered red may not exceed red_cap x the stronger of G and B, unless it was recorded that high
    R2 = np.minimum(R2, np.maximum(R, red_cap * np.maximum(G, B)))
    B2 = B + (0.5 * (mG - mB) * (1 - B) * G if mB < mG else 0)
    comp = np.stack([R2, G, B2], -1)
    # 2. water mask
    water = _water_mask(rgb)[..., None]
    # 3. white balance, strength varies with mask
    # gains measured on reef/subject pixels only (water would make grey-world over-correct the subject)
    reef = water[..., 0] < 0.3
    share = float(reef.mean())
    sample = comp[reef] if share > 0.02 else comp.reshape(-1, 3)
    means = sample.mean(0)
    gains = np.clip(means.mean() / np.maximum(means, 1e-3), 1 / gain_max, gain_max)
    strength = wb_subject * float(np.clip(share / 0.3, 0.4, 1.0))  # little reef in view: correct more gently
    k = strength * (1 - water) + wb_water * water
    wb = comp * (1 + k * (gains - 1))
    # 4. tone: levels on luminance, same affine map on all channels
    # levels: black point from luminance, white point from the brightest channel, so no channel clips
    Y = wb @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    lo = np.percentile(Y, 0.5)
    hi = np.percentile(wb.max(-1), 99.8)
    out = np.clip((wb - lo) / max(hi - lo, 1e-3), 0, 1)
    # Pale-subject protection. Pixels that were bright and nearly colourless in the original
    # (white coral, pale sponge, sand) may not end up red-dominant, so they stay white, not pink.
    Yorig = rgb @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    sat0 = rgb.max(-1) - rgb.min(-1)
    pale = np.clip((Yorig - 0.45) / 0.25, 0, 1) * np.clip((0.25 - sat0) / 0.12, 0, 1)
    pale = ndimage.gaussian_filter(pale, 2)
    # pale pixels keep the lightness of the correction but only a fraction of its colour shift,
    # so they read as off-white instead of pink or magenta
    # near-white pixels keep the colour the camera recorded; only their brightness follows the correction
    Lw = np.array([0.2126, 0.7152, 0.0722], np.float32)
    ratio = (out @ Lw) / np.maximum(Yorig, 1e-3)
    keep = np.clip(rgb * ratio[..., None], 0, 1)
    out = out * (1 - pale[..., None]) + keep * pale[..., None]
    # 5. chroma (before the brightness check, since a chroma lift on blue scenes lowers luminance)
    gray = out.mean(-1, keepdims=True)
    out = np.clip(gray + (out - gray) * chroma, 0, 1)
    Y0 = np.median(Yorig)
    Y1 = np.median(out @ np.array([0.2126, 0.7152, 0.0722], np.float32))
    for _ in range(3):  # gamma lift until no darker than the original (a few steps: gamma acts per channel)
        if not (0 < Y1 < Y0 * 1.02):
            break
        g = np.clip(np.log(min(Y0 * 1.03, 0.85)) / np.log(Y1), 0.5, 1.0)
        out = out ** g
        Y1 = np.median(out @ np.array([0.2126, 0.7152, 0.0722], np.float32))
    img = Image.fromarray((out * 255 + 0.5).astype(np.uint8))
    if sharpen:
        img = img.filter(ImageFilter.UnsharpMask(radius=max(1, round(img.width / 1600)), percent=50, threshold=3))
    # 6. QC
    o = np.asarray(img, np.float32) / 255
    wm = water[..., 0] > 0.5
    qc = {
        "water_share": float(wm.mean()),
        "water_blue_minus_red": float((o[..., 2][wm] - o[..., 0][wm]).mean()) if wm.any() else None,
        "water_sat": float((o.max(-1) - o.min(-1))[wm].mean()) if wm.any() else None,
        "red_clip": float((o[..., 0] > 0.99).mean()),
        "pale_to_pink": float(((o[..., 0] - np.maximum(o[..., 1], o[..., 2]) > 0.04) & (Yorig > 0.5) & (sat0 < 0.2)).mean()),
        "brightness_change": float(np.median(o @ np.array([0.2126, 0.7152, 0.0722])) - Y0),
    }
    return img, qc


def qc_flags(qc):
    f = []
    if qc["water_share"] > 0.05:
        if qc["water_blue_minus_red"] is not None and qc["water_blue_minus_red"] < 0.05:
            f.append("water not blue (grey or magenta)")
        if qc["water_sat"] is not None and qc["water_sat"] < 0.08:
            f.append("water looks grey")
    if qc["red_clip"] > 0.01:
        f.append("red clipping")
    if qc.get("pale_to_pink", 0) > 0.01:
        f.append("pale areas turned pink")
    if qc["brightness_change"] < -0.02:
        f.append("darker than original")
    return f
