"""Toolbox of Photoshop-equivalent operations (see docs/recipe-guide.md).

Each photo's edit is an ORDERED LIST of steps, e.g.
  [{"op": "red_denoise", "sigma": 1.5}, {"op": "auto_levels", "snap": 0.9}, ...]
Any op may be used, skipped, repeated or reordered. Every op except the two mask ops accepts
"where": "all" (default) | "subject" | "background" (needs an earlier subject_mask step) |
"water" | "not_water" (needs an earlier water_mask step). This is an adjustment layer with a layer mask.
subject_mask and water_mask only define masks; they do not change pixels.

No op paints, clones or generates pixels: each output pixel is a function of the same input pixel,
or of a smooth neighbourhood statistic (blur, local contrast, noise reduction).
"""
import numpy as np
from PIL import Image, ImageFilter
from scipy import ndimage
from . import _style as P
from . import match_color as MC
from ._selective import selective_color as _sc
from ._finish import lasso_colour_mask

LW = np.array([.2126, .7152, .0722], np.float32)


def _f(img):
    return np.asarray(img.convert('RGB'), np.float32) / 255


def _i(a):
    return Image.fromarray((np.clip(a, 0, 1) * 255 + .5).astype(np.uint8))


def _hue(a):
    mx = a.max(-1); mn = a.min(-1); d = np.maximum(mx - mn, 1e-6)
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    return np.where(mx == R, ((G - B) / d) % 6, np.where(mx == G, (B - R) / d + 2, (R - G) / d + 4)) * 60


# ---- operations: (img, ctx, **params) -> img ----

def red_denoise(img, ctx, sigma=1.5):
    """Reduce Noise on the red channel only. Use before any step that stretches red."""
    a = _f(img); r = ndimage.median_filter(a[..., 0], size=3)
    a[..., 0] = ndimage.gaussian_filter(r, sigma * a.shape[1] / 1000); return _i(a)


def colour_noise(img, ctx, sigma=4.0):
    """Reduce Noise, colour only (Photoshop "Reduce Color Noise" / Camera Raw Color noise reduction):
    blurs the two colour channels of YCbCr and keeps luminance, so detail is untouched. Use after a strong
    red stretch leaves orange/yellow or pink/green blotches. sigma in pixels per 1000 px of width."""
    y, cb, cr = img.convert('YCbCr').split()
    s = sigma * img.width / 1000
    cb = Image.fromarray(np.clip(ndimage.gaussian_filter(np.asarray(cb, np.float32), s) + .5, 0, 255).astype(np.uint8))
    cr = Image.fromarray(np.clip(ndimage.gaussian_filter(np.asarray(cr, np.float32), s) + .5, 0, 255).astype(np.uint8))
    return Image.merge('YCbCr', (y, cb, cr)).convert('RGB')


def luma_noise(img, ctx, size=1.5, sigma=0.6):
    """Reduce Noise, luminance (Photoshop Reduce Noise "Strength"): median then a light blur on Y of YCbCr,
    colour kept. Only for grainy, murky frames where stretching turns sensor noise into speckle."""
    y, cb, cr = img.convert('YCbCr').split(); a = np.asarray(y, np.float32)
    k = max(3, int(round(size * img.width / 1000)) | 1)  # size and sigma are per 1000 px of width
    a = ndimage.gaussian_filter(ndimage.median_filter(a, size=k), sigma * img.width / 1000)
    return Image.merge('YCbCr', (Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)), cb, cr)).convert('RGB')


