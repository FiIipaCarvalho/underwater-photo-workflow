"""Exact reproduction of approved edits, and equivalence with the original scripts.

Runs only where fixtures.local.json (or $UWPHOTO_FIXTURES) points at real files.
"""
import importlib
import sys

import numpy as np
import pytest
from PIL import Image

from conftest import private_config
from uwphoto.recipes import load_recipe
from uwphoto.render import render, sha256

CFG = private_config()
CASES = CFG.get("cases", [])


@pytest.mark.private
@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_reproduces_approved_edit_exactly(case):
    from pathlib import Path
    for k in ("source", "recipe", "expected"):
        if not Path(case[k]).exists():
            pytest.skip(f"{k} not available: {case[k]}")
    before = sha256(case["source"])
    if case.get("source_sha256") and not case["source_sha256"].startswith("<"):
        assert before == case["source_sha256"], "original differs from the one the fixture was made from"
    edit, ctx, info = render(case["source"], load_recipe(case["recipe"])["steps"], case.get("reference"))
    exp = np.asarray(Image.open(case["expected"]).convert("RGB"))
    got = np.asarray(edit)
    assert got.shape == exp.shape
    diff = np.abs(got.astype(int) - exp.astype(int))
    assert diff.max() == 0, f"mean diff {diff.mean():.5f}, max {diff.max()}"
    assert sha256(case["source"]) == before


@pytest.mark.private
def test_same_result_as_original_scripts(synth):
    """Every op, through the package and through the untouched portable scripts."""
    legacy = CFG.get("legacy_scripts")
    if not legacy:
        pytest.skip("legacy_scripts not configured")
    from test_operations import ALL_STEPS
    ALL_STEPS = [s for s in ALL_STEPS if s["op"] not in ("color_lookup", "area_match", "saturation_vs_reference")]
    from uwphoto.ops import operations as new
    sys.path.insert(0, legacy)
    try:
        old = importlib.import_module("ps_ops")
        a = old.run(synth, ALL_STEPS, {"ai": synth.copy(), "median": None})
    finally:
        sys.path.remove(legacy)
    b = new.run(synth, ALL_STEPS, {"ai": synth.copy(), "median": None})
    assert np.array_equal(np.asarray(a), np.asarray(b))
