"""The box's close runs on two threads (GitHub issue #104).

``Dictation._mark_wrong`` runs :meth:`tersio.verdict.Marker.mark` in a worker
thread, and ``mark`` calls the box's close from there once the judgment is on
disk.  The event loop meanwhile may already be presenting the next dictation.
A close that belonged to the *old* box must not undo the *new* one: the box on
screen would then be a box the presenter believes is not standing, and every
press on it would record nothing.

Driven at the ``tests/test_box.py`` seam — a fake drawing, a real
:class:`~tersio.verdict.Marker` over a log in ``tmp_path``.
"""

from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path

from test_box import FakeBox, FakeDelivery, FakeNotifier, _dictation, _settle_all

from tersio import box
from tersio.verdict import Marker


def _verdicts(path: Path) -> list[tuple[str, str]]:
    if not path.exists():
        return []
    lines = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    return [(x["dictation"], x["verdict"]) for x in lines if x.get("kind") == "verdict"]


def _wired(tmp_path: Path):  # noqa: ANN202
    path = tmp_path / "empirics.jsonl"
    drawing = FakeBox()
    marker = Marker(path=path)
    presenter = box.BoxPresenter(
        delivery=FakeDelivery(), notifier=FakeNotifier(), box=drawing, marker=marker
    )
    return presenter, drawing, marker, path


def test_a_close_from_the_mark_thread_landing_after_a_newer_box_leaves_it_judgeable(
    tmp_path: Path,
) -> None:
    presenter, drawing, marker, path = _wired(tmp_path)
    judgment_on_disk = threading.Event()
    let_the_close_run = threading.Event()
    real_write = marker._write

    def write_then_wait(target):  # noqa: ANN001, ANN202
        written = real_write(target)
        # The window of the ticket: the judgment is written, the close has not
        # yet been called, and the event loop presents the next dictation.
        judgment_on_disk.set()
        assert let_the_close_run.wait(5)
        return written

    marker._write = write_then_wait  # type: ignore[method-assign]

    async def go() -> None:
        await presenter.present(_dictation("first"))
        await presenter.recorded("stamp-1")
        worker = threading.Thread(target=marker.mark)
        worker.start()
        assert await asyncio.to_thread(judgment_on_disk.wait, 5)
        await presenter.present(_dictation("second"))
        await presenter.recorded("stamp-2")
        let_the_close_run.set()
        await asyncio.to_thread(worker.join, 5)
        # The user judges the box they can see.
        drawing.press_wrong()
        await _settle_all()

    asyncio.run(go())

    assert _verdicts(path) == [("stamp-1", "wrong"), ("stamp-2", "wrong")]


def test_the_close_still_works_with_the_event_loop_gone(tmp_path: Path) -> None:
    presenter, drawing, marker, path = _wired(tmp_path)

    async def go() -> None:
        await presenter.present(_dictation("only"))
        await presenter.recorded("stamp-1")

    asyncio.run(go())  # the loop is closed from here on

    assert marker.mark().written is True
    assert drawing.hides == 1
    assert _verdicts(path) == [("stamp-1", "wrong")]
