"""Two shortcuts in one portal session, and the gesture reset they made necessary.

Phase 1 had one hotkey and one gesture machine.  Two keys means two machines,
which means a press on one can arrive while the other owns the microphone — and
a gesture told it started a dictation it never got would read the user's next
press as the tap that ends it.  That is what :meth:`Gesture.reset` is for and
what most of this file is about.

The portal itself is faked.  What it actually does when asked for two shortcuts
was measured by hand (the plan's Phase 5 Build notes); what is tested here is
what Tersio asks it for.
"""

from __future__ import annotations

import asyncio

import pytest

from tersio import shortcuts
from tersio.desktop import portal_hotkeys
from tersio.desktop.kde import hotkeys
from tersio.shortcuts import Gesture, Shortcut, default_shortcuts
from tersio.desktop.portal_hotkeys import HotkeyListener


class FakePortal:
    """Answers the three portal calls the listener makes, and remembers them."""

    def __init__(self, registered: set[str] | None = None) -> None:
        self.registered = registered or set()
        self.calls: list[tuple[str, list]] = []

    async def add_match(self, rule: str) -> None:  # noqa: ARG002
        return None

    async def request(self, interface, member, signature, body, **kwargs):  # noqa: ANN001, ARG002
        self.calls.append((member, body))
        if member == "CreateSession":
            return None, {"session_handle": _V("/session/1")}
        if member == "ListShortcuts":
            return None, {
                "shortcuts": _V([(sid, {}) for sid in self.registered])
            }
        return None, {}

    @property
    def bound_ids(self) -> list[str]:
        """Every shortcut id passed to ``BindShortcuts``, in order."""
        return [
            entry[0]
            for member, body in self.calls
            if member == "BindShortcuts"
            for entry in body[1]
        ]


class _V:
    def __init__(self, value) -> None:  # noqa: ANN001
        self.value = value


class FakeBus:
    def __init__(self) -> None:
        self.handlers: list = []

    def add_message_handler(self, handler) -> None:  # noqa: ANN001
        self.handlers.append(handler)


async def _noop(_shortcut_id: str, _action: str) -> None:
    return None


def _start(portal: FakePortal, **kwargs) -> HotkeyListener:  # noqa: ANN003
    listener = HotkeyListener(FakeBus(), portal, _noop, **kwargs)
    asyncio.run(listener.start())
    return listener


# ---------------------------------------------------------------------------
# The three shortcuts
# ---------------------------------------------------------------------------

def test_the_default_shortcuts_are_cleaned_then_raw_then_mark_then_translate() -> None:
    cleaned, raw, mark, translate, revise = default_shortcuts()
    assert len(default_shortcuts()) == 5
    assert revise.id == "tersio-revise"
    assert revise.trigger == shortcuts.DEFAULT_TRIGGER_REVISE
    assert translate.id == "tersio-translate"
    assert translate.trigger == shortcuts.DEFAULT_TRIGGER_TRANSLATE
    assert cleaned.id == "tersio-dictate"
    assert raw.id == "tersio-dictate-raw"
    assert mark.id == "tersio-mark-wrong"
    assert cleaned.trigger == shortcuts.DEFAULT_TRIGGER
    assert raw.trigger == shortcuts.DEFAULT_TRIGGER_RAW
    assert mark.trigger == shortcuts.DEFAULT_TRIGGER_MARK


def test_every_key_but_the_mark_key_can_be_held() -> None:
    """The three dictation keys and the revision key take the tap-or-hold
    gesture (spec #624 § The key and the gesture).  Holding the mark key would
    have to mean something, and it means nothing."""
    cleaned, raw, mark, translate, revise = default_shortcuts()
    assert (
        cleaned.holdable,
        raw.holdable,
        mark.holdable,
        translate.holdable,
        revise.holdable,
    ) == (
        True,
        True,
        False,
        True,
        True,
    )


def test_the_translate_key_has_a_gesture_machine_with_hold_and_tap() -> None:
    """A dictation key gets the tap-versus-hold machine, like cleaned and raw."""
    listener = HotkeyListener(FakeBus(), FakePortal(), _noop)
    gesture = listener._gestures["tersio-translate"]  # noqa: SLF001
    assert gesture.pressed(1.0) == Gesture.START
    assert gesture.released(2.0) == Gesture.STOP_HOLD
    assert gesture.pressed(3.0) == Gesture.START
    assert gesture.released(3.1) is None
    assert gesture.pressed(4.0) == Gesture.STOP_TOGGLE


