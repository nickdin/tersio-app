"""The clipboard half of delivery, with fake helper processes.

Only the clipboard half.  The keystroke half needs a granted RemoteDesktop
session and a window to paste into, which is a hand-drive, not a test
(``docs/plans/2026-08-19-tersio-v1-plan.md`` AC1).

What is worth pinning here is the read-back.  ``wl-copy`` returns before the
clipboard actually serves the new text, so Tersio reads it back until it matches
before pressing Ctrl+V — because pasting early delivers *whatever was on the
clipboard before*, which in the worst case is a password.  Silently skipping
that check is exactly the failure this file exists to catch, and it happened:
between commits ``61dc255`` and Phase 2 the loop sat unreachable after a
``return``, so every delivery pasted unverified.
"""

from __future__ import annotations

import asyncio

import pytest

from tersio.desktop import clipboard
from tersio.desktop.kde import deliver
from tersio.desktop.kde.deliver import Delivery
from tersio.desktop import DeliveryError


class FakeProc:
    """A clipboard helper that answers with whatever the test tells it to."""

    def __init__(self, stdout: bytes = b"", returncode: int = 0, hang: bool = False) -> None:
        self._stdout = stdout
        self.returncode = returncode
        self._hang = hang
        self.killed = False
        self.reaped = False
        self.stdin_received: bytes | None = None

    async def communicate(self, stdin: bytes | None = None):  # noqa: ANN201
        self.stdin_received = stdin
        if self._hang:
            await asyncio.sleep(3600)
        return self._stdout, b""

    def kill(self) -> None:
        self.killed = True

    async def wait(self) -> int:
        self.reaped = True
        return -9


def _delivery() -> Delivery:
    """A Delivery with no bus and no portal — the clipboard half needs neither."""
    return Delivery(bus=None, portal=None)


def _fake_exec(monkeypatch: pytest.MonkeyPatch, procs: dict[str, list[FakeProc]]) -> None:
    """Serve *procs* by clipboard helper name, one per call, in order.

    The helper is looked for **anywhere in the command line**, not only at the
    front of it.  Since GitHub issue #94 the writer is launched as
    ``systemd-run --user --scope … -- wl-copy``, so that the process it leaves
    behind does not sit in Tersio's own control group and keep systemd calling
    the unit active (``tersio/desktop/kde/deliver.py``'s ``_SCOPE_LAUNCHER``).  These tests
    are about what reaches the clipboard and are indifferent to the wrapper;
    the wrapper itself is pinned in ``tests/test_deliver.py``.
    """

    async def create(program: str, *args, **kwargs):  # noqa: ANN001, ANN202, ARG001
        argv = [program, *args]
        named = [name for name in procs if name in argv]
        assert len(named) == 1, f"no clipboard helper this test knows about in {argv}"
        queue = procs[named[0]]
        return queue.pop(0) if len(queue) > 1 else queue[0]

    monkeypatch.setattr(asyncio, "create_subprocess_exec", create)


def test_text_that_reads_back_correctly_is_accepted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = "Tersio levererar åäö."
    copy = FakeProc()
    paste = FakeProc(stdout=text.encode("utf-8"))
    _fake_exec(monkeypatch, {"wl-copy": [copy], "wl-paste": [paste]})

    asyncio.run(_delivery()._clipboard_set(text))
    assert copy.stdin_received == text.encode("utf-8")


