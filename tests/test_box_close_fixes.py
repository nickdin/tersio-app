"""The three findings the wave-2 reviews filed against GitHub issue #104.

#104 bound the mark key's close to its box number and put the box's fields
under a lock.  These tests pin what that left open, each by pausing one thread
*between* two steps and running the other thread's step in the gap by hand, so
the interleaving is the same on every run:

* #175 / #184 — a dismiss press reads "this is the box on screen" on the GTK
  thread and only afterwards closes; a dictation finishing in between must not
  have its box hidden.
* #184 (second half) — a mark-key close refused because a newer box's show is
  in flight must still take the old box down when that show fails.
* #183 — the lock itself: replacing it with ``contextlib.nullcontext()`` must
  turn a test red.

Driven at the ``tests/test_box.py`` seam — a fake drawing, a real
:class:`~tersio.verdict.Marker` over a log in ``tmp_path``.
"""

from __future__ import annotations

import asyncio
import threading
from pathlib import Path

from test_box import FakeBox, FakeDelivery, FakeNotifier, _dictation
from test_box_close_threads import _verdicts

from tersio import box
from tersio.verdict import Marker

#: Long enough for a thread that is not blocked to finish, short enough that a
#: thread that *is* blocked (on the box's lock, by design) costs a fraction of
#: a second rather than a hang.
GAP_S = 0.5


class OrderedBox(FakeBox):
    """A :class:`FakeBox` that remembers the order of shows and hides.

    The order is the whole point: the drawing runs a hide queued behind a show
    *after* that show, so ``["show", "show", "hide"]`` is a new box that was
    drawn and then taken down.
    """

    def __init__(self, **kwargs) -> None:  # noqa: ANN003
        super().__init__(**kwargs)
        self.events: list[str] = []

    def show(self, text, note, buttons, *, mark=None, layout=None):  # noqa: ANN001, ANN201
        self.events.append("show")
        return super().show(text, note, buttons, mark=mark, layout=layout)

    def hide(self) -> None:
        self.events.append("hide")
        super().hide()


def _wired(tmp_path: Path, drawing: FakeBox):  # noqa: ANN202
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)
    presenter = box.BoxPresenter(
        delivery=FakeDelivery(), notifier=FakeNotifier(), box=drawing, marker=marker
    )
    return presenter, marker, path


def _run_in_thread(make_coroutine) -> threading.Thread:  # noqa: ANN001
    """Run a coroutine to the end on a thread of its own, event loop and all.

    The pause below happens while a thread may hold the box's lock, and the
    dictation racing it must be able to *block* on that lock without stopping
    the test's own thread.
    """
    thread = threading.Thread(target=lambda: asyncio.run(make_coroutine()))
    thread.start()
    return thread


async def _first_box(presenter: box.BoxPresenter) -> None:
    await presenter.present(_dictation("first"))
    await presenter.recorded("stamp-1")


async def _second_box(presenter: box.BoxPresenter) -> None:
    await presenter.present(_dictation("second"))
    await presenter.recorded("stamp-2")


def test_a_dismiss_pausing_between_its_check_and_its_close_does_not_hide_a_newer_box(
    tmp_path: Path, monkeypatch
) -> None:  # noqa: ANN001
    drawing = OrderedBox()
    presenter, marker, path = _wired(tmp_path, drawing)
    asyncio.run(_first_box(presenter))
    paused, resume = threading.Event(), threading.Event()
    dismiss_thread = threading.Thread(target=drawing.press_dismiss)

    real_logger = box.logger

    class Logger:
        """The gap: the dismiss logs on the GTK thread once it has decided the
        box is the one on screen, and before it closes.  It stops at its first
        line, whatever that line is, so the pause does not depend on wording."""

        def __getattr__(self, name):  # noqa: ANN001, ANN202
            real = getattr(real_logger, name)

            def call(*args, **kwargs):  # noqa: ANN002, ANN003, ANN202
                if threading.current_thread() is dismiss_thread and not paused.is_set():
                    paused.set()
                    assert resume.wait(10)
                return real(*args, **kwargs)

            return call

    monkeypatch.setattr(box, "logger", Logger())
    dismiss_thread.start()
    assert paused.wait(10)
    second = _run_in_thread(lambda: _second_box(presenter))
    # Done at once if nothing stops it; blocked on the box's lock if the
    # dismiss's check and close are one guarded step.
    second.join(GAP_S)
    resume.set()
    dismiss_thread.join(10)
    second.join(10)
    monkeypatch.undo()

    # A hide queued behind the second box's show is the second box, gone.
    assert drawing.events[-1] == "show"
    assert marker.mark().written is True
    assert _verdicts(path)[-1] == ("stamp-2", "wrong")


def test_the_lock_holds_a_dictation_back_while_a_close_is_between_its_check_and_its_writes(
    tmp_path: Path,
) -> None:
    drawing = OrderedBox()
    presenter, marker, path = _wired(tmp_path, drawing)
    asyncio.run(_first_box(presenter))
    paused, resume = threading.Event(), threading.Event()
    real_showing = marker.showing
    closing_thread: list[threading.Thread] = []

    def showing(stamp, **kwargs):  # noqa: ANN001, ANN003, ANN202
        # The close has passed its "is this the box on screen" check and has
        # cleared its own fields; it has not yet hidden anything.
        if stamp is None and closing_thread and not paused.is_set():
            if threading.current_thread() is closing_thread[0]:
                paused.set()
                assert resume.wait(10)
        return real_showing(stamp, **kwargs)

    marker.showing = showing  # type: ignore[method-assign]
    mark_thread = threading.Thread(target=marker.mark)
    closing_thread.append(mark_thread)
    mark_thread.start()
    assert paused.wait(10)
    second = _run_in_thread(lambda: _second_box(presenter))
    # Done at once without the lock; blocked on it while the close is mid-way.
    second.join(GAP_S)
    resume.set()
    mark_thread.join(10)
    second.join(10)

    assert drawing.events[-1] == "show"
    marker.showing = real_showing  # type: ignore[method-assign]
    assert marker.mark().written is True
    assert _verdicts(path) == [("stamp-1", "wrong"), ("stamp-2", "wrong")]


def test_a_close_refused_while_a_newer_show_is_in_flight_is_acted_on_when_that_show_fails(
    tmp_path: Path,
) -> None:
    class MarkedWhileShowing(OrderedBox):
        """The second box's show is in flight when the mark key judges the
        first box, and that show then fails."""

        marker: Marker

        def show(self, text, note, buttons, *, mark=None, layout=None):  # noqa: ANN001, ANN201
            confirm = super().show(text, note, buttons, mark=mark, layout=layout)
            if len(self.shown) < 2:
                return confirm

            def judged_then_failed(_timeout):  # noqa: ANN001, ANN202
                assert self.marker.mark().written is True
                return False

            return judged_then_failed

    drawing = MarkedWhileShowing()
    presenter, marker, path = _wired(tmp_path, drawing)
    drawing.marker = marker

    async def go() -> None:
        await _first_box(presenter)
        await presenter.present(_dictation("second"))

    asyncio.run(go())

    # Box 1 is judged `wrong`, and a judged box comes down.  The close that did
    # it was refused as stale while box 2 was numbered; box 2 never appeared,
    # so box 1 is the box on screen again and must not be left standing.
    assert _verdicts(path) == [("stamp-1", "wrong")]
    assert drawing.events == ["show", "show", "hide"]
