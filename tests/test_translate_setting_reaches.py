"""The translate key's setting reaches both places that build the shortcut set.

GitHub issue #317: ``hotkey_translate`` (#299) is handed to the daemon's
``_shortcuts_from`` and to the Hyprland bind-line printer, and nothing failed
when either ignored it.  ``docs/internals/prompts-and-routing.md``: a setting that is read and
never handed over is a setting that does nothing.
"""

from __future__ import annotations

import pytest

from tersio import daemon
from tersio.config import Config
from tersio.desktop.hyprland import __main__ as printer
from tersio.shortcuts import DEFAULT_TRIGGER_TRANSLATE, SHORTCUT_ID_TRANSLATE

#: A key no default uses, so a passing test cannot be the default showing through.
CHOSEN = "F7"


def _config() -> Config:
    cfg = Config._defaults()
    cfg.hotkey_translate = CHOSEN
    return cfg


def test_the_chosen_key_is_not_a_default() -> None:
    assert CHOSEN != DEFAULT_TRIGGER_TRANSLATE


def test_the_daemon_gives_the_translate_shortcut_the_configured_key() -> None:
    (translate,) = [s for s in daemon._shortcuts_from(_config()) if s.id == SHORTCUT_ID_TRANSLATE]

    assert translate.trigger == CHOSEN


def test_the_printer_binds_the_translate_shortcut_to_the_configured_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _config()
    monkeypatch.setattr(printer.Config, "load", classmethod(lambda cls, *a: cfg))  # noqa: ARG005

    assert printer.main([]) == 0
    out = capsys.readouterr().out

    assert f'hl.bind("{CHOSEN}", hl.dsp.global("io.github.nickdin.Tersio:{SHORTCUT_ID_TRANSLATE}")' in out