def backscatter(img, ctx, size=8, threshold=0.07, max_density=0.03, min_size=0.15, grow=1.0, feather=1.0):
    """Backscatter removal (Photoshop Dust & Scratches / Spot Healing, done with a mask): finds specks that are
    brighter than their surroundings and smaller than `size` (per 1000 px of width), and fills each one from the
    pixels around it (normalised blur of the unmasked image). Larger bright areas (fish, coral, sand) are kept.
    threshold: how much brighter than the surroundings (0-1 of luminance) a speck must be.
    max_density: specks are kept only where under this fraction of nearby pixels are candidates (texture guard).
    min_size: ignore specks smaller than this fraction of `size` (pixel noise is luma_noise's job)."""
    a = _f(img); w = img.width / 1000
    y = a @ np.array([0.299, 0.587, 0.114], np.float32)
    k = max(3, int(round(size * w)) | 1)
    top = y - ndimage.grey_opening(y, size=(k, k))
    cand = top > threshold
    # isolated specks only: where bright candidates are dense (coral texture, sand ripples, fins) nothing is touched
    dens = ndimage.uniform_filter(cand.astype(np.float32), size=6 * k)
    m = cand & (dens < max_density)
    lab, n = ndimage.label(m)
    if n:
        area = ndimage.sum(m, lab, index=np.arange(1, n + 1))
        m = np.isin(lab, 1 + np.nonzero(area >= max(2, (k * min_size) ** 2))[0])
    m = ndimage.binary_dilation(m, iterations=max(1, int(round(grow * w))))
    m = ndimage.gaussian_filter(m.astype(np.float32), max(0.5, feather * w))[..., None]
    s = max(1.0, k / 2)
    keep = 1 - np.clip(m * 2, 0, 1)
    fill = ndimage.gaussian_filter(a * keep, (s, s, 0)) / np.maximum(ndimage.gaussian_filter(keep, (s, s, 0)), 1e-3)
    ctx['backscatter'] = m
    return _i(a * (1 - m) + fill * m)


def dehaze(img, ctx, amount=0.3):
    return _i(P.dehaze(_f(img), amount)[0])


def channel_mixer(img, ctx, r_from_g=0.15, r_from_b=0.0, keep=1.0):
    """Channel Mixer, red output = keep x Red + r_from_g x Green + r_from_b x Blue.
    keep < 1 takes less of a noisy, red-starved red channel (blotchy orange after correction)."""
    return _i(P.mixer(_f(img), r_from_g, r_from_b, keep))


def auto_levels(img, ctx, lo=0.3, hi=99.7, snap=0.9, mid=(1.08, 1.03, 0.80)):
    """Levels per channel (Auto Color) + neutral-midtone snap toward a per-channel target `mid`."""
    return _i(P.levels_per_channel(_f(img), lo, hi, snap, 0.0, tuple(mid) if mid else None))


def levels(img, ctx, lo=0.5, hi=99.8):
    """Levels on luminance, same mapping on all channels (contrast without colour shift)."""
    a = _f(img); Y = a @ LW; l, h = np.percentile(Y, [lo, hi])
    return _i((a - l) / max(h - l, 1e-3))


def neutral_shadows(img, ctx, amount=1.0):
    return _i(P.neutral_shadows(_f(img), amount=amount))


def color_balance(img, ctx, shadows=(0, 0, 0), highlights=(0, 0, 0)):
    return _i(P.color_balance(_f(img), tuple(shadows), tuple(highlights)))


def color_balance_mids(img, ctx, shift=(-0.009, -0.005, 0.035)):
    """Color Balance on midtones and highlights (weight rises with luminance up to 0.4)."""
    a = _f(img); w = np.clip((a @ LW)[..., None] / 0.4, 0, 1)
    return _i(a + w * np.array(shift, np.float32))


def exposure(img, ctx, target=0.46):
    return _i(P.exposure(_f(img), target))


def curves_gamma(img, ctx, gamma=1.1):
    """Curves midpoint on all channels: gamma > 1 darkens, < 1 brightens."""
    return _i(_f(img) ** gamma)


def shadows_highlights(img, ctx, amount=0.4):
    return _i(P.shadows_highlights(_f(img), amount))


def s_curve(img, ctx, strength=0.1):
    return _i(P.curves_s(_f(img), strength))


def clarity(img, ctx, amount=0.2):
    return _i(P.clarity(_f(img), amount))


def vibrance(img, ctx, amount=0.15):
    return _i(P.vibrance(_f(img), amount))


def saturation(img, ctx, factor=1.1):
    a = _f(img); g = a.mean(-1, keepdims=True); return _i(g + (a - g) * factor)


