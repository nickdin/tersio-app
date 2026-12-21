"""Reading the text marked in any window, on KDE Plasma and on Hyprland (#626).

The read is the primary selection, taken with ``wl-paste --primary`` through
data control (``docs/research/reading-marked-text.md`` on branch
``research/reading-marked-text``).  It answers one of four ways: the text,
nothing marked, middle-click paste switched off (named as the desktop names
it), or unreadable with a reason.

Every helper process here is a fake served through the reader's ``spawn``
seam, and Hyprland's socket is a fake ``request``: no test starts a real
``wl-paste`` or ``kreadconfig6``, reaches the bus or a compositor.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

import pytest

from tersio.desktop import Marked, MarkedText, MiddleClickOff, NothingMarked, Unreadable
from tersio.desktop.hyprland import ipc
from tersio.desktop.hyprland import marked as hyprland_marked
from tersio.desktop.kde import marked as kde_marked

#: What ``wl-paste`` prints on standard error when the primary is empty
#: (wl-clipboard v2.3.0, ``src/wl-paste.c`` line 267).
NOTHING_IS_COPIED = b"Nothing is copied\n"

#: What ``wl-paste --type text`` prints when what is marked has no text type
#: (wl-clipboard v2.3.0, ``src/wl-paste.c`` lines 222-244).
NOT_TEXT = b'Clipboard content is not available as requested type "text"\n'


class FakeProc:
    """A helper process that answers with whatever the test tells it to."""

    def __init__(
        self,
        stdout: bytes = b"",
        stderr: bytes = b"",
        returncode: int = 0,
        hang: bool = False,
    ) -> None:
        self._stdout = stdout
        self._stderr = stderr
        self._returncode = returncode
        self.returncode: int | None = None
        self.hang = hang
        self.killed = False
        self.reaped = False

    async def communicate(self, stdin: bytes | None = None) -> tuple[bytes, bytes]:
        if self.hang:
            await asyncio.sleep(3600)
        self.returncode = self._returncode
        return self._stdout, self._stderr

    def kill(self) -> None:
        self.killed = True

    async def wait(self) -> int:
        self.reaped = True
        self.returncode = -9
        return -9


class FakeSpawn:
    """Serves one fake process per program name, and records every command."""

    def __init__(self, **procs: FakeProc | BaseException) -> None:
        self._procs = procs
        self.commands: list[list[str]] = []

    async def __call__(self, argv: list[str], **kwargs: object) -> FakeProc:
        self.commands.append(list(argv))
        program = argv[0].replace("-", "_")
        if program not in self._procs:
            raise AssertionError(f"the reader started {argv[0]!r}, which the test did not expect")
        answer = self._procs[program]
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def started(self, program: str) -> bool:
        return any(command[0] == program for command in self.commands)


class FakeRequest:
    """A fake Hyprland socket request: answers every command with *answer*."""

    def __init__(self, answer: str | BaseException) -> None:
        self._answer = answer
        self.asked: list[str] = []

    async def __call__(self, command: str) -> str:
        self.asked.append(command)
        if isinstance(self._answer, BaseException):
            raise self._answer
        return self._answer


#: Hyprland v0.56.2's ``getoption`` answer for a boolean option, as its format
#: string writes it (``src/debug/HyprCtl.cpp``, ``dispatchGetOption``).
HYPR_ON = '{"option": "misc:middle_click_paste", "bool": true, "set": false }'
HYPR_OFF = '{"option": "misc:middle_click_paste", "bool": false, "set": true }'

#: How long a test waits for a reader before failing it, so a reader that has
#: lost its own time limit turns a test red instead of hanging the suite on a
#: fake helper that sleeps for an hour.
_TEST_PATIENCE_S = 5.0

Reader = Callable[[], Awaitable[MarkedText]]


def _kde(spawn: FakeSpawn) -> Reader:
    return kde_marked.reader(spawn=spawn)


def _hyprland(
    spawn: FakeSpawn, setting: str | BaseException = HYPR_ON, request: FakeRequest | None = None
) -> Reader:
    return hyprland_marked.reader(
        spawn=spawn, request=request if request is not None else FakeRequest(setting)
    )


def _read(reader: Reader) -> MarkedText:
    return asyncio.run(asyncio.wait_for(reader(), timeout=_TEST_PATIENCE_S))


# --- the text -------------------------------------------------------------


@pytest.mark.parametrize("desktop", ["kde", "hyprland"])
def test_the_marked_text_comes_back_as_the_text(desktop: str) -> None:
    """Something marked is handed back whole, and the setting is never asked.

    Break: decoding or trimming the read wrongly, or asking the middle-click
    setting when text came back (an XWayland program publishes the primary
    with the setting off, so the setting says nothing about a read that
    worked).
    """
    marked = "  Hej på dig\n  två rader\n"
    reader, setting_asked, spawn = _reader_for(desktop, FakeProc(stdout=marked.encode()))

    assert _read(reader) == Marked(marked)
    assert spawn.commands == [["wl-paste", "--primary", "--no-newline", "--type", "text"]]
    assert not setting_asked()


# --- nothing marked, and the middle-click setting -------------------------


def _kde_setting(answer: bytes) -> FakeProc:
    """``kreadconfig6`` answering *answer* on standard output."""
    return FakeProc(stdout=answer)


@pytest.mark.parametrize("desktop", ["kde", "hyprland"])
def test_an_empty_read_with_the_setting_on_is_nothing_marked(desktop: str) -> None:
    """Nothing marked and the setting on answers *nothing marked*.

    Break: blaming the setting for every empty read, or answering *unreadable*
    for ``wl-paste``'s ordinary "Nothing is copied" (exit 1).
    """
    if desktop == "kde":
        spawn = FakeSpawn(
            wl_paste=FakeProc(stderr=NOTHING_IS_COPIED, returncode=1),
            kreadconfig6=_kde_setting(b"true\n"),
        )
        reader = _kde(spawn)
    else:
        spawn = FakeSpawn(wl_paste=FakeProc(stderr=NOTHING_IS_COPIED, returncode=1))
        reader = _hyprland(spawn, setting=HYPR_ON)

    assert _read(reader) == NothingMarked()


@pytest.mark.parametrize("desktop", ["kde", "hyprland"])
def test_an_empty_text_read_is_nothing_marked(desktop: str) -> None:
    """A read that succeeds with no characters is *nothing marked*, not empty text.

    Break: handing an empty string on as if it were marked text.
    """
    if desktop == "kde":
        spawn = FakeSpawn(wl_paste=FakeProc(stdout=b""), kreadconfig6=_kde_setting(b"true\n"))
        reader = _kde(spawn)
    else:
        spawn = FakeSpawn(wl_paste=FakeProc(stdout=b""))
        reader = _hyprland(spawn, setting=HYPR_ON)

    assert _read(reader) == NothingMarked()


def test_kde_with_the_setting_off_names_plasmas_own_switch() -> None:
    """An empty read with Plasma's switch off answers *middle-click off*, named as Plasma names it.

    Break: answering *nothing marked* (the user would mark text again and
    again with nothing to tell them why), or naming the switch in words that
    are not Plasma's own.
    """
    spawn = FakeSpawn(
        wl_paste=FakeProc(stderr=NOTHING_IS_COPIED, returncode=1),
        kreadconfig6=_kde_setting(b"false\n"),
    )

    answer = _read(_kde(spawn))

    assert answer == MiddleClickOff(
        "Middle-click: Pastes selected text (System Settings → General Behavior)"
    )
    assert [
        "kreadconfig6", "--file", "kwinrc", "--group", "Wayland",
        "--key", "EnablePrimarySelection", "--type", "bool", "--default", "true",
    ] in spawn.commands


def test_hyprland_with_the_option_off_names_its_own_option() -> None:
    """An empty read with ``misc:middle_click_paste`` off answers *middle-click off*, naming that option.

    Break: answering *nothing marked*, or asking anything but
    ``getoption misc:middle_click_paste`` over the bounded socket.
    """
    spawn = FakeSpawn(wl_paste=FakeProc(stderr=NOTHING_IS_COPIED, returncode=1))
    request = FakeRequest(HYPR_OFF)

    answer = _read(_hyprland(spawn, request=request))

    assert answer == MiddleClickOff("misc:middle_click_paste")
    assert request.asked == ["j/getoption misc:middle_click_paste"]


def test_hyprland_reads_an_option_held_as_an_integer() -> None:
    """A Hyprland that answers the option as ``"int": 0`` is read as off.

    Break: reading only the ``bool`` key, so an older Hyprland's switched-off
    option would pass as unknown and the user be told nothing is marked.
    """
    spawn = FakeSpawn(wl_paste=FakeProc(stderr=NOTHING_IS_COPIED, returncode=1))
    off_as_int = '{"option": "misc:middle_click_paste", "int": 0, "set": true }'

    assert _read(_hyprland(spawn, setting=off_as_int)) == MiddleClickOff("misc:middle_click_paste")


@pytest.mark.parametrize(
    "kreadconfig6",
    [
        FakeProc(stderr=b"kreadconfig6: error\n", returncode=1),
        FakeProc(stdout=b"maybe\n"),
        FakeProc(hang=True),
        FileNotFoundError("kreadconfig6"),
    ],
    ids=["fails", "answers-nonsense", "hangs", "not-installed"],
)
def test_kde_with_the_setting_unreadable_is_nothing_marked(
    kreadconfig6: FakeProc | BaseException,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A Plasma switch that cannot be read is unknown, and unknown is not off.

    Break: treating a failed reading as *off*, which would send the user to
    change a setting nobody saw switched off; or saying nothing about the
    failed reading; or leaving a hung ``kreadconfig6`` running.
    """
    monkeypatch.setattr(kde_marked, "SETTING_TIMEOUT_S", 0.01)
    spawn = FakeSpawn(
        wl_paste=FakeProc(stderr=NOTHING_IS_COPIED, returncode=1),
        kreadconfig6=kreadconfig6,
    )

    assert _read(_kde(spawn)) == NothingMarked()
    assert "middle-click setting" in caplog.text
    if isinstance(kreadconfig6, FakeProc) and kreadconfig6.hang:
        assert kreadconfig6.killed and kreadconfig6.reaped


