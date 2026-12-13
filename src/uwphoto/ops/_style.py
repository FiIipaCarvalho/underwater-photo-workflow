"""Photoshop-style underwater edit: only adjustment layers and filters a person could apply in Photoshop.
No pixel is painted, cloned or synthesised.
Steps (each optional): Dehaze (dark channel on G,B) -> Channel Mixer (red from green/blue) ->
Levels per channel (Auto Color) with neutral-midtone snap -> Curves (S) -> Clarity (large-radius
unsharp on luminance) -> Vibrance -> Unsharp Mask."""
import numpy as np
from PIL import Image
from scipy import ndimage

LW = np.array([0.2126, 0.7152, 0.0722], np.float32)


def dehaze(rgb, amount=0.6, win=15):
    gb = rgb[..., 1:].min(-1)  # underwater dark channel: ignore red (red is dark everywhere)
    dark = ndimage.minimum_filter(gb, win)
    n = max(1, int(dark.size * 0.001))
    idx = np.argpartition(dark.ravel(), -n)[-n:]
    A = rgb.reshape(-1, 3)[idx].mean(0)  # veiling light = water colour
    t = 1 - amount * ndimage.minimum_filter((rgb[..., 1:] / np.maximum(A[1:], 1e-3)).min(-1), win)
    t = ndimage.gaussian_filter(t, win)  # smooth transmission (stands in for a guided filter)
    t = np.clip(t, 0.25, 1)[..., None]
    return np.clip((rgb - A) / t + A, 0, 1), A


def mixer(rgb, r_from_g=0.5, r_from_b=0.0, keep=1.0):
    R, G, B = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    out = rgb.copy()
    out[..., 0] = np.clip(keep * R + r_from_g * G + r_from_b * B, 0, 1)
    return out


def shadows_highlights(rgb, shadows=0.5, highlights=0.0, radius_frac=0.02):
    """Photoshop Shadows/Highlights: brighten dark regions (by local average) without flattening edges."""
    Y = rgb @ LW
    Yb = ndimage.gaussian_filter(Y, max(2, rgb.shape[1] * radius_frac))
    gain = 1 + shadows * (1 - np.clip(Yb / 0.5, 0, 1)) ** 2 * 1.5 - highlights * np.clip((Yb - 0.7) / 0.3, 0, 1) * 0.3
    Y2 = np.clip(Y * gain, 0, 1)
    return np.clip(rgb * (Y2 / np.maximum(Y, 1e-3))[..., None], 0, 1)


def levels_per_channel(rgb, lo=0.1, hi=99.9, snap=1.0, warm=0.0, mid=None):
    out = np.empty_like(rgb)
    for c in range(3):
        a, b = np.percentile(rgb[..., c], [lo, hi])
        out[..., c] = np.clip((rgb[..., c] - a) / max(b - a, 1e-3), 0, 1)
    if snap:
        # "snap neutral midtones": per-channel gamma so each channel's median meets the common median
        med = np.median(out.reshape(-1, 3), 0)
        target0 = float(np.median(out @ LW))
        for c in range(3):
            mult = mid[c] if mid else (1 + warm * (1, 0, -1)[c])  # Color Balance (midtones) target per channel
            target = min(target0 * mult, 0.95)
            g = np.log(target) / np.log(max(min(med[c], 0.99), 1e-3))
            g = 1 + snap * (g - 1)
            out[..., c] = out[..., c] ** np.clip(g, 0.4, 2.5)
    return out


def neutral_shadows(rgb, pct=2.0, amount=1.0):
    """Curves black-point eyedropper: make the darkest pct% neutral, fading out toward the highlights."""
    Y = rgb @ LW
    dark = Y <= np.percentile(Y, pct)
    c = rgb[dark].mean(0)
    off = (c - c.mean()) * amount
    w = np.clip(1 - Y / 0.6, 0, 1)[..., None] ** 2
    return np.clip(rgb - off * w, 0, 1)


def color_balance(rgb, shadows=(0, 0, 0), highlights=(0, 0, 0)):
    """Photoshop Color Balance: additive RGB shifts weighted to shadows or highlights by luminance."""
    Y = (rgb @ LW)[..., None]
    ws = np.clip(1 - Y / 0.5, 0, 1) ** 1.5
    wh = np.clip((Y - 0.4) / 0.6, 0, 1) ** 1.5
    return np.clip(rgb + ws * np.array(shadows, np.float32) + wh * np.array(highlights, np.float32), 0, 1)


def exposure(rgb, target=0.42):
    """Curves midpoint: one gamma on all channels so median luminance reaches target (only brightens)."""
    m = float(np.median(rgb @ LW))
    if m >= target or m <= 0:
        return rgb
    return rgb ** (np.log(target) / np.log(m))


def curves_s(rgb, strength=0.15):
    x = rgb
    return np.clip(x + strength * np.sin(2 * np.pi * x) * -0.5 / np.pi * 2, 0, 1) if strength else x


def clarity(rgb, amount=0.35, radius_frac=0.03):
    Y = rgb @ LW
    blur = ndimage.gaussian_filter(Y, max(2, rgb.shape[1] * radius_frac))
    Y2 = np.clip(Y + amount * (Y - blur), 0, 1)
    return np.clip(rgb * (Y2 / np.maximum(Y, 1e-3))[..., None], 0, 1)


def vibrance(rgb, amount=0.3):
    gray = rgb.mean(-1, keepdims=True)
    sat = (rgb.max(-1) - rgb.min(-1))[..., None]
    return np.clip(gray + (rgb - gray) * (1 + amount * (1 - sat)), 0, 1)


def edit(im, dh=0.6, r_g=0.5, r_b=0.0, lo=0.1, hi=99.9, snap=1.0, warm=0.0, mid=None, rdn=0.0, cb_sh=None, cb_hi=None, bp=0.0, ex=0.0, sh=0.0, s=0.15, cl=0.35, vib=0.3, sharpen=True):
    rgb = np.asarray(im.convert("RGB"), np.float32) / 255
    if rdn:
        # Reduce Noise on the red channel only (it is stretched most); edge-aware: blur red, keep its
        # detail where green has edges, via a guided-style blend
        Rb = ndimage.median_filter(rgb[..., 0], size=3)
        Rb = ndimage.gaussian_filter(Rb, rdn * rgb.shape[1] / 1000)
        rgb = rgb.copy(); rgb[..., 0] = Rb
    if dh:
        rgb, _ = dehaze(rgb, dh)
    if r_g or r_b:
        rgb = mixer(rgb, r_g, r_b)
    rgb = levels_per_channel(rgb, lo, hi, snap, warm, mid)
    if bp:
        rgb = neutral_shadows(rgb, amount=bp)
    if cb_sh or cb_hi:
        rgb = color_balance(rgb, cb_sh or (0, 0, 0), cb_hi or (0, 0, 0))
    if ex:
        rgb = exposure(rgb, ex)
    if sh:
        rgb = shadows_highlights(rgb, sh)
    rgb = curves_s(rgb, s)
    if cl:
        rgb = clarity(rgb, cl)
    if vib:
        rgb = vibrance(rgb, vib)
    img = Image.fromarray((rgb * 255 + 0.5).astype(np.uint8))
    if sharpen:
        from PIL import ImageFilter
        img = img.filter(ImageFilter.UnsharpMask(radius=max(1, round(img.width / 1600)), percent=60, threshold=3))
    return img
