"""Findings #155, #156, #167 and #168 against the fifth judgment (#102, #152).

**#155.**  ``never_shown`` was noted by two presenters, one each for pasting and
for a stranded dictation.  A third road — a box that could not be drawn, or a
presenter that raised and the pipeline put the text on the clipboard itself —
reached no box and filed nothing, so the record read it as a judgment that
failed to be recorded.  The rule now lives where the delivery is known: any
delivered dictation that was not shown in a box.

**#156.**  A Quit landing between the paste and the log line must still end the
dictation ``never_shown``, exactly once, and never beside a judgment already
written for it.

**#167 and #168.**  A stranded dictation is driven through the real roads: the
presenter ``_what_the_user_sees`` builds, and the real ``pipeline.process``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path

import numpy as np
import pytest

from cleanupsources import FakeCleanupSource
from desktops import NoProfileWindow, fake_detect  # noqa: F401  (imported for its side of the suite's walls)
from test_box import FakeBox, FakeDelivery, FakeNotifier
from tersio import box, daemon, emplog, pipeline
from tersio.config import Config
from tersio.present import FinishedDictation
from tersio.shortcuts import Gesture, default_shortcuts
from tersio.verdict import Marker

CLEANED_KEY, RAW_KEY, _MARK_KEY, _TRANSLATE_KEY, _REVISE_KEY = (s.id for s in default_shortcuts())


def _verdicts(path: Path) -> list[tuple[str, str]]:
    if not path.exists():
        return []
    lines = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines()]
    return [(ln["dictation"], ln["verdict"]) for ln in lines if ln.get("kind") == "verdict"]


def _record() -> daemon._InFlight:  # noqa: SLF001
    return daemon._InFlight(mode="raw", samples=1, captured=time.monotonic())  # noqa: SLF001


def _noting(inner, marker: Marker):  # noqa: ANN001, ANN202
    return daemon._DeliveryNotingPresenter(inner, _record(), marker=marker)  # noqa: SLF001


def _dictation(text: str = "hej") -> FinishedDictation:
    return FinishedDictation(text=text, mode="raw")


# ---------------------------------------------------------------------------
# #155 — the delivery decides, not each presenter
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "drawing",
    [
        FakeBox(show_error=RuntimeError("no display")),
        FakeBox(appears=False),
        None,
    ],
    ids=["show-raises", "draw-fails", "no-drawing"],
)
def test_a_box_that_could_not_be_drawn_ends_never_shown(
    tmp_path: Path, drawing: FakeBox | None
) -> None:
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)
    inner = box.BoxPresenter(
        delivery=FakeDelivery(), notifier=FakeNotifier(), box=drawing, marker=marker
    )
    presenter = _noting(inner, marker)

    async def go() -> None:
        delivered = await presenter.present(_dictation())
        assert not delivered.boxed
        marker.remember("A")
        await presenter.recorded("A")
        marker.remember("B")

    asyncio.run(go())

    assert _verdicts(path) == [("A", "never_shown")]


def test_a_presenter_that_raised_leaves_a_dictation_that_ends_never_shown(
    tmp_path: Path,
) -> None:
    """The pipeline puts the text on the clipboard itself; nothing was shown."""
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)

    class Raises:
        async def listening(self) -> None: ...
        async def transcribing(self) -> None: ...
        async def cleaning(self) -> None: ...
        async def translating(self) -> None: ...
        async def ended(self) -> None: ...
        async def recorded(self, stamp: str | None) -> None: ...

        async def present(self, dictation: FinishedDictation):  # noqa: ANN202
            raise RuntimeError("the drawing fell over")

    presenter = _noting(Raises(), marker)

    async def go() -> None:
        with pytest.raises(RuntimeError):
            await presenter.present(_dictation())
        marker.remember("A")
        await presenter.recorded("A")
        marker.remember("B")

    asyncio.run(go())

    assert _verdicts(path) == [("A", "never_shown")]


def test_a_dictation_in_a_box_is_not_never_shown(tmp_path: Path) -> None:
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)
    drawing = FakeBox()
    inner = box.BoxPresenter(
        delivery=FakeDelivery(), notifier=FakeNotifier(), box=drawing, marker=marker
    )
    presenter = _noting(inner, marker)

    async def go() -> None:
        delivered = await presenter.present(_dictation())
        assert delivered.boxed
        marker.remember("A")
        await presenter.recorded("A")
        marker.remember("B")
        marker.flush_never_shown()

    asyncio.run(go())

    assert ("A", "never_shown") not in _verdicts(path)


# ---------------------------------------------------------------------------
# #156 — the shutdown filing, driven, and a Quit inside the gap
# ---------------------------------------------------------------------------


class _Closable:
    def close(self) -> None:
        return None


class _AsyncClosable:
    async def close(self) -> None:
        return None


def _quit(dictation: daemon.Dictation | None, notifier) -> None:  # noqa: ANN001
    asyncio.run(
        daemon._report_and_shut_down(  # noqa: SLF001
            dictation=dictation,
            notifier=notifier,
            release=lambda: None,
            recorder=_Closable(),  # type: ignore[arg-type]
            focus=_AsyncClosable(),  # type: ignore[arg-type]
        )
    )


def _dictation_object(marker: Marker) -> daemon.Dictation:
    obj = daemon.Dictation(
        cfg=Config._defaults(),
        recorder=object(),
        transcriber=object(),
        cleanup=FakeCleanupSource(lambda _cfg: object()),
        presenter=object(),
        delivery=FakeDelivery(),
        notifier=FakeNotifier(),
        focus=None,
        marker=marker,
    )
    return obj


def test_quitting_files_the_waiting_never_shown(tmp_path: Path) -> None:
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)
    marker.remember("A")
    marker.never_shown("A")

    _quit(_dictation_object(marker), FakeNotifier())

    assert _verdicts(path) == [("A", "never_shown")]


def test_a_quit_before_the_log_line_still_files_once_the_line_exists(
    tmp_path: Path,
) -> None:
    """Paste, Quit, then the note: the notification round trip is that wide."""
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)
    marker.remember("A")

    _quit(_dictation_object(marker), FakeNotifier())
    assert _verdicts(path) == []

    marker.never_shown("A")  # the pipeline's ``recorded`` arriving late

    assert _verdicts(path) == [("A", "never_shown")]


def test_a_late_note_is_never_filed_twice(tmp_path: Path) -> None:
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)
    marker.remember("A")
    _quit(_dictation_object(marker), FakeNotifier())

    marker.never_shown("A")
    marker.never_shown("A")
    marker.flush_never_shown()

    assert _verdicts(path) == [("A", "never_shown")]


def test_a_late_note_never_lands_beside_a_judgment_already_written(
    tmp_path: Path,
) -> None:
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)
    marker.remember("A")
    assert marker.mark().written  # Ctrl+Alt+B on the pasted dictation
    _quit(_dictation_object(marker), FakeNotifier())

    marker.never_shown("A")

    assert _verdicts(path) == [("A", "wrong")]


# ---------------------------------------------------------------------------
# #167 — a stranded dictation, pasting on, through the road the code produces
# ---------------------------------------------------------------------------


class _Recorder:
    def start(self) -> None:
        return None

    #: What the real recorder reports after a stop; the daemon reads it (#271).
    microphone_lost_after_s = None

    def stop(self):  # noqa: ANN201
        return np.full(16000, 0.3, dtype=np.float32)

    def close(self) -> None:
        return None


def test_a_stranded_dictation_with_pasting_on_ends_never_shown_through_the_real_presenter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pasting on: ``_what_the_user_sees`` builds the presenter, ``_finish`` wraps it."""
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)
    cfg = Config._defaults()
    cfg.paste_into_focused_window = True
    delivery = FakeDelivery()
    notifier = FakeNotifier()
    monkeypatch.setattr(daemon.overlay, "wrap", lambda inner, **_: inner)
    monkeypatch.setattr(
        daemon.box,
        "build",
        lambda **_kw: pytest.fail("pasting is on: no box may be built"),
    )
    monkeypatch.setattr(
        daemon.profile_window, "build", lambda **_: NoProfileWindow()
    )
    presenter = daemon._what_the_user_sees(  # noqa: SLF001
        cfg, delivery=delivery, notifier=notifier, focus=None, marker=marker
    )
    stamps = iter(["A", "B"])

    async def fake_process(audio, mode, **kwargs):  # noqa: ANN001, ANN202
        p = kwargs["presenter"]
        delivered = await p.present(FinishedDictation(text="hej", mode=mode))
        stamp = next(stamps)
        marker.remember(stamp)
        await p.recorded(stamp)
        return "clipboard_raw" if not delivered.pasted else "pasted_raw"

    obj = daemon.Dictation(
        cfg=cfg,
        recorder=_Recorder(),
        transcriber=object(),
        cleanup=FakeCleanupSource(lambda _cfg: object()),
        presenter=presenter,
        delivery=delivery,
        notifier=notifier,
        focus=None,
        marker=marker,
    )
    obj.attach(type("L", (), {"reset": lambda self, _id: None})())
    monkeypatch.setattr(pipeline, "process", fake_process)

    async def drive() -> None:
        await obj.on_gesture(RAW_KEY, Gesture.START)
        await obj.on_gesture(RAW_KEY, Gesture.STOP_STRANDED)
        await obj.on_gesture(RAW_KEY, Gesture.START)
        await obj.on_gesture(RAW_KEY, Gesture.STOP_STRANDED)

    asyncio.run(drive())

    assert _verdicts(path) == [("A", "never_shown")]


