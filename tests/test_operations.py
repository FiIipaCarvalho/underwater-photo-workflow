import numpy as np
import pytest

from uwphoto.ops import operations as ops

ALL_STEPS = [
    {"op": "subject_mask", "polygon": [[300, 120], [520, 120], [520, 380], [300, 380]], "feather": 8, "sat_lo": 0},
    {"op": "water_mask", "exclude_subject": True},
    {"op": "red_denoise", "sigma": 1.2},
    {"op": "colour_noise", "sigma": 3},
    {"op": "luma_noise"},
    {"op": "backscatter"},
    {"op": "dehaze", "amount": 0.2},
    {"op": "channel_mixer", "r_from_g": 0.12, "keep": 0.85},
    {"op": "auto_levels", "snap": 0.3},
    {"op": "levels"},
    {"op": "neutral_shadows", "amount": 0.3},
    {"op": "color_balance", "shadows": [0.02, 0, -0.01], "highlights": [0, 0.01, -0.02]},
    {"op": "color_balance_mids", "where": "background"},
    {"op": "exposure"},
    {"op": "curves_gamma", "where": "water"},
    {"op": "shadows_highlights", "amount": 0.2},
    {"op": "s_curve"},
    {"op": "clarity", "where": "not_water"},
    {"op": "vibrance"},
    {"op": "saturation", "factor": 1.05, "where": "subject"},
    {"op": "hue_saturation", "sat": -0.1},
    {"op": "selective_color", "reds": [-0.1, 0, 0]},
    {"op": "photo_filter", "density": 0.05},
    {"op": "graduated"},
    {"op": "match_color", "strength": 0.5},
    {"op": "color_lookup", "strength": 0.8, "fit_on": "background"},
    {"op": "area_match", "strength": 0.8, "fit_on": "subject"},
    {"op": "saturation_vs_reference", "relative": 0.25, "reason": "test", "where": "subject"},
    {"op": "unsharp", "percent": 40, "threshold": 4},
]


def test_every_op_is_exercised():
    assert {s["op"] for s in ALL_STEPS} == set(ops.OPS)


def test_all_ops_keep_size_and_mode(synth):
    ctx = {"ai": synth.copy(), "median": None}
    out = ops.run(synth, ALL_STEPS, ctx)
    assert out.size == synth.size and out.mode == "RGB"
    assert ctx["match_color_source"] == "ai_reference"
    for k in ("mask", "water", "backscatter"):
        assert ctx[k].shape[:2] == (synth.height, synth.width)


def test_default_steps_keep_size(synth):
    assert ops.run(synth, ops.DEFAULT_STEPS, {"ai": None, "median": None}).size == synth.size


def test_unknown_op_fails_clearly(synth):
    with pytest.raises(ValueError, match="unknown operation 'magic_wand'"):
        ops.run(synth, [{"op": "magic_wand"}], {})


def test_bad_parameter_fails_clearly(synth):
    with pytest.raises(ValueError, match="clarity: bad parameters"):
        ops.run(synth, [{"op": "clarity", "amout": 0.2}], {})


def test_bad_where_fails(synth):
    with pytest.raises(ValueError, match="unknown where"):
        ops.run(synth, [{"op": "clarity", "where": "fish"}], {})


@pytest.mark.parametrize("where,need", [("subject", "subject_mask"), ("background", "subject_mask"),
                                        ("water", "water_mask"), ("not_water", "water_mask")])
def test_masked_step_without_mask_fails(synth, where, need):
    with pytest.raises(ValueError, match=need):
        ops.run(synth, [{"op": "clarity", "where": where}], {})


def test_match_color_without_reference_is_recorded_noop(synth):
    ctx = {"ai": None, "median": None}
    out = ops.run(synth, [{"op": "match_color"}], ctx)
    assert np.array_equal(np.asarray(out), np.asarray(synth))
    assert ctx["match_color_source"].startswith("none")


def test_match_color_median_fallback(synth):
    ctx = {"ai": synth.copy(), "median": None}
    ops.run(synth, [{"op": "match_color"}], ctx)
    ctx2 = {"ai": None, "median": ctx["fit"]}
    ops.run(synth, [{"op": "match_color"}], ctx2)
    assert ctx2["match_color_source"] == "median_fit"


def test_mask_polygon_scales_from_900_grid(synth):
    # a box drawn on the 900-px grid covering the left half must land on the left half at any size
    big = synth.resize((1800, 1350))
    for im in (synth, big):
        ctx = {}
        ops.run(im, [{"op": "subject_mask", "polygon": [[0, 0], [450, 0], [450, 675], [0, 675]],
                      "feather": 0, "sat_lo": 0, "sat_span": 0.0001}], ctx)
        m = ctx["mask"][..., 0]
        w = im.width
        assert m[:, : int(w * 0.45)].mean() > 0.9 and m[:, int(w * 0.55):].mean() < 0.1


def test_ops_are_deterministic(synth):
    a = ops.run(synth, ALL_STEPS, {"ai": synth.copy(), "median": None})
    b = ops.run(synth, ALL_STEPS, {"ai": synth.copy(), "median": None})
    assert np.array_equal(np.asarray(a), np.asarray(b))


def test_saturation_vs_reference_hits_target_and_is_recorded(synth):
    poly = [[300, 120], [520, 120], [520, 380], [300, 380]]
    ctx = {"ai": synth.copy()}
    ops.run(synth, [{"op": "subject_mask", "polygon": poly, "sat_lo": 0},
                    {"op": "saturation_vs_reference", "relative": 0.25, "reason": "shell", "where": "subject"}], ctx)
    d = ctx["departures"][0]
    assert abs(d["result_chroma"] / d["ai_chroma"] - 1.25) < 0.03 and d["reason"] == "shell"


def test_saturation_vs_reference_needs_reason(synth):
    ctx = {"ai": synth.copy()}
    with pytest.raises(ValueError, match="reason"):
        ops.run(synth, [{"op": "subject_mask", "polygon": [[0, 0], [900, 0], [900, 675]], "sat_lo": 0},
                        {"op": "saturation_vs_reference", "relative": 0.25, "where": "subject"}], ctx)
