"""What the record, the History and a second send say about a revision
(GitHub issues #664, #665, #666, #668 and #670, spec #624).

The parts are ``test_revision_key``'s: the daemon receiving the key, the real
box presenter over a fake drawing, a fake engine and the real record.
"""

from __future__ import annotations

import asyncio
import functools
from pathlib import Path

import pytest

from cleanupsources import always
from desktops import NoProfileWindow, fake_detect  # noqa: F401 — the daemon tests' guard looks for it
from test_box import FakeDelivery
from test_cap_ends_dictation import _settle, _until
from test_revision_key import REVISE, REVISED_TEXT, FakeEngine, Parts, _lines
from test_own_server import _cfg, _FakeHttpx
from test_revision_key import SPOKEN, _messages
from test_revision_pasted import Pasting
from test_revision_typed_instruction import Typing
from test_tray_in_the_daemon import _fake_the_whole_desktop, _wait_until
from tersio import box, cleanup, daemon, emplog, history, mirror, present, revision
from tersio.audio import RecorderError
from tersio.cleanup import CleanerError
from tersio.revision_reply import Refusal, Revised


def _judgment_lines(tmp_path: Path) -> list[dict]:
    return [ln for ln in _lines(tmp_path) if ln.get("kind") == "verdict"]


def _box_fails_at_the_result(parts: Parts) -> None:
    """The box draws the marked text and then cannot draw the revised one."""

    class Meanwhile(FakeEngine):
        def revise(self, text: str, instruction: str):  # noqa: ANN201
            parts.drawing.appears = False
            return super().revise(text, instruction)

    parts.engine = Meanwhile()  # what the source builds at the press


def _revise_once(parts: Parts) -> None:
    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.tap(REVISE, 3.0)
        await _settle()
        parts.marker.flush_never_shown()

    asyncio.run(go())


def _rows() -> int:
    # Asked at the call, so that the wall's replacement is the one that answers.
    record = mirror.read_record(emplog.log_path())
    return len(history.build(record, record.revisions[0].when).rows)


# --- #670: a second send to an engine that is still down ------------------------


UNREACHABLE = "The engine could not be reached. Press Enter to try again."


def _on_the_own_server(parts: Parts, monkeypatch: pytest.MonkeyPatch) -> _FakeHttpx:
    """The real cleanup source on the ``own-server`` road, over a pretend client
    whose chat calls fail: nothing leaves the machine."""
    fake = _FakeHttpx(chat=_FakeHttpx.RequestError("connection refused"))
    monkeypatch.setattr(cleanup, "_import_httpx", lambda: fake)
    own = _cfg()
    for name in ("cleanup_provider", "cleanup_address", "cleanup_model"):
        setattr(parts.cfg, name, getattr(own, name))
    parts.revisions._cleanup = cleanup.CleanupSource(parts.cfg)
    return fake


def _send_twice(parts: Parts, meanwhile=lambda: None) -> None:  # noqa: ANN001
    async def go() -> None:
        await parts.tap(REVISE, 1.0)
        await parts.tap(REVISE, 3.0)
        await _until(lambda: len(_messages(parts)) == 1)
        await _settle()
        meanwhile()
        parts.drawing.shown[-1][2].entered(SPOKEN)
        await _until(lambda: len(_messages(parts)) == 2)
        await _settle()

    asyncio.run(go())


@pytest.mark.parametrize("road", ["anthropic", "own-server"])
def test_enter_after_a_failure_sends_again_and_writes_a_second_line_on_every_road(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, road: str
) -> None:
    """Breaks if an own server that is still down is told as *Cleanup is off*
    at the second send, or that send leaves no line of its own (#670)."""
    parts = Parts(engine=FakeEngine(error=CleanerError("down")))
    fake = _on_the_own_server(parts, monkeypatch) if road == "own-server" else None

    def server_goes() -> None:
        if fake is not None:
            fake.reachable = False

    _send_twice(parts, server_goes)

    assert _messages(parts) == [UNREACHABLE, UNREACHABLE]
    lines = [ln for ln in _lines(tmp_path) if ln.get("kind") == "revision"]
    assert [(ln["outcome"], ln["instruction_sent"]) for ln in lines] == [
        ("engine_unreachable", SPOKEN), ("engine_unreachable", SPOKEN),
    ]
    assert lines[1]["failure"]
    assert parts.notifier.said == []


