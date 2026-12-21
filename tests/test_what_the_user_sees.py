"""Which presenter the daemon builds, and what the setting changes.

GitHub issue #41 turned "where does a finished dictation go" into a choice
Tersio makes once, at startup, from
:attr:`tersio.config.Config.paste_into_focused_window`.  Off — the default —
the text appears in a box the user copies from; on, Tersio pastes into the
window the dictation was spoken into, exactly as it did before, focus guard
and all.

That decision lives in :func:`tersio.daemon._what_the_user_sees`, and this file
is what drives it.  Nothing here starts the daemon, opens a window or touches
GTK: the two builders it calls are replaced, which is the same discipline every
other file that reaches into ``tersio.daemon`` follows
(``tests/test_box.py::test_every_test_that_starts_the_daemon_replaces_the_box_too``).

**The same setting decides a second thing since GitHub issue #85**, and the
bottom half of this file drives that: whether the focus guard is turned on at
all.  Only :class:`~tersio.present.PastingPresenter` ever reads the window a
dictation was spoken into, so a run that shows a box reads no window — and
:func:`tersio.daemon._focus_guard_for` is where that is decided.
"""

from __future__ import annotations

import ast
import asyncio
import logging
from pathlib import Path

import pytest

from desktops import NoProfileWindow
from tersio import box, daemon
from tersio.config import Config
from tersio.present import PastingPresenter
from tersio.verdict import Marker


class FakeDelivery:
    """The clipboard and the keystroke, kept apart so a paste can be spotted."""

    def __init__(self) -> None:
        self.pasted: list[str] = []
        self.copied: list[str] = []

    async def deliver(self, text: str) -> None:
        self.pasted.append(text)

    async def copy(self, text: str) -> None:
        self.copied.append(text)


class FakeNotifier:
    """Collects every statement made to the user, kind by kind.

    It answers the whole of :class:`~tersio.notify.Notifier` because a fake
    that has lost a method does not fail a test — the caller catches the
    ``AttributeError`` and the message silently never happens (GitHub issue
    #76).  ``tests/test_notify.py`` is where the next omission is made to fail.
    """

    def __init__(self) -> None:
        self.said: list[str] = []
        self.stayed: list[str] = []

    async def start(self) -> None:
        return None

    async def say(self, message: str) -> None:
        self.said.append(message)

    async def stay(self, message: str) -> None:
        self.stayed.append(message)


class FakeFocusGuard:
    """Stands in for the guard, so a presenter carrying one can be recognised."""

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


def _no_drawing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Neither surface is drawn: the sign passes through, the box has none.

    Both are what the real builders do on a machine that cannot draw, so what
    is under test is the choice rather than the drawing — and no GTK window
    opens on a machine that *can* draw, which is this one.
    """
    monkeypatch.setattr(daemon.overlay, "wrap", lambda inner, **_: inner)
    monkeypatch.setattr(
        daemon.box,
        "build",
        lambda **kwargs: box.BoxPresenter(box=None, **kwargs),
    )
    monkeypatch.setattr(
        daemon.profile_window, "build", lambda **_: NoProfileWindow()
    )


def _build(monkeypatch: pytest.MonkeyPatch, *, pasting: bool, focus=None):  # noqa: ANN001, ANN202
    _no_drawing(monkeypatch)
    cfg = Config._defaults()
    cfg.paste_into_focused_window = pasting
    return daemon._what_the_user_sees(
        cfg,
        delivery=FakeDelivery(),
        notifier=FakeNotifier(),
        focus=focus,
    )


def test_the_box_is_what_tersio_builds_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The ticket's default, at the one line that decides it."""
    presenter = _build(monkeypatch, pasting=False)

    assert isinstance(presenter, box.BoxPresenter)


def test_the_setting_puts_the_paster_back(monkeypatch: pytest.MonkeyPatch) -> None:
    """The ticket's sixth criterion: with the setting on, today's behaviour."""
    presenter = _build(monkeypatch, pasting=True)

    assert isinstance(presenter, PastingPresenter)


def test_the_paster_still_gets_the_focus_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """*focus guard included* is written into the criterion, so it is checked.

    The guard is what makes pasting safe at all, and a setting that turned
    pasting on without it would be worse than the arrangement this ticket
    replaced.
    """
    guard = FakeFocusGuard()
    presenter = _build(monkeypatch, pasting=True, focus=guard)

    assert presenter._focus is guard


