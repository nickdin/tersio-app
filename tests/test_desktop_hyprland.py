"""Hyprland's half of the desktop layer (GitHub issue #97), with Hyprland faked.

Nothing here reaches a compositor, a portal or a real ``hyprctl``: every answer
Hyprland would give is a string in this file, shaped as Hyprland v0.56.2's
``src/debug/HyprCtl.cpp`` writes it.
"""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

import pytest

from tersio import desktop
from tersio.desktop import NoDesktop, detect
from tersio.desktop import hyprland, kde
from tersio.desktop.hyprland import hotkeys as hk
from tersio.desktop.hyprland.deliver import Delivery
from tersio.desktop.hyprland.focus import FocusGuard
from tersio.identity import APP_ID
from tersio.shortcuts import (
    SHORTCUT_ID,
    SHORTCUT_ID_MARK,
    SHORTCUT_ID_RAW,
    SHORTCUT_ID_REVISE,
    SHORTCUT_ID_TRANSLATE,
    default_shortcuts,
)

SHORTCUTS = default_shortcuts()


def _binds(*descriptions: str) -> str:
    return json.dumps([
        {"dispatcher": "__lua", "arg": "7", "description": d, "modmask": 64, "key": "SPACE"}
        for d in descriptions
    ])


def _registered(app_id: str = APP_ID) -> str:
    return json.dumps([{"name": f"{app_id}:{s.id}", "description": s.description} for s in SHORTCUTS])


# ---------------------------------------------------------------------------
# The lines the user pastes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("trigger", "keys"),
    [("LOGO+SPACE", "SUPER + SPACE"), ("CTRL+SPACE", "CTRL + SPACE"), ("CTRL+ALT+B", "CTRL + ALT + B"),
     ("logo+shift+d", "SUPER + SHIFT + D")],
)
def test_a_trigger_is_written_the_way_hyprland_lua_writes_keys(trigger: str, keys: str) -> None:
    assert hk.keys_for(trigger) == keys


def test_every_shortcut_gets_one_line_naming_its_own_id_under_tersios_app_id() -> None:
    lines = hk.bind_lines(SHORTCUTS)

    assert len(lines) == 5
    for shortcut, line in zip(SHORTCUTS, lines):
        assert line.startswith("hl.bind(")
        assert f'hl.dsp.global("{APP_ID}:{shortcut.id}")' in line
        assert f"[{APP_ID}:{shortcut.id}]" in line


def test_the_lines_follow_the_shortcuts_rather_than_a_fixed_string() -> None:
    renamed = [s._replace(id="tersio-something-else", trigger="ALT+F1") for s in SHORTCUTS[:1]]

    (line,) = hk.bind_lines(renamed, app_id="an.app")

    assert '"ALT + F1"' in line
    assert 'hl.dsp.global("an.app:tersio-something-else")' in line


def test_a_bind_is_found_by_the_id_in_its_description() -> None:
    lines_as_hyprland_reports_them = _binds(*(hk.description_for(s) for s in SHORTCUTS))

    assert hk.missing_binds(lines_as_hyprland_reports_them, SHORTCUTS) == []
    assert hk.missing_binds(_binds("Launch apps"), SHORTCUTS) == list(SHORTCUTS)
    only_raw = _binds(hk.description_for(SHORTCUTS[1]))
    assert [s.id for s in hk.missing_binds(only_raw, SHORTCUTS)] == [
        SHORTCUT_ID,
        SHORTCUT_ID_MARK,
        SHORTCUT_ID_TRANSLATE,
        SHORTCUT_ID_REVISE,
    ]


def test_the_printer_prints_a_line_for_the_translate_key() -> None:
    lines = hk.bind_lines(SHORTCUTS)
    (translate_line,) = [line for line in lines if SHORTCUT_ID_TRANSLATE in line]

    assert f'hl.dsp.global("{APP_ID}:{SHORTCUT_ID_TRANSLATE}")' in translate_line


def test_the_check_reports_the_translate_key_missing_when_absent_and_present_when_found() -> None:
    without = _binds(*(hk.description_for(s) for s in SHORTCUTS if s.id != SHORTCUT_ID_TRANSLATE))
    with_it = _binds(*(hk.description_for(s) for s in SHORTCUTS))

    assert [s.id for s in hk.missing_binds(without, SHORTCUTS)] == [SHORTCUT_ID_TRANSLATE]
    assert hk.missing_binds(with_it, SHORTCUTS) == []