def hue_saturation(img, ctx, centre=50, width=35, hue=0.0, sat=0.0, light=0.0):
    """Hue/Saturation on one hue range (degrees; reds 0, oranges 30, yellows 55, greens 120, cyans 180,
    blues 220, magentas 300). hue: shift in degrees; sat, light: relative change (-0.25 = 25% less)."""
    import colorsys  # noqa: F401  (documentation: standard HSV hue rotation)
    a = _f(img); h0 = _hue(a); dist = np.abs((h0 - centre + 180) % 360 - 180)
    w = np.clip(1 - dist / width, 0, 1)
    if hue:
        mx = a.max(-1); mn = a.min(-1); c = mx - mn
        h = ((h0 + hue * w) % 360) / 60
        x = c * (1 - np.abs(h % 2 - 1))
        z = np.zeros_like(c)
        hi = np.floor(h).astype(int) % 6
        r = np.choose(hi, [c, x, z, z, x, c]); g = np.choose(hi, [x, c, c, x, z, z]); b = np.choose(hi, [z, z, x, c, c, x])
        a = np.stack([r, g, b], -1) + mn[..., None]
    w = w[..., None]
    g = a.mean(-1, keepdims=True); a = g + (a - g) * (1 + sat * w)
    return _i(a * (1 + light * w))


def selective_color(img, ctx, reds=(0, 0, 0), yellows=(0, 0, 0)):
    """Selective Color, relative mode: (cyan, magenta, yellow) changes for Reds and Yellows."""
    fam = {k: tuple(v) for k, v in (('reds', reds), ('yellows', yellows)) if any(v)}
    return _sc(img, fam) if fam else img


def photo_filter(img, ctx, colour=(0.93, 0.54, 0.13), density=0.2):
    """Photo Filter (default Warming 85), preserve luminosity."""
    a = _f(img); c = np.array(colour, np.float32) / max(colour)
    Y = a @ LW; f = a * (1 - density) + a * c * density
    return _i(f * (Y / np.maximum(f @ LW, 1e-3))[..., None])


def graduated(img, ctx, strength=0.15, start=0.55, direction='bottom', shift=(0, 0, 0)):
    """Graduated filter: exposure down by `strength` (and optional colour shift) from `start` to the edge."""
    a = _f(img); H, W = a.shape[:2]
    t = {'bottom': np.linspace(0, 1, H)[:, None], 'top': np.linspace(1, 0, H)[:, None],
         'right': np.linspace(0, 1, W)[None, :], 'left': np.linspace(1, 0, W)[None, :]}[direction]
    g = np.clip((t - start) / (1 - start), 0, 1)[..., None]
    return _i(a * (1 - strength * g) + g * np.array(shift, np.float32))


def unsharp(img, ctx, radius=None, percent=50, threshold=3):
    r = radius or max(1, round(img.width / 1600))
    return img.filter(ImageFilter.UnsharpMask(radius=r, percent=percent, threshold=threshold))


def match_color(img, ctx, strength=0.85):
    """Match Color to the AI version: fitted global Channel Mixer + per-channel Curves.
    No AI version for this photo -> median fit of the photos already matched (ctx['median'])."""
    if ctx.get('ai') is not None:
        M, luts = MC.fit(img, ctx['ai'])
        ctx['fit'] = (M, luts)
        ctx['match_color_source'] = 'ai_reference'
    elif ctx.get('median') is not None:
        M, luts = ctx['median']
        ctx['match_color_source'] = 'median_fit'
    else:
        # Legacy behaviour kept at op level for equivalence with the original scripts.
        # The runner (render.py) never gets here: it requires an AI reference for every photo.
        ctx['match_color_source'] = 'none (step skipped)'
        return img
    return MC.apply(img, M, luts, strength)


def subject_mask(img, ctx, polygon, feather=12, sat_lo=0.06, sat_span=0.10):
    """Lasso (polygon in 900-px-wide preview coordinates) x Color Range (coloured pixels). Sets the mask."""
    ctx['mask'] = lasso_colour_mask(img, [tuple(p) for p in polygon], feather, sat_lo, sat_span)
    return img


