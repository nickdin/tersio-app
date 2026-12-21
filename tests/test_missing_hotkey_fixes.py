"""Findings against issue #136's missing-hotkey lines, from wave 2's reviews.

Each section is one finding.  The fakes are the ones
``tests/test_missing_hotkey_lines.py`` uses: ``hyprctl`` answers strings, the
portal is a listener that does nothing, and the daemon's start-up is the real
``run()`` with the desktop replaced.  Nothing here reaches a compositor.
"""
from __future__ import annotations

import asyncio
import json
import re

import pytest

import test_tray_in_the_daemon as harness
from desktops import PARTS
from tersio import daemon, tray
from tersio.desktop import MissingHotkeys, hyprland
from tersio.desktop.hyprland import hotkeys as hk
from tersio.identity import APP_ID
from tersio.shortcuts import default_shortcuts, registered_shortcuts

SHORTCUTS = default_shortcuts()


def _binds_for(*shortcuts, app_id: str = APP_ID) -> str:  # noqa: ANN002
    return json.dumps(
        [
            {"dispatcher": "__lua", "description": hk.description_for(s, app_id)}
            for s in shortcuts
        ]
    )


def _registered(app_id: str = APP_ID) -> str:
    return json.dumps([{"name": f"{app_id}:{s.id}"} for s in SHORTCUTS])


class _Bus:
    unique_name = ":1.9"

    def add_message_handler(self, handler: object) -> None:
        return None


class _Listener:
    async def start(self) -> None:
        return None

    def reset(self, shortcut_id: str) -> None:
        return None


class _Hyprctl:
    """A ``hyprctl`` whose answers the test changes while Tersio runs."""

    def __init__(self, binds: str, app_id: str = APP_ID) -> None:
        self.binds = binds
        self.app_id = app_id
        self.broken = False

    async def __call__(self, args):  # noqa: ANN001, ANN202
        if self.broken:
            raise OSError("no socket")
        return {"globalshortcuts": _registered(self.app_id), "binds": self.binds}[args[-1]]


def _one_missing() -> MissingHotkeys:
    return MissingHotkeys((SHORTCUTS[2].description,), hk.PRINT_LINES_REMEDY)


# ---------------------------------------------------------------------------
# Finding #176 (with #181): the tray re-asks when its menu opens
# ---------------------------------------------------------------------------


def _tray_asking(first: MissingHotkeys | None, answers) -> tray.Tray:  # noqa: ANN001
    async def recheck() -> MissingHotkeys | None:
        return answers()

    return tray.Tray(
        pause=tray.Pause(), stop=lambda: None, missing_hotkeys=first, recheck_missing=recheck
    )


def test_opening_the_menu_after_the_lines_were_pasted_clears_the_tray_line() -> None:
    t = _tray_asking(_one_missing(), lambda: None)
    assert tray.MISSING_HOTKEYS_ITEM in [i.id for i in t.menu()]

    changed = asyncio.run(t.menu_opening())

    assert changed is True
    assert tray.MISSING_HOTKEYS_ITEM not in [i.id for i in t.menu()]
    assert SHORTCUTS[2].description not in t.tooltip


def test_opening_the_menu_shows_a_line_that_went_missing_after_start_up() -> None:
    t = _tray_asking(None, _one_missing)

    asyncio.run(t.menu_opening())

    assert tray.MISSING_HOTKEYS_ITEM in [i.id for i in t.menu()]


def test_a_recheck_that_cannot_be_answered_keeps_the_last_answer() -> None:
    def cannot() -> None:
        raise OSError("no socket")

    t = _tray_asking(_one_missing(), cannot)

    changed = asyncio.run(t.menu_opening())

    assert changed is False
    assert tray.MISSING_HOTKEYS_ITEM in [i.id for i in t.menu()]


