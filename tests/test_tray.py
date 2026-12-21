"""The icon in the panel: what it shows, and what its two menu entries do.

GitHub issue #39.  Everything decidable about the tray lives in
:mod:`tersio.tray` and is driven here with a fake icon that draws nothing.  The
D-Bus half is :mod:`tersio.tray_sni` and is tested in
``tests/test_tray_sni.py``; the split is :mod:`tersio.overlay` and
:mod:`tersio.desktop.layershell`'s, and for the same reason — no test in this
repository reaches a desktop.

**Pause is a fact with one home.**  :class:`tersio.tray.Pause` holds it, the
tray is the only thing that writes it, and :class:`tersio.daemon.Dictation` is
the only thing that reads it.  Two copies of "is Tersio paused" would drift,
and the way that drift shows up is a hotkey that does nothing beside an icon
that says everything is fine — which is exactly the fault the icon exists to
rule out.
"""

from __future__ import annotations

import asyncio
import threading

import pytest

from tersio import tray
from tersio.cleanup import REMEDY_SETUP, REMEDY_UNLOCK, CleanupUnavailable
from tersio.tray import PAUSE_ITEM, QUIT_ITEM, Pause, Tray


class FakeIcon:
    """Counts what the desktop would have been asked to redraw.

    *error* makes every call fail, which is how "a tray that cannot be redrawn
    never costs a pause" is checked rather than claimed.
    """

    def __init__(self, error: Exception | None = None) -> None:
        self._error = error
        self.starts = 0
        self.refreshes = 0
        self.closes = 0

    async def start(self) -> None:
        self.starts += 1
        if self._error is not None:
            raise self._error

    async def refresh(self) -> None:
        self.refreshes += 1
        if self._error is not None:
            raise self._error

    async def close(self) -> None:
        self.closes += 1
        if self._error is not None:
            raise self._error


def _tray(icon: FakeIcon | None = None):  # noqa: ANN202
    """A tray with a fake icon, plus the list its Quit entry writes into."""
    stopped: list[bool] = []
    icon = FakeIcon() if icon is None else icon
    obj = Tray(pause=Pause(), stop=lambda: stopped.append(True))
    obj.attach(icon)
    return obj, icon, stopped


# ---------------------------------------------------------------------------
# What the icon says
# ---------------------------------------------------------------------------


def test_a_fresh_tersio_is_not_paused() -> None:
    assert Pause().paused is False


def test_the_running_icon_and_the_paused_icon_are_different_pictures() -> None:
    """The criterion is that a pause is never mistaken for a fault.

    A tooltip nobody hovers over cannot carry that, so the picture has to
    change too.  Both names are Breeze's own and both were confirmed present on
    this machine on 2026-08-26.
    """
    assert tray.RUNNING_ICON != tray.PAUSED_ICON


def test_the_icon_changes_when_tersio_is_paused() -> None:
    obj, _, _ = _tray()
    assert obj.icon_name == tray.RUNNING_ICON

    asyncio.run(obj.clicked(PAUSE_ITEM))

    assert obj.icon_name == tray.PAUSED_ICON


def test_the_tooltip_names_tersio_in_both_states() -> None:
    """An acceptance criterion of its own: the tooltip has to say whose icon
    this is.  A panel holds a dozen small pictures and none of them is labelled.
    """
    obj, _, _ = _tray()
    assert "Tersio" in obj.tooltip

    asyncio.run(obj.clicked(PAUSE_ITEM))

    assert "Tersio" in obj.tooltip


def test_the_tooltip_says_which_state_tersio_is_in() -> None:
    obj, _, _ = _tray()
    running = obj.tooltip

    asyncio.run(obj.clicked(PAUSE_ITEM))

    assert obj.tooltip != running
    assert "pause" in obj.tooltip.lower()


# ---------------------------------------------------------------------------
# The menu
# ---------------------------------------------------------------------------


def test_the_menu_has_exactly_the_two_entries_the_ticket_asks_for() -> None:
    obj, _, _ = _tray()

    assert [item.id for item in obj.menu()] == [PAUSE_ITEM, QUIT_ITEM]


