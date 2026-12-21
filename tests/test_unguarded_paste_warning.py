"""Pasting with the wrong-window check off says so (GitHub issue #247).

With ``paste_into_focused_window`` on, Tersio pastes into whichever window has
focus when the text is ready, unless the focus guard sees that the user moved.
When the guard could not start, or could not read the window for one delivery,
that check is missing and the text can land in a window the user left.  The
desktops' guards logged it; nobody reads a log of a Tersio started at login.

Three surfaces, one test group each:

* at start-up, pasting on and the guard off: one card that stays, and a greyed
  tray line while it is off.  The guard on, or pasting off, shows neither;
* per delivery: a paste with no focus reading carries one note, a guarded paste
  none;
* the rule that stays: nothing is withheld on a missing reading.

The words are driven here; the card on a real screen and the tray line on a
real panel are not.
"""
from __future__ import annotations

import asyncio
import dataclasses

import pytest

import test_tray_in_the_daemon as harness
from desktops import PARTS
from test_pipeline import (
    FOUNDING_CLEANED,
    FOUNDING_RAW,
    FakeCleaner,
    FakeDelivery,
    FakeFocus,
    FakeTranscriber,
    _run,
)
from tersio import daemon, present, tray
from tersio.config import Config
from tersio.desktop import Window
from tersio.present import FinishedDictation, PastingPresenter

SPOKEN_IN = Window("uuid-a", "org.kde.kate", "notes.md — Kate")
MOVED_TO = Window("uuid-b", "firefox", "Inbox")


# ---------------------------------------------------------------------------
# Start-up: the card and the tray line
# ---------------------------------------------------------------------------


class _Guard(harness.FakeFocusGuard):
    """A focus guard whose start-up answer the test chooses, and which counts asks."""

    def __init__(self, order: list[str], *, on: bool) -> None:
        super().__init__(order)
        self._on = on
        self.starts = 0

    async def start(self) -> bool:
        self.starts += 1
        return self._on


def _start(
    monkeypatch: pytest.MonkeyPatch, *, pasting: bool, guard_on: bool
) -> "tuple[list[str], tray.Tray, _Guard]":
    """A real ``run()`` with pasting and the guard as given; the cards that
    stayed, the tray it built and the guard it asked."""
    made: list[harness.FakeNotifier] = []
    guards: list[_Guard] = []

    class Recording(harness.FakeNotifier):
        def __init__(self, _bus: object) -> None:
            super().__init__()
            made.append(self)

    real = harness._fake_the_whole_desktop

    def fake(monkeypatch, error=None, cleanup=None):  # noqa: ANN001, ANN202
        started = real(monkeypatch, error, cleanup)
        monkeypatch.setattr(daemon, "Notifier", Recording)
        monkeypatch.setattr(
            daemon.Config,
            "load",
            classmethod(
                lambda cls, *a: dataclasses.replace(  # noqa: ARG005
                    Config._defaults(), paste_into_focused_window=pasting
                )
            ),
        )

        def guard(_bus: object) -> _Guard:
            made_guard = _Guard(started.order, on=guard_on)
            guards.append(made_guard)
            return made_guard

        monkeypatch.setattr(PARTS, "focus", guard)
        return started

    monkeypatch.setattr(harness, "_fake_the_whole_desktop", fake)

    async def look(started: harness._Started) -> None:
        return None

    started = harness._run_until_the_icon_is_up(monkeypatch, look)
    return made[0].stayed, started.trays[0], guards[0]


def _paste_guard_lines(icon_tray: tray.Tray) -> "list[tray.MenuItem]":
    return [item for item in icon_tray.menu() if item.id == tray.PASTE_GUARD_ITEM]