def test_the_translate_shortcut_id_is_chosen_once() -> None:
    """Never renamed, for the portal reason ``CLAUDE.md`` § Traps gives."""
    assert shortcuts.SHORTCUT_ID_TRANSLATE == "tersio-translate"


def test_the_cleaned_shortcut_keeps_the_id_it_has_held_since_phase_one() -> None:
    """Renaming it is what would leave the old name still holding the key.

    ``CLAUDE.md`` § Traps says never to rename a shortcut id, and the reason is
    measured: the desktop grants a key that another shortcut already holds and
    reports success while attaching nothing.  This is that rule, pinned.
    """
    assert shortcuts.SHORTCUT_ID == "tersio-dictate"


def test_the_cleaned_key_is_meta_d_and_the_raw_key_is_ctrl_space() -> None:
    """The defaults, pinned (GitHub issues #5 and #240).

    Cleaned is the mode Nicklas uses for nearly everything.  It was Meta+Space
    from the swap of issue #5 until issue #240, which moved it to Meta+D because
    Omarchy's launcher also holds Meta+Space.  ``LOGO`` is the only spelling of the Windows
    key the desktop accepts — ``META``, ``SUPER``, ``Meta`` and ``WIN`` are all
    taken without complaint and then attached to nothing.
    """
    cleaned, raw, mark, _translate, _revise = default_shortcuts()
    assert cleaned.trigger == "LOGO+D"
    assert raw.trigger == "CTRL+SPACE"
    assert mark.trigger == "CTRL+ALT+B"


def test_the_swap_moved_the_keys_and_left_every_id_alone() -> None:
    """The half of the swap that must NOT change, and the reason it rode along here.

    Renaming a shortcut id is what provokes the portal's silent false success:
    the old name keeps the key, the new name asks for it, and the desktop
    reports a grant it never made.  So the keys trade places while all three ids
    stay exactly as they were — and the trade is only possible at all because
    moving to Tersio's own desktop identity registers the three afresh, which is
    the one moment a requested key is read (``tersio/identity.py``).
    """
    assert (
        shortcuts.SHORTCUT_ID,
        shortcuts.SHORTCUT_ID_RAW,
        shortcuts.SHORTCUT_ID_MARK,
        shortcuts.SHORTCUT_ID_TRANSLATE,
    ) == (
        "tersio-dictate",
        "tersio-dictate-raw",
        "tersio-mark-wrong",
        "tersio-translate",
    )


@pytest.mark.parametrize(
    "already_registered",
    [
        set(),
        {"tersio-dictate"},
        {"tersio-dictate-raw"},
        {"tersio-mark-wrong"},
        {"tersio-dictate", "tersio-dictate-raw"},
        {"tersio-dictate", "tersio-mark-wrong"},
        {"tersio-dictate-raw", "tersio-mark-wrong"},
        {"tersio-translate"},
        {"tersio-dictate", "tersio-dictate-raw", "tersio-mark-wrong"},
        # The upgrade (GitHub issue #629): a user who has the four keys from
        # before the revision key existed gets all five bound in one call.
        {"tersio-dictate", "tersio-dictate-raw", "tersio-mark-wrong", "tersio-translate"},
        {"tersio-revise"},
    ],
)
def test_whatever_is_missing_all_five_are_bound_together(
    already_registered: set[str],
) -> None:
    """Every way the set can be incomplete, and the answer is the same one.

    ``BindShortcuts`` REPLACES this component's whole shortcut set rather than
    adding to it, so a call naming two ids deletes the third — from the portal's
    list and from ``kglobalshortcutsrc`` alike, saying nothing.  The two tests
    below this one pin the two cases that actually happened; this pins the rule
    they came from, for every subset, so no future edit can satisfy the examples
    and break the rule.
    """
    portal = FakePortal(registered=already_registered)
    _start(portal)
    assert portal.bound_ids == [
        shortcuts.SHORTCUT_ID,
        shortcuts.SHORTCUT_ID_RAW,
        shortcuts.SHORTCUT_ID_MARK,
        shortcuts.SHORTCUT_ID_TRANSLATE,
        shortcuts.SHORTCUT_ID_REVISE,
    ]
    assert len([m for m, _ in portal.calls if m == "BindShortcuts"]) == 1


