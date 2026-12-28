# underwater-photo-workflow (`uwphoto`)

Reproducible, non-generative colour correction of underwater photographs, guided by an AI reference.

Underwater photos lose red light with depth and distance. An image-generation model can produce a convincing "natural" version, but it redraws content: anatomy, markings, particles, background. This toolbox keeps the AI image as a **colour and tone target only**, and rebuilds the photo from the untouched original with conventional, Photoshop-equivalent adjustments recorded as a JSON recipe.

Two products are always kept separate:

- **AI natural reference** (`<id>-natural.png`): generative; may redraw content. Never a pixel source, never evidence for identification.
- **Edit** (`<id>-photoshop_style.png`): built only from the original. No generated, painted, cloned or copied pixels.

## Workflow

1. **Create the AI reference** from the original with any image-editing model, using `prompts/natural-reference.txt`. Reject and retry if it changes anatomy, structures or framing. Record the model and prompt. Every photo gets one before editing; `uwphoto render` refuses to run without it.
2. **Write a recipe**: copy `templates/recipe.example.json` and tune its ordered `steps` (`docs/recipe-guide.md`, `uwphoto ops`).
3. **Render and review**: iterate at preview size, then render full size. Each render writes review sheets and a QC file that measures how close the edit is to the reference.
4. **Look at it**: full frame and 100%. Automated scores propose; a person decides.

The aim is to approximate the reference in colour, tone and contrast, never its detail. `match_color`, `color_lookup` (3D LUT) and `area_match` fit the edit toward the reference without copying its pixels. Deliberate departures (e.g. a subject more saturated than the reference) are allowed but recorded with a reason.

## Install

Python 3.10+.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

## Use

```bash
uwphoto ops                                   # list steps and parameters
uwphoto grid photo.JPG                        # 900-px grid for drawing mask polygons
uwphoto render photo.JPG --recipe photo-photoshop_style.json \
    --reference photo-natural.png --preview-width 1200 --output preview.png
uwphoto render photo.JPG --recipe photo-photoshop_style.json --reference photo-natural.png
uwphoto render IMG_0001.JPG --recipe recipes.json --id IMG_0001 \
    --reference IMG_0001-natural.png          # combined recipe file keyed by photo id
```

Each render writes beside the output:

| File | Contents |
|---|---|
| `-review.jpg` | original, edit without the reference-fitted steps, edit, reference |
| `-ref_diff.jpg` | where the edit still differs from the reference |
| `-100pct.jpg` | 100% crop (`--subject-box x1,y1,x2,y2` to choose it) |
| `-mask_assessment.jpg` | area, if any, where separate processing would get closer to the reference |
| mask previews | when masks are used |
| `-qc.json` | source checksum before/after, sizes, clipping, luminance percentiles, distance to the reference, recorded departures, mask assessment, steps |

`--save-fit DIR` keeps the photo's Match Color fit for later analysis.

## Review page

```bash
uwphoto review --project project.json          # then open http://127.0.0.1:8766
```

A page on this computer only, for every photo that has an edit or a candidate:

- a grid with action buttons (default: Closer to AI, Sharper, Rotate, Remove) and a note per photo;
- click a photo to compare the original, the AI reference and the current edit;
- when candidates exist, choose one or keep the current edit; their QC numbers are shown.

Every click saves to the picks file: `{"<id>": {"actions": [...], "note": "...", "candidate": "<file>" | "rejected"}}`. Originals, references, edits and candidates are only read; display copies are cached in `<review>/_review_cache/`.

The project file says where a trip's files are: copy `templates/project.example.json` and keep it with your own setup, not in this repository. `--picks FILE` uses another picks file, for example a copy for testing.

## Your own setup

This repository is generic. Keep your own photo folders, project settings, approved fixtures and any publishing to a website **outside it**: in your own workspace or a private repository that installs this package and calls `uwphoto`. Nothing here assumes a folder layout or a website.

## Tests

```bash
pytest
```

Exact-reproduction tests on real photos run only when `fixtures.local.json` (git-ignored; see `tests/fixtures.example.json`) points at local files of your own; otherwise they are skipped.

## Privacy

`.gitignore` excludes images, AI references, outputs, Match Color fits, dive logs, GPS/track files, local configuration and credentials. Originals are only read; every render records their checksum before and after.

## Licence

MIT, see `LICENSE`.
