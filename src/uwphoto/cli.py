"""Command line: uwphoto render | grid | review | ops."""
import argparse
import json
import sys
from pathlib import Path

from .recipes import RecipeError, load_recipe


def _render(a):
    from .render import MissingReference, render_to_files
    try:
        recipe = load_recipe(a.recipe, a.id)
    except RecipeError as e:
        sys.exit(f"recipe error: {e}")
    stem = a.id or a.input.stem
    output = a.output or a.input.with_name(stem + "-photoshop_style.png")
    if output.resolve() == a.input.resolve():
        sys.exit("refusing to overwrite the original")
    fit_out = (a.save_fit / f"{stem}.npz") if a.save_fit else None
    box = [int(x) for x in a.subject_box.split(",")] if a.subject_box else None
    try:
        qc = render_to_files(a.input, recipe, output, a.reference, a.preview_width, box, stem, fit_out)
    except MissingReference as e:
        sys.exit(f"stopped: {e}")
    except ValueError as e:
        sys.exit(f"error: {e}")
    print(json.dumps({k: v for k, v in qc.items() if k != "steps"}, indent=2))


def _grid(a):
    from .grid import make_grid
    print(make_grid(a.input, a.output))


def _review(a):
    from .review import serve
    serve(a.project, a.port, a.picks)


def _ops(a):
    import inspect
    from .ops.operations import OPS
    for name, f in OPS.items():
        print(f"{name}{inspect.signature(f)}".replace("(img, ctx, ", "(").replace("(img, ctx)", "()"))


def main(argv=None):
    p = argparse.ArgumentParser(prog="uwphoto", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("render", help="render a recipe from the untouched original")
    r.add_argument("input", type=Path, help="original photo (read only)")
    r.add_argument("--recipe", type=Path, required=True, help="per-photo recipe, step list, or combined file")
    r.add_argument("--id", help="photo id (needed for a combined recipe file; also names outputs)")
    r.add_argument("--reference", type=Path,
                   help="AI natural reference (<id>-natural.png), required: create it first; colour/tone target only")
    r.add_argument("--save-fit", type=Path, metavar="DIR", help="save this photo's Match Color fit as DIR/<id>.npz")
    r.add_argument("--output", type=Path)
    r.add_argument("--preview-width", type=int)
    r.add_argument("--subject-box", help="x1,y1,x2,y2 in original pixels, for the 100%% crop")
    r.set_defaults(func=_render)

    g = sub.add_parser("grid", help="900-px coordinate grid for drawing mask polygons")
    g.add_argument("input", type=Path)
    g.add_argument("--output", type=Path)
    g.set_defaults(func=_grid)

    v = sub.add_parser("review", help="review page: compare edits, mark changes, choose candidates")
    v.add_argument("--project", type=Path, required=True, help="project file (templates/project.example.json)")
    v.add_argument("--port", type=int, default=8766)
    v.add_argument("--picks", type=Path, help="picks file to use instead of the project's")
    v.set_defaults(func=_review)

    o = sub.add_parser("ops", help="list operations and their parameters")
    o.set_defaults(func=_ops)

    a = p.parse_args(argv)
    a.func(a)


if __name__ == "__main__":
    main()