def test_a_brand_new_component_asks_for_the_swapped_keys_in_one_call() -> None:
    """What the identity change makes happen, once, on Nicklas's desktop.

    Moving to Tersio's own name means the desktop has never heard of this
    component, so ``ListShortcuts`` comes back empty and all four shortcuts are
    registered for the first time.  That is the moment — the only moment — the
    requested keys are honoured, which is why the swap is done here and nowhere
    else (GitHub issue #5).
    """
    portal = FakePortal(registered=set())
    _start(portal)
    asked = [
        (entry[0], entry[1]["preferred_trigger"].value)
        for member, body in portal.calls
        if member == "BindShortcuts"
        for entry in body[1]
    ]
    assert asked == [
        ("tersio-dictate", "LOGO+D"),
        ("tersio-dictate-raw", "CTRL+SPACE"),
        ("tersio-mark-wrong", "CTRL+ALT+B"),
        ("tersio-translate", shortcuts.DEFAULT_TRIGGER_TRANSLATE),
        ("tersio-revise", shortcuts.DEFAULT_TRIGGER_REVISE),
    ]


def test_every_shortcut_is_registered_in_one_call_on_a_fresh_machine(
) -> None:
    """One call, so a first run opens KDE's settings window once, not three times."""
    portal = FakePortal(registered=set())
    _start(portal)
    assert portal.bound_ids == [
        shortcuts.SHORTCUT_ID,
        shortcuts.SHORTCUT_ID_RAW,
        shortcuts.SHORTCUT_ID_MARK,
        shortcuts.SHORTCUT_ID_TRANSLATE,
        shortcuts.SHORTCUT_ID_REVISE,
    ]
    assert len([m for m, _ in portal.calls if m == "BindShortcuts"]) == 1


def test_one_missing_shortcut_re_registers_both_not_just_the_missing_one() -> None:
    """The defect that made this rule: ``BindShortcuts`` REPLACES the set.

    Measured 2026-08-19 on this machine.  Binding ``[tersio-dictate-raw]``
    alone, with ``tersio-dictate`` present and holding Ctrl+Space, left the
    portal listing only the raw one and left ``kglobalshortcutsrc`` holding only
    the raw one — the other shortcut deleted, from both, with no error and
    nothing in any log.  Binding only what is missing therefore destroys what is
    not, and the two hotkeys took turns wiping each other out across restarts.

    So: if anything is missing, everything is bound.
    """
    portal = FakePortal(registered={"tersio-dictate", "tersio-mark-wrong"})
    _start(portal)
    assert portal.bound_ids == [
        shortcuts.SHORTCUT_ID,
        shortcuts.SHORTCUT_ID_RAW,
        shortcuts.SHORTCUT_ID_MARK,
        shortcuts.SHORTCUT_ID_TRANSLATE,
        shortcuts.SHORTCUT_ID_REVISE,
    ]


def test_a_subset_is_never_passed_to_bind_whichever_one_is_missing() -> None:
    """The same rule from the other side, so neither order can regress."""
    portal = FakePortal(registered={"tersio-dictate-raw"})
    _start(portal)
    assert portal.bound_ids == [
        shortcuts.SHORTCUT_ID,
        shortcuts.SHORTCUT_ID_RAW,
        shortcuts.SHORTCUT_ID_MARK,
        shortcuts.SHORTCUT_ID_TRANSLATE,
        shortcuts.SHORTCUT_ID_REVISE,
    ]


def test_nothing_is_registered_when_they_all_already_exist() -> None:
    """Phase 1's rule, still standing: ``BindShortcuts`` opens KDE's Shortcuts
    settings window every time it is called, and doing that on every start is
    what Nicklas reported after a day of use."""
    portal = FakePortal(
        registered={
            "tersio-dictate",
            "tersio-dictate-raw",
            "tersio-mark-wrong",
            "tersio-translate",
            "tersio-revise",
        }
    )
    _start(portal)
    assert portal.bound_ids == []


