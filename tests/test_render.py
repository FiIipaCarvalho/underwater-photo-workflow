import json

import numpy as np
import pytest
from PIL import Image

from uwphoto.cli import main
from uwphoto.render import sha256


def test_render_cli_writes_products_and_leaves_original(tmp_path, synth_jpg):
    before = sha256(synth_jpg)
    recipe = tmp_path / "r.json"
    recipe.write_text(json.dumps({"steps": [
        {"op": "subject_mask", "polygon": [[300, 100], [600, 100], [600, 500], [300, 500]], "sat_lo": 0},
        {"op": "backscatter"},
        {"op": "clarity", "where": "subject"},
        {"op": "match_color", "strength": 0.6}]}))
    ref = tmp_path / "ref.png"
    Image.open(synth_jpg).resize((290, 218)).save(ref)
    main(["render", str(synth_jpg), "--recipe", str(recipe), "--reference", str(ref),
          "--save-fit", str(tmp_path / "fits")])
    stem = tmp_path / "PX000001"
    for suffix in ("-photoshop_style.png", "-review.jpg", "-100pct.jpg", "-qc.json",
                   "-subject_mask.jpg", "-backscatter_mask.jpg", "-ref_diff.jpg"):
        assert (tmp_path / f"PX000001{suffix}").exists(), suffix
    assert (tmp_path / "fits" / "PX000001.npz").exists()
    qc = json.loads((tmp_path / "PX000001-qc.json").read_text())
    assert qc["source_unchanged"] and sha256(synth_jpg) == before
    assert qc["output_size"] == qc["source_size"] == [320, 240]
    assert qc["match_color_source"] == "ai_reference"
    assert set(qc["masks"]) == {"subject_mask", "backscatter_mask"}
    assert len(qc["luminance_percentiles_1_50_99"]) == 3


def ref_for(tmp_path, synth_jpg):
    ref = tmp_path / "PX000001-natural.png"
    Image.open(synth_jpg).resize((290, 218)).save(ref)
    return str(ref)


@pytest.mark.parametrize("steps", ["[]", '[{"op": "match_color"}]'])
def test_render_requires_ai_reference(tmp_path, synth_jpg, steps):
    recipe = tmp_path / "r.json"
    recipe.write_text(steps)
    with pytest.raises(SystemExit, match="no AI natural reference.*PX000001-natural.png"):
        main(["render", str(synth_jpg), "--recipe", str(recipe), "--output", str(tmp_path / "a.png")])
    assert not (tmp_path / "a.png").exists()


def test_missing_reference_file(tmp_path, synth_jpg):
    recipe = tmp_path / "r.json"
    recipe.write_text("[]")
    with pytest.raises(SystemExit, match="AI reference not found"):
        main(["render", str(synth_jpg), "--recipe", str(recipe), "--reference", str(tmp_path / "nope.png"),
              "--output", str(tmp_path / "a.png")])


def test_no_fits_dir_option(tmp_path, synth_jpg):
    with pytest.raises(SystemExit):
        main(["render", str(synth_jpg), "--recipe", "x.json", "--fits-dir", str(tmp_path)])


def test_preview_width(tmp_path, synth_jpg):
    recipe = tmp_path / "r.json"
    recipe.write_text("[]")
    main(["render", str(synth_jpg), "--recipe", str(recipe), "--reference", ref_for(tmp_path, synth_jpg), "--preview-width", "160",
          "--output", str(tmp_path / "p.png")])
    assert Image.open(tmp_path / "p.png").size == (160, 120)


def test_refuses_to_overwrite_original(tmp_path, synth_jpg):
    recipe = tmp_path / "r.json"
    recipe.write_text("[]")
    with pytest.raises(SystemExit, match="overwrite"):
        main(["render", str(synth_jpg), "--recipe", str(recipe), "--reference", ref_for(tmp_path, synth_jpg),
              "--output", str(synth_jpg)])


def test_unknown_op_exits_with_message(tmp_path, synth_jpg):
    recipe = tmp_path / "r.json"
    recipe.write_text('[{"op": "content_aware_fill"}]')
    with pytest.raises(SystemExit, match="unknown operation"):
        main(["render", str(synth_jpg), "--recipe", str(recipe), "--reference", ref_for(tmp_path, synth_jpg),
              "--output", str(tmp_path / "x.png")])


def test_grid(tmp_path, synth_jpg):
    main(["grid", str(synth_jpg)])
    assert Image.open(tmp_path / "PX000001-grid.jpg").width == 900


def test_measurements_stable():
    from uwphoto.render import measure
    a = np.zeros((10, 10, 3), np.uint8); a[0, :, :] = 255
    m = measure(Image.fromarray(a))
    assert m["clip_percent_rgb"] == [10.0, 10.0, 10.0]
    assert m["luminance_percentiles_1_50_99"][1] == 0.0


def test_reference_match_rewards_closeness(synth):
    from uwphoto.ops import operations as ops
    from uwphoto.render import reference_match
    ref = ops.run(synth, [{"op": "channel_mixer", "r_from_g": 0.3}, {"op": "s_curve", "strength": 0.2}], {})
    same, _ = reference_match(ref, ref)
    raw, _ = reference_match(synth, ref)
    assert same["delta_e_mean"] == 0 and same["contrast_ratio_edit_to_ref"] == 1
    assert raw["delta_e_mean"] > 1
    assert len(raw["worst_tiles_col_row_dE"]) == 3


def test_review_with_reference_fit_ops(tmp_path, synth_jpg):
    recipe = tmp_path / "r.json"
    recipe.write_text(json.dumps([{"op": "color_lookup"}, {"op": "area_match"}]))
    main(["render", str(synth_jpg), "--recipe", str(recipe), "--reference", ref_for(tmp_path, synth_jpg),
          "--output", str(tmp_path / "o.png")])
    qc = json.loads((tmp_path / "PX000001-qc.json").read_text())
    assert qc["reference_match_without_match_color"] is not None