@pytest.mark.parametrize(
    "answer",
    [
        ipc.HyprlandUnanswered("Hyprland did not answer"),
        "no such option",
        '{"option": "misc:middle_click_paste", "set": false }',
    ],
    ids=["unanswered", "no-such-option", "no-value"],
)
def test_hyprland_with_the_option_unreadable_is_nothing_marked(
    answer: str | BaseException, caplog: pytest.LogCaptureFixture
) -> None:
    """A Hyprland option that cannot be read is unknown, and unknown is not off.

    Break: treating ``no such option``, an unanswered socket or an answer with
    no value as *off*; or saying nothing about the failed reading.
    """
    spawn = FakeSpawn(wl_paste=FakeProc(stderr=NOTHING_IS_COPIED, returncode=1))

    assert _read(_hyprland(spawn, setting=answer)) == NothingMarked()
    assert "could not read Hyprland's misc:middle_click_paste" in caplog.text


# --- unreadable -----------------------------------------------------------


def _reader_for(
    desktop: str, wl_paste: FakeProc | BaseException
) -> tuple[Reader, Callable[[], bool], FakeSpawn]:
    """The desktop's reader over *wl_paste*, with a switch that would say *off*.

    Returns the reader, a question that says whether the desktop's switch was
    asked (``kreadconfig6`` started on KDE, ``getoption`` sent on Hyprland),
    and the fake that started the helpers.
    """
    if desktop == "kde":
        spawn = FakeSpawn(wl_paste=wl_paste, kreadconfig6=_kde_setting(b"false\n"))
        return _kde(spawn), lambda: spawn.started("kreadconfig6"), spawn
    spawn = FakeSpawn(wl_paste=wl_paste)
    request = FakeRequest(HYPR_OFF)
    return _hyprland(spawn, request=request), lambda: bool(request.asked), spawn


