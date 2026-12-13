"""Finishing steps used after Match Color, plus masked edits. All are Photoshop-equivalent adjustments
(Levels, Curves, Clarity, Vibrance/Saturation, Unsharp Mask, Lasso + Color Range mask, Color Balance,
Hue/Saturation, graduated filter). No pixel is painted, cloned or generated."""
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from scipy import ndimage
from ._style import curves_s, vibrance, clarity

LW = np.array([.2126, .7152, .0722], np.float32)


def punch(img, lo=0.5, hi=99.8, s=0.08, cl=0.2, vib=0.0, sat=1.0):
    """Levels (same on all channels) -> S-curve -> Clarity -> Vibrance/Saturation -> Unsharp Mask."""
    a = np.asarray(img.convert('RGB'), np.float32) / 255
    Y = a @ LW; l, h = np.percentile(Y, [lo, hi])
    a = np.clip((a - l) / (h - l), 0, 1); a = curves_s(a, s); a = clarity(a, cl)
    if vib: a = vibrance(a, vib)
    g = a.mean(-1, keepdims=True); a = np.clip(g + (a - g) * sat, 0, 1)
    return Image.fromarray((a * 255 + .5).astype(np.uint8)).filter(ImageFilter.UnsharpMask(radius=3, percent=40, threshold=2))


def lasso_colour_mask(img, polygon_900, feather=12, sat_lo=0.06, sat_span=0.10):
    """Lasso (polygon given in 900-px-wide preview coordinates), feathered, multiplied by a Color Range
    selection of coloured pixels (excludes white/grey areas inside the lasso). Returns HxWx1 in 0..1."""
    W, H = img.size; k = W / 900
    L = Image.new('L', (W, H), 0); ImageDraw.Draw(L).polygon([(x * k, y * k) for x, y in polygon_900], fill=255)
    L = ndimage.gaussian_filter(np.asarray(L, np.float32) / 255, feather)
    a = np.asarray(img.convert('RGB'), np.float32) / 255
    sat = a.max(-1) - a.min(-1)
    cr = ndimage.gaussian_filter(np.clip((sat - sat_lo) / sat_span, 0, 1), 4)
    return (L * cr)[..., None]


def saturation(img, f):
    x = np.asarray(img.convert('RGB'), np.float32) / 255; g = x.mean(-1, keepdims=True)
    return Image.fromarray((np.clip(g + (x - g) * f, 0, 1) * 255 + .5).astype(np.uint8))


def composite(inside, outside, mask):
    x = np.asarray(inside, np.float32); y = np.asarray(outside, np.float32)
    return Image.fromarray((y * (1 - mask) + x * mask + .5).astype(np.uint8))


def debrown(img, blue=0.035, ydesat=0.25, gamma=1.12, grad=0.18):
    """Background clean-up: Color Balance (+blue in mids/highlights), Hue/Saturation Yellows desaturate,
    Curves midtone darken, graduated filter darkening the bottom 45% of the frame."""
    a = np.asarray(img.convert('RGB'), np.float32) / 255
    H = a.shape[0]
    Y = (a @ LW)[..., None]; w = np.clip(Y / 0.4, 0, 1)
    a[..., 2:3] += blue * w; a[..., 0:1] -= blue * 0.25 * w; a[..., 1:2] -= blue * 0.15 * w
    mx = a.max(-1); mn = a.min(-1); d = np.maximum(mx - mn, 1e-6)
    R, G, B = a[..., 0], a[..., 1], a[..., 2]
    h = np.where(mx == R, ((G - B) / d) % 6, np.where(mx == G, (B - R) / d + 2, (R - G) / d + 4)) * 60
    wy = np.clip(1 - np.abs(h - 50) / 35, 0, 1)[..., None]
    g = a.mean(-1, keepdims=True); a = g + (a - g) * (1 - ydesat * wy)
    a = np.clip(a, 0, 1) ** gamma
    if grad:
        yy = np.linspace(0, 1, H)[:, None, None]; gw = np.clip((yy - 0.55) / 0.45, 0, 1)
        a = a * (1 - grad * gw)
    return Image.fromarray((np.clip(a, 0, 1) * 255 + .5).astype(np.uint8))