# ---------------------------------------------------------------------------
# #168 — a stranded dictation's outcome, through the real pipeline
# ---------------------------------------------------------------------------


from test_pipeline import FakeTranscriber  # noqa: E402


def test_a_stranded_dictation_with_pasting_off_is_logged_boxed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real ``pipeline.process``, the real presenter, the log's own line."""
    path = tmp_path / "empirics.jsonl"
    monkeypatch.setattr(emplog, "log_path", lambda: path)
    cfg = Config._defaults()
    cfg.paste_into_focused_window = False
    marker = Marker(path=path)
    drawing = FakeBox()
    delivery = FakeDelivery()
    notifier = FakeNotifier()
    presenter = box.BoxPresenter(
        delivery=delivery, notifier=notifier, box=drawing, marker=marker
    )
    obj = daemon.Dictation(
        cfg=cfg,
        recorder=_Recorder(),
        transcriber=FakeTranscriber(),
        cleanup=FakeCleanupSource(lambda _cfg: object()),
        presenter=presenter,
        delivery=delivery,
        notifier=notifier,
        focus=None,
        marker=marker,
    )
    obj.attach(type("L", (), {"reset": lambda self, _id: None})())

    async def drive() -> None:
        await obj.on_gesture(RAW_KEY, Gesture.START)
        await obj.on_gesture(RAW_KEY, Gesture.STOP_STRANDED)

    asyncio.run(drive())

    entries = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines()]
    dictations = [e for e in entries if e.get("kind", "dictation") == "dictation"]
    assert [d["outcome"] for d in dictations] == ["boxed_raw"], dictations
    assert len(drawing.shown) == 1, "the stranded text never reached the box"


def test_the_one_setting_guard_reads_finish_too() -> None:
    """``Dictation._finish`` reads the same setting ``_what_the_user_sees`` does."""
    source = Path(daemon.__file__).read_text(encoding="utf-8")
    start = source.index("async def _finish")
    finish = source[start : source.index("\n    async def ", start + 10)]
    assert "paste_into_focused_window" in finish
    assert "_ClipboardOnlyPresenter(" in finish
