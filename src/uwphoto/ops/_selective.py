"""Photoshop Selective Color (relative mode), Reds and Yellows only. The colour amount a pixel
belongs to a family is how far its strongest channel exceeds the middle one (as in Photoshop), times a
smooth hue window. Neutral pixels (greys, whites, blacks) are untouched. Global: same rule everywhere."""
import numpy as np
from PIL import Image


def _hue(rgb):
    mx = rgb.max(-1); mn = rgb.min(-1); d = np.maximum(mx - mn, 1e-6)
    R, G, B = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    h = np.where(mx == R, ((G - B) / d) % 6, np.where(mx == G, (B - R) / d + 2, (R - G) / d + 4)) * 60
    return h


def _window(h, centre, width):
    dist = np.abs((h - centre + 180) % 360 - 180)
    return np.clip(1 - dist / width, 0, 1)


def selective_color(img, families):
    """families: {"reds": (dC, dM, dY), "yellows": (...)} in -1..1 relative changes of cyan, magenta, yellow."""
    rgb = np.asarray(img.convert("RGB"), np.float32) / 255
    srt = np.sort(rgb, -1)
    amount = srt[..., 2] - srt[..., 1]  # strongest minus middle channel
    amount = np.maximum(amount, (srt[..., 2] - srt[..., 0]) * 0.5)
    h = _hue(rgb)
    centres = {"reds": (0, 45), "yellows": (55, 40)}
    out = rgb.copy()
    for fam, (dc, dm, dy) in families.items():
        c, wd = centres[fam]
        w = (_window(h, c, wd) * np.clip(amount * 3, 0, 1))[..., None]
        cmy = 1 - out
        cmy = cmy * (1 + w * np.array([dc, dm, dy], np.float32))
        out = 1 - np.clip(cmy, 0, 1)
    return Image.fromarray((np.clip(out, 0, 1) * 255 + 0.5).astype(np.uint8))
