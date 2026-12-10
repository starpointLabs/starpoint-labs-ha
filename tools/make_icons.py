"""Make the integration's brand images from the two Starpoint Labs drawings (SVG, black on transparent).

    .venv\\Scripts\\python -m uv pip install --python .venv\\Scripts\\python.exe resvg-py
    .venv\\Scripts\\python tools\\make_icons.py --square <square mark .svg> --logo <wide logo .svg>

Writes into custom_components/starpoint_labs/brand/, where Home Assistant 2026.3 and later, and the Marketplace,
look for a custom integration's images (Home Assistant's brand rules: PNG, transparent, trimmed):

- icon.png 256 x 256 and icon@2x.png 512 x 512: the square mark, filling the square, in black;
- logo.png and logo@2x.png: the wide logo trimmed to what it draws, in its own proportions, its shortest side
  (the height) 256 and 512;
- dark_icon*.png and dark_logo*.png: the same in white, for the dark theme.

The drawings are not in this repository; only the images made from them are.
Needs resvg-py (renders the SVG) and Pillow (Home Assistant's test requirements bring it).
"""

from __future__ import annotations

import argparse
import io
import re
import sys
from pathlib import Path

import resvg_py
from PIL import Image

OUT = Path(__file__).parents[1] / "custom_components" / "starpoint_labs" / "brand"
SCALES = {"": 1, "@2x": 2}
ICON_SIDE = 256  # icon.png; icon@2x.png twice that
LOGO_HEIGHT = 256  # logo.png's shortest side (Home Assistant: 128 to 256); logo@2x.png twice that
COLOURS = {"": (0, 0, 0), "dark_": (255, 255, 255)}
LARGE = 4096  # rendered this large once, then scaled down: clean edges at every size


def _plain_size(text: str) -> str:
    """The root element's width and height as the viewBox's numbers: the renderer takes no "in" or "mm"."""
    root = re.search(r"<svg\b[^>]*>", text)
    view = re.search(r'viewBox="\s*[-\d.]+[\s,]+[-\d.]+[\s,]+([\d.]+)[\s,]+([\d.]+)\s*"', root.group(0) if root else "")
    if root is None or view is None:
        return text
    tag = re.sub(r'\s(width|height)="[^"]*"', "", root.group(0))
    tag = tag.replace("<svg", f'<svg width="{view.group(1)}" height="{view.group(2)}"', 1)
    return text[: root.start()] + tag + text[root.end() :]


def render(svg: Path) -> Image.Image:
    """The drawing, large, trimmed to what it draws."""
    text = _plain_size(svg.read_text(encoding="utf-8"))
    png = bytes(resvg_py.svg_to_bytes(svg_string=text, width=LARGE))
    img = Image.open(io.BytesIO(png)).convert("RGBA")
    box = img.getchannel("A").getbbox()
    return img.crop(box) if box else img


def recolour(img: Image.Image, rgb: tuple[int, int, int]) -> Image.Image:
    """Every pixel this colour, keeping its coverage (alpha)."""
    out = Image.new("RGBA", img.size, (*rgb, 0))
    out.putalpha(img.getchannel("A"))
    return out


def scaled(img: Image.Image, width: int, height: int) -> Image.Image:
    return img.resize((width, height), Image.LANCZOS)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--square", type=Path, required=True, help="the square mark, an SVG")
    ap.add_argument("--logo", type=Path, required=True, help="the wide logo, an SVG")
    args = ap.parse_args()
    mark, logo = render(args.square), render(args.logo)
    OUT.mkdir(parents=True, exist_ok=True)
    made = []
    for prefix, rgb in COLOURS.items():
        for suffix, k in SCALES.items():
            side = ICON_SIDE * k
            made.append((OUT / f"{prefix}icon{suffix}.png", scaled(recolour(mark, rgb), side, side)))
            h = LOGO_HEIGHT * k
            w = round(logo.width * h / logo.height)
            made.append((OUT / f"{prefix}logo{suffix}.png", scaled(recolour(logo, rgb), w, h)))
    for path, img in made:
        img.save(path, optimize=True)
        print(f"{path.relative_to(OUT.parents[2]).as_posix()}  {img.width} x {img.height}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