# ---------------------------------------------------------------------------
# The liveness announcement, removed (GitHub issue #4)
# ---------------------------------------------------------------------------

#: Registration states that reach the two different ends of ``start()``: one
#: where every shortcut is missing and all four are bound, and one where none
#: is missing and nothing is bound.  The announcement used to run after both.
_BOTH_ENDS_OF_START = [
    set(),
    {"tersio-dictate", "tersio-dictate-raw", "tersio-mark-wrong", "tersio-translate", "tersio-revise"},
]


@pytest.mark.parametrize("already_registered", _BOTH_ENDS_OF_START)
def test_starting_the_listener_never_reads_the_desktops_shortcut_record(
    monkeypatch: pytest.MonkeyPatch,
    already_registered: set[str],
) -> None:
    """GitHub issue #4: the announcement was removed rather than repaired.

    ``_report_binding`` used to read ``~/.config/kglobalshortcutsrc`` after
    binding and announce the hotkeys live or dead.  It got the answer wrong in
    both directions — the file holds one record per component Tersio has ever
    been started from, and nothing in it says which component is this run's — so
    a session reading its output was worse off than one reading nothing.

    This pins the removal at its seam rather than at its wording: no reading, no
    answer to announce.  It also replaces the fixture this file used to carry,
    which faked ``stored_bindings`` so the suite would not read Nicklas's own
    desktop file and wait three seconds per shortcut for a record that would
    never appear.  With nothing in ``start()`` reading it, that fake has nothing
    left to prevent — and this test fails if the read comes back.
    """
    def refuse(*_args, **_kwargs):  # noqa: ANN002, ANN003, ANN202
        raise AssertionError(
            "start() read the desktop's shortcut record; issue #4 removed that"
        )

    monkeypatch.setattr(hotkeys, "stored_bindings", refuse)
    _start(FakePortal(registered=already_registered))


@pytest.mark.parametrize("already_registered", _BOTH_ENDS_OF_START)
def test_starting_the_listener_claims_nothing_about_a_key_being_live(
    caplog: pytest.LogCaptureFixture,
    already_registered: set[str],
) -> None:
    """The first acceptance criterion of GitHub issue #4, in words.

    The three sentences pinned here are the three the announcement could say.
    Whether the key is really live is now the tray's question (GitHub issue
    #43); the honest answer at startup is to say nothing.
    """
    with caplog.at_level("DEBUG", logger="tersio.hotkey"):
        _start(FakePortal(registered=already_registered))

    assert "hotkey live" not in caplog.text
    assert "MAY NOT BE LIVE" not in caplog.text
    assert "could not confirm the hotkey is live" not in caplog.text


def test_the_config_can_change_which_keys_are_asked_for() -> None:
    portal = FakePortal(registered=set())
    _start(
        portal,
        shortcuts=default_shortcuts(
            "META+D", "META+SHIFT+D", "META+ALT+D", "META+CTRL+D", "META+CTRL+R"
        ),
    )
    triggers = [
        entry[1]["preferred_trigger"].value
        for member, body in portal.calls
        if member == "BindShortcuts"
        for entry in body[1]
    ]
    assert triggers == ["META+D", "META+SHIFT+D", "META+ALT+D", "META+CTRL+D", "META+CTRL+R"]


def test_a_listener_with_no_shortcuts_is_refused() -> None:
    """It would bind nothing, receive nothing, and say it was ready."""
    with pytest.raises(ValueError, match="never do anything"):
        HotkeyListener(FakeBus(), FakePortal(), _noop, shortcuts=[])


def test_each_shortcut_gets_a_description_a_person_can_read() -> None:
    """It is the only place in System Settings a shortcut explains itself."""
    for shortcut in default_shortcuts():
        assert shortcut.description
        assert shortcut.description != shortcut.id


# ---------------------------------------------------------------------------
# Gesture.reset — the one the second shortcut made necessary
# ---------------------------------------------------------------------------

