"""Bringing a window to the front, and waiting for focus to reach it (GitHub issue #710).

The desktop layer's new ability, part one of #693: the window a press read is put
in front of the others — switching workspace when it is on another — and a
bounded wait says whether focus really arrived.  Hyprland is faked at its socket
(the connection seam of :mod:`tersio.desktop.hyprland.ipc`, as
``tests/test_hyprland_ipc.py`` does) and KDE at the bus (as
``tests/test_focusguard.py`` does).  Nothing here reaches a compositor.

Three rules every test below guards:

* **An unknown window is nothing to bring forward, not a failure.**  A press
  whose window could not be read goes on and pastes where focus is.
* **Every failure is a reported result, never an exception and never a hang.**
* **Hyprland's connection is closed on every road out**: a connection left open
  freezes the whole desktop.
"""
from __future__ import annotations

import asyncio
import functools
import json
import time
from pathlib import Path

import pytest
from dbus_fast import MessageType, RequestNameReply

from tersio.desktop import Window, front
from tersio.desktop.front import FrontOutcome
from tersio.desktop.hyprland import focus as hypr_focus
from tersio.desktop.hyprland import ipc
from tersio.desktop.kde import focus as kde_focus
import desktops

# ---------------------------------------------------------------------------
# Hyprland, faked at the socket
# ---------------------------------------------------------------------------


