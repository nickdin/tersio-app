"""GitHub issue #280: two log lines said less, or other, than what happened.

An exception with no message (a ``TimeoutError()``) was logged as ``()``, and
the pasting start-up line claimed a focus guard that had not started.  Every
fake answers or raises; nothing reaches a compositor or opens a window.
"""
from __future__ import annotations

import asyncio
import logging

import pytest

from desktops import NoProfileWindow
from tersio import box, daemon, tray
from tersio.config import Config
from tersio.desktop.hyprland import hotkeys as hk
from tersio.shortcuts import default_shortcuts


class _Listener:
    async def start(self) -> None:
        return None

    def reset(self, shortcut_id: str) -> None:
        return None


class _Delivery:
    async def deliver(self, text: str) -> None: ...
    async def copy(self, text: str) -> None: ...


class _Notifier:
    async def start(self) -> None: ...
    async def say(self, message: str) -> None: ...
    async def stay(self, message: str) -> None: ...


class _Guard:
    async def start(self) -> bool:
        return True

    async def close(self) -> None:
        return None

    async def current(self):  # noqa: ANN202
        return None

    async def bring_forward(self, window):  # noqa: ANN001, ANN202
        from tersio.desktop import front

        return front.done() if window else front.nothing_to_do()

    async def wait_for_focus(self, window, timeout=1.0):  # noqa: ANN001, ANN202
        from tersio.desktop import front

        return await front.wait_until_focused(self.current, window, timeout=timeout)


async def _hyprctl_times_out(args):  # noqa: ANN001, ANN202
    raise TimeoutError()


def test_the_hyprland_check_names_a_timeout_that_has_no_message(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger="tersio.desktop.hyprland.hotkeys"):
        asyncio.run(
            hk.HyprlandHotkeys(_Listener(), default_shortcuts(), _hyprctl_times_out).start()
        )

    [line] = [r.getMessage() for r in caplog.records if "could not ask Hyprland" in r.getMessage()]
    assert "TimeoutError" in line


def test_the_hyprland_check_still_prints_a_message_when_there_is_one(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def run(args):  # noqa: ANN001, ANN202
        raise OSError("no socket")

    with caplog.at_level(logging.WARNING, logger="tersio.desktop.hyprland.hotkeys"):
        asyncio.run(hk.HyprlandHotkeys(_Listener(), default_shortcuts(), run).start())

    assert "no socket" in caplog.text


@pytest.mark.parametrize(
    ("failure", "expected"),
    [(TimeoutError(), "TimeoutError"), (RuntimeError("bus gone"), "bus gone")],
    ids=["no-message", "message"],
)
def test_the_trays_recheck_names_what_failed(
    failure: BaseException, expected: str, caplog: pytest.LogCaptureFixture
) -> None:
    async def recheck():  # noqa: ANN202
        raise failure

    t = tray.Tray(
        pause=tray.Pause(), stop=lambda: None, missing_hotkeys=None, recheck_missing=recheck
    )

    with caplog.at_level(logging.WARNING, logger="tersio.tray"):
        asyncio.run(t._check_hotkeys())

    [line] = [
        r.getMessage()
        for r in caplog.records
        if "could not check whether the hotkeys" in r.getMessage()
    ]
    assert expected in line


def _build(monkeypatch: pytest.MonkeyPatch, *, pasting: bool, focus) -> None:  # noqa: ANN001
    monkeypatch.setattr(daemon.overlay, "wrap", lambda inner, **_: inner)
    monkeypatch.setattr(
        daemon.box, "build", lambda **kw: box.BoxPresenter(box=None, **kw)
    )
    monkeypatch.setattr(
        daemon.profile_window, "build", lambda **_: NoProfileWindow()
    )
    cfg = Config._defaults()
    cfg.paste_into_focused_window = pasting
    daemon._what_the_user_sees(
        cfg, delivery=_Delivery(), notifier=_Notifier(), focus=focus
    )


def test_pasting_without_a_guard_does_not_claim_one(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="tersio.daemon"):
        _build(monkeypatch, pasting=True, focus=None)

    messages = [r.getMessage() for r in caplog.records]
    assert not [m for m in messages if "with the focus guard" in m]
    assert [m for m in messages if "window is not checked" in m]


def test_pasting_with_a_guard_still_says_so(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="tersio.daemon"):
        _build(monkeypatch, pasting=True, focus=_Guard())

    messages = [r.getMessage() for r in caplog.records]
    assert [m for m in messages if "with the focus guard" in m]
    assert not [m for m in messages if "not checked" in m]