def test_the_pause_entry_offers_the_move_that_is_available() -> None:
    """One entry, two labels — never "Pause" next to a Tersio already paused.

    A menu that offers an action already taken is a menu that cannot be used to
    read the state, and reading the state is half of what this icon is for.
    """
    obj, _, _ = _tray()
    assert obj.menu()[0].label == tray.PAUSE_LABEL

    asyncio.run(obj.clicked(PAUSE_ITEM))

    assert obj.menu()[0].label == tray.RESUME_LABEL


def test_quit_is_always_offered_by_the_same_words() -> None:
    obj, _, _ = _tray()
    assert obj.menu()[1].label == tray.QUIT_LABEL

    asyncio.run(obj.clicked(PAUSE_ITEM))

    assert obj.menu()[1].label == tray.QUIT_LABEL


# ---------------------------------------------------------------------------
# Clicking
# ---------------------------------------------------------------------------


def test_clicking_pause_pauses_and_asks_the_desktop_to_redraw() -> None:
    obj, icon, _ = _tray()

    asyncio.run(obj.clicked(PAUSE_ITEM))

    assert obj.paused is True
    assert icon.refreshes == 1


def test_clicking_it_again_resumes_without_anything_being_rebuilt() -> None:
    """"Unpause restores them, all without restarting" — the criterion.

    Nothing is torn down and nothing is built: the flag goes back and the
    picture goes back with it.
    """
    obj, icon, _ = _tray()

    asyncio.run(obj.clicked(PAUSE_ITEM))
    asyncio.run(obj.clicked(PAUSE_ITEM))

    assert obj.paused is False
    assert obj.icon_name == tray.RUNNING_ICON
    assert icon.starts == 0, "resuming rebuilt the icon"


def test_clicking_quit_asks_the_daemon_to_stop() -> None:
    """It asks; it does not shut anything down itself.

    The shutdown is :func:`tersio.daemon.run`'s own ``finally`` — the one that
    names a lost dictation and then releases the shortcuts, the portal session
    and the microphone.  A second shutdown path here would be a second thing to
    keep correct, and the first one to fall behind.
    """
    obj, _, stopped = _tray()

    asyncio.run(obj.clicked(QUIT_ITEM))

    assert stopped == [True]


def test_quitting_does_not_pause_on_the_way_out() -> None:
    """A dictation still in the pipeline is finished by the shutdown, not
    refused by a pause nobody asked for."""
    obj, _, _ = _tray()

    asyncio.run(obj.clicked(QUIT_ITEM))

    assert obj.paused is False


def test_a_click_on_an_entry_the_menu_does_not_have_changes_nothing() -> None:
    """The id comes off the message bus, so it is somebody else's number."""
    obj, icon, stopped = _tray()

    asyncio.run(obj.clicked(99))

    assert obj.paused is False
    assert stopped == []
    assert icon.refreshes == 0


# ---------------------------------------------------------------------------
# When the tray cannot be drawn
# ---------------------------------------------------------------------------


