"""The app's icon, drawn in code so there is no image file to keep in step."""

from PIL import Image, ImageDraw


def draw(size: int = 64, *, paused: bool = False) -> Image.Image:
    """A pulse line on a rounded square: blue when monitoring, grey when paused."""
    scale = 4  # drawn large and shrunk, for smooth edges
    n = size * scale
    image = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    pen = ImageDraw.Draw(image)
    pen.rounded_rectangle((0, 0, n - 1, n - 1), radius=n // 5,
                          fill="#667085" if paused else "#1d4ed8")
    if paused:
        for left in (0.30, 0.56):
            pen.rounded_rectangle((n * left, n * 0.26, n * (left + 0.14), n * 0.74),
                                  radius=n // 40, fill="white")
    else:
        points = [(0.12, 0.54), (0.32, 0.54), (0.42, 0.26), (0.56, 0.78), (0.66, 0.54),
                  (0.88, 0.54)]
        pen.line([(x * n, y * n) for x, y in points], fill="white", width=n // 13, joint="curve")
    return image.resize((size, size), Image.Resampling.LANCZOS)