def test_a_recheck_that_hangs_does_not_hold_the_menu(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tray, "MENU_ASK_TIMEOUT_S", 0.05)

    async def never() -> MissingHotkeys | None:
        await asyncio.sleep(60)

    t = tray.Tray(
        pause=tray.Pause(), stop=lambda: None, missing_hotkeys=_one_missing(), recheck_missing=never
    )

    changed = asyncio.run(asyncio.wait_for(t.menu_opening(), 1.0))

    assert changed is False


def test_hyprland_answers_a_recheck_from_what_hyprctl_says_now() -> None:
    hyprctl = _Hyprctl(_binds_for(SHORTCUTS[0], SHORTCUTS[1]))
    built = hyprland.build(_Bus())
    listener = built.hotkeys(lambda *_: asyncio.sleep(0), None)
    listener._listener = _Listener()
    listener._hyprctl = hyprctl

    async def drive() -> tuple:
        await listener.start()
        at_start = built.missing_hotkeys()
        hyprctl.binds = _binds_for(*SHORTCUTS)  # the user pasted the lines and reloaded
        after_reload = await built.recheck_missing_hotkeys()
        return at_start, after_reload, built.missing_hotkeys()

    at_start, after_reload, afterwards = asyncio.run(drive())

    assert at_start is not None
    assert after_reload is None
    assert afterwards is None


def test_hyprland_that_cannot_be_asked_again_raises_rather_than_answering_nothing() -> None:
    hyprctl = _Hyprctl(_binds_for(SHORTCUTS[0]))
    built = hyprland.build(_Bus())
    listener = built.hotkeys(lambda *_: asyncio.sleep(0), None)
    listener._listener = _Listener()
    listener._hyprctl = hyprctl

    async def drive() -> None:
        await listener.start()
        hyprctl.broken = True
        await built.recheck_missing_hotkeys()

    with pytest.raises(OSError):
        asyncio.run(drive())
    assert built.missing_hotkeys() is not None


def test_the_daemon_hands_the_tray_the_desktops_recheck(monkeypatch: pytest.MonkeyPatch) -> None:
    real = harness._fake_the_whole_desktop
    answers = [_one_missing()]

    async def recheck() -> MissingHotkeys | None:
        return answers[-1]

    def fake(monkeypatch, error=None, cleanup=None):  # noqa: ANN001, ANN202
        started = real(monkeypatch, error, cleanup)
        monkeypatch.setattr(PARTS, "missing_hotkeys", lambda: answers[0])
        monkeypatch.setattr(PARTS, "recheck_missing_hotkeys", recheck)
        return started

    monkeypatch.setattr(harness, "_fake_the_whole_desktop", fake)
    seen: dict = {}

    async def look(started: harness._Started) -> None:
        answers.append(None)  # the lines were pasted while Tersio ran
        await started.trays[0].menu_opening()
        seen["ids"] = [i.id for i in started.trays[0].menu()]

    harness._run_until_the_icon_is_up(monkeypatch, look)

    assert tray.MISSING_HOTKEYS_ITEM not in seen["ids"]


# ---------------------------------------------------------------------------
# Finding #177 (with #180): the remedy leads to lines that work
# ---------------------------------------------------------------------------

OTHER = "other.App"


def _start(hyprctl: _Hyprctl) -> hk.MissingState:
    state = hk.MissingState()
    asyncio.run(hk.HyprlandHotkeys(_Listener(), SHORTCUTS, hyprctl, state=state).start())
    return state


def _printed(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], *argv: str) -> str:
    from tersio.config import Config
    from tersio.desktop.hyprland import __main__ as printer

    monkeypatch.setattr(printer.Config, "load", classmethod(lambda cls, *a: Config._defaults()))  # noqa: ARG005
    assert printer.main(list(argv)) == 0
    return capsys.readouterr().out


def _descriptions(lines: str) -> list[str]:
    return re.findall(r'description = "([^"]+)"', lines)


def test_held_under_another_app_id_the_remedy_names_that_app_id() -> None:
    missing = _start(_Hyprctl(_binds_for(), app_id=OTHER)).get()

    assert missing is not None
    assert f"--app-id {OTHER}" in missing.remedy


