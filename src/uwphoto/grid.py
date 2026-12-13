"""900-pixel-wide coordinate grid used to draw subject_mask polygons."""
from pathlib import Path
from PIL import Image, ImageDraw


def make_grid(input_path, output=None):
    input_path = Path(input_path)
    im = Image.open(input_path).convert("RGB")
    im = im.resize((900, round(im.height * 900 / im.width)), Image.Resampling.LANCZOS)
    d = ImageDraw.Draw(im)
    for x in range(0, im.width, 50):
        d.line([(x, 0), (x, im.height)], fill=(255, 255, 0) if x % 100 == 0 else (120, 120, 0), width=1)
        if x % 100 == 0: d.text((x + 2, 2), str(x), fill="yellow")
    for y in range(0, im.height, 50):
        d.line([(0, y), (im.width, y)], fill=(255, 255, 0) if y % 100 == 0 else (120, 120, 0), width=1)
        if y % 100 == 0: d.text((2, y + 2), str(y), fill="yellow")
    out = Path(output) if output else input_path.with_name(input_path.stem + "-grid.jpg")
    im.save(out, quality=90)
    return out
