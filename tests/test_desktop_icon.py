"""The icon says "a pulse between two nodes", even at the size the taskbar uses."""

import re

import pytest

from helpers import REPO_ROOT

pytest.importorskip("PIL")

from PIL import Image, ImageColor  # noqa: E402

from netmonlt.desktop_icon import BLUE, GREEN, GREY, ICO_SIZES, draw, save_ico  # noqa: E402


def near(pixel, colour, tolerance=40):
    return pixel[3] == 255 and all(
        abs(a - b) <= tolerance for a, b in zip(pixel[:3], ImageColor.getrgb(colour), strict=True))


@pytest.mark.parametrize("size", ICO_SIZES)
def test_both_nodes_and_the_pulse_can_be_told_apart_at_every_size(size):
    icon = draw(size)

    def at(x, y):
        return icon.getpixel((int(x * size), int(y * size)))

    assert near(at(0.17, 0.5), GREEN) and near(at(0.82, 0.5), GREEN)
    whites = [(x, y) for x in range(size) for y in range(size)
              if near(icon.getpixel((x, y)), "white", 60)]
    rows = [y / size for _, y in whites]
    assert min(rows) < 0.35 and max(rows) > 0.6  # it goes up and down: a pulse, not a bar
    assert near(at(0.18, 0.2), BLUE) and near(at(0.82, 0.8), BLUE)  # clear space around them
    assert icon.getpixel((0, 0))[3] < 128  # rounded corners


def test_the_colours_are_the_dashboards():
    page = (REPO_ROOT / "src/netmonlt/templates/dashboard.html").read_text(encoding="utf-8")
    light, dark = page.split("prefers-color-scheme: dark", 1)
    assert re.search(rf"--accent:{BLUE}\b", light) and re.search(rf"--up:{GREEN}\b", dark)
    assert re.search(rf"--muted:{GREY}\b", light)


def test_paused_looks_different():
    assert near(draw(16, paused=True).getpixel((8, 2)), GREY)
    assert draw(16, paused=True).tobytes() != draw(16).tobytes()


def test_the_icon_file_holds_every_size_as_drawn(tmp_path):
    save_ico(tmp_path / "x.ico")
    with Image.open(tmp_path / "x.ico") as ico:
        assert ico.info["sizes"] == {(n, n) for n in ICO_SIZES}
        ico.size = (16, 16)
        assert ico.convert("RGBA").tobytes() == draw(16).tobytes()