class _Writer:
    def __init__(self) -> None:
        self.written = b""
        self.closed = False

    def write(self, data: bytes) -> None:
        self.written += data

    async def drain(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True

    async def wait_closed(self) -> None:
        return None


class _Reader:
    def __init__(self, answer: bytes, *, hang: bool = False) -> None:
        self._answer = answer
        self._hang = hang

    async def read(self, n: int = -1) -> bytes:  # noqa: ARG002
        if self._hang:
            await asyncio.sleep(3600)
        return self._answer


class Socket:
    """Hyprland's socket: one connection per request, each answered by *answers*.

    *answers* maps a command to its answer text, or to ``"hang"`` for a request
    that is never answered, or to an ``OSError`` for a refused connection.  Every
    connection made is kept in :attr:`writers`, so a test can ask whether each
    was closed.
    """

    def __init__(self, answers: dict[str, "str | Exception"]) -> None:
        self.answers = answers
        self.writers: list[_Writer] = []

    async def connect(self, path: str):  # noqa: ANN201, ARG002
        writer = _Writer()
        self.writers.append(writer)
        return _Waiting(self, writer), writer

    @property
    def asked(self) -> list[str]:
        return [writer.written.decode() for writer in self.writers]


class _Waiting(_Reader):
    """A reader that looks up its answer once it knows what was written."""

    def __init__(self, socket: Socket, writer: _Writer) -> None:
        super().__init__(b"")
        self._socket = socket
        self._writer = writer

    async def read(self, n: int = -1) -> bytes:  # noqa: ARG002
        answer = self._socket.answers[self._writer.written.decode()]
        if isinstance(answer, Exception):
            raise answer
        if answer == "hang":
            await asyncio.sleep(3600)
        return answer.encode()


def _guard(socket: Socket, tmp_path: Path, timeout: float = 1.0) -> hypr_focus.FocusGuard:
    request = functools.partial(
        ipc.request, path=tmp_path / "hypr.sock", connect=socket.connect, timeout=timeout
    )
    return hypr_focus.FocusGuard(request=request)


def _client(stable_id: str, address: str, resource_class: str = "firefox", workspace: int = 1) -> dict:
    return {
        "address": address,
        "stableId": stable_id,
        "class": resource_class,
        "title": "t",
        "workspace": {"id": workspace, "name": str(workspace)},
    }


#: Two windows of one program, the wanted one second: a lookup by class, by title
#: or by position finds the other.
CLIENTS = json.dumps(
    [
        _client("2b", "0xaaa0", workspace=1),
        _client("1a", "0xbbb0", workspace=3),
        _client("3c", "0xccc0", "kate", workspace=2),
    ]
)
WANTED = Window("1a", "firefox", "t")
#: How a Lua config takes it (Omarchy's): the one the wave read back as ``ok`` on desk.
FOCUS_COMMAND = '/dispatch hl.dsp.focus({ window = "address:0xbbb0" })'
#: The legacy config's spelling, which a Lua config answers with a syntax error.
LEGACY_FOCUS_COMMAND = "/dispatch focuswindow address:0xbbb0"
LUA_SYNTAX_ERROR = (
    "error: 3 [string \"return hl.dispatch(focuswindow address:0xbbb0...\"]:1: "
    "')' expected near 'address'\n"
    " -> Note: dispatch in lua is a shorthand for hl.dispatch(...), "
    "your syntax might need to be updated."
)


def test_hyprland_brings_the_window_forward_found_by_stable_id(tmp_path: Path) -> None:
    """Breaks if the window is found by anything but ``stableId`` — its class, or
    the first client listed — which would focus the other firefox."""
    socket = Socket({"j/clients": CLIENTS, FOCUS_COMMAND: "ok"})

    result = asyncio.run(_guard(socket, tmp_path).bring_forward(WANTED))

    assert result.outcome is FrontOutcome.DONE
    assert socket.asked == ["j/clients", FOCUS_COMMAND]


def test_hyprland_a_lua_config_is_asked_in_lua_and_the_legacy_spelling_is_never_sent(
    tmp_path: Path,
) -> None:
    """A Lua config answers the legacy spelling with a syntax error (#714).  Breaks
    if only the legacy spelling is sent: the Lua config refuses it and the window
    is never brought forward."""
    socket = Socket(
        {
            "j/clients": CLIENTS,
            FOCUS_COMMAND: "ok",
            LEGACY_FOCUS_COMMAND: LUA_SYNTAX_ERROR,
        }
    )

    result = asyncio.run(_guard(socket, tmp_path).bring_forward(WANTED))

    assert result.outcome is FrontOutcome.DONE
    assert socket.asked == ["j/clients", FOCUS_COMMAND]


def test_hyprland_a_legacy_config_gets_the_legacy_spelling_after_the_lua_one_is_unknown(
    tmp_path: Path,
) -> None:
    """A legacy config answers ``Invalid dispatcher`` to the Lua spelling, having
    run nothing.  Breaks if only the Lua spelling is sent (a legacy config is then
    never brought forward), or if the legacy one is sent after any other answer
    (a real refusal asked twice)."""
    socket = Socket(
        {
            "j/clients": CLIENTS,
            FOCUS_COMMAND: "Invalid dispatcher",
            LEGACY_FOCUS_COMMAND: "ok",
        }
    )

    result = asyncio.run(_guard(socket, tmp_path).bring_forward(WANTED))

    assert result.outcome is FrontOutcome.DONE
    assert socket.asked == ["j/clients", FOCUS_COMMAND, LEGACY_FOCUS_COMMAND]


def test_hyprland_a_real_refusal_of_the_lua_spelling_is_not_asked_again_in_legacy(
    tmp_path: Path,
) -> None:
    """Breaks if any answer but ``Invalid dispatcher`` sends the legacy spelling."""
    socket = Socket({"j/clients": CLIENTS, FOCUS_COMMAND: "Window not found"})

    result = asyncio.run(_guard(socket, tmp_path).bring_forward(WANTED))

    assert result.outcome is FrontOutcome.FAILED
    assert "Window not found" in result.reason
    assert socket.asked == ["j/clients", FOCUS_COMMAND]


def test_hyprland_both_spellings_refused_is_a_failure_saying_what_each_answered(
    tmp_path: Path,
) -> None:
    """Breaks if the failure hides either answer."""
    socket = Socket(
        {"j/clients": CLIENTS, FOCUS_COMMAND: "Invalid dispatcher", LEGACY_FOCUS_COMMAND: "Window not found"}
    )

    result = asyncio.run(_guard(socket, tmp_path).bring_forward(WANTED))

    assert result.outcome is FrontOutcome.FAILED
    assert "Invalid dispatcher" in result.reason
    assert "Window not found" in result.reason


def test_hyprland_asks_for_the_window_with_one_focus_dispatch_and_no_workspace_dispatch(
    tmp_path: Path,
) -> None:
    """Only what is sent: one focus dispatch, nothing moving the window or
    switching the workspace by itself.  Breaks if a second dispatch is added.
    That the workspace really changes is
    ``test_hyprland_a_window_on_another_workspace_is_focused_and_its_workspace_made_current``."""
    socket = Socket({"j/clients": CLIENTS, FOCUS_COMMAND: "ok"})

    asyncio.run(_guard(socket, tmp_path).bring_forward(WANTED))

    dispatches = [command for command in socket.asked if command.startswith("/dispatch")]
    assert dispatches == [FOCUS_COMMAND]


def test_hyprland_with_no_window_has_nothing_to_bring_and_asks_nothing(tmp_path: Path) -> None:
    """Breaks if an unknown window is a failure, or if it still asks Hyprland."""
    socket = Socket({})

    result = asyncio.run(_guard(socket, tmp_path).bring_forward(None))

    assert result.outcome is FrontOutcome.NOTHING_TO_DO
    assert not result.failed
    assert socket.asked == []


def test_hyprland_a_window_that_has_closed_is_a_failure_that_says_so(tmp_path: Path) -> None:
    """Breaks if a window no longer listed is dispatched to anyway or called done."""
    socket = Socket({"j/clients": CLIENTS})

    result = asyncio.run(_guard(socket, tmp_path).bring_forward(Window("99z", "firefox", "Gone")))

    assert result.outcome is FrontOutcome.FAILED
    assert "no longer open" in result.reason
    assert socket.asked == ["j/clients"]


def test_hyprland_a_refused_dispatch_is_a_failure_carrying_hyprlands_words(tmp_path: Path) -> None:
    """Breaks if anything but Hyprland's own ``ok`` counts as success."""
    socket = Socket({"j/clients": CLIENTS, FOCUS_COMMAND: "Window not found"})

    result = asyncio.run(_guard(socket, tmp_path).bring_forward(WANTED))

    assert result.outcome is FrontOutcome.FAILED
    assert "Window not found" in result.reason


@pytest.mark.parametrize("clients", ["not json", "{}", json.dumps([_client("1a", "")])])
def test_hyprland_an_unreadable_client_list_is_a_failure_not_an_exception(
    tmp_path: Path, clients: str
) -> None:
    """Breaks if a client list that is not JSON, not a list, or holds a window with
    no address escapes as an exception instead of a ``FAILED`` result."""
    socket = Socket({"j/clients": clients})

    result = asyncio.run(_guard(socket, tmp_path).bring_forward(WANTED))

    assert result.outcome is FrontOutcome.FAILED


@pytest.mark.parametrize("silent", ["j/clients", FOCUS_COMMAND])
def test_hyprland_a_request_that_is_never_answered_fails_and_closes_every_connection(
    tmp_path: Path, silent: str
) -> None:
    """The first request and the dispatch each hang once.  Breaks if the failure
    road leaves a connection open (that freezes the desktop) or waits on."""
    socket = Socket({"j/clients": CLIENTS, FOCUS_COMMAND: "ok", silent: "hang"})

    result = asyncio.run(_guard(socket, tmp_path, timeout=0.05).bring_forward(WANTED))

    assert result.outcome is FrontOutcome.FAILED
    assert "did not answer" in result.reason
    assert socket.writers and all(writer.closed for writer in socket.writers)


def test_hyprland_a_refused_connection_is_a_failure(tmp_path: Path) -> None:
    """Breaks if a refused connection raises, or leaves its writer open."""
    socket = Socket({"j/clients": ConnectionRefusedError("refused")})

    result = asyncio.run(_guard(socket, tmp_path).bring_forward(WANTED))

    assert result.outcome is FrontOutcome.FAILED
    assert all(writer.closed for writer in socket.writers)


def test_hyprland_both_requests_close_their_connection_on_success(tmp_path: Path) -> None:
    """Breaks if the success road leaves either of the two connections open."""
    socket = Socket({"j/clients": CLIENTS, FOCUS_COMMAND: "ok"})

    asyncio.run(_guard(socket, tmp_path).bring_forward(WANTED))

    assert len(socket.writers) == 2
    assert all(writer.closed for writer in socket.writers)


def test_hyprland_a_bug_is_not_disguised_as_a_failed_bring_forward(tmp_path: Path) -> None:
    """Breaks if ``bring_forward`` catches everything: a programming error in the
    request must propagate, and only Hyprland's own failures become answers."""
    async def broken(command: str) -> str:  # noqa: ARG001
        raise ZeroDivisionError

    with pytest.raises(ZeroDivisionError):
        asyncio.run(hypr_focus.FocusGuard(request=broken).bring_forward(WANTED))


# -- the wait --------------------------------------------------------------


def _active(stable_id: str) -> str:
    return json.dumps({"address": "0x1", "stableId": stable_id, "class": "firefox", "title": "t"})


class FakeHyprland:
    """A Hyprland that keeps state: a current workspace and one focused window.

    Handed to :class:`Socket` as its *answers*.  ``j/clients`` lists the windows,
    ``j/activewindow`` names the focused one, ``j/activeworkspace`` the current
    workspace.  A focus dispatch changes both **only in the spelling this config
    accepts**: *config* ``"lua"`` takes the Lua one and answers the legacy one
    with a syntax error, ``"legacy"`` the reverse.  Focusing a window moves the
    current workspace to the window's, as Hyprland's ``focus`` does.
    """

    def __init__(self, config: str, *, focused: str = "2b", workspace: int = 1) -> None:
        self.config = config
        self.focused = focused
        self.workspace = workspace
        self.windows = {c["stableId"]: c for c in json.loads(CLIENTS)}

    def __getitem__(self, command: str) -> str:
        if command == "j/clients":
            return CLIENTS
        if command == "j/activewindow":
            return json.dumps(self.windows[self.focused])
        if command == "j/activeworkspace":
            return json.dumps({"id": self.workspace})
        for client in self.windows.values():
            address = client["address"]
            if command == lua_spelling(address):
                return self._focus(client) if self.config == "lua" else "Invalid dispatcher"
            if command == legacy_spelling(address):
                return self._focus(client) if self.config == "legacy" else LUA_SYNTAX_ERROR
        raise KeyError(command)

    def _focus(self, client: dict) -> str:
        self.focused = client["stableId"]
        self.workspace = client["workspace"]["id"]
        return "ok"


def lua_spelling(address: str) -> str:
    return f'/dispatch hl.dsp.focus({{ window = "address:{address}" }})'


def legacy_spelling(address: str) -> str:
    return f"/dispatch focuswindow address:{address}"


@pytest.mark.parametrize("config", ["lua", "legacy"])
def test_hyprland_a_window_on_another_workspace_is_focused_and_its_workspace_made_current(
    tmp_path: Path, config: str
) -> None:
    """The wanted window is on workspace 3, the focused one on 1.  Breaks if
    ``bring_forward`` sends a request the configured Hyprland accepts but that
    focuses another window (or none): the wait then fails, and the workspace
    stays 1.  Both configs, so neither spelling is the only one checked."""
    hyprland = FakeHyprland(config, focused="2b", workspace=1)
    guard = _guard(Socket(hyprland), tmp_path)  # type: ignore[arg-type]

    brought = asyncio.run(guard.bring_forward(WANTED))
    waited = asyncio.run(guard.wait_for_focus(WANTED, timeout=1.0))

    assert brought.outcome is FrontOutcome.DONE
    assert waited.outcome is FrontOutcome.DONE
    assert hyprland.focused == "1a"
    assert hyprland.workspace == 3


@pytest.mark.parametrize("config", ["lua", "legacy"])
def test_hyprland_the_wait_fails_when_nothing_moved_the_focus(tmp_path: Path, config: str) -> None:
    """The fake's state is the evidence: with no bring-forward the wanted window
    does not have focus, so the wait must say so.  Breaks if the wait reports
    ``DONE`` without reading the focused window."""
    hyprland = FakeHyprland(config, focused="2b", workspace=1)

    waited = asyncio.run(_guard(Socket(hyprland), tmp_path).wait_for_focus(WANTED, timeout=0.1))  # type: ignore[arg-type]

    assert waited.outcome is FrontOutcome.FAILED
    assert hyprland.workspace == 1


def test_hyprland_the_wait_ends_as_soon_as_focus_is_on_the_window(tmp_path: Path) -> None:
    """Breaks if the wait is a fixed sleep: three readings are three requests."""
    readings = [_active("2b"), _active("2b"), _active("1a")]
    asked: list[str] = []

    async def request(command: str) -> str:
        asked.append(command)
        return readings.pop(0)

    result = asyncio.run(
        hypr_focus.FocusGuard(request=request).wait_for_focus(WANTED, timeout=1.0)
    )

    assert result.outcome is FrontOutcome.DONE
    assert asked == ["j/activewindow"] * 3


def test_hyprland_a_window_that_never_gets_focus_fails_within_the_bound_naming_what_has_it() -> None:
    """Breaks if the wait is unbounded, or the failure names no window."""

    async def request(command: str) -> str:  # noqa: ARG001
        return _active("2b")

    started = time.monotonic()
    result = asyncio.run(hypr_focus.FocusGuard(request=request).wait_for_focus(WANTED, timeout=0.1))

    assert time.monotonic() - started < 1.0
    assert result.outcome is FrontOutcome.FAILED
    assert "did not reach" in result.reason
    assert "it is on" in result.reason


def test_hyprland_a_focus_that_cannot_be_read_is_not_called_another_window() -> None:
    """Breaks if an unreadable focus is reported as a different window (unknown is
    not changed) — the reason must say it could not be read."""

    async def request(command: str) -> str:  # noqa: ARG001
        raise ipc.HyprlandUnanswered("no socket")

    result = asyncio.run(hypr_focus.FocusGuard(request=request).wait_for_focus(WANTED, timeout=0.1))

    assert result.outcome is FrontOutcome.FAILED
    assert "could not be read" in result.reason
    assert "it is on" not in result.reason


def test_hyprland_waiting_for_no_window_is_nothing_to_wait_for_and_asks_nothing() -> None:
    """Breaks if an unknown window is waited for, or Hyprland is still asked."""
    asked: list[str] = []

    async def request(command: str) -> str:
        asked.append(command)
        return "{}"

    result = asyncio.run(hypr_focus.FocusGuard(request=request).wait_for_focus(None))

    assert result.outcome is FrontOutcome.NOTHING_TO_DO
    assert asked == []


# ---------------------------------------------------------------------------
# KDE, faked at the bus
# ---------------------------------------------------------------------------


class _Reply:
    def __init__(self, message_type: MessageType = MessageType.METHOD_RETURN) -> None:
        self.body = [0]
        self.message_type = message_type
        self.error_name = "org.kde.KWin.Error"


class KWin:
    """A KWin that runs the activation script as the real one would.

    The script asks the guard which window (``Target``), looks among *open*
    windows for it, and answers ``Activated``.  *silent* is a KWin that loads the
    script and never lets it answer.
    """

    def __init__(self, open_windows: set[str], *, silent: bool = False, refuse: set[str] | None = None) -> None:
        self.open_windows = open_windows
        self.silent = silent
        self.refuse = refuse or set()
        self.members: list[str] = []
        self.loaded: list[str] = []
        self.targets_asked: list[str] = []
        self.guard: kde_focus.FocusGuard | None = None

    def export(self, path: str, _interface) -> None:  # noqa: ANN001
        return None

    async def request_name(self, name: str, flags=None) -> RequestNameReply:  # noqa: ANN001, ARG002
        return RequestNameReply.PRIMARY_OWNER

    async def call(self, message):  # noqa: ANN001, ANN201
        self.members.append(message.member)
        if message.member in self.refuse:
            return _Reply(MessageType.ERROR)
        if message.member == "loadScript":
            self.loaded.append(Path(message.body[0]).name)
        if message.member == "start" and self.guard is not None:
            callback = self.guard._callback  # noqa: SLF001
            if self.loaded[-1] == "kwin_focus.js":
                callback.Report("uuid-a", "kate", "Kate")
            elif not self.silent:
                # What the script's call gets back over the bus: the decorated
                # method's own body, since its wrapper discards the return.
                target = type(callback).Target.__wrapped__(callback)
                self.targets_asked.append(target)
                callback.Activated("activated" if target in self.open_windows else "gone")
        return _Reply()


def _kde(**kwargs) -> tuple[kde_focus.FocusGuard, KWin]:  # noqa: ANN003
    kwin = KWin(kwargs.pop("open_windows", {"uuid-a"}), **kwargs)
    guard = kde_focus.FocusGuard(kwin)
    kwin.guard = guard
    guard._enabled = True  # noqa: SLF001 — start() is covered by test_focusguard.py
    return guard, kwin


def test_kde_the_activation_script_is_asked_for_the_window_and_activates_it() -> None:
    """Breaks if the script is never told which window, or if it is not run."""
    guard, kwin = _kde(open_windows={"{uuid-a}"})

    result = asyncio.run(guard.bring_forward(Window("{uuid-a}", "kate", "Kate")))

    assert result.outcome is FrontOutcome.DONE
    assert kwin.targets_asked == ["{uuid-a}"]
    assert kwin.loaded == ["kwin_activate.js"]


def test_kde_the_script_is_unloaded_before_and_after_every_activation() -> None:
    """A script left in KWin outlives the Tersio that loaded it.  Breaks if either
    unload is dropped from the activation."""
    guard, kwin = _kde()

    asyncio.run(guard.bring_forward(Window("uuid-a")))

    assert kwin.members == ["unloadScript", "loadScript", "start", "unloadScript"]


def test_kde_with_no_window_has_nothing_to_bring_and_asks_kwin_nothing() -> None:
    """Breaks if an unknown window is a failure, or still loads a script."""
    guard, kwin = _kde()

    result = asyncio.run(guard.bring_forward(None))

    assert result.outcome is FrontOutcome.NOTHING_TO_DO
    assert kwin.members == []


def test_kde_a_window_that_has_closed_is_a_failure_that_says_so() -> None:
    """KWin's script answers ``gone``.  Breaks if that counts as done."""
    guard, _ = _kde(open_windows=set())

    result = asyncio.run(guard.bring_forward(Window("uuid-a", "kate", "Kate")))

    assert result.outcome is FrontOutcome.FAILED
    assert "no longer open" in result.reason


@pytest.mark.parametrize("member", ["loadScript", "start"])
def test_kde_a_kwin_that_refuses_the_script_is_a_failure_and_unloads(member: str) -> None:
    """Breaks if a refused load or start is reported as ``DONE``, or returns
    without the final unload."""
    guard, kwin = _kde(refuse={member})

    result = asyncio.run(guard.bring_forward(Window("uuid-a")))

    assert result.outcome is FrontOutcome.FAILED
    assert kwin.members[-1] == "unloadScript"


def test_kde_a_kwin_that_never_answers_is_a_failure_within_the_bound_not_a_hang(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Breaks if the wait for the script's answer is unbounded or the script is
    left loaded after the give-up."""
    monkeypatch.setattr(kde_focus, "_READING_TIMEOUT_S", 0.02)
    guard, kwin = _kde(silent=True)

    result = asyncio.run(guard.bring_forward(Window("uuid-a")))

    assert result.outcome is FrontOutcome.FAILED
    assert "did not answer" in result.reason
    assert kwin.members[-1] == "unloadScript"


def test_kde_a_guard_that_is_off_cannot_activate_and_says_so() -> None:
    """Breaks if a guard that is off still talks to KWin, or says ``DONE``."""
    guard, kwin = _kde()
    guard._enabled = False  # noqa: SLF001

    result = asyncio.run(guard.bring_forward(Window("uuid-a")))

    assert result.outcome is FrontOutcome.FAILED
    assert kwin.members == []


def test_kde_a_late_answer_with_nobody_waiting_is_dropped_and_no_target_is_left() -> None:
    """Otherwise the next activation is served the last one's answer."""
    guard, _ = _kde()
    callback = guard._callback  # noqa: SLF001

    callback.Activated("activated")

    assert callback.activation is None
    assert type(callback).Target.__wrapped__(callback) == ""


def test_kde_the_wait_ends_when_kwin_says_the_window_has_focus() -> None:
    """Breaks if the wait does not read focus through the reading script, or
    does not end on a matching reading."""
    guard, kwin = _kde()

    result = asyncio.run(guard.wait_for_focus(Window("uuid-a"), timeout=1.0))

    assert result.outcome is FrontOutcome.DONE
    assert kwin.loaded == ["kwin_focus.js"]


def test_kde_the_wait_for_a_window_that_never_gets_focus_fails_within_the_bound() -> None:
    """Breaks if another window's focus counts as the wanted one, or the wait
    outlasts its bound."""
    guard, _ = _kde()

    result = asyncio.run(guard.wait_for_focus(Window("uuid-other", "x", "Other"), timeout=0.1))

    assert result.outcome is FrontOutcome.FAILED
    assert "did not reach" in result.reason


def test_guard_the_activation_script_ships_and_names_the_two_calls_back() -> None:
    """A guard on the file: the script is the other half of the handshake with
    ``_Callback``, and a rename on one side only turns every activation into a
    timeout."""
    script = kde_focus.ACTIVATE_SCRIPT_PATH.read_text()

    assert '"Target"' in script and '"Activated"' in script
    assert "workspace.activeWindow = " in script


# ---------------------------------------------------------------------------
# The surface and the shared wait
# ---------------------------------------------------------------------------


def test_the_wait_for_no_window_is_nothing_to_wait_for_and_reads_nothing() -> None:
    """Breaks if the shared wait reads focus for an unknown window."""
    reads: list[int] = []

    async def current() -> Window | None:
        reads.append(1)
        return None

    result = asyncio.run(front.wait_until_focused(current, None))

    assert result.nothing_to_do
    assert reads == []


def test_a_reading_that_hangs_cannot_hold_the_wait_past_its_bound() -> None:
    """The bound covers the whole wait, not each reading."""

    async def current() -> Window | None:
        await asyncio.sleep(3600)
        return None

    result = asyncio.run(front.wait_until_focused(current, Window("a"), timeout=0.05))

    assert result.failed


def test_every_test_desktop_answers_both_new_abilities(monkeypatch: pytest.MonkeyPatch) -> None:
    """A test's own focus part has neither method.  Breaks if the fake desktop
    leaves any test desktop without them."""

    class Plain:
        async def current(self) -> Window | None:
            return Window("a")

    monkeypatch.setattr(desktops.PARTS, "portal", lambda bus: object())
    monkeypatch.setattr(desktops.PARTS, "delivery", lambda bus, signals: object())
    monkeypatch.setattr(desktops.PARTS, "focus", lambda bus: Plain())
    monkeypatch.setattr(desktops.PARTS, "listener", lambda *args: object())

    desktop = asyncio.run(desktops.fake_detect(object()))

    assert asyncio.run(desktop.focus.bring_forward(Window("a"))).done
    assert asyncio.run(desktop.focus.bring_forward(None)).nothing_to_do
    assert asyncio.run(desktop.focus.wait_for_focus(Window("a"), timeout=0.1)).done
    assert asyncio.run(desktop.focus.current()) == Window("a")
