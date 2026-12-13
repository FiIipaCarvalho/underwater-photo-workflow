"""Shared fixtures.

Private regression cases (real photos, never committed) are listed in a local JSON file:
$UWPHOTO_FIXTURES, or fixtures.local.json at the repository root. See
tests/fixtures.example.json. Tests that need them are skipped when the file or the
photos are absent, so the suite runs anywhere.
"""
import json
import os
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def private_config():
    p = Path(os.environ.get("UWPHOTO_FIXTURES", ROOT / "fixtures.local.json"))
    if not p.exists():
        return {}
    cfg = json.loads(p.read_text())
    expand = lambda v: os.path.expanduser(v) if isinstance(v, str) else v
    cfg["cases"] = [{k: expand(v) for k, v in c.items()} for c in cfg.get("cases", [])]
    if "legacy_scripts" in cfg:
        cfg["legacy_scripts"] = expand(cfg["legacy_scripts"])
    return cfg


def synthetic(w=320, h=240, seed=0):
    """A blue-green-cast 'underwater' frame with a warm subject and noise."""
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:h, 0:w] / max(w, h)
    a = np.stack([0.10 + 0.05 * x, 0.45 + 0.20 * y, 0.55 + 0.15 * (1 - y)], -1)
    yy, xx = np.mgrid[0:h, 0:w]
    blob = ((xx - w * 0.45) ** 2 + (yy - h * 0.5) ** 2) < (min(w, h) * 0.2) ** 2
    a[blob] = [0.45, 0.40, 0.30]
    a += rng.normal(0, 0.03, a.shape)
    specks = rng.random((h, w)) > 0.997
    a[specks] = 0.95
    return Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8))


@pytest.fixture
def synth():
    return synthetic()


@pytest.fixture
def synth_jpg(tmp_path):
    p = tmp_path / "PX000001.JPG"
    synthetic().save(p, quality=92)
    return p
