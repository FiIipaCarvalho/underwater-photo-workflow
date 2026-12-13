import numpy as np
from scipy import ndimage
from PIL import Image

from uwphoto.assess import assess_mask
from uwphoto.ops import operations as ops


def scene(w=480, h=360, seed=1):
    """Textured reef with a small fish of the SAME colours, slightly brighter, with a dark outline."""
    rng = np.random.default_rng(seed)
    a = np.empty((h, w, 3), np.float32)
    a[:] = [0.30, 0.45, 0.40]
    a += ndimage.gaussian_filter(rng.normal(0, 0.08, a.shape), (2, 2, 0))
    m = np.zeros((h, w), bool); m[150:200, 200:280] = True
    a[m] += 0.06
    ring = ndimage.binary_dilation(m, iterations=2) & ~m
    a[ring] *= 0.4
    return np.clip(a, 0, 1), m


def img(a): return Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8))


def test_uniform_cast_needs_no_mask():
    a, m = scene()
    src = img(a)
    ref = img(a[..., [1, 1, 2]] * [1.2, 0.9, 0.8])          # one global colour change
    res = assess_mask(src, src, ref)
    assert not res["recommended"], res["recommendation"]


def test_subject_needing_its_own_colour_is_flagged():
    a, m = scene()
    src = img(a)
    r = a.copy()
    r[~m] = r[~m] * [1.5, 0.9, 0.8]                         # reef warmed
    r[m] = r[m] * [0.7, 1.0, 1.4]                             # fish, same colours, cooled
    res = assess_mask(src, src, img(r))
    c = res["candidate"]
    assert c and c["real_object"] and c["inside_gain"] >= 3.0, res
    assert res["recommended"], res["recommendation"]
    assert c["polygon_900"] and len(c["polygon_900"]) >= 3


def test_existing_mask_is_scored():
    a, m = scene()
    src = img(a)
    ctx = {}
    ops.run(src, [{"op": "subject_mask", "polygon": [[281, 206], [619, 206], [619, 469], [281, 469]], "sat_lo": 0}], ctx)
    res = assess_mask(src, src, img(a * 1.05), ctx["mask"][..., 0])
    assert "existing_mask" in res and res["existing_mask"]["gain"] < 1.0


def test_reference_fit_ops_need_reference_and_mask(synth):
    import pytest
    with pytest.raises(ValueError, match="AI reference"):
        ops.run(synth, [{"op": "color_lookup"}], {})
    with pytest.raises(ValueError, match="subject_mask"):
        ops.run(synth, [{"op": "area_match", "fit_on": "subject"}], {"ai": synth})


def test_reference_fit_moves_toward_reference(synth):
    from uwphoto.render import reference_match
    ref = ops.run(synth, [{"op": "channel_mixer", "r_from_g": 0.4}, {"op": "s_curve", "strength": 0.2}], {})
    out = ops.run(synth, [{"op": "color_lookup"}, {"op": "area_match"}], {"ai": ref})
    assert reference_match(out, ref)[0]["delta_e_mean"] < 0.5 * reference_match(synth, ref)[0]["delta_e_mean"]
    assert out.size == synth.size