def test_a_redraw_that_fails_never_costs_the_pause(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The flag is what stops the dictation; the picture only reports it.

    So a panel that will not redraw leaves a Tersio that is genuinely paused
    behind an icon that says otherwise — bad, said out loud, and still better
    than a pause that silently did not happen.
    """
    obj, _, _ = _tray(FakeIcon(RuntimeError("the panel went away")))

    with caplog.at_level("ERROR", logger="tersio.tray"):
        asyncio.run(obj.clicked(PAUSE_ITEM))

    assert obj.paused is True
    assert "the panel went away" in caplog.text


def test_closing_the_tray_takes_the_icon_off_the_panel() -> None:
    obj, icon, _ = _tray()

    asyncio.run(obj.close())

    assert icon.closes == 1


def test_closing_a_tray_that_never_got_an_icon_is_harmless() -> None:
    """Which is the state :func:`tersio.tray.build` leaves behind on a desktop
    with no tray at all, and the daemon's teardown closes it unconditionally."""
    obj = Tray(pause=Pause(), stop=lambda: None)

    asyncio.run(obj.close())

    assert obj.paused is False


def test_an_icon_that_cannot_be_built_leaves_tersio_dictating(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tray is a convenience; the hotkeys are the program.

    :mod:`tersio.overlay`'s rule, applied again: a start that cannot draw says
    so and carries on.  What it costs here is named out loud, because with no
    terminal the log line is the only sign.
    """
    def refuse() -> type:
        raise tray.TrayError("no StatusNotifierWatcher on this bus")

    monkeypatch.setattr(tray, "_import_icon", refuse)

    with caplog.at_level("ERROR", logger="tersio.tray"):
        built = asyncio.run(tray.build(object(), pause=Pause(), stop=lambda: None))

    assert "no StatusNotifierWatcher" in caplog.text
    assert asyncio.run(built.clicked(PAUSE_ITEM)) is None


def test_a_built_tray_is_put_on_the_panel_straight_away() -> None:
    """Building it is not showing it — the icon has to be registered too."""
    icon = FakeIcon()

    built = asyncio.run(
        tray.build(object(), pause=Pause(), stop=lambda: None, icon=icon)
    )

    assert icon.starts == 1
    assert built.icon_name == tray.RUNNING_ICON


def test_an_icon_that_will_not_register_leaves_tersio_dictating(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The failure that actually happens: the bus is there and the watcher
    is not, so building the object works and registering it does not."""
    icon = FakeIcon(RuntimeError("no such name org.kde.StatusNotifierWatcher"))

    with caplog.at_level("ERROR", logger="tersio.tray"):
        built = asyncio.run(
            tray.build(object(), pause=Pause(), stop=lambda: None, icon=icon)
        )

    assert "org.kde.StatusNotifierWatcher" in caplog.text
    assert built.paused is False


# ---------------------------------------------------------------------------
# The third state: cleaned dictation has no key
# ---------------------------------------------------------------------------


def _off(remedy: str = REMEDY_SETUP) -> CleanupUnavailable:
    """The answer a cleaned dictation gets when there is no usable key."""
    return CleanupUnavailable("no ANTHROPIC_API_KEY anywhere yet", remedy)


def _tray_with_cleanup(ask=None):  # noqa: ANN001, ANN202
    """A tray, its fake icon, and the shared flag the daemon would write."""
    state = tray.CleanupState()
    icon = FakeIcon()
    obj = Tray(pause=Pause(), stop=lambda: None, cleanup=state, ask=ask)
    obj.attach(icon)
    return obj, icon, state


def test_a_fresh_tersio_believes_cleaned_dictation_works() -> None:
    """Nothing has been asked yet, and the icon must not cry wolf at login.

    The start-up ask happens before the icon is built, so by the time anything
    is drawn the answer is in — see ``tests/test_tray_in_the_daemon.py``.
    """
    assert tray.CleanupState().available is True
    assert tray.CleanupState().remedy is None


def test_the_three_states_are_three_different_pictures() -> None:
    """The acceptance criterion in one line: broken is distinct from both
    normal and paused, so the panel can be read across the room."""
    assert len({tray.RUNNING_ICON, tray.PAUSED_ICON, tray.CLEANUP_OFF_ICON}) == 3


def test_the_icon_says_so_when_cleaned_dictation_has_no_key() -> None:
    obj, _, state = _tray_with_cleanup()
    assert obj.icon_name == tray.RUNNING_ICON

    asyncio.run(state.record(_off()))

    assert obj.icon_name == tray.CLEANUP_OFF_ICON


def test_a_key_that_appears_puts_the_ordinary_picture_back() -> None:
    """GitHub issue #95: the key can be stored while Tersio is running, so the
    icon has to be able to go back as well as forward."""
    obj, _, state = _tray_with_cleanup()
    asyncio.run(state.record(_off()))

    asyncio.run(state.record(object()))  # a Cleaner, as far as this cares

    assert obj.icon_name == tray.RUNNING_ICON
    assert obj.cleanup_available is True


def test_a_pause_wins_the_picture_when_both_are_true() -> None:
    """A forgotten pause looking like a fault is the whole reason this icon
    exists, so nothing may hide it — not even a second real problem."""
    obj, _, state = _tray_with_cleanup()
    asyncio.run(state.record(_off()))

    asyncio.run(obj.clicked(PAUSE_ITEM))

    assert obj.icon_name == tray.PAUSED_ICON


def test_the_tooltip_names_the_fix_rather_than_saying_something_is_wrong() -> None:
    obj, _, state = _tray_with_cleanup()

    asyncio.run(state.record(_off()))

    assert "Tersio" in obj.tooltip
    assert REMEDY_SETUP in obj.tooltip
    assert "raw" in obj.tooltip.lower(), "it must say what still works"


def test_the_tooltip_says_both_when_tersio_is_paused_and_has_no_key() -> None:
    """The picture can only carry one of them; the words carry both, because a
    reader who resumes must not be left thinking cleanup came back with it."""
    obj, _, state = _tray_with_cleanup()
    asyncio.run(state.record(_off()))

    asyncio.run(obj.clicked(PAUSE_ITEM))

    assert "pause" in obj.tooltip.lower()
    assert REMEDY_SETUP in obj.tooltip


def test_the_two_ways_of_having_no_key_are_told_apart_in_words() -> None:
    """Nothing stored and a keyring nobody could ask need different repairs.

    ``setup`` writes to the same store and fails the same way, so telling
    somebody with a locked keyring to store a key sends them to the one command
    that repeats the failure (GitHub issue #95).  The remedy arrives already
    phrased, which is what keeps this module from having to know they are two.
    """
    obj, _, state = _tray_with_cleanup()

    asyncio.run(state.record(_off(REMEDY_UNLOCK)))
    locked = obj.tooltip

    asyncio.run(state.record(_off(REMEDY_SETUP)))

    assert REMEDY_UNLOCK in locked
    assert locked != obj.tooltip
    assert REMEDY_SETUP in obj.tooltip


# ---------------------------------------------------------------------------
# What the menu says about it
# ---------------------------------------------------------------------------


def test_the_ordinary_menu_is_still_two_entries_long() -> None:
    """A menu that grows is a menu somebody has to read, and the line about a
    missing key is there only while there is one."""
    obj, _, _ = _tray_with_cleanup()

    assert [item.id for item in obj.menu()] == [PAUSE_ITEM, QUIT_ITEM]


def test_the_menu_says_what_is_wrong_and_what_to_do_about_it() -> None:
    """The acceptance criterion: clicking the icon opens the menu, so this is
    where "says what is wrong and what to do" has to land."""
    obj, _, state = _tray_with_cleanup()

    asyncio.run(state.record(_off()))
    first = obj.menu()[0]

    assert first.id == tray.CLEANUP_ITEM
    assert tray.CLEANUP_OFF_LABEL in first.label
    assert REMEDY_SETUP in first.label


def test_that_line_cannot_be_clicked() -> None:
    """A tray handed no terminal opener has nothing for a click to do, so its
    line stays the greyed statement naming the command (GitHub issue #95).
    With an opener the line is the clickable *Set up cleanup…*
    (``tests/test_tray_set_up_cleanup.py``, issue #699)."""
    obj, _, state = _tray_with_cleanup()
    asyncio.run(state.record(_off()))

    assert obj.menu()[0].enabled is False


def test_clicking_it_anyway_changes_nothing() -> None:
    """A disabled entry sends no event — but the ids arrive off the message
    bus, so this is not something the menu gets to assume."""
    obj, icon, state = _tray_with_cleanup()
    asyncio.run(state.record(_off()))
    icon.refreshes = 0

    asyncio.run(obj.clicked(tray.CLEANUP_ITEM))

    assert obj.paused is False
    assert icon.refreshes == 0


def test_pause_and_quit_keep_their_numbers_when_the_line_appears() -> None:
    """The numbers come back from the panel when an entry is clicked, so an
    entry appearing above them must not renumber anything."""
    obj, _, state = _tray_with_cleanup()
    asyncio.run(state.record(_off()))

    assert [item.id for item in obj.menu()] == [
        tray.CLEANUP_ITEM,
        PAUSE_ITEM,
        QUIT_ITEM,
    ]


# ---------------------------------------------------------------------------
# When the panel is told
# ---------------------------------------------------------------------------


def test_the_panel_is_redrawn_the_moment_the_answer_changes() -> None:
    obj, icon, state = _tray_with_cleanup()

    assert asyncio.run(state.record(_off())) is True
    assert icon.refreshes == 1


def test_the_same_answer_twice_is_not_redrawn_twice() -> None:
    """Every cleaned dictation of a keyless morning produces this answer, and
    a repaint each time is three D-Bus announcements per dictation to draw the
    picture that is already there."""
    obj, icon, state = _tray_with_cleanup()
    asyncio.run(state.record(_off()))

    assert asyncio.run(state.record(_off())) is False
    assert icon.refreshes == 1


def test_a_refusal_whose_remedy_changed_is_redrawn() -> None:
    """A keyring that locks while Tersio runs turns "store a key" into "unlock
    your keyring", and the menu prints the remedy."""
    obj, icon, state = _tray_with_cleanup()
    asyncio.run(state.record(_off(REMEDY_SETUP)))

    assert asyncio.run(state.record(_off(REMEDY_UNLOCK))) is True
    assert icon.refreshes == 2


def test_a_state_nothing_is_watching_still_records() -> None:
    """Which is a Dictation built without a tray — every daemon test, and every
    run whose tray could not be put on the panel."""
    state = tray.CleanupState()

    assert asyncio.run(state.record(_off())) is True
    assert state.available is False


# ---------------------------------------------------------------------------
# Opening the menu asks again
# ---------------------------------------------------------------------------


def test_opening_the_menu_asks_whether_there_is_a_key_now() -> None:
    """The moment that makes ``./run.sh setup`` visible without dictating.

    GitHub issue #95 moved the key into the desktop secret store, which answers
    a running process at any time — so an icon painted once at start-up would go
    on saying "no key" all day after the key was stored.
    """
    answers = [_off(), object()]
    obj, icon, state = _tray_with_cleanup(ask=answers.pop)
    asyncio.run(state.record(_off()))
    icon.refreshes = 0

    changed = asyncio.run(obj.menu_opening())

    assert changed is True
    assert obj.icon_name == tray.RUNNING_ICON
    assert icon.refreshes == 1


def test_the_lookup_never_runs_on_the_event_loop() -> None:
    """It ends in a bounded ``thread.join`` of up to seven seconds
    (``tersio/secretstore_dbus.py``), and this loop carries every hotkey, every
    notification and every box confirmation.  Blocking it stops all three, and
    it blocks hardest in exactly the state this whole feature is for — no key
    stored.  ``tersio/daemon.py``'s ``Dictation._run_pipeline`` makes the same
    crossing for the same reason.
    """
    where: list[int] = []

    def ask():  # noqa: ANN202
        where.append(threading.get_ident())
        return _off()

    obj, _, _ = _tray_with_cleanup(ask=ask)

    async def open_it() -> None:
        where.append(threading.get_ident())
        await obj.menu_opening()

    asyncio.run(open_it())

    assert len(where) == 2
    assert where[0] != where[1], "the key lookup ran on the event loop"


def test_a_slow_lookup_does_not_hang_the_menu(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The panel is waiting for this answer, so the wait is bounded.

    The slow case is a keyring that is not answering, and that is exactly the
    case where the menu is already showing the right thing — so it is drawn
    without waiting, and corrected by the repaint when the answer lands.
    """
    monkeypatch.setattr(tray, "MENU_ASK_TIMEOUT_S", 0.01)
    let_go = threading.Event()

    def ask():  # noqa: ANN202
        let_go.wait(timeout=5.0)
        return _off()

    obj, icon, _ = _tray_with_cleanup(ask=ask)

    async def open_then_let_the_lookup_finish() -> bool:
        answered = await obj.menu_opening()
        let_go.set()
        await obj._checking  # noqa: SLF001 — the lookup the menu did not wait for
        return answered

    try:
        assert asyncio.run(open_then_let_the_lookup_finish()) is False
    finally:
        let_go.set()

    assert obj.icon_name == tray.CLEANUP_OFF_ICON, "the late answer never landed"
    assert icon.refreshes == 1


def test_two_openings_in_a_row_share_one_lookup() -> None:
    """Openings that arrive before the first lookup has begun asking (the same
    loop tick) share it, so they start one thread against a keyring that is not
    answering rather than two.  An opening after the lookup has begun asking
    starts its own (GitHub issue #112)."""
    asked: list[int] = []

    def ask():  # noqa: ANN202
        asked.append(1)
        return _off()

    obj, _, _ = _tray_with_cleanup(ask=ask)

    async def open_it_twice() -> None:
        await asyncio.gather(obj.menu_opening(), obj.menu_opening())

    asyncio.run(open_it_twice())

    assert len(asked) == 1


def test_a_tray_with_nowhere_to_ask_answers_without_asking() -> None:
    """Which is every tray built before GitHub issue #43, and every one in a
    test that does not care."""
    obj, icon, _ = _tray_with_cleanup()

    assert asyncio.run(obj.menu_opening()) is False
    assert icon.refreshes == 0


def test_a_lookup_that_fails_leaves_the_last_answer_standing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A stale picture is worse than a true one and better than a menu that
    stopped answering."""
    def ask():  # noqa: ANN202
        raise RuntimeError("the secret store went away")

    obj, _, state = _tray_with_cleanup(ask=ask)
    asyncio.run(state.record(_off()))

    with caplog.at_level("WARNING", logger="tersio.tray"):
        assert asyncio.run(obj.menu_opening()) is False

    assert "the secret store went away" in caplog.text
    assert obj.icon_name == tray.CLEANUP_OFF_ICON


def test_nothing_in_the_tray_polls() -> None:
    """A timer asking every few seconds would be a D-Bus round trip for ever, to
    learn nothing about a state that changes when somebody runs one command.

    The two moments that ask are the two moments the answer matters: a cleaned
    dictation, and the menu being opened.  Read as text because a poll started
    somewhere in this module would otherwise only show up as a slow, silent
    cost nobody measures.
    """
    from pathlib import Path

    source = Path(tray.__file__).read_text()

    for timer in ("call_later", "call_at", "asyncio.sleep", "while True"):
        assert timer not in source, f"{timer} looks like a poll in tersio/tray.py"


def test_closing_gives_up_on_a_lookup_that_is_still_waiting() -> None:
    """A shutdown is never made to wait on a keyring that is not answering, and
    the answer has nothing left to draw into by then.

    Turns red when the loop in ``Tray.close()`` that cancels every pending
    menu lookup is removed (#536): the lookup then keeps running past the
    close.  Both checks on the lookup are made inside the running loop, because
    ``asyncio.run`` cancels every task still pending on its way out and would
    do the cancelling this test is there to prove ``close()`` did.
    """
    let_go = threading.Event()
    seen: dict[str, object] = {}

    def ask():  # noqa: ANN202
        let_go.wait(timeout=5.0)
        return _off()

    obj, icon, _ = _tray_with_cleanup(ask=ask)

    async def open_then_close() -> None:
        opening = asyncio.ensure_future(obj.menu_opening())
        await asyncio.sleep(0)
        await obj.close()
        seen["cancelling"] = obj._checking.cancelling()  # noqa: SLF001
        await asyncio.sleep(0)
        seen["cancelled"] = obj._checking.cancelled()  # noqa: SLF001
        opening.cancel()

    try:
        asyncio.run(open_then_close())
    finally:
        let_go.set()

    assert icon.closes == 1
    assert seen["cancelling"] > 0  # type: ignore[operator]
    assert seen["cancelled"] is True