def test_reset_makes_the_next_press_a_fresh_start() -> None:
    """The whole point: a refused start must not leave the machine armed.

    Without this the user's next press on that key would be read as the second
    tap ending a dictation they never began — the key would appear to do
    nothing every other time.
    """
    gesture = Gesture()
    assert gesture.pressed(1.0) == Gesture.START
    gesture.reset()
    assert not gesture.active
    assert gesture.released(1.1) is None
    assert gesture.pressed(2.0) == Gesture.START


def test_reset_keeps_the_key_held_so_autorepeat_is_still_caught() -> None:
    """The refusal must not undo the guard against the desktop repeating itself."""
    gesture = Gesture()
    gesture.pressed(1.0)
    gesture.reset()
    assert gesture.pressed(1.05) is None  # still the same physical press


def test_resetting_a_gesture_that_was_never_started_is_harmless() -> None:
    gesture = Gesture()
    gesture.reset()
    assert gesture.pressed(1.0) == Gesture.START


def test_the_listener_resets_only_the_shortcut_it_is_asked_about() -> None:
    listener = HotkeyListener(FakeBus(), FakePortal(), _noop)
    cleaned, raw, _mark, _translate, _revise = default_shortcuts()
    assert listener._gestures[cleaned.id].pressed(1.0) == Gesture.START  # noqa: SLF001
    assert listener._gestures[raw.id].pressed(1.0) == Gesture.START  # noqa: SLF001
    listener.reset(cleaned.id)
    assert not listener._gestures[cleaned.id].active  # noqa: SLF001
    assert listener._gestures[raw.id].active  # noqa: SLF001


def test_resetting_an_unknown_shortcut_does_nothing() -> None:
    listener = HotkeyListener(FakeBus(), FakePortal(), _noop)
    listener.reset("something-else")  # must not raise


# ---------------------------------------------------------------------------
# Signals reaching the right gesture
# ---------------------------------------------------------------------------

class FakeSignal:
    """A portal ``Activated`` / ``Deactivated`` message."""

    def __init__(self, shortcut_id: str, member: str = "Activated",
                 session: str = "/session/1") -> None:
        from dbus_fast import MessageType

        self.message_type = MessageType.SIGNAL
        self.interface = portal_hotkeys.INTERFACE
        self.member = member
        self.body = [session, shortcut_id, 0, {}]


def test_each_shortcut_drives_its_own_gesture() -> None:
    seen: list[tuple[str, str]] = []

    async def record(shortcut_id: str, action: str) -> None:
        seen.append((shortcut_id, action))

    async def drive() -> None:
        listener = HotkeyListener(FakeBus(), FakePortal(), record)
        await listener.start()
        listener._on_signal(FakeSignal("tersio-dictate"))  # noqa: SLF001
        listener._on_signal(FakeSignal("tersio-dictate-raw"))  # noqa: SLF001
        await asyncio.sleep(0)

    asyncio.run(drive())
    assert seen == [
        ("tersio-dictate", Gesture.START),
        ("tersio-dictate-raw", Gesture.START),
    ]


