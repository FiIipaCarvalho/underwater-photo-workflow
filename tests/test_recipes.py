import json

import pytest

from uwphoto.ops.operations import DEFAULT_STEPS
from uwphoto.recipes import RecipeError, load_recipe

STEPS = [{"op": "clarity", "amount": 0.1}]


def write(tmp_path, data):
    p = tmp_path / "r.json"
    p.write_text(json.dumps(data))
    return p


def test_bare_list(tmp_path):
    assert load_recipe(write(tmp_path, STEPS))["steps"] == STEPS


def test_per_photo_recipe_keeps_meta(tmp_path):
    r = load_recipe(write(tmp_path, {"steps": STEPS, "notes": "n", "ai_tool": "x"}))
    assert r["steps"] == STEPS and r["meta"] == {"notes": "n", "ai_tool": "x"}


def test_combined_file(tmp_path):
    p = write(tmp_path, {"PB1": {"steps": STEPS, "notes": "n"}, "PB2": {"notes": "only notes"}})
    assert load_recipe(p, "PB1")["steps"] == STEPS
    r2 = load_recipe(p, "PB2")
    assert r2["steps"] == DEFAULT_STEPS and r2["provenance"].startswith("default")
    assert load_recipe(p, "PB3")["provenance"].startswith("default")


def test_combined_file_needs_id(tmp_path):
    with pytest.raises(RecipeError, match="--id"):
        load_recipe(write(tmp_path, {"PB1": {"steps": STEPS}}))


def test_steps_need_op(tmp_path):
    with pytest.raises(RecipeError, match='"op"'):
        load_recipe(write(tmp_path, [{"amount": 1}]))


def test_default_steps_not_shared(tmp_path):
    p = write(tmp_path, {})
    load_recipe(p, "X")["steps"][0]["sigma"] = 99
    assert DEFAULT_STEPS[0]["sigma"] == 1.5


def test_example_recipes_load():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    for f in ("templates/recipe.example.json", "examples/barracuda-recipe.json"):
        assert load_recipe(root / f)["steps"]
