"""The app's icon, drawn in code so there is no image file to keep in step.

A pulse running between two network nodes, in the dashboard's own colours: its accent blue, and the
green it uses for a device that is up. The shapes are few and thick so that they survive at 16x16.
"""

from pathlib import Path

from PIL import Image, ImageDraw

BLUE, GREEN, GREY = "#2563eb", "#6ce9a6", "#667085"  # --accent, --up (dark theme), --muted
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
_PULSE = ((0.18, 0.5), (0.36, 0.5), (0.44, 0.2), (0.56, 0.8), (0.64, 0.5), (0.82, 0.5))
_NODE_RADIUS, _LINE_WIDTH = 0.13, 0.09


def draw(size: int = 64, *, paused: bool = False) -> Image.Image:
    """The icon at one size: blue with the pulse when monitoring, grey with two bars when paused."""
    n = size * 8  # drawn large and shrunk, for smooth edges
    image = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    pen = ImageDraw.Draw(image)
    pen.rounded_rectangle((0, 0, n - 1, n - 1), radius=n // 5, fill=GREY if paused else BLUE)
    if paused:
        for left in (0.30, 0.56):
            pen.rounded_rectangle((n * left, n * 0.26, n * (left + 0.14), n * 0.74),
                                  radius=n // 40, fill="white")
    else:
        pen.line([(x * n, y * n) for x, y in _PULSE], fill="white", width=int(n * _LINE_WIDTH),
                 joint="curve")
        for x, y in (_PULSE[0], _PULSE[-1]):
            pen.ellipse([(c + d) * n for d in (-_NODE_RADIUS, _NODE_RADIUS) for c in (x, y)],
                        fill=GREEN)
    return image.resize((size, size), Image.Resampling.LANCZOS)


def save_ico(path: Path) -> None:
    """A Windows icon file. Each size is drawn on its own, not shrunk from the largest."""
    *smaller, largest = (draw(size) for size in ICO_SIZES)
    largest.save(path, sizes=[(size, size) for size in ICO_SIZES], append_images=smaller)