def test_a_gesture_handler_that_falls_over_is_never_silent(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Nothing awaits these tasks, so an exception has one place left to go.

    Every gesture runs as its own task and no one reads its result, so a failure
    surfaces only as asyncio's "Task exception was never retrieved" at
    garbage-collection time — if at all. That is a dictation lost with no
    explanation, which is the silent failure the tree's fail-loud rule exists to
    stop.

    **This check moved here from ``tests/test_daemon.py`` on 2026-08-25**
    (GitHub issue #66). A dictation stranded by a lost release used to run on a
    detached task of the daemon's own with a backstop of its own; it is now an
    ordinary awaited dictation, so this is the backstop it has.
    """
    async def broken(_shortcut_id: str, _action: str) -> None:
        # Deliberately carrying no message: under ``%s`` an exception like this
        # prints as an empty string, and the line would read "the gesture
        # handler failed: " and stop — a report of a lost dictation with the one
        # useful word taken out. ``%r`` names the class, the traceback names the
        # line.
        raise RuntimeError

    async def drive() -> None:
        listener = HotkeyListener(FakeBus(), FakePortal(), broken)
        await listener.start()
        listener._on_signal(FakeSignal("tersio-dictate"))  # noqa: SLF001
        while listener._tasks:  # noqa: SLF001
            await asyncio.gather(*listener._tasks, return_exceptions=True)  # noqa: SLF001
            # The done callback runs on the next turn of the loop, not when
            # gather returns, so give it one.
            await asyncio.sleep(0)

    with caplog.at_level("ERROR", logger="tersio.hotkey"):
        asyncio.run(drive())

    assert "the gesture handler failed" in caplog.text
    assert "RuntimeError" in caplog.text, "the failure was logged as an empty string"
    assert "Traceback" in caplog.text, "nothing says where it broke"


def test_a_signal_for_a_shortcut_tersio_does_not_own_is_ignored() -> None:
    listener = HotkeyListener(FakeBus(), FakePortal(), _noop)
    listener._session = "/session/1"  # noqa: SLF001
    assert listener._on_signal(FakeSignal("someone-elses-shortcut")) is None  # noqa: SLF001


def test_a_signal_from_another_session_is_ignored() -> None:
    listener = HotkeyListener(FakeBus(), FakePortal(), _noop)
    listener._session = "/session/1"  # noqa: SLF001
    signal = FakeSignal("tersio-dictate", session="/session/other")
    assert listener._on_signal(signal) is None  # noqa: SLF001
    assert not listener._gestures["tersio-dictate"].active  # noqa: SLF001


# ---------------------------------------------------------------------------
# The third shortcut: one press, one meaning (GitHub issue #35)
# ---------------------------------------------------------------------------

def test_the_mark_key_reports_one_action_on_the_press() -> None:
    seen: list[tuple[str, str]] = []

    async def record(shortcut_id: str, action: str) -> None:
        seen.append((shortcut_id, action))

    async def drive() -> None:
        listener = HotkeyListener(FakeBus(), FakePortal(), record)
        await listener.start()
        listener._on_signal(FakeSignal(shortcuts.SHORTCUT_ID_MARK))  # noqa: SLF001
        await asyncio.sleep(0)

    asyncio.run(drive())
    assert seen == [(shortcuts.SHORTCUT_ID_MARK, shortcuts.PRESS)]


def test_the_mark_key_says_nothing_on_the_release() -> None:
    """No tap-versus-hold: holding it must not mean something else."""
    seen: list[tuple[str, str]] = []

    async def record(shortcut_id: str, action: str) -> None:
        seen.append((shortcut_id, action))

    async def drive() -> None:
        listener = HotkeyListener(FakeBus(), FakePortal(), record)
        await listener.start()
        listener._on_signal(FakeSignal(shortcuts.SHORTCUT_ID_MARK, member="Deactivated"))  # noqa: SLF001
        await asyncio.sleep(0)

    asyncio.run(drive())
    assert seen == []


def test_pressing_the_mark_key_twice_reports_twice() -> None:
    """Unlike a dictation key, the second press is not a toggle of the first."""
    seen: list[tuple[str, str]] = []

    async def record(shortcut_id: str, action: str) -> None:
        seen.append((shortcut_id, action))

    async def drive() -> None:
        listener = HotkeyListener(FakeBus(), FakePortal(), record)
        await listener.start()
        for _ in range(2):
            listener._on_signal(FakeSignal(shortcuts.SHORTCUT_ID_MARK))  # noqa: SLF001
            listener._on_signal(  # noqa: SLF001
                FakeSignal(shortcuts.SHORTCUT_ID_MARK, member="Deactivated")
            )
        await asyncio.sleep(0)

    asyncio.run(drive())
    assert seen == [
        (shortcuts.SHORTCUT_ID_MARK, shortcuts.PRESS),
        (shortcuts.SHORTCUT_ID_MARK, shortcuts.PRESS),
    ]


def test_resetting_the_mark_shortcut_is_harmless() -> None:
    """It owns no gesture machine; the caller must not have to know that."""
    listener = _start(FakePortal())
    listener.reset(shortcuts.SHORTCUT_ID_MARK)


def test_the_mark_key_avoids_the_combinations_hidden_inside_it() -> None:
    """CTRL+ALT+W was rejected: release Alt first and Ctrl+W closes a tab."""
    assert shortcuts.DEFAULT_TRIGGER_MARK == "CTRL+ALT+B"
