"""Switching the active profile from the tray menu (issue #353).

The menu lists the profiles in ``config.json``, marks the active one, and a
click on another writes ``active_profile``.  The file is read as the menu opens.

Every settings file here is written into ``tmp_path``.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from pathlib import Path

import pytest

import test_tray_in_the_daemon
from test_daemon import CLEANED_KEY
from test_profile_reread import _dictate, _dictating
from test_tray_in_the_daemon import _run_until_the_icon_is_up
from tersio import config, daemon, tray, tray_sni
from tersio.config import Config
from tersio.shortcuts import Gesture
from tersio.tray import Pause, Tray

TERSE = {"name": "Terse", "polish": 3}
CHATTY = {"name": "Chatty", "polish": 0}
FORMAL = {"name": "Formal", "written_language": 3}
STANDARD = {"name": "Standard"}


def _write(path: Path, *profiles: dict, active: object, **other: object) -> None:
    path.write_text(
        json.dumps({"profiles": list(profiles), "active_profile": active, **other}),
        encoding="utf-8",
    )


@pytest.fixture
def settings(tmp_path: Path) -> Path:
    path = tmp_path / "config.json"
    _write(path, STANDARD, TERSE, CHATTY, active="Terse")
    return path


class CountingIcon:
    def __init__(self) -> None:
        self.refreshes = 0

    async def refresh(self) -> None:
        self.refreshes += 1


def _tray(path: Path, pause: Pause | None = None) -> Tray:
    return Tray(
        pause=pause or Pause(), stop=lambda: None, profiles=tray.ProfileList(path)
    )


def _entries(obj: Tray) -> "dict[str, int]":
    """The profile entries on the menu now: label to number, in order."""
    return {
        item.label: item.id
        for item in obj.menu()
        if item.label.startswith("Profile: ")
    }


def _open(obj: Tray) -> "dict[str, int]":
    asyncio.run(obj.menu_opening())
    return _entries(obj)


def _active_in(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))["active_profile"]


# ---------------------------------------------------------------------------
# The list
# ---------------------------------------------------------------------------


def test_the_menu_lists_every_profile_and_marks_the_active_one(settings: Path) -> None:
    entries = _open(_tray(settings))

    assert list(entries) == [
        "Profile: Standard",
        "Profile: Terse (active)",
        "Profile: Chatty",
    ]


def test_the_list_sits_between_the_window_entry_and_the_version(
    settings: Path,
) -> None:
    obj = Tray(
        pause=Pause(),
        stop=lambda: None,
        open_profiles=lambda: None,
        profiles=tray.ProfileList(settings),
        version="1.2",
    )
    asyncio.run(obj.menu_opening())

    items = obj.menu()
    assert [item.label for item in items] == [
        "Pause",
        "Profiles…",
        "Profile: Standard",
        "Profile: Terse (active)",
        "Profile: Chatty",
        "Tersio 1.2",
        "Quit",
    ]
    assert all(item.enabled for item in items if item.label.startswith("Profile: "))


def test_nothing_is_listed_before_the_menu_has_opened(settings: Path) -> None:
    """Never painted from start-up: building the tray reads nothing, so the
    first opening shows the file as it is then."""
    obj = _tray(settings)
    assert _entries(obj) == {}

    _write(settings, STANDARD, FORMAL, active="Formal")

    assert list(_open(obj)) == ["Profile: Standard", "Profile: Formal (active)"]


def test_a_profile_added_after_start_up_is_in_the_next_menu(settings: Path) -> None:
    obj = _tray(settings)
    assert "Profile: Formal" not in _open(obj)

    _write(settings, STANDARD, TERSE, CHATTY, FORMAL, active="Terse")

    assert "Profile: Formal" in _open(obj)


def test_a_change_is_announced_to_the_panel_and_no_change_is_not(
    settings: Path,
) -> None:
    obj = _tray(settings)
    icon = CountingIcon()
    obj.attach(icon)

    assert asyncio.run(obj.menu_opening()) is True
    assert asyncio.run(obj.menu_opening()) is False
    assert icon.refreshes == 1

    _write(settings, STANDARD, TERSE, CHATTY, active="Chatty")

    assert asyncio.run(obj.menu_opening()) is True
    assert icon.refreshes == 2


def test_the_file_is_read_off_the_event_loop(
    settings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    threads: list = []

    def reading(path: Path):  # noqa: ANN202
        threads.append(threading.current_thread())
        return (("Standard",), "Standard")

    monkeypatch.setattr(tray, "read_profile_names", reading)

    _open(_tray(settings))

    assert len(threads) == 1 and threads[0] is not threading.main_thread()


def test_a_reading_that_comes_back_late_does_not_replace_a_newer_one(
    settings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    release = threading.Event()
    calls: list = []

    def reading(path: Path):  # noqa: ANN202
        calls.append(path)
        if len(calls) == 1:
            assert release.wait(5)
            return (("Old",), "Old")
        return (("New",), "New")

    monkeypatch.setattr(tray, "read_profile_names", reading)
    listed = tray.ProfileList(settings)

    async def two_openings() -> None:
        first = asyncio.ensure_future(listed.reread())
        while not calls:
            await asyncio.sleep(0.001)
        await listed.reread()
        release.set()
        await first

    asyncio.run(two_openings())

    assert [item.label for item in listed.items()] == ["Profile: New (active)"]


def test_a_name_written_twice_is_listed_once(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    _write(path, TERSE, CHATTY, TERSE, active="Terse")

    items = _tray(path)
    asyncio.run(items.menu_opening())

    labels = [i.label for i in items.menu() if i.label.startswith("Profile: ")]
    assert labels == ["Profile: Terse (active)", "Profile: Chatty"]


def test_an_unknown_active_profile_shows_what_the_next_dictation_would_use(
    tmp_path: Path,
) -> None:
    path = tmp_path / "config.json"
    _write(path, TERSE, active="Gone")
    obj = _tray(path)

    assert list(_open(obj)) == ["Profile: Standard (active)", "Profile: Terse"]


@pytest.mark.parametrize(
    "content",
    [
        None,
        b'{"profiles": [',
        b"[1]",
        b"\xff\xfe",
        # A list for the active name used to be a case here ("list-active");
        # since #393 the tray lists the profiles with Standard active
        # (tests/test_active_profile_not_a_name.py).  A list for a profile's
        # name was another ("list-name"); since #422 the tray skips that entry
        # as start-up does
        # (test_a_list_or_an_object_for_a_profile_name_lists_the_profiles_that_remain
        # below, and tests/test_list_named_profile_every_road.py).
    ],
    ids=["missing", "half-written", "a-list", "not-utf-8"],
)
def test_a_file_that_cannot_be_read_lists_nothing_says_so_and_is_left_alone(
    settings: Path, content: bytes | None, caplog: pytest.LogCaptureFixture
) -> None:
    obj = _tray(settings)
    assert _open(obj), "listed while the file reads"
    if content is None:
        settings.unlink()
    else:
        settings.write_bytes(content)
    before = sorted(settings.parent.iterdir())

    assert _open(obj) == {}

    assert "the tray menu cannot list the profiles" in caplog.text
    assert sorted(settings.parent.iterdir()) == before
    if content is not None:
        assert settings.read_bytes() == content


@pytest.mark.parametrize("not_a_name", [[], {}], ids=["a-list", "an-object"])
def test_a_list_or_an_object_for_a_profile_name_lists_the_profiles_that_remain(
    settings: Path, not_a_name: object, caplog: pytest.LogCaptureFixture
) -> None:
    """Issue #422: ``list-name`` was a refusal case of the test above.  The
    entry is skipped as start-up skips it; with no profile left, Standard is
    listed, and the file is not touched."""
    settings.write_bytes(json.dumps({"profiles": [{"name": not_a_name}]}).encode())
    obj = _tray(settings)
    before = settings.read_bytes()

    with caplog.at_level(logging.WARNING):
        listed = list(_open(obj))

    assert listed == ["Profile: Standard (active)"]
    assert "the tray menu cannot list the profiles" not in caplog.text
    assert settings.read_bytes() == before


@pytest.mark.parametrize(
    "active", [["Terse"], {"x": 1}], ids=["list-active", "object-active"]
)
def test_a_list_or_an_object_for_the_active_name_lists_the_profiles_with_standard_active(
    settings: Path, active: object, caplog: pytest.LogCaptureFixture
) -> None:
    """Issue #393: ``list-active`` was a refusal case of the test above."""
    _write(settings, TERSE, CHATTY, active=active)
    obj = _tray(settings)
    before = settings.read_bytes()

    with caplog.at_level(logging.WARNING):
        listed = list(_open(obj))

    assert listed == [
        "Profile: Standard (active)",
        "Profile: Terse",
        "Profile: Chatty",
    ]
    assert "the tray menu cannot list the profiles" not in caplog.text
    assert settings.read_bytes() == before