@pytest.mark.parametrize("desktop", ["kde", "hyprland"])
def test_a_read_that_outlasts_its_time_limit_is_unreadable_never_nothing_marked(
    desktop: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A ``wl-paste`` that hangs is killed, reaped, and answers *unreadable* with a reason.

    Break: no time limit (the press would wait forever on an old
    ``wl-clipboard`` under Plasma 6.4 or later); a timeout answered as
    *nothing marked* or *middle-click off*, which the read never saw; or the
    hung helper left running or unreaped.
    """
    from tersio.desktop import primary

    monkeypatch.setattr(primary, "READ_TIMEOUT_S", 0.01)
    hung = FakeProc(hang=True)
    reader, setting_asked, _spawn = _reader_for(desktop, hung)

    answer = _read(reader)

    assert isinstance(answer, Unreadable)
    assert "did not answer" in answer.reason
    assert hung.killed and hung.reaped
    assert not setting_asked()


@pytest.mark.parametrize("desktop", ["kde", "hyprland"])
def test_marked_content_that_is_not_text_is_unreadable(desktop: str) -> None:
    """A marked picture answers *unreadable*, saying it is not text.

    Break: folding ``wl-paste``'s "not available as requested type" into
    *nothing marked*, or asking the setting about a read that found something.
    """
    reader, setting_asked, _spawn = _reader_for(desktop, FakeProc(stderr=NOT_TEXT, returncode=1))

    answer = _read(reader)

    assert isinstance(answer, Unreadable)
    assert "not text" in answer.reason
    assert not setting_asked()


@pytest.mark.parametrize("desktop", ["kde", "hyprland"])
def test_a_missing_wl_paste_is_unreadable_naming_the_package(desktop: str) -> None:
    """No ``wl-paste`` on the machine answers *unreadable*, naming what to install.

    Break: letting ``FileNotFoundError`` escape the reader, which promises
    never to raise.
    """
    reader, setting_asked, _spawn = _reader_for(desktop, FileNotFoundError("wl-paste"))

    answer = _read(reader)

    assert isinstance(answer, Unreadable)
    assert "wl-clipboard" in answer.reason
    assert not setting_asked()


@pytest.mark.parametrize("desktop", ["kde", "hyprland"])
def test_any_other_failure_is_unreadable_carrying_wl_pastes_own_words(desktop: str) -> None:
    """A read that fails some other way answers *unreadable*, with what ``wl-paste`` said.

    Break: answering *nothing marked* for a failure (here, a compositor that
    offers no primary selection), or dropping the words that say what went
    wrong.
    """
    said = b"The compositor does not seem to support primary selection\n"
    reader, setting_asked, _spawn = _reader_for(desktop, FakeProc(stderr=said, returncode=1))

    answer = _read(reader)

    assert isinstance(answer, Unreadable)
    assert "does not seem to support primary selection" in answer.reason
    assert not setting_asked()


# --- each desktop hands its reader out ------------------------------------


@pytest.mark.parametrize(
    ("desktop", "setting"),
    [
        ("kde", "Middle-click: Pastes selected text (System Settings → General Behavior)"),
        ("hyprland", "misc:middle_click_paste"),
    ],
)
def test_each_desktop_hands_out_a_reader_that_asks_its_own_switch(
    desktop: str, setting: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The detected desktop's ``read_marked_text`` reads, and asks that desktop's switch.

    Break: a ``build()`` that leaves the field at its default (every read
    would answer *unreadable*), or wires one desktop's switch into the other.
    The helpers are reached only through the seams the readers look up when
    built, faked here, so nothing real starts.
    """
    from unittest.mock import MagicMock

    from tersio.desktop import clipboard, hyprland, kde

    spawn = FakeSpawn(
        wl_paste=FakeProc(stderr=NOTHING_IS_COPIED, returncode=1),
        kreadconfig6=_kde_setting(b"false\n"),
    )
    monkeypatch.setattr(clipboard, "spawn", spawn)
    monkeypatch.setattr(ipc, "request", FakeRequest(HYPR_OFF))
    package = kde if desktop == "kde" else hyprland

    built = package.build(MagicMock())

    assert _read(built.read_marked_text) == MiddleClickOff(setting)


def test_a_desktop_nobody_taught_to_read_says_so() -> None:
    """A desktop built without a reader answers *unreadable*, never *nothing marked*.

    Break: a ``Desktop.read_marked_text`` default that answers *nothing
    marked*, which would tell the user to mark text on a desktop where marking
    cannot help.  Asked through a ``Desktop`` built with only the fields every
    desktop must give, so it is the field's default that answers.
    """
    from unittest.mock import MagicMock

    from tersio.desktop import Desktop

    built = Desktop(
        name="a desktop with no reader",
        hotkeys=MagicMock(),
        focus=MagicMock(),
        delivery=MagicMock(),
        signals=MagicMock(),
        screen_lock_interfaces=(),
    )

    answer = _read(built.read_marked_text)

    assert isinstance(answer, Unreadable)
    assert "no way" in answer.reason