def water_mask(img, ctx, exclude_subject=False):
    """Select open water / haze: smooth, low-texture, blue-green areas.
    Sets ctx['water']; later steps can use where="water" or where="not_water".
    exclude_subject=True subtracts an earlier subject_mask (smooth blue-cast fish otherwise count as water)."""
    from ._colour_correct import _water_mask
    w = _water_mask(_f(img))[..., None]
    if exclude_subject:
        if ctx.get('mask') is None:
            raise ValueError('water_mask exclude_subject needs a subject_mask step before it')
        w = w * (1 - ctx['mask'])
    ctx['water'] = w
    return img


from .reference_fit import color_lookup, area_match, saturation_vs_reference  # noqa: E402

OPS = {f.__name__: f for f in (red_denoise, colour_noise, luma_noise, backscatter, dehaze, channel_mixer, auto_levels, levels, neutral_shadows,
                               color_balance, color_balance_mids, exposure, curves_gamma, shadows_highlights,
                               s_curve, clarity, vibrance, saturation, hue_saturation, selective_color,
                               photo_filter, graduated, unsharp, match_color, color_lookup, area_match, saturation_vs_reference,
                               subject_mask, water_mask)}


def run(img, steps, ctx):
    for st in steps:
        st = dict(st); op = st.pop('op', None); where = st.pop('where', 'all')
        if op not in OPS:
            raise ValueError(f'unknown operation {op!r}; known: {", ".join(sorted(OPS))}')
        if where not in ('all', 'subject', 'background', 'water', 'not_water'):
            raise ValueError(f'{op}: unknown where={where!r}')
        try:
            new = OPS[op](img, ctx, **st)
        except TypeError as e:
            raise ValueError(f'{op}: bad parameters {sorted(st)}: {e}') from None
        if where != 'all' and op not in ('subject_mask', 'water_mask'):
            key = 'mask' if where in ('subject', 'background') else 'water'
            m = ctx.get(key)
            if m is None:
                raise ValueError(f'{op} uses where={where} but no {"subject_mask" if key == "mask" else "water_mask"} step came earlier')
            m = m if where in ('subject', 'water') else 1 - m
            new = _i(_f(img) * (1 - m) + _f(new) * m)
        img = new
    return img


# A tested starting point (from an approved shallow-reef edit, without its subject mask).
# Used only when a combined recipe file has no entry for a photo; tune every photo.
DEFAULT_STEPS = [
    {"op": "red_denoise", "sigma": 1.5},
    {"op": "channel_mixer", "r_from_g": 0.15},
    {"op": "auto_levels", "lo": 0.3, "hi": 99.7, "snap": 0.9, "mid": [1.08, 1.03, 0.80]},
    {"op": "neutral_shadows", "amount": 1.0},
    {"op": "color_balance", "shadows": [0.04, -0.01, -0.03], "highlights": [0.01, 0.03, -0.12]},
    {"op": "exposure", "target": 0.46},
    {"op": "shadows_highlights", "amount": 0.4},
    {"op": "clarity", "amount": 0.15},
    {"op": "vibrance", "amount": 0.15},
    {"op": "unsharp", "percent": 60, "threshold": 3},
    {"op": "match_color", "strength": 0.85},
    {"op": "levels", "lo": 0.5, "hi": 99.8},
    {"op": "s_curve", "strength": 0.10},
    {"op": "clarity", "amount": 0.25},
    {"op": "unsharp", "radius": 3, "percent": 40, "threshold": 2},
    {"op": "selective_color", "reds": [-0.25, 0.05, 0.0], "yellows": [-0.20, 0.10, 0.0]},
    {"op": "color_balance_mids", "shift": [-0.006, -0.004, 0.025]},
    {"op": "hue_saturation", "centre": 50, "width": 35, "sat": -0.15},
    {"op": "curves_gamma", "gamma": 1.06},
    {"op": "graduated", "strength": 0.12, "start": 0.55, "direction": "bottom"},
]