# ---------------------------------------------------------------------------
# The click
# ---------------------------------------------------------------------------


def test_a_click_on_another_profile_writes_it_and_moves_the_mark(
    settings: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    obj = _tray(settings)
    chatty = _open(obj)["Profile: Chatty"]

    asyncio.run(obj.clicked(chatty))

    assert _active_in(settings) == "Chatty"
    assert list(_entries(obj)) == [
        "Profile: Standard",
        "Profile: Terse",
        "Profile: Chatty (active)",
    ]
    assert "the active profile is now 'Chatty'" in caplog.text


def test_a_click_changes_only_the_active_profile_in_what_the_file_holds_now(
    settings: Path,
) -> None:
    listed = tray.ProfileList(settings)
    obj = Tray(pause=Pause(), stop=lambda: None, profiles=listed)
    chatty = _open(obj)["Profile: Chatty"]
    # Hand edits made after the menu was built, one of them a key Tersio does
    # not have.
    edited = {
        "profiles": [TERSE, {"name": "Chatty", "polish": 2, "mine": "x"}],
        "active_profile": "Terse",
        "sounds": False,
        "a_key_of_my_own": ["å", 1],
    }
    settings.write_text(json.dumps(edited), encoding="utf-8")

    asyncio.run(obj.clicked(chatty))

    after = json.loads(settings.read_text(encoding="utf-8"))
    assert after == {**edited, "active_profile": "Chatty"}
    assert list(after) == list(edited)


def test_a_click_on_a_profile_that_has_gone_changes_nothing_and_says_so(
    settings: Path, caplog: pytest.LogCaptureFixture
) -> None:
    obj = _tray(settings)
    chatty = _open(obj)["Profile: Chatty"]
    _write(settings, STANDARD, TERSE, FORMAL, active="Terse")
    before = settings.read_bytes()

    asyncio.run(obj.clicked(chatty))

    assert settings.read_bytes() == before
    assert "the profile 'Chatty' is no longer there" in caplog.text
    assert list(_entries(obj)) == [
        "Profile: Standard",
        "Profile: Terse (active)",
        "Profile: Formal",
    ]


def test_a_click_from_an_older_menu_still_means_the_same_profile(
    settings: Path,
) -> None:
    """A panel may hold a menu from before the last opening."""
    obj = _tray(settings)
    first = _open(obj)
    _write(settings, STANDARD, CHATTY, active="Standard")
    _open(obj)
    _write(settings, STANDARD, CHATTY, FORMAL, active="Standard")
    third = _open(obj)

    assert third["Profile: Chatty"] == first["Profile: Chatty"]
    assert third["Profile: Formal"] not in first.values()
    before = settings.read_bytes()
    asyncio.run(obj.clicked(first["Profile: Terse (active)"]))
    assert settings.read_bytes() == before


def test_a_profile_that_comes_back_has_its_old_number(settings: Path) -> None:
    obj = _tray(settings)
    first = _open(obj)
    _write(settings, STANDARD, active="Standard")
    _open(obj)
    _write(settings, CHATTY, TERSE, STANDARD, active="Terse")
    again = _open(obj)

    assert again["Profile: Chatty"] == first["Profile: Chatty"]
    assert again["Profile: Terse (active)"] == first["Profile: Terse (active)"]


def test_no_profile_entry_has_the_number_of_any_other_entry(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    fixed = {
        name: value for name, value in vars(tray).items() if name.endswith("_ITEM")
    }
    first_profile = fixed.pop("FIRST_PROFILE_ITEM")
    assert "PROFILES_ITEM" in fixed and len(fixed) >= 11
    assert len(set(fixed.values())) == len(fixed)
    obj = _tray(path)
    given: dict[str, int] = {}

    # More profiles than there are numbers below the first one, then others.
    for batch in ([f"a{i}" for i in range(30)], [f"b{i}" for i in range(30)]):
        _write(path, *({"name": n} for n in batch), active=batch[0])
        entries = _open(obj)
        assert len(entries) == len(batch)
        assert len(set(entries.values())) == len(entries)
        for label, number in entries.items():
            name = label.removeprefix("Profile: ").removesuffix(" (active)")
            assert given.setdefault(name, number) == number

    assert len(set(given.values())) == 60
    assert min(given.values()) == first_profile
    assert first_profile > max(fixed.values()) and 0 not in given.values()


def test_a_click_on_the_active_profile_leaves_the_file_byte_for_byte(
    settings: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    obj = _tray(settings)
    terse = _open(obj)["Profile: Terse (active)"]
    before = settings.read_bytes()

    asyncio.run(obj.clicked(terse))

    assert settings.read_bytes() == before
    assert "'Terse' is already the active profile" in caplog.text


def test_a_switch_while_paused_is_allowed(settings: Path) -> None:
    pause = Pause()
    pause.toggle()
    obj = _tray(settings, pause)
    chatty = _open(obj)["Profile: Chatty"]

    asyncio.run(obj.clicked(chatty))

    assert _active_in(settings) == "Chatty"
    assert pause.paused


@pytest.mark.parametrize("content", [None, b'{"profiles": ['], ids=["missing", "broken"])
def test_a_click_on_a_file_that_cannot_be_read_writes_and_creates_nothing(
    settings: Path, content: bytes | None, caplog: pytest.LogCaptureFixture
) -> None:
    obj = _tray(settings)
    chatty = _open(obj)["Profile: Chatty"]
    if content is None:
        settings.unlink()
    else:
        settings.write_bytes(content)
    before = sorted(settings.parent.iterdir())

    asyncio.run(obj.clicked(chatty))

    assert "the active profile was not changed to 'Chatty'" in caplog.text
    assert sorted(settings.parent.iterdir()) == before
    if content is not None:
        assert settings.read_bytes() == content


def test_a_write_that_fails_is_said_and_the_mark_does_not_move(
    settings: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    obj = _tray(settings)
    chatty = _open(obj)["Profile: Chatty"]

    def refuse(path: Path, payload: str) -> None:
        raise PermissionError("read-only")

    monkeypatch.setattr("tersio.config._write_atomically", refuse)

    asyncio.run(obj.clicked(chatty))

    assert "the active profile was not changed to 'Chatty'" in caplog.text
    assert "Profile: Terse (active)" in _entries(obj)


def test_the_write_happens_off_the_event_loop(
    settings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    obj = _tray(settings)
    chatty = _open(obj)["Profile: Chatty"]
    threads: list = []

    def writing(name: str, *, path: Path) -> bool:
        threads.append(threading.current_thread())
        return True

    monkeypatch.setattr(tray, "write_active_profile", writing)

    asyncio.run(obj.clicked(chatty))

    assert len(threads) == 1 and threads[0] is not threading.main_thread()


def test_write_active_profile_never_creates_a_missing_file(tmp_path: Path) -> None:
    path = tmp_path / "absent" / "config.json"

    with pytest.raises(config.ConfigNotUpdatable):
        config.write_active_profile("Standard", path=path)

    assert not path.parent.exists()


# ---------------------------------------------------------------------------
# Through to the dictation, the carrier and the daemon
# ---------------------------------------------------------------------------


def test_the_next_dictation_is_cleaned_with_the_profile_chosen(settings: Path) -> None:
    cfg = Config.load(settings)
    obj = _tray(settings)
    chatty = _open(obj)["Profile: Chatty"]
    dictation, cleaner = _dictating(cfg)

    async def switch_then_dictate() -> None:
        await obj.clicked(chatty)
        await _dictate(dictation)

    asyncio.run(switch_then_dictate())

    assert [profile for _text, profile, _language in cleaner.calls] == ["Chatty"]


def test_a_switch_while_recording_changes_nothing_about_that_dictation(
    settings: Path,
) -> None:
    cfg = Config.load(settings)
    obj = _tray(settings)
    chatty = _open(obj)["Profile: Chatty"]
    dictation, cleaner = _dictating(cfg)

    async def switch_midway_then_dictate_again() -> None:
        await _dictate_with_a_click(dictation, obj, chatty)
        await _dictate(dictation)

    async def _dictate_with_a_click(running, menu: Tray, number: int) -> None:  # noqa: ANN001
        await running.on_gesture(CLEANED_KEY, Gesture.START)
        await menu.clicked(number)
        assert _active_in(settings) == "Chatty"
        await running.on_gesture(CLEANED_KEY, Gesture.STOP_HOLD)

    asyncio.run(switch_midway_then_dictate_again())

    assert [profile for _text, profile, _language in cleaner.calls] == [
        "Terse",
        "Chatty",
    ]


def test_an_underscore_in_a_name_reaches_the_panel_doubled(tmp_path: Path) -> None:
    """One underscore marks a keyboard shortcut to the panel and is not shown."""
    path = tmp_path / "config.json"
    _write(path, {"name": "my_mail"}, active="my_mail")
    obj = _tray(path)
    number = _open(obj)["Profile: my_mail (active)"]

    sent = tray_sni.one_property(obj.menu(), number, "label")

    assert sent.value == "Profile: my__mail (active)"


def test_a_click_from_the_panel_reaches_the_file(settings: Path) -> None:
    obj = _tray(settings)
    chatty = _open(obj)["Profile: Chatty"]

    asyncio.run(tray_sni.handle_event(obj, chatty, tray_sni.CLICKED))

    assert _active_in(settings) == "Chatty"


def test_the_running_daemon_lists_the_file_its_settings_came_from(
    settings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = Config.load(settings)
    seen: dict = {}

    async def open_the_menu(started) -> None:  # noqa: ANN001
        obj = started.trays[0]
        await obj.menu_opening()
        chatty = _entries(obj)["Profile: Chatty"]
        await obj.clicked(chatty)
        seen["entries"] = list(_entries(obj))

    real = test_tray_in_the_daemon._fake_the_whole_desktop

    def with_my_settings(patch, *args):  # noqa: ANN001, ANN202
        started = real(patch, *args)
        patch.setattr(daemon.Config, "load", classmethod(lambda cls, *a: cfg))  # noqa: ARG005
        return started

    monkeypatch.setattr(
        test_tray_in_the_daemon, "_fake_the_whole_desktop", with_my_settings
    )

    _run_until_the_icon_is_up(monkeypatch, open_the_menu)

    assert seen["entries"][-1] == "Profile: Chatty (active)"
    assert _active_in(settings) == "Chatty"
