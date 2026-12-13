"""Load an ordered list of correction steps from any of the recipe formats in use.

Accepted formats:
  1. a bare list of steps: [{"op": ...}, ...]
  2. a per-photo recipe: {"steps": [...], "notes": ..., ...}
  3. a combined file keyed by photo id:
     {"IMG_0001": {"steps": [...]}, ...}; needs photo_id. A photo with no entry, or an
     entry without "steps", uses DEFAULT_STEPS.
"""
import copy
import json
from pathlib import Path

from .ops.operations import DEFAULT_STEPS


class RecipeError(ValueError):
    pass


def load_recipe(path, photo_id=None):
    """Return {"steps": [...], "provenance": str, "meta": dict}."""
    path = Path(path)
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as e:
        raise RecipeError(f"{path}: not valid JSON ({e})") from None
    if isinstance(data, list):
        return _checked({"steps": data, "provenance": "recipe file", "meta": {}}, path)
    if not isinstance(data, dict):
        raise RecipeError(f"{path}: expected a list of steps or an object")
    if "steps" in data:
        meta = {k: v for k, v in data.items() if k != "steps"}
        return _checked({"steps": data["steps"], "provenance": "recipe file", "meta": meta}, path)
    # legacy combined file keyed by photo id
    if photo_id is None:
        raise RecipeError(f"{path}: looks like a combined recipe file; pass the photo id (--id)")
    entry = data.get(photo_id)
    if not entry or "steps" not in entry:
        meta = {k: v for k, v in (entry or {}).items()}
        return {"steps": copy.deepcopy(DEFAULT_STEPS), "provenance": "default (no entry in combined file)", "meta": meta}
    meta = {k: v for k, v in entry.items() if k != "steps"}
    return _checked({"steps": entry["steps"], "provenance": f"combined file entry {photo_id}", "meta": meta}, path)


def _checked(r, path):
    if not isinstance(r["steps"], list) or not all(isinstance(s, dict) and "op" in s for s in r["steps"]):
        raise RecipeError(f"{path}: every step must be an object with an \"op\" key")
    return r