def test_pasting_on_and_the_guard_off_raises_one_card_that_stays(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stayed, _, _ = _start(monkeypatch, pasting=True, guard_on=False)

    assert stayed == [present.UNGUARDED_PASTE_WORDS]


def test_pasting_on_and_the_guard_off_puts_a_greyed_line_in_the_tray(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, icon_tray, _ = _start(monkeypatch, pasting=True, guard_on=False)

    lines = _paste_guard_lines(icon_tray)
    assert [(line.label, line.enabled) for line in lines] == [
        (present.UNGUARDED_PASTE_WORDS, False)
    ]
    assert present.UNGUARDED_PASTE_WORDS in icon_tray.tooltip


def test_pasting_on_and_the_guard_on_shows_neither(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stayed, icon_tray, guard = _start(monkeypatch, pasting=True, guard_on=True)

    assert guard.starts == 1, "the guard was asked, so this is the road under test"
    assert stayed == []
    assert _paste_guard_lines(icon_tray) == []
    assert present.UNGUARDED_PASTE_WORDS not in icon_tray.tooltip


def test_pasting_off_and_a_guard_that_would_fail_shows_neither(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stayed, icon_tray, guard = _start(monkeypatch, pasting=False, guard_on=False)

    # Ticket #711: the window is read at every press whatever the setting, so
    # the reading is started once even with pasting off; what stays true is
    # that a reading that would not start raises no card and no tray line.
    assert guard.starts == 1, "the reading is started once, with pasting off too"
    assert stayed == []
    assert _paste_guard_lines(icon_tray) == []
    assert present.UNGUARDED_PASTE_WORDS not in icon_tray.tooltip


def test_the_words_name_the_risk_and_the_fix_in_plain_language() -> None:
    words = present.UNGUARDED_PASTE_WORDS

    assert "window" in words
    assert "paste_into_focused_window" in words, "the way back to the box is named"
    assert "focus guard" not in words.lower(), "a developer's word, not the user's"


def test_the_tray_line_is_a_plain_statement_with_a_number_of_its_own() -> None:
    icon_tray = tray.Tray(
        pause=tray.Pause(), stop=lambda: None, paste_guard=present.UNGUARDED_PASTE_WORDS
    )
    numbers = [item.id for item in icon_tray.menu()]

    assert len(numbers) == len(set(numbers)), "no entry shares another's number"
    assert not any(
        item.enabled for item in icon_tray.menu() if item.id == tray.PASTE_GUARD_ITEM
    )


def test_a_tray_built_without_the_new_parameter_shows_no_line() -> None:
    icon_tray = tray.Tray(pause=tray.Pause(), stop=lambda: None)

    assert _paste_guard_lines(icon_tray) == []


# ---------------------------------------------------------------------------
# Per delivery: the one-off note
# ---------------------------------------------------------------------------


def _dictation(target_window: "Window | None") -> FinishedDictation:
    return FinishedDictation(text="Hello.", mode="cleaned", target_window=target_window)


def test_a_paste_with_no_guard_is_marked_unchecked() -> None:
    presenter = PastingPresenter(delivery=FakeDelivery(), focus=None)

    delivered = asyncio.run(presenter.present(_dictation(None)))

    assert delivered.pasted and delivered.unchecked


def test_a_paste_whose_reading_failed_is_marked_unchecked() -> None:
    presenter = PastingPresenter(delivery=FakeDelivery(), focus=FakeFocus(None))

    delivered = asyncio.run(presenter.present(_dictation(SPOKEN_IN)))

    assert delivered.pasted and delivered.unchecked


def test_a_paste_with_no_window_at_the_start_is_marked_unchecked() -> None:
    presenter = PastingPresenter(delivery=FakeDelivery(), focus=FakeFocus(SPOKEN_IN))

    delivered = asyncio.run(presenter.present(_dictation(None)))

    assert delivered.pasted and delivered.unchecked


def test_a_guarded_paste_is_not_marked() -> None:
    presenter = PastingPresenter(delivery=FakeDelivery(), focus=FakeFocus(SPOKEN_IN))

    delivered = asyncio.run(presenter.present(_dictation(SPOKEN_IN)))

    assert delivered.pasted and not delivered.unchecked


def test_a_withheld_paste_is_not_marked_either() -> None:
    delivery = FakeDelivery()
    presenter = PastingPresenter(delivery=delivery, focus=FakeFocus(MOVED_TO))

    delivered = asyncio.run(presenter.present(_dictation(SPOKEN_IN)))

    assert not delivered.pasted and not delivered.unchecked
    assert delivery.pasted == []


def test_unknown_is_still_not_changed_the_unchecked_paste_goes_ahead() -> None:
    delivery = FakeDelivery()
    presenter = PastingPresenter(delivery=delivery, focus=FakeFocus(None))

    asyncio.run(presenter.present(_dictation(SPOKEN_IN)))

    assert delivery.pasted == ["Hello."]


def test_an_unchecked_paste_that_failed_keeps_the_failures_own_sentence() -> None:
    from tersio.desktop import DeliveryError

    delivery = FakeDelivery(deliver_error=DeliveryError("no keys", text_saved=True))
    presenter = PastingPresenter(delivery=delivery, focus=None)

    delivered = asyncio.run(presenter.present(_dictation(None)))

    assert delivered.failure == present.PASTE_FAILED
    assert not delivered.unchecked


def test_the_pipeline_says_the_note_once_after_an_unchecked_paste() -> None:
    outcome, parts, _ = _run(
        transcriber=FakeTranscriber("vi ses klockan tre"),
        cleaner=FakeCleaner("Vi ses klockan tre."),
        focus=None,
    )

    assert outcome == "pasted_cleaned"
    assert parts["notifier"].said == [present.PASTED_UNCHECKED_NOTICE]


def test_the_pipeline_says_nothing_after_a_guarded_paste() -> None:
    _, parts, _ = _run(
        transcriber=FakeTranscriber("vi ses klockan tre"),
        cleaner=FakeCleaner("Vi ses klockan tre."),
        focus=FakeFocus(SPOKEN_IN),
        target_window=SPOKEN_IN,
    )

    assert parts["notifier"].said == []


def test_the_note_joins_the_numbers_caution_into_one_statement() -> None:
    """One dictation makes one statement; the desktop would replace a first card."""
    _, parts, _ = _run(
        transcriber=FakeTranscriber(FOUNDING_RAW),
        cleaner=FakeCleaner(FOUNDING_CLEANED),
        focus=None,
    )

    said = parts["notifier"].said
    assert len(said) == 1
    assert present.PASTED_UNCHECKED_NOTICE in said[0]
    assert present.NUMBERS_CHANGED_NOTICE in said[0]


def test_the_note_says_what_it_is_in_the_issues_words() -> None:
    assert "without checking the window" in present.PASTED_UNCHECKED_NOTICE.lower()
