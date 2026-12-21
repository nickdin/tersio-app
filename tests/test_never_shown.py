"""A stranded dictation and the judgment surface (GitHub issues #152 and #102).

Two tickets share this file because both are about the same road: a dictation
whose hotkey release was lost, and the presenter it is handed to.

**#152.**  A stranded dictation used to go through ``_ClipboardOnlyPresenter``
always, and so never reached the box — no copy button, no edit field, no
thumbs-down — even when pasting was off and there was no paste to prevent.
Now the setting ``paste_into_focused_window`` decides: off, the ordinary
presenter (the box); on, the clipboard-only wrapper stays, because a stranded
dictation must never be pasted while its modifier may still be held.

**#102.**  Every dictation that was never put in front of the user to judge
ends with the fifth judgment, ``never_shown``, on a second line pointing at the
first.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import numpy as np
import pytest

from cleanupsources import FakeCleanupSource
from desktops import NoProfileWindow
from tersio import daemon, emplog, pipeline
from tersio.config import Config
from tersio.present import Delivered, FinishedDictation, PastingPresenter
from tersio.shortcuts import Gesture, default_shortcuts
from tersio.verdict import Marker

CLEANED_KEY, RAW_KEY, _MARK_KEY, _TRANSLATE_KEY, _REVISE_KEY = (s.id for s in default_shortcuts())


class _Recorder:
    """Records for one stop and hands back a second of audio."""

    def start(self) -> None:
        return None

    #: What the real recorder reports after a stop; the daemon reads it (#271).
    microphone_lost_after_s = None

    def stop(self):  # noqa: ANN201
        return np.full(16000, 0.3, dtype=np.float32)

    def close(self) -> None:
        return None


class _Notifier:
    def __init__(self) -> None:
        self.said: list[str] = []

    async def start(self) -> None:
        return None

    async def say(self, message: str) -> None:
        self.said.append(message)

    async def stay(self, message: str) -> None:
        self.said.append(message)


class _Delivery:
    """The clipboard and the keystroke, kept apart so a paste can be spotted."""

    def __init__(self) -> None:
        self.pasted: list[str] = []
        self.copied: list[str] = []

    async def deliver(self, text: str) -> None:
        self.pasted.append(text)

    async def copy(self, text: str) -> None:
        self.copied.append(text)


class _Box:
    """A presenter that shows a box: whatever it is handed is 'in the box'."""

    def __init__(self) -> None:
        self.shown: list[str] = []
        self.stamps: list[str | None] = []

    async def listening(self) -> None:
        return None

    async def transcribing(self) -> None:
        return None

    async def cleaning(self) -> None:
        return None

    async def translating(self) -> None:
        return None

    async def present(self, dictation: FinishedDictation) -> Delivered:
        self.shown.append(dictation.text)
        return Delivered(pasted=False, boxed=True)

    async def ended(self) -> None:
        return None

    async def recorded(self, stamp: str | None) -> None:
        self.stamps.append(stamp)


def _stranded(*, pasting: bool, mode_key: str = RAW_KEY):  # noqa: ANN202
    """Drive one stranded dictation through a Dictation with a fake pipeline.

    The fake pipeline hands the text to whichever presenter the daemon gave it,
    the way the real one does, and returns the outcome that presenter's
    delivery earns.
    """
    cfg = Config._defaults()
    cfg.paste_into_focused_window = pasting
    box = _Box()
    delivery = _Delivery()
    notifier = _Notifier()
    seen: list[object] = []

    async def fake_process(audio, mode, **kwargs):  # noqa: ANN001, ANN202
        presenter = kwargs["presenter"]
        seen.append(presenter)
        delivered = await presenter.present(
            FinishedDictation(text="hej", mode=mode)
        )
        return "boxed_raw" if delivered.boxed else "clipboard_raw"

    obj = daemon.Dictation(
        cfg=cfg,
        recorder=_Recorder(),
        transcriber=object(),
        cleanup=FakeCleanupSource(lambda _cfg: object()),
        presenter=box,
        delivery=delivery,
        notifier=notifier,
        focus=None,
    )
    obj.attach(type("L", (), {"reset": lambda self, _id: None})())
    original = pipeline.process
    pipeline.process = fake_process  # type: ignore[assignment]
    try:

        async def drive() -> None:
            await obj.on_gesture(mode_key, Gesture.START)
            await obj.on_gesture(mode_key, Gesture.STOP_STRANDED)

        asyncio.run(drive())
    finally:
        pipeline.process = original  # type: ignore[assignment]
    return seen, box, delivery, notifier


# ---------------------------------------------------------------------------
# #152 — where a stranded dictation goes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("key", [CLEANED_KEY, RAW_KEY])
def test_a_stranded_dictation_with_pasting_off_is_shown_in_the_box(key: str) -> None:
    """The box gets the text, and it is not left on the clipboard instead."""
    seen, box, delivery, _ = _stranded(pasting=False, mode_key=key)

    assert box.shown == ["hej"], "the stranded dictation never reached the box"
    assert seen[0]._inner is box, "the box is not the presenter it was given"  # noqa: SLF001
    assert delivery.copied == [], "the text went to the clipboard as well"
    assert delivery.pasted == []
    assert not isinstance(
        seen[0]._inner, daemon._ClipboardOnlyPresenter  # noqa: SLF001
    ), "a stranded dictation with pasting off still took the clipboard-only road"


@pytest.mark.parametrize("pasting", [False, True])
def test_a_stranded_dictation_still_says_it_was_finished_for_the_user(
    pasting: bool,
) -> None:
    """The notice about the lost release stays on both roads."""
    _, _, _, notifier = _stranded(pasting=pasting)

    assert any(
        "was finished for you" in line and "never reported a release" in line
        for line in notifier.said
    ), notifier.said


# ---------------------------------------------------------------------------
# #102 — a dictation nobody was shown ends with the fifth judgment
# ---------------------------------------------------------------------------
#
# The word is about the judgment surface, not about delivery: a pasted
# dictation reached the user and a stranded one reached the clipboard, and
# neither was ever put in front of the user to judge.  It is written **late** —
# when a newer dictation is logged, or at shutdown — so that ``Ctrl+Alt+B``
# pressed in the meantime still judges the dictation first and the dictation
# then ends in exactly one judgment.


def _verdicts(path: Path) -> list[tuple[str, str]]:
    """``(dictation, verdict)`` for every judgment line, in the order written."""
    if not path.exists():
        return []
    lines = [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines()]
    return [(ln["dictation"], ln["verdict"]) for ln in lines if ln.get("kind") == "verdict"]


def test_the_fifth_judgment_is_spelled_never_shown() -> None:
    """The spelling the mirror counts; changing it silently splits the record."""
    assert emplog.VERDICT_NEVER_SHOWN == "never_shown"
    assert emplog.VERDICT_NEVER_SHOWN in emplog.JUDGMENTS
    assert len(emplog.JUDGMENTS) == 5


def test_it_is_written_as_a_second_line_and_the_first_is_untouched(
    tmp_path: Path,
) -> None:
    path = tmp_path / "empirics.jsonl"
    path.write_text('{"timestamp": "A", "kind": "dictation"}\n', encoding="utf-8")

    assert emplog.write_verdict(
        dictation="A", verdict=emplog.VERDICT_NEVER_SHOWN, path=path
    )

    first, second = path.read_text(encoding="utf-8").splitlines()
    assert first == '{"timestamp": "A", "kind": "dictation"}'
    assert json.loads(second)["verdict"] == "never_shown"
    assert json.loads(second)["dictation"] == "A"


def test_a_pasted_dictation_ends_never_shown_when_the_next_one_is_logged(
    tmp_path: Path,
) -> None:
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)
    presenter = PastingPresenter(delivery=_Delivery(), marker=marker)

    marker.remember("A")
    asyncio.run(presenter.recorded("A"))
    assert _verdicts(path) == [], "written before the user could judge it"

    marker.remember("B")
    assert _verdicts(path) == [("A", "never_shown")]


def test_ctrl_alt_b_judging_a_pasted_dictation_first_means_no_never_shown(
    tmp_path: Path,
) -> None:
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)
    presenter = PastingPresenter(delivery=_Delivery(), marker=marker)

    marker.remember("A")
    asyncio.run(presenter.recorded("A"))
    assert marker.mark().written
    marker.remember("B")
    marker.flush_never_shown()

    assert _verdicts(path) == [("A", "wrong")]


def test_the_last_dictation_of_a_run_is_settled_at_shutdown(tmp_path: Path) -> None:
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)
    presenter = PastingPresenter(delivery=_Delivery(), marker=marker)

    marker.remember("A")
    asyncio.run(presenter.recorded("A"))
    marker.flush_never_shown()
    marker.flush_never_shown()  # a second flush writes nothing more

    assert _verdicts(path) == [("A", "never_shown")]


def test_a_stranded_dictation_on_the_clipboard_road_ends_never_shown(
    tmp_path: Path,
) -> None:
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)
    presenter = daemon._ClipboardOnlyPresenter(  # noqa: SLF001
        _Box(), _Delivery(), marker=marker
    )

    marker.remember("A")
    asyncio.run(presenter.recorded("A"))
    marker.flush_never_shown()

    assert _verdicts(path) == [("A", "never_shown")]


def test_a_dictation_the_log_could_not_write_is_not_judged(tmp_path: Path) -> None:
    """A ``None`` stamp has no line to point at."""
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)
    presenter = PastingPresenter(delivery=_Delivery(), marker=marker)

    asyncio.run(presenter.recorded(None))
    marker.flush_never_shown()

    assert _verdicts(path) == []


def test_the_daemon_hands_the_pasting_presenter_the_marker_it_judges_with(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One marker, or the deferred judgment is never flushed by anyone."""
    # The sign is a drawing; nothing in the suite may open it.
    monkeypatch.setattr(daemon.overlay, "wrap", lambda inner, **_: inner)
    monkeypatch.setattr(daemon.box, "build", lambda **_kwargs: _Box())
    monkeypatch.setattr(
        daemon.profile_window, "build", lambda **_: NoProfileWindow()
    )
    cfg = Config._defaults()
    cfg.paste_into_focused_window = True
    marker = Marker()
    presenter = daemon._what_the_user_sees(  # noqa: SLF001
        cfg, delivery=_Delivery(), notifier=_Notifier(), focus=None, marker=marker
    )
    inner = getattr(presenter, "_inner", presenter)
    assert isinstance(inner, PastingPresenter)
    assert inner._marker is marker  # noqa: SLF001