def test_under_our_own_app_id_the_remedy_is_the_plain_command() -> None:
    missing = _start(_Hyprctl(_binds_for())).get()

    assert missing is not None
    assert missing.remedy == hk.PRINT_LINES_REMEDY
    assert "--app-id" not in missing.remedy


def test_a_recheck_under_another_app_id_names_it_too() -> None:
    listener = hk.HyprlandHotkeys(
        _Listener(), SHORTCUTS, _Hyprctl(_binds_for(), app_id=OTHER), state=hk.MissingState()
    )

    missing = asyncio.run(listener.recheck())

    assert missing is not None
    assert f"--app-id {OTHER}" in missing.remedy


def test_the_printer_writes_lines_for_the_app_id_it_is_given(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out = _printed(monkeypatch, capsys, "--app-id", OTHER)

    assert f'hl.dsp.global("{OTHER}:' in out
    assert APP_ID not in out


def test_the_printer_with_no_argument_still_writes_our_own_app_id(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out = _printed(monkeypatch, capsys)

    assert f'hl.dsp.global("{APP_ID}:' in out


def test_following_the_remedy_gives_lines_the_check_accepts(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The printed lines, pasted, leave nothing missing under the id Hyprland has."""
    hyprctl = _Hyprctl(_binds_for(), app_id=OTHER)
    remedy = _start(hyprctl).get().remedy  # type: ignore[union-attr]
    app_id = remedy.split("--app-id ")[1].split(" ")[0].rstrip(",.")

    lines = _printed(monkeypatch, capsys, "--app-id", app_id)
    hyprctl.binds = json.dumps(
        [{"dispatcher": "__lua", "description": d} for d in _descriptions(lines)]
    )

    # The check holds the keys the daemon claims under the config the printer
    # read: the revision key only while `revision_key` is on (#629).
    from tersio.config import Config

    claimed = registered_shortcuts(Config._defaults())
    assert asyncio.run(hk.HyprlandHotkeys(_Listener(), claimed, hyprctl).recheck()) is None


# ---------------------------------------------------------------------------
# Finding #179: the card is tested in the order the real desktop fills it
# ---------------------------------------------------------------------------


class _Recording(harness.FakeNotifier):
    made: list["_Recording"] = []

    def __init__(self, _bus: object) -> None:
        super().__init__()
        _Recording.made.append(self)


def test_the_card_is_raised_from_an_answer_that_only_start_up_writes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """On Hyprland the answer is written *inside* ``start()``; read before it, it is empty.

    The fake desktop below answers from a :class:`MissingState` that stays empty
    until the real :class:`HyprlandHotkeys` has started, so a ``run()`` that
    asked the desktop before starting the listener would raise no card.
    """
    state = hk.MissingState()
    real = harness._fake_the_whole_desktop

    def listener(_bus, _portal, _on_gesture, _shortcuts):  # noqa: ANN001, ANN202
        return hk.HyprlandHotkeys(
            _Listener(), SHORTCUTS, _Hyprctl(_binds_for(SHORTCUTS[0], SHORTCUTS[1])), state=state
        )

    def fake(monkeypatch, error=None, cleanup=None):  # noqa: ANN001, ANN202
        started = real(monkeypatch, error, cleanup)
        monkeypatch.setattr(PARTS, "listener", listener)
        monkeypatch.setattr(PARTS, "missing_hotkeys", state.get)
        monkeypatch.setattr(daemon, "Notifier", _Recording)
        return started

    monkeypatch.setattr(harness, "_fake_the_whole_desktop", fake)
    monkeypatch.setattr(_Recording, "made", [])
    seen: dict = {}

    async def look(started: harness._Started) -> None:
        seen["tooltip"] = started.trays[0].tooltip

    assert state.get() is None  # nothing has started yet
    harness._run_until_the_icon_is_up(monkeypatch, look)

    [card] = _Recording.made[0].stayed
    assert SHORTCUTS[2].description in card
    assert SHORTCUTS[2].description in seen["tooltip"]


# ---------------------------------------------------------------------------
# Finding #178: nothing is written under the Hyprland configuration path
# ---------------------------------------------------------------------------


def _snapshot(root) -> dict[str, bytes | None]:  # noqa: ANN001
    """Every path under *root* with its content (``None`` for a directory) and mtime."""
    found: dict[str, bytes | None] = {}
    for path in sorted(root.rglob("*")):
        key = f"{path.relative_to(root)}@{path.stat().st_mtime_ns}"
        found[key] = None if path.is_dir() else path.read_bytes()
    return found


def test_checking_and_printing_write_nothing_under_the_hyprland_config(
    monkeypatch: pytest.MonkeyPatch, tmp_path, capsys: pytest.CaptureFixture[str]  # noqa: ANN001
) -> None:
    """The state that tempts a writer — a line missing — leaves ``hypr/`` as it was.

    ``HOME`` and ``XDG_CONFIG_HOME`` point at a temporary directory holding a
    ``hypr/`` with a bindings file in it, so a write anywhere a config path is
    built from either would show up as a new file or a changed one.
    """
    from tersio.desktop.hyprland import __main__ as printer

    hypr = tmp_path / ".config" / "hypr"
    hypr.mkdir(parents=True)
    (hypr / "bindings.lua").write_text("-- the user's own binds\n")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    before = _snapshot(hypr)

    hyprctl = _Hyprctl(_binds_for(SHORTCUTS[0]))
    state = _start(hyprctl)
    listener = hk.HyprlandHotkeys(_Listener(), SHORTCUTS, hyprctl, state=state)
    asyncio.run(listener.recheck())
    assert printer.main(["--app-id", OTHER]) == 0

    assert state.get() is not None  # the check found something to tempt a writer
    assert capsys.readouterr().out  # and the printer printed rather than wrote
    assert _snapshot(hypr) == before


# ---------------------------------------------------------------------------
# Wording (Finding #176's brief): *key* belongs to the cleanup key
# ---------------------------------------------------------------------------


def _two_missing() -> MissingHotkeys:
    return MissingHotkeys((SHORTCUTS[1].description, SHORTCUTS[2].description), hk.PRINT_LINES_REMEDY)


def test_the_tray_line_says_keyboard_shortcut_and_never_no_key() -> None:
    label = tray.missing_hotkeys_label(_one_missing())

    assert label.startswith("No keyboard shortcut yet for ")
    assert "No key yet" not in label


def test_the_tooltip_and_menu_carry_the_same_words() -> None:
    t = tray.Tray(pause=tray.Pause(), stop=lambda: None, missing_hotkeys=_one_missing())

    assert "No keyboard shortcut yet for" in t.tooltip
    assert "No key yet" not in t.tooltip
    [line] = [i for i in t.menu() if i.id == tray.MISSING_HOTKEYS_ITEM]
    assert "No key yet" not in line.label


def test_the_card_says_that_hotkey_for_one_and_those_hotkeys_for_several() -> None:
    one = _one_missing().card_text
    several = _two_missing().card_text

    assert "that hotkey does nothing" in one
    assert "those hotkeys do nothing" not in one
    assert "those hotkeys do nothing" in several
    assert "that hotkey" not in several
    assert "no key yet" not in one.lower()
    assert hk.PRINT_LINES_REMEDY in one


def test_the_daemon_raises_the_card_the_desktop_words(monkeypatch: pytest.MonkeyPatch) -> None:
    real = harness._fake_the_whole_desktop

    def fake(monkeypatch, error=None, cleanup=None):  # noqa: ANN001, ANN202
        started = real(monkeypatch, error, cleanup)
        monkeypatch.setattr(PARTS, "missing_hotkeys", _one_missing)
        monkeypatch.setattr(daemon, "Notifier", _Recording)
        return started

    monkeypatch.setattr(harness, "_fake_the_whole_desktop", fake)
    monkeypatch.setattr(_Recording, "made", [])

    async def look(started: harness._Started) -> None:
        return None

    harness._run_until_the_icon_is_up(monkeypatch, look)

    assert _Recording.made[0].stayed == [_one_missing().card_text]