def test_it_is_one_or_the_other_never_both(monkeypatch: pytest.MonkeyPatch) -> None:
    """A box that then pasted would deliver the same dictation twice."""
    boxed = _build(monkeypatch, pasting=False)
    pasting = _build(monkeypatch, pasting=True)

    assert not isinstance(boxed, PastingPresenter)
    assert not isinstance(pasting, box.BoxPresenter)


def test_turning_pasting_on_is_said_out_loud(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A Tersio that puts text into windows says so once, where it can be read.

    The default says nothing, because the box is visible on screen and needs no
    announcement; the setting is the one that changes what happens to somebody
    else's document.
    """
    with caplog.at_level(logging.INFO, logger="tersio.daemon"):
        _build(monkeypatch, pasting=True)

    assert "paste_into_focused_window is on" in caplog.text


def test_the_sign_goes_in_front_of_whichever_was_built(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The overlay wraps rather than replaces, and it does so either way.

    ``wrap`` is handed the presenter the setting chose, and what it returns is
    what the daemon uses — the hazard GitHub issue #62 pinned, restated here
    because the expression it pinned now has a branch in it.

    Turns red when ``daemon._what_the_user_sees`` returns the inner presenter
    instead of what ``overlay.wrap`` returned: the fake ``wrap`` hands back a
    distinct wrapper, and that wrapper is what must come out, for both
    settings of ``paste_into_focused_window``.
    """
    wrapped: list[object] = []
    wrappers: list[object] = []

    def recording_wrap(inner, **_):  # noqa: ANN001, ANN202
        wrapped.append(inner)
        wrapper = object()
        wrappers.append(wrapper)
        return wrapper

    monkeypatch.setattr(daemon.overlay, "wrap", recording_wrap)
    monkeypatch.setattr(
        daemon.box, "build", lambda **kwargs: box.BoxPresenter(box=None, **kwargs)
    )
    monkeypatch.setattr(
        daemon.profile_window, "build", lambda **_: NoProfileWindow()
    )
    cfg = Config._defaults()

    returned: list[object] = []
    for pasting in (False, True):
        cfg.paste_into_focused_window = pasting
        returned.append(
            daemon._what_the_user_sees(
                cfg,
                delivery=FakeDelivery(),
                notifier=FakeNotifier(),
                focus=None,
            )
        )

    assert isinstance(wrapped[0], box.BoxPresenter)
    assert isinstance(wrapped[1], PastingPresenter)
    assert returned[0] is wrappers[0]
    assert returned[1] is wrappers[1]


# ---------------------------------------------------------------------------
# Whether the focus guard is turned on at all — GitHub issue #85
#
# The same setting decides both halves.  With pasting off nothing would read
# the window a dictation was spoken into, so it is not read: no KWin script is
# loaded at start-up, and no window is read before the microphone opens.
# ---------------------------------------------------------------------------


class FakeGuard:
    """A focus guard that counts whether anybody asked it to turn on."""

    def __init__(self, starts: bool = True) -> None:
        self._starts = starts
        self.start_calls = 0

    async def start(self) -> bool:
        self.start_calls += 1
        return self._starts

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


def _guard_for(*, pasting: bool, guard: FakeGuard):  # noqa: ANN202
    cfg = Config._defaults()
    cfg.paste_into_focused_window = pasting
    reader = asyncio.run(daemon._window_reader_for(guard))
    return daemon._focus_guard_for(cfg, reader)


def test_the_box_path_reads_the_window_but_turns_no_guard_on() -> None:
    """GitHub issue #711 overturned "no reader, so no reading" (issue #85).

    The window is read at every press whatever the setting, so the reading is
    started with pasting off (one ``start()``); the *guard*, the part that
    refuses a paste, stays off.  Red if the guard comes on with pasting off
    (``is None`` fails) or the reading is not started (``start_calls == 1``
    fails, and every press then carries *unknown*).
    """
    guard = FakeGuard()

    assert _guard_for(pasting=False, guard=guard) is None
    assert guard.start_calls == 1


def test_turning_pasting_on_turns_the_focus_guard_on() -> None:
    """With a reader present, everything stays exactly as it was."""
    guard = FakeGuard()

    assert _guard_for(pasting=True, guard=guard) is guard
    assert guard.start_calls == 1


def test_a_guard_that_would_not_start_is_still_off() -> None:
    """A desktop that will not run the script is a Tersio without a guard.

    ``None`` rather than an object answering ``None`` to everything, which is
    what the caller has always passed on: the pipeline then skips the reading
    instead of paying for one per delivery that can never succeed.
    """
    guard = FakeGuard(starts=False)

    assert _guard_for(pasting=True, guard=guard) is None
    assert guard.start_calls == 1


def test_one_setting_decides_both_the_box_and_the_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The two halves must never disagree, and this is what says so.

    They are two functions reading one setting, and the pairing is the whole of
    GitHub issue #85: a box beside a live focus guard is the reading with no
    reader the ticket removed, and a paster beside no guard is pasting into
    whatever window happens to have focus when the text is ready.
    """
    for pasting in (False, True):
        presenter = _build(monkeypatch, pasting=pasting)
        guard = FakeGuard()
        turned_on = _guard_for(pasting=pasting, guard=guard) is not None

        assert isinstance(presenter, PastingPresenter) is turned_on, (
            f"paste_into_focused_window={pasting}: the presenter and the focus "
            "guard disagree about whether a window is read"
        )


def test_the_guard_being_off_by_default_is_said_out_loud(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A guard that is silently absent is worse than one openly missing.

    ``tersio/desktop/kde/focus.py`` says that about every way ``start()`` can fail;
    not being asked to start is one more way, and it says it here instead.
    """
    with caplog.at_level(logging.INFO, logger="tersio.daemon"):
        _guard_for(pasting=False, guard=FakeGuard())

    assert "focus guard is off" in caplog.text


# ---------------------------------------------------------------------------
# One judgment for one dictation (GitHub issue #42)
# ---------------------------------------------------------------------------

def test_the_box_writes_its_judgments_through_the_marker_it_was_given(
    monkeypatch: pytest.MonkeyPatch, tmp_path,  # noqa: ANN001
) -> None:
    """The box and the mark hotkey must reach the same object.

    Two of them is the confusion GitHub issue #42 removes: ``Ctrl+Alt+B`` would
    go on judging the last dictation the log wrote, while the box judged the one
    the user is looking at, and the two differ on every ending the box does not
    show.
    """
    _no_drawing(monkeypatch)
    marker = Marker(path=tmp_path / "empirics.jsonl")
    cfg = Config._defaults()
    cfg.paste_into_focused_window = False

    presenter = daemon._what_the_user_sees(
        cfg,
        delivery=FakeDelivery(),
        notifier=FakeNotifier(),
        focus=None,
        marker=marker,
    )

    assert presenter._marker is marker  # noqa: SLF001


def test_the_daemon_hands_the_box_and_the_hotkey_the_same_marker() -> None:
    """The wiring, read out of ``_serve`` rather than started.

    Starting the daemon here would need a bus, two portals and both surfaces;
    what has to be true is structural and can be read.  A ``marker=`` on one of
    the two calls and not the other, or two different names, is the divergence
    coming back.
    """
    source = (Path(daemon.__file__)).read_text(encoding="utf-8")
    serve = next(
        node
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "_serve"
    )

    given: dict[str, str] = {}
    for node in ast.walk(serve):
        if not isinstance(node, ast.Call):
            continue
        called = node.func
        name = (
            called.id
            if isinstance(called, ast.Name)
            else getattr(called, "attr", None)
        )
        if name == "to_thread" and node.args and isinstance(node.args[0], ast.Name):
            # The presenter is built in a worker thread and it has to stay
            # there (GitHub issue #62), so the builder arrives here as
            # ``asyncio.to_thread(_what_the_user_sees, ...)``.
            name = node.args[0].id
        if name not in ("_what_the_user_sees", "Dictation"):
            continue
        for keyword in node.keywords:
            if keyword.arg == "marker" and isinstance(keyword.value, ast.Name):
                given[name] = keyword.value.id

    assert set(given) == {"_what_the_user_sees", "Dictation"}, (
        "one of the two was built without a marker"
    )
    assert len(set(given.values())) == 1, (
        "the box and the mark hotkey were given two different markers"
    )
