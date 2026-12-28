"""The documentation's checkable claims: links resolve, the README stays short, and the number of
tests it states is the number that exists."""

import re

import pytest

from helpers import REPO_ROOT

DOCS = [REPO_ROOT / "README.md", REPO_ROOT / "SECURITY.md",
        *sorted((REPO_ROOT / "docs").glob("*.md"))]


def _slug(heading: str) -> str:
    """GitHub's anchor for a heading."""
    text = re.sub(r"[`*]", "", heading.strip().lower())
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def _prose(path) -> str:
    return re.sub(r"```.*?```", "", path.read_text(encoding="utf-8"), flags=re.S)


@pytest.mark.parametrize("path", DOCS, ids=lambda p: p.name)
def test_every_relative_link_and_anchor_resolves(path):
    broken = []
    for target in re.findall(r"\]\(([^)\s]+)\)", _prose(path)):
        if target.startswith(("http://", "https://", "mailto:")):
            continue
        name, _, anchor = target.partition("#")
        linked = (path.parent / name).resolve() if name else path
        if not linked.exists():
            broken.append(target)
        elif anchor and anchor not in {_slug(h) for h in re.findall(
                r"^#+ (.+)$", _prose(linked), flags=re.M)}:
            broken.append(target)
    assert not broken


def test_the_learning_guide_covers_every_module():
    guide = (REPO_ROOT / "docs/LEARN.md").read_text(encoding="utf-8")
    source = REPO_ROOT / "src/netmonlt"
    modules = {p.relative_to(source).as_posix() for p in source.rglob("*.py")
               if p.name != "__init__.py"}
    assert not {m for m in modules if f"`{m}`" not in guide}
    assert re.findall(r"^\*\*(\d+)\. ", guide, flags=re.M) == [str(n) for n in range(1, 26)]


def test_the_readme_stays_short():
    assert len((REPO_ROOT / "README.md").read_text(encoding="utf-8").splitlines()) <= 175


def test_nothing_points_at_the_old_repository_name():
    files = [*DOCS, *(REPO_ROOT / ".github").rglob("*.yml"), REPO_ROOT / "pyproject.toml"]
    assert not [p.name for p in files if "ImLukeRT/Test-" in p.read_text(encoding="utf-8")]


def test_the_readme_states_the_real_number_of_tests(request):
    """Checked only on a full run: a filtered run collects fewer tests."""
    config = request.config
    if config.option.keyword or config.option.markexpr or config.args != ["tests"]:
        pytest.skip("only meaningful when the whole suite is collected")
    stated = re.search(r"^(\d+) automated tests", (REPO_ROOT / "README.md").read_text(
        encoding="utf-8"), flags=re.M)
    assert int(stated.group(1)) == len(request.session.items)
    summary = (REPO_ROOT / "docs/PULL_REQUEST.md").read_text(encoding="utf-8")
    assert f"- {stated.group(1)} automated tests" in summary