def test_a_line_pasted_for_another_app_id_counts_as_missing() -> None:
    """It would never fire, so calling it bound would be the lie the ticket forbids."""
    wrong = _binds(*(hk.description_for(s, "org.other") for s in SHORTCUTS))

    assert hk.missing_binds(wrong, SHORTCUTS) == list(SHORTCUTS)
    assert hk.missing_binds(wrong, SHORTCUTS, app_id="org.other") == []


@pytest.mark.parametrize("answer", ["not json", '{"binds": []}', "[1, 2]"])
def test_an_answer_in_an_unknown_shape_is_named_rather_than_read(answer: str) -> None:
    with pytest.raises(hk.UnexpectedAnswer):
        hk.missing_binds(answer, SHORTCUTS)


def test_a_bind_with_no_description_is_simply_not_tersios() -> None:
    no_description = json.dumps([{"dispatcher": "__lua", "description": None}])
    assert hk.missing_binds(no_description, SHORTCUTS) == list(SHORTCUTS)


def test_the_registered_app_id_is_read_from_the_shortcut_names() -> None:
    assert hk.registered_app_ids(_registered(), SHORTCUTS) == {APP_ID}
    assert hk.registered_app_ids(_registered("org.other"), SHORTCUTS) == {"org.other"}
    assert hk.registered_app_ids("[]", SHORTCUTS) == set()


