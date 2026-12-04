"""The tray menu names the running version (GitHub issue #137).

The reader of git's description is injected, so every case is decided here by
what the reader answers; nothing in this file runs git against a real checkout
except the one test that points it at an empty folder.
"""

from __future__ import annotations

import re
from pathlib import Path

from tersio import tray, version
from tersio.tray import VERSION_ITEM, Pause, Tray

ROOT = Path(__file__).resolve().parent.parent


def _menu_line(words: str | None):  # noqa: ANN202
    obj = Tray(pause=Pause(), stop=lambda: None, version=words)
    return [item for item in obj.menu() if item.id == VERSION_ITEM]


def test_a_reader_answering_a_tag_gives_the_tag() -> None:
    assert version.running_version(lambda: "v0.1.0") == "v0.1.0"


def test_a_description_past_a_tag_gives_the_tag_marked_changed() -> None:
    line = version.running_version(lambda: "v0.1.0-3-g0a1b2c3")
    assert line == f"v0.1.0 {version.CHANGED_MARKER}"


def test_a_reader_answering_nothing_gives_unversioned_never_a_blank() -> None:
    for nothing in (None, "", "  \n"):
        assert version.running_version(lambda n=nothing: n) == version.UNVERSIONED


def test_the_menu_carries_the_line_greyed_out() -> None:
    (item,) = _menu_line(version.running_version(lambda: "v0.1.0"))
    assert item.label == "Tersio v0.1.0"
    assert item.enabled is False


def test_a_tray_with_no_version_has_no_line() -> None:
    assert _menu_line(None) == []


def test_the_reader_is_called_once_however_often_the_menu_is_drawn() -> None:
    calls: list[int] = []

    def reader() -> str:
        calls.append(1)
        return "v0.1.0"

    obj = Tray(pause=Pause(), stop=lambda: None, version=version.running_version(reader))
    for _ in range(5):
        obj.menu()
    assert len(calls) == 1


def test_the_daemon_reads_the_version_once_and_nothing_else_does() -> None:
    source = (ROOT / "tersio/daemon.py").read_text()
    reads = re.findall(r"running_version\(|git_description\(", source)
    assert reads == ["running_version("]
    tray_source = (ROOT / "tersio/tray.py").read_text()
    assert "version.running_version(" not in tray_source
    assert "git_description" not in tray_source


def test_git_that_cannot_answer_is_none_not_an_error(tmp_path: Path) -> None:
    assert version.git_description(tmp_path) is None


def test_the_version_id_is_its_own_number() -> None:
    ids = [
        tray.PAUSE_ITEM,
        tray.QUIT_ITEM,
        tray.CLEANUP_ITEM,
        tray.MISSING_HOTKEYS_ITEM,
        tray.MIRROR_ITEM,
        VERSION_ITEM,
    ]
    assert len(set(ids)) == len(ids)