def test_a_clipboard_that_never_holds_the_text_refuses_to_paste(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The regression test for the unreachable read-back.

    Without the check this returns quietly and Ctrl+V delivers the previous
    clipboard contents into the user's document.
    """
    _fake_exec(
        monkeypatch,
        {"wl-copy": [FakeProc()], "wl-paste": [FakeProc(stdout=b"something else")]},
    )
    monkeypatch.setattr(clipboard, "_CLIPBOARD_SETTLE_TRIES", 3)
    monkeypatch.setattr(clipboard, "_CLIPBOARD_SETTLE_INTERVAL_S", 0.0)

    with pytest.raises(DeliveryError, match="never came back holding the text"):
        asyncio.run(_delivery()._clipboard_set("hej"))


def test_a_clipboard_that_settles_late_is_waited_for(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """wl-copy returns before its helper serves the text — that is the normal case."""
    _fake_exec(
        monkeypatch,
        {
            "wl-copy": [FakeProc()],
            "wl-paste": [
                FakeProc(stdout=b"the old contents"),
                FakeProc(stdout=b"the old contents"),
                FakeProc(stdout="hej".encode()),
            ],
        },
    )
    monkeypatch.setattr(clipboard, "_CLIPBOARD_SETTLE_INTERVAL_S", 0.0)
    asyncio.run(_delivery()._clipboard_set("hej"))


def test_a_failing_wl_copy_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_exec(monkeypatch, {"wl-copy": [FakeProc(returncode=1)]})
    with pytest.raises(DeliveryError, match="wl-copy failed"):
        asyncio.run(_delivery()._clipboard_set("hej"))


def test_a_missing_wl_clipboard_package_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    async def create(program: str, *args, **kwargs):  # noqa: ANN001, ANN202, ARG001
        raise FileNotFoundError(program)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", create)
    with pytest.raises(DeliveryError, match="wl-clipboard"):
        asyncio.run(_delivery()._clipboard_set("hej"))


def test_a_wedged_helper_is_killed_rather_than_waited_on_forever(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """This runs inside the delivery lock: one hang would wedge every dictation."""
    hung = FakeProc(hang=True)
    _fake_exec(monkeypatch, {"wl-copy": [hung]})
    monkeypatch.setattr(clipboard, "_CLIPBOARD_TIMEOUT_S", 0.05)

    with pytest.raises(DeliveryError, match="did not answer"):
        asyncio.run(_delivery()._clipboard_set("hej"))
    assert hung.killed is True
    assert hung.reaped is True


def test_delivering_nothing_leaves_the_clipboard_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Blanking the clipboard because a dictation heard nothing would be theft."""

    async def create(program: str, *args, **kwargs):  # noqa: ANN001, ANN202, ARG001
        raise AssertionError(f"{program} must not run for empty text")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", create)
    delivery = _delivery()
    delivery._session = "/fake/session"
    asyncio.run(delivery.deliver(""))


# ---------------------------------------------------------------------------
# The clipboard-only path, and telling the two delivery failures apart
# ---------------------------------------------------------------------------
# Both arrived with Phase 5.  `copy` is what the focus guard uses when the user
# has moved to another window; `text_saved` is what lets the pipeline say
# "your text is on the clipboard" rather than "your dictation is lost", which
# is the difference between one keystroke and starting over.


def test_copy_writes_the_clipboard_and_sends_no_keystroke(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    text = "Vi tar mötet på torsdag."
    _fake_exec(monkeypatch, {
        "wl-copy": [FakeProc()],
        "wl-paste": [FakeProc(stdout=text.encode("utf-8"))],
    })
    delivery = _delivery()
    # A bus of None would raise the moment a keystroke was attempted, which is
    # the assertion: nothing here may reach the keyboard.
    asyncio.run(delivery.copy(text))


def test_copying_nothing_leaves_the_clipboard_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_exec(monkeypatch, {"wl-copy": [], "wl-paste": []})
    asyncio.run(_delivery().copy(""))


def test_a_clipboard_that_refuses_the_text_says_nothing_was_saved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _fake_exec(monkeypatch, {"wl-copy": [FakeProc(returncode=1)]})
    with pytest.raises(DeliveryError) as raised:
        asyncio.run(_delivery().copy("hej"))
    assert raised.value.text_saved is False


def test_a_delivery_error_defaults_to_claiming_nothing_was_saved() -> None:
    """The safe direction: sending the user to press Ctrl+V on the wrong thing
    is worse than telling them a dictation is gone when it is recoverable."""
    assert DeliveryError("something went wrong").text_saved is False


def test_a_keystroke_that_fails_after_the_clipboard_took_the_text_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The whole reason ``text_saved`` exists, and the only place it is set.

    The clipboard step succeeded, so the dictation is one Ctrl+V away.  Marked
    in ``deliver`` rather than at every raise inside the keystroke path, because
    that is the one place that knows the clipboard half already went through.
    """
    text = "Vi tar mötet på torsdag."
    _fake_exec(monkeypatch, {
        "wl-copy": [FakeProc()],
        "wl-paste": [FakeProc(stdout=text.encode("utf-8"))],
    })
    delivery = _delivery()
    delivery._session = "/session/1"

    async def refuse() -> None:
        raise DeliveryError("the desktop refused keysym 0x76")

    monkeypatch.setattr(delivery, "_paste", refuse)
    with pytest.raises(DeliveryError) as raised:
        asyncio.run(delivery.deliver(text))
    assert raised.value.text_saved is True