def test_the_print_command_prints_the_keys_the_config_names(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tersio.config import Config
    from tersio.desktop.hyprland import __main__ as printing

    cfg = Config._defaults()
    cfg.hotkey_cleaned, cfg.hotkey_raw = "LOGO+CTRL+X", "F9"
    monkeypatch.setattr(printing.Config, "load", classmethod(lambda cls, *a: cfg))  # noqa: ARG005

    assert printing.main() == 0
    out = capsys.readouterr().out
    assert 'hl.bind("SUPER + CTRL + X", hl.dsp.global("io.github.nickdin.Tersio:tersio-dictate")' in out
    assert 'hl.bind("F9", hl.dsp.global("io.github.nickdin.Tersio:tersio-dictate-raw")' in out
    assert "tersio-mark-wrong" in out


# ---------------------------------------------------------------------------
# Starting: register, then say what is missing
# ---------------------------------------------------------------------------


class _Listener:
    def __init__(self, fail: Exception | None = None) -> None:
        self.started = False
        self.reset_ids: list[str] = []
        self.fail = fail

    async def start(self) -> None:
        if self.fail:
            raise self.fail
        self.started = True

    def reset(self, shortcut_id: str) -> None:
        self.reset_ids.append(shortcut_id)


def _hyprctl(answers: dict[str, str] | Exception):
    asked: list[list[str]] = []

    async def run(args):  # noqa: ANN001, ANN202
        asked.append(list(args))
        if isinstance(answers, Exception):
            raise answers
        return answers[args[-1]]

    return run, asked


def _start(listener: _Listener, answers, caplog: pytest.LogCaptureFixture) -> list[list[str]]:  # noqa: ANN001
    run, asked = _hyprctl(answers)
    with caplog.at_level(logging.DEBUG, logger="tersio.desktop.hyprland.hotkeys"):
        asyncio.run(hk.HyprlandHotkeys(listener, SHORTCUTS, run).start())
    return asked


def test_before_the_lines_are_pasted_the_log_says_what_to_paste(caplog: pytest.LogCaptureFixture) -> None:
    listener = _Listener()

    _start(listener, {"globalshortcuts": _registered(), "binds": _binds("Launch apps")}, caplog)

    assert listener.started
    text = caplog.text
    assert "5 of Tersio's 5 hotkeys have no key yet" in text
    for line in hk.bind_lines(SHORTCUTS):
        assert line in text


def test_with_every_line_pasted_nothing_is_asked_of_the_user(caplog: pytest.LogCaptureFixture) -> None:
    binds = _binds(*(hk.description_for(s) for s in SHORTCUTS))

    _start(_Listener(), {"globalshortcuts": _registered(), "binds": binds}, caplog)

    assert "every Tersio hotkey has a bind" in caplog.text
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


def test_the_lines_use_the_app_id_hyprland_actually_has(caplog: pytest.LogCaptureFixture) -> None:
    _start(_Listener(), {"globalshortcuts": _registered("org.launcher"), "binds": "[]"}, caplog)

    assert "org.launcher" in caplog.text
    assert 'hl.dsp.global("org.launcher:tersio-dictate")' in caplog.text


def test_tersios_own_app_id_wins_when_hyprland_has_both(caplog: pytest.LogCaptureFixture) -> None:
    both = json.dumps(json.loads(_registered("aaa.first")) + json.loads(_registered()))

    _start(_Listener(), {"globalshortcuts": both, "binds": "[]"}, caplog)

    assert f'hl.dsp.global("{APP_ID}:tersio-dictate")' in caplog.text
    assert "not " + APP_ID not in caplog.text


def test_a_bug_in_the_check_is_not_disguised_as_hyprland_being_away(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*_args: object) -> list:
        raise KeyError("a bug")

    monkeypatch.setattr(hk, "registered_app_ids", broken)

    with pytest.raises(KeyError):
        _start(_Listener(), {"globalshortcuts": "[]", "binds": "[]"}, caplog)


def test_a_hyprland_that_cannot_be_asked_is_said_and_does_not_stop_dictation(
    caplog: pytest.LogCaptureFixture,
) -> None:
    listener = _Listener()

    _start(listener, RuntimeError("no socket"), caplog)

    assert listener.started
    assert "could not ask Hyprland" in caplog.text
    assert "no socket" in caplog.text


def test_a_refused_registration_is_not_hidden_behind_the_check(caplog: pytest.LogCaptureFixture) -> None:
    run, asked = _hyprctl({})
    with pytest.raises(desktop.DesktopError):
        asyncio.run(hk.HyprlandHotkeys(_Listener(desktop.DesktopError("refused")), SHORTCUTS, run).start())
    assert asked == []


def test_reset_reaches_the_gesture() -> None:
    listener = _Listener()
    hk.HyprlandHotkeys(listener, SHORTCUTS, _hyprctl({})[0]).reset(SHORTCUT_ID_RAW)
    assert listener.reset_ids == [SHORTCUT_ID_RAW]


# ---------------------------------------------------------------------------
# Choosing Hyprland
# ---------------------------------------------------------------------------


@pytest.fixture
def hypr_socket(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A Hyprland session: the variable set, and a socket where it says.

    The socket is a file that answers ``is_socket`` for this path only — a real
    Unix socket would need ``import socket``, which
    ``tests/test_bench_cleanup.py`` forbids in every test file.
    """
    directory = tmp_path / "hypr" / "abc123"
    directory.mkdir(parents=True)
    fake = directory / ".socket.sock"
    fake.write_text("")
    real_is_socket = Path.is_socket
    monkeypatch.setattr(Path, "is_socket", lambda self: self == fake or real_is_socket(self))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "abc123")


class _NoKWinBus:
    unique_name = ":1.9"

    def __init__(self) -> None:
        self.handlers: list[object] = []

    async def call(self, message):  # noqa: ANN001, ANN202
        from dbus_fast import Message, MessageType

        return Message(message_type=MessageType.METHOD_RETURN, reply_serial=1, signature="b", body=[False])

    def add_message_handler(self, handler: object) -> None:
        self.handlers.append(handler)


def test_hyprland_is_chosen_when_its_socket_is_live(hypr_socket: None) -> None:
    found = asyncio.run(detect(_NoKWinBus()))

    assert found.name == "Hyprland"
    assert isinstance(found.delivery, Delivery)
    assert isinstance(found.focus, FocusGuard)
    assert found.screen_lock_interfaces == ()
    assert isinstance(found.hotkeys(lambda *_: asyncio.sleep(0), None), hk.HyprlandHotkeys)


def test_a_signature_whose_socket_is_gone_is_not_hyprland(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "left-over")

    with pytest.raises(NoDesktop) as refused:
        asyncio.run(detect(_NoKWinBus()))

    assert hyprland.LOOKS_FOR in str(refused.value)
    assert kde.LOOKS_FOR in str(refused.value)
    assert "docs/desktops.md" in str(refused.value)


def test_a_plain_file_where_the_socket_should_be_is_not_hyprland(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "hypr" / "sig").mkdir(parents=True)
    (tmp_path / "hypr" / "sig" / ".socket.sock").write_text("")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "sig")

    assert asyncio.run(hyprland.offered(None)) is False


def test_no_signature_is_not_hyprland(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE", raising=False)
    assert hyprland.socket_path() is None