def test_an_own_server_refusing_the_password_at_a_second_send_leaves_no_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Breaks if a refused password is told as an unreachable engine, or a line
    is written for a send that never left (#670)."""
    parts = Parts()
    fake = _on_the_own_server(parts, monkeypatch)

    def password_refused() -> None:
        fake.get_status = 401

    _send_twice(parts, password_refused)

    assert _messages(parts)[-1].startswith("Cleanup is off — nothing was delivered.")
    assert len([ln for ln in _lines(tmp_path) if ln.get("kind") == "revision"]) == 1


# --- #668: a box that cannot be drawn for the revised text is said -------------


def test_a_revised_text_whose_box_fails_is_said_and_the_old_box_comes_down(
    tmp_path: Path,
) -> None:
    """Breaks if nobody is told that the revised text is on the clipboard
    (#668), or the box with the marked text stays up."""
    parts = Parts()
    _box_fails_at_the_result(parts)

    _revise_once(parts)

    assert parts.delivery.copied == [REVISED_TEXT]
    assert parts.notifier.said == [box.BOX_FAILED]
    assert parts.drawing.hides == 1


def test_a_clipboard_that_refused_is_said_too(tmp_path: Path) -> None:
    """Breaks if a revised text that reached neither the box nor the clipboard
    is lost with nothing said (#668)."""
    parts = Parts()
    parts.delivery = FakeDelivery(copy_error=OSError("no clipboard"))
    parts.box._delivery = parts.delivery
    _box_fails_at_the_result(parts)

    _revise_once(parts)

    assert parts.notifier.said == [present.CLIPBOARD_UNREACHABLE]


# --- #666: a changed line is kept when the key replaces the box ----------------


def _redraw(typing: Typing) -> None:
    """What the drawing does with the field when a box has gone up."""
    layout = typing.parts.drawing.layouts[-1]
    typing.field.set_text(box.INSTRUCTION_FIELD, kept=layout.kept_line)


@pytest.mark.parametrize("trouble", ["silence", "transcription", "microphone"])
@pytest.mark.parametrize(
    ("change", "kept"),
    [(lambda e: e.type("!"), SPOKEN + "!"), (lambda e: e.set_text(""), "")],
    ids=["added-to", "emptied"],
)
def test_the_line_as_the_user_left_it_comes_back_after_nothing_is_heard(
    tmp_path: Path, trouble: str, change, kept: str  # noqa: ANN001
) -> None:
    """Breaks if the box after silence, a failed transcription or a failed
    microphone holds the instruction from before the user's changes (#666), or
    a line that was never sent reaches the record."""
    typing = Typing(engine=FakeEngine(Refusal("question", None)))
    parts = typing.parts

    async def go() -> None:
        await typing.tap()
        await parts.tap(REVISE, 3.0)
        await _until(lambda: len(parts.drawing.shown) == 2)
        await _settle()
        _redraw(typing)
        assert typing.entry.get_text() == SPOKEN
        change(typing.entry)
        await _settle()
        if trouble == "silence":
            parts.transcriber.text = ""
        elif trouble == "transcription":
            parts.transcriber.error = RuntimeError("no model")
        else:
            parts.recorder._start_error = RecorderError("no microphone")
        boxes = len(parts.drawing.shown)
        await parts.tap(REVISE, 10.0)
        _redraw(typing)
        if trouble != "microphone":
            await parts.tap(REVISE, 12.0)
        await _until(lambda: len(parts.drawing.shown) >= boxes + 2)
        await _settle()

    asyncio.run(go())

    assert parts.drawing.layouts[-1].kept_line == kept
    assert [ln["instruction_sent"] for ln in _lines(tmp_path)] == [SPOKEN]


# --- #665: the listeners are told of a revision's line -------------------------


def _listening(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> "list[tuple[str | None, int, bool]]":
    """Have every flow built from here on tell a listener: each telling notes
    the stamp, and how many revision lines and whether the recording were there
    at that moment."""
    told: "list[tuple[str | None, int, bool]]" = []

    def listener(stamp: "str | None") -> None:
        lines = [ln for ln in _lines(tmp_path) if ln.get("kind") == "revision"]
        told.append((stamp, len(lines), bool(list(tmp_path.rglob("*.wav")))))

    monkeypatch.setattr(
        revision, "Revisions", functools.partial(revision.Revisions, logged=listener)
    )
    return told


@pytest.mark.parametrize(
    "reply", [Revised(REVISED_TEXT), Refusal("question", None)], ids=["revised", "refused"]
)
def test_the_listeners_are_told_once_a_revisions_line_and_recording_are_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reply: object
) -> None:
    """Breaks if a revision tells nobody (#665), tells before its line or its
    recording is on the disk, or only a revised text is told."""
    told = _listening(monkeypatch, tmp_path)
    parts = Parts(engine=FakeEngine(reply))

    _revise_once(parts)

    [line] = [ln for ln in _lines(tmp_path) if ln.get("kind") == "revision"]
    assert told == [(line["timestamp"], 1, True)]


def test_the_listeners_are_told_of_a_pasted_revision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Breaks if a pasted revision, which is judged only later, announces
    nothing, so an open History does not list it (#665)."""
    told = _listening(monkeypatch, tmp_path)
    pasting = Pasting(monkeypatch)

    async def go() -> None:
        await pasting.revise("spoken")
        await _settle()
        await _until(lambda: bool(pasting.keyboard.pasted))

    asyncio.run(go())

    assert len(told) == 1


def test_the_daemon_hands_the_flow_its_own_logged_listeners(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Breaks if the daemon builds the flow without a way to tell
    ``Dictation.logged_listeners``, which the History's list is one of (#665)."""
    started = _fake_the_whole_desktop(monkeypatch)
    monkeypatch.setattr(daemon, "CleanupSource", always())
    monkeypatch.setattr(daemon.profile_window, "build", lambda **_: NoProfileWindow())
    built: dict = {}
    flow, dictation_class = revision.Revisions, daemon.Dictation

    def build_flow(**kwargs: object):  # noqa: ANN202
        built["logged"] = kwargs.get("logged")
        return flow(**kwargs)  # type: ignore[arg-type]

    def build_dictation(**kwargs: object):  # noqa: ANN202
        built["dictation"] = dictation_class(**kwargs)  # type: ignore[arg-type]
        return built["dictation"]

    monkeypatch.setattr(revision, "Revisions", build_flow)
    monkeypatch.setattr(daemon, "Dictation", build_dictation)
    told: "list[str]" = []

    async def drive() -> None:
        run = asyncio.create_task(daemon.run())
        try:
            await _wait_until(lambda: bool(started.trays), "the tray was built")
            built["dictation"].logged_listeners.append(told.append)
            assert built["logged"] is not None
            built["logged"]("a stamp")
        finally:
            run.cancel()
            try:
                await run
            except asyncio.CancelledError:
                pass

    asyncio.run(drive())

    assert told == ["a stamp"]


# --- #664: the clipboard road is on the record ----------------------------------


def test_a_revised_text_on_the_clipboard_is_filed_so_and_keeps_its_row(
    tmp_path: Path,
) -> None:
    """Breaks if the never-shown line of a revision whose box could not be drawn
    does not say its text is on the clipboard, or the row goes when it is filed."""
    parts = Parts()
    _box_fails_at_the_result(parts)

    _revise_once(parts)

    assert parts.delivery.copied == [REVISED_TEXT]
    [line] = _judgment_lines(tmp_path)
    assert (line["verdict"], line.get("clipboard")) == ("never_shown", True)
    assert "pasted" not in line
    assert _rows() == 1


def test_a_clipboard_that_refused_leaves_no_mark_and_no_row(tmp_path: Path) -> None:
    """Breaks if the line says the text is on the clipboard when the clipboard
    would not take it, or a row is listed for a text the user never got."""
    parts = Parts()
    parts.delivery = FakeDelivery(copy_error=OSError("no clipboard"))
    parts.box._delivery = parts.delivery
    _box_fails_at_the_result(parts)

    _revise_once(parts)

    [line] = _judgment_lines(tmp_path)
    assert line["verdict"] == "never_shown"
    assert "clipboard" not in line
    assert _rows() == 0
