"""Make the integration's brand images from the Starpoint Labs logo (an SVG, dark on transparent).

    .venv\\Scripts\\python -m uv pip install --python .venv\\Scripts\\python.exe resvg-py
    .venv\\Scripts\\python tools\\make_icons.py <path to the logo .svg>

Writes into custom_components/starpoint_labs/brand/ (where Home Assistant 2026.3 and later, and the
Marketplace, look for a custom integration's images):

- icon.png 256 x 256 and icon@2x.png 512 x 512: the logo, which is wide, centred on a transparent square with
  a margin, in its own colour (black);
- dark_icon.png and dark_icon@2x.png: the same in white, for the dark theme.

Stand-ins until a proper icon is drawn. The logo itself is not in this repository; only the images are.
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
SIZES = {"": 256, "@2x": 512}
MARGIN = 0.06  # of the side, on the left and right; the logo is wide, so top and bottom have more


def _plain_size(text: str) -> str:
    """The root element's width and height as the viewBox's numbers: the renderer takes no "in" or "mm"."""
    root = re.search(r"<svg\b[^>]*>", text)
    view = re.search(r'viewBox="\s*[-\d.]+[\s,]+[-\d.]+[\s,]+([\d.]+)[\s,]+([\d.]+)\s*"', root.group(0) if root else "")
    if root is None or view is None:
        return text
    tag = re.sub(r'\s(width|height)="[^"]*"', "", root.group(0))
    tag = tag.replace("<svg", f'<svg width="{view.group(1)}" height="{view.group(2)}"', 1)
    return text[: root.start()] + tag + text[root.end() :]


def render(svg: Path, width: int) -> Image.Image:
    """The logo at this width, cropped to what it draws."""
    text = _plain_size(svg.read_text(encoding="utf-8"))
    png = bytes(resvg_py.svg_to_bytes(svg_string=text, width=width))
    img = Image.open(io.BytesIO(png)).convert("RGBA")
    box = img.getbbox()
    return img.crop(box) if box else img


def recolour(img: Image.Image, rgb: tuple[int, int, int]) -> Image.Image:
    """Every pixel this colour, keeping its coverage (alpha)."""
    out = Image.new("RGBA", img.size, (*rgb, 0))
    out.putalpha(img.getchannel("A"))
    return out


def square(logo: Image.Image, side: int) -> Image.Image:
    inner = round(side * (1 - 2 * MARGIN))
    scale = inner / max(logo.size)
    fitted = logo.resize((max(1, round(logo.width * scale)), max(1, round(logo.height * scale))), Image.LANCZOS)
    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    canvas.alpha_composite(fitted, ((side - fitted.width) // 2, (side - fitted.height) // 2))
    return canvas


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("svg", type=Path, help="the logo, an SVG")
    args = ap.parse_args()
    big = render(args.svg, 4096)  # rendered large once, then scaled down: clean edges at every size
    colours = {"": None, "dark_": (255, 255, 255)}
    OUT.mkdir(parents=True, exist_ok=True)
    for prefix, rgb in colours.items():
        logo = big if rgb is None else recolour(big, rgb)
        for suffix, side in SIZES.items():
            path = OUT / f"{prefix}icon{suffix}.png"
            square(logo, side).save(path, optimize=True)
            print(f"{path.relative_to(OUT.parents[2])}  {side} x {side}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
