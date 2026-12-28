"""Rewriting the YAML file: validated, backed up, atomic, and never over someone's own edits."""

import os
import sys
from fnmatch import fnmatch
from pathlib import Path

import pytest
import yaml

from helpers import REPO_ROOT
from netmonlt import config_file
from netmonlt.config_file import (
    MAX_BACKUPS,
    NO_FILE,
    ChangedError,
    ConfigFile,
    ConfigFileError,
    HandEditedError,
)
from netmonlt.inventory import InventoryError, load_inventory

RAW = {"mode": "real", "poll_interval_s": 10,
       "devices": [{"name": "röuter", "address": "192.0.2.1", "authorized": True}]}
RAW["devices"][0]["name"] = "router"
HAND = "# my notes\nmode: real\ndevices:\n  - {name: nas, address: 192.0.2.9, authorized: true}\n"


@pytest.fixture
def config(tmp_path):
    return ConfigFile(tmp_path / "devices.yaml")


def test_a_saved_file_loads_like_any_other_and_is_recognised_as_untouched(config):
    inventory, old = config.save(RAW, revision=NO_FILE)
    assert old is None and [d.name for d in inventory.devices] == ["router"]
    assert load_inventory(config.path) == inventory
    found = config.read()
    assert found.raw == RAW and found.managed
    assert not config.backup_dir.exists()  # there was nothing to back up


def test_saving_again_needs_no_question_and_keeps_a_backup(config):
    config.save(RAW, revision=NO_FILE)
    first = config.path.read_bytes()
    config.save({**RAW, "poll_interval_s": 20}, revision=config.read().revision)
    assert load_inventory(config.path).poll_interval_s == 20
    assert [p.read_bytes() for p in config.backup_dir.iterdir()] == [first]


@pytest.mark.parametrize("edit", [
    lambda data: data + b"# a comment at the end\n",
    lambda data: data.replace(b"poll_interval_s: 10", b"poll_interval_s: 30"),
    lambda data: data.replace(b"\n", b"\r\n"),  # an editor changed the line endings
    lambda data: HAND.encode(),
], ids=["comment", "value", "line-endings", "own-file"])
def test_a_hand_edited_file_is_only_replaced_when_agreed(config, edit):
    config.save(RAW, revision=NO_FILE)
    config.path.write_bytes(edit(config.path.read_bytes()))
    edited, revision = config.path.read_bytes(), config.read().revision
    assert not config.read().managed
    with pytest.raises(HandEditedError, match="comments and layout are lost"):
        config.save(RAW, revision=revision)
    assert config.path.read_bytes() == edited  # untouched, and no backup clutter
    assert not config.backup_dir.exists()
    config.save(RAW, revision=revision, replace_hand_edited=True)
    assert config.read().managed
    assert edited in [p.read_bytes() for p in config.backup_dir.iterdir()]


def test_a_forged_marker_does_not_make_a_file_look_untouched(config):
    config.path.write_text("# netmonlt-check: " + "0" * 64 + "\n" + HAND, encoding="utf-8")
    assert not config.read().managed


def test_a_file_that_changed_since_the_page_was_opened_is_not_overwritten(config):
    config.save(RAW, revision=NO_FILE)
    opened = config.read().revision
    config.save({**RAW, "poll_interval_s": 20}, revision=opened)  # another tab saves first
    with pytest.raises(ChangedError, match="Reload the page"):
        config.save(RAW, revision=opened)
    with pytest.raises(ChangedError):
        config.save(RAW, revision=NO_FILE)  # "there was no file" is out of date too
    assert load_inventory(config.path).poll_interval_s == 20


def test_an_invalid_inventory_is_never_written(config):
    config.save(RAW, revision=NO_FILE)
    before = config.path.read_bytes()
    with pytest.raises(InventoryError):
        config.save({**RAW, "devices": []}, revision=config.read().revision)
    assert config.path.read_bytes() == before


def test_a_failed_write_leaves_the_old_file_whole_and_no_debris(config, monkeypatch):
    config.save(RAW, revision=NO_FILE)
    before, revision = config.path.read_bytes(), config.read().revision

    def full_disk(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("netmonlt.config_file.os.replace", full_disk)
    with pytest.raises(ConfigFileError, match="No space left.*Nothing was changed"):
        config.save({**RAW, "poll_interval_s": 20}, revision=revision)
    assert config.path.read_bytes() == before
    assert sorted(p.name for p in config.path.parent.iterdir()) == ["backups", "devices.yaml"]


def test_undo_restores_the_previous_bytes_or_removes_a_new_file(config):
    _, old = config.save(RAW, revision=NO_FILE)
    config.undo(old)
    assert not config.path.exists()
    config.path.write_text(HAND, encoding="utf-8")
    _, old = config.save(RAW, revision=config.read().revision, replace_hand_edited=True)
    config.undo(old)
    assert config.path.read_text(encoding="utf-8") == HAND


def test_only_a_bounded_number_of_its_own_backups_are_kept(config):
    config.save(RAW, revision=NO_FILE)
    config.backup_dir.mkdir()
    mine = config.backup_dir / "devices.keep-me.yaml"
    mine.write_text("precious", encoding="utf-8")
    for n in range(MAX_BACKUPS + 5):
        config.save({**RAW, "poll_interval_s": 11 + n}, revision=config.read().revision)
    kept = [p for p in config.backup_dir.iterdir() if p != mine]
    assert len(kept) == MAX_BACKUPS and mine.read_text(encoding="utf-8") == "precious"
    intervals = {yaml.safe_load(p.read_bytes())["poll_interval_s"] for p in kept}
    assert max(intervals) == 11 + MAX_BACKUPS + 3  # the newest are the ones kept


@pytest.mark.skipif(sys.platform == "win32", reason="symbolic links and modes are POSIX here")
def test_a_symbolic_link_is_followed_and_permissions_are_kept(tmp_path):
    real = tmp_path / "real.yaml"
    real.write_text(HAND, encoding="utf-8")
    os.chmod(real, 0o640)
    link = tmp_path / "link.yaml"
    link.symlink_to(real)
    config = ConfigFile(link)
    config.save(RAW, revision=config.read().revision, replace_hand_edited=True)
    assert link.is_symlink() and load_inventory(real).devices[0].name == "router"
    assert real.stat().st_mode & 0o777 == 0o640


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes")
def test_a_new_file_is_readable_only_by_its_owner(config):
    config.save(RAW, revision=NO_FILE)
    assert config.path.stat().st_mode & 0o077 == 0


def test_unreadable_and_oversized_files_are_explained(config, monkeypatch):
    config.path.write_bytes(b"#" * (1024 * 1024 + 1))
    with pytest.raises(ConfigFileError, match="too large"):
        config.read()
    config.path.write_text("- a list\n", encoding="utf-8")
    with pytest.raises(InventoryError, match="must be a YAML mapping"):
        config.read()


def test_a_half_written_file_would_not_be_added_to_git(tmp_path, monkeypatch):
    """Before it replaces the old one, a new file has a temporary name. It holds private addresses,
    so if the power went at that moment, git must ignore what is left."""
    made = []
    monkeypatch.setattr(config_file.os, "replace", lambda a, b: made.append(Path(a).name))
    config_file.ConfigFile(tmp_path / "devices.real.yaml").save(
        {"mode": "real", "devices": [
            {"name": "nas", "address": "192.0.2.9", "type": "nas", "authorized": True}]},
        revision="none")
    ignored = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").split("\n")
    assert made and all(any(fnmatch(name, rule) for rule in ignored) for name in made)
