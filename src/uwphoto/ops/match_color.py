"""Match Color style fit: one global Channel Mixer (3x3 + offset) plus one Curves per channel, fitted so
the edit's colours approach a reference image. Global adjustments only: every output pixel is a fixed
function of the same input pixel's RGB, identical across the whole photo."""
import numpy as np
from PIL import Image
from scipy import ndimage


def fit(edit_img, ref_img, blur=3, nbins=64):
    ref = ref_img.convert("RGB")
    X = np.asarray(edit_img.convert("RGB").resize(ref.size, Image.LANCZOS), np.float32) / 255
    Y = np.asarray(ref, np.float32) / 255
    Xb = np.stack([ndimage.gaussian_filter(X[..., c], blur) for c in range(3)], -1).reshape(-1, 3)
    Yb = np.stack([ndimage.gaussian_filter(Y[..., c], blur) for c in range(3)], -1).reshape(-1, 3)
    A = np.c_[Xb, np.ones(len(Xb))]
    M, *_ = np.linalg.lstsq(A, Yb, rcond=None)  # 4x3 mixer
    Z = np.clip(A @ M, 0, 1)
    luts = []
    xs = np.linspace(0, 1, 256)
    for c in range(3):
        q = np.quantile(Z[:, c], np.linspace(0, 1, nbins + 1))
        idx = np.clip(np.searchsorted(q, Z[:, c]) - 1, 0, nbins - 1)
        cx = np.array([Z[idx == k, c].mean() if (idx == k).any() else np.nan for k in range(nbins)])
        cy = np.array([Yb[idx == k, c].mean() if (idx == k).any() else np.nan for k in range(nbins)])
        ok = ~np.isnan(cx)
        cy = np.maximum.accumulate(cy[ok])  # Curves must be monotonic
        luts.append(np.interp(xs, np.r_[0, cx[ok], 1], np.r_[0, cy, max(cy[-1], 1)]))
    return M, np.array(luts)


def apply(img, M, luts, strength=1.0):
    X = np.asarray(img.convert("RGB"), np.float32) / 255
    Z = np.clip(np.c_[X.reshape(-1, 3), np.ones(X.size // 3)] @ M, 0, 1).reshape(X.shape)
    out = np.stack([np.interp(Z[..., c], np.linspace(0, 1, 256), luts[c]) for c in range(3)], -1)
    out = X * (1 - strength) + out * strength
    return Image.fromarray((np.clip(out, 0, 1) * 255 + 0.5).astype(np.uint8))
