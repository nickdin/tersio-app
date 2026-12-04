"""Wave 2 fixes to what the history's part holds and when it reads (#475's findings).

Each test names the finding it answers.  The part, its loop and its record are
those of ``tests/test_history_window.py``; nothing here touches the desktop.
"""
from __future__ import annotations

import threading
import time
from datetime import date, timedelta

import pytest

from tests.test_history_window import (  # noqa: F401 — the fixtures are used by name
    EARLIER,
    NOW,
    _World,
    _line,
    loop,
    world,
)
from tersio import history_window, mirror
from tersio.history import DATES_REVERSED, Filter, Period


# ---------------------------------------------------------------------------
# #488: a list that says why it is empty does not also say nothing has arrived
# ---------------------------------------------------------------------------


def test_488_two_dates_in_the_wrong_order_are_said_and_the_list_does_not_say_nothing_arrived(
    world: _World,
) -> None:
    world.write(_line(EARLIER, "a dictation that has arrived"))
    world.part.refresh()
    world.part.set_period(Period.DATES)

    world.part.set_dates("2026-12-03", "2026-12-01")

    snap = world.part.snapshot()
    assert DATES_REVERSED in (snap.problem or "")
    assert snap.empty_line is None


def test_488_a_list_empty_for_no_problem_still_says_which_kind_of_empty(
    world: _World,
) -> None:
    world.part.refresh()
    assert world.part.snapshot().empty_line == history_window.NOTHING_YET

    world.write(_line(EARLIER - timedelta(days=3), "an old one"))
    world.part.refresh()
    world.part.set_period(Period.TODAY)

    assert world.part.snapshot().empty_line == history_window.NOTHING_MATCHES


# ---------------------------------------------------------------------------
# #487: narrowing works on the rows already built
# ---------------------------------------------------------------------------


def _a_week_of_dictating(world: _World) -> None:
    for days_ago in (0, 0, 1, 3, 6, 7, 20, 40):
        when = NOW - timedelta(days=days_ago, hours=days_ago % 3 + 1)
        world.write(_line(when, f"Invoice number {days_ago} from the {when:%B} run"))
    world.write(_line(NOW - timedelta(days=2), "nothing about money here"))
    world.part.refresh()


def test_487_choosing_a_period_or_typing_a_word_does_not_build_the_view_again(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    built: "list[int]" = []
    real_build = history_window.build

    def counting(*args, **kwargs):  # noqa: ANN002, ANN003, ANN202
        built.append(1)
        return real_build(*args, **kwargs)

    monkeypatch.setattr(history_window, "build", counting)
    _a_week_of_dictating(world)
    assert built == [1], "a reading builds the view once"

    world.part.set_period(Period.TODAY)
    world.part.set_period(Period.LAST_SEVEN_DAYS)
    world.part.set_words("invoice")
    world.part.set_words("")
    world.part.set_period(Period.DATES)
    world.part.set_dates("2026-11-20", "2026-12-01")

    assert built == [1], "narrowing reads the rows already built"


@pytest.mark.parametrize(
    "narrowed",
    [
        Filter(),
        Filter(Period.TODAY),
        Filter(Period.LAST_SEVEN_DAYS),
        Filter(words="INVOICE"),
        Filter(Period.LAST_SEVEN_DAYS, words="invoice number 3"),
        Filter(words="no such word"),
        Filter(words="  invoice  "),
        Filter(Period.DATES, first=date(2026, 11, 20), last=date(2026, 12, 1)),
        Filter(Period.DATES, first=date(2026, 12, 1)),
        Filter(Period.DATES, last=date(2026, 11, 25)),
        Filter(Period.DATES),
        Filter(Period.DATES, first=date(2026, 12, 3), last=date(2026, 12, 1)),
    ],
    ids=lambda f: f"{f.period.name}-{f.first}-{f.last}-{f.words!r}",
)
def test_487_the_rows_narrowed_from_those_built_are_the_rows_a_fresh_build_would_give(
    world: _World, narrowed: Filter
) -> None:
    _a_week_of_dictating(world)
    world.part.set_period(narrowed.period)
    world.part.set_dates(
        narrowed.first.isoformat() if narrowed.first else "",
        narrowed.last.isoformat() if narrowed.last else "",
    )
    world.part.set_words(narrowed.words)

    expected = history_window.build(mirror.read_record(world.path), NOW, narrowed)

    assert world.part.snapshot().view == expected


def test_487_a_view_being_built_does_not_hold_the_snapshot_the_drawing_asks_for(
    world: _World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.write(_line(EARLIER, "a dictation"))
    inside, release = threading.Event(), threading.Event()
    real_build = history_window.build

    def slow(*args, **kwargs):  # noqa: ANN002, ANN003, ANN202
        inside.set()
        assert release.wait(5), "the build was never released"
        return real_build(*args, **kwargs)

    monkeypatch.setattr(history_window, "build", slow)
    reading = threading.Thread(target=world.part.refresh, name="slow-read")
    reading.start()
    assert inside.wait(5)
    asked: "list[object]" = []
    drawing = threading.Thread(target=lambda: asked.append(world.part.snapshot()), name="gtk")
    drawing.start()
    drawing.join(2)
    answered_while_building = not drawing.is_alive()
    release.set()
    reading.join(5)
    drawing.join(5)

    assert answered_while_building, "the snapshot waited for a build that was still running"


def test_487_narrowing_a_year_of_dictating_takes_under_a_tenth_of_a_second(
    world: _World, record_property: "pytest.RecordProperty"
) -> None:
    """36 500 synthetic dictations, a year at a hundred a day (the fixture of
    ``tests/test_history_view.py``'s timing test).  Each narrowing is timed on
    its own, the best of three, because other work may be running."""
    start = NOW - timedelta(days=365)
    world.write(
        *(
            _line(start + timedelta(seconds=n * 864), f"dictation number {n}")
            for n in range(36_500)
        )
    )
    world.part.refresh()
    assert world.part.snapshot().view.total == 36_500

    def timed(call) -> float:  # noqa: ANN001
        best = float("inf")
        for _ in range(3):
            began = time.perf_counter()
            call()
            best = min(best, time.perf_counter() - began)
        return best

    seconds = {
        "a period": timed(lambda: (world.part.set_period(Period.LAST_SEVEN_DAYS), world.part.set_period(Period.ALL))),
        "a word": timed(lambda: world.part.set_words("number 3")),
        "a longer word": timed(lambda: world.part.set_words("number 36")),
        "two dates": timed(lambda: (world.part.set_period(Period.DATES), world.part.set_dates("2026-06-01", "2026-06-30"))),
    }
    for what, took in seconds.items():
        record_property(f"narrow_36500_{what.replace(' ', '_')}_seconds", round(took, 4))
    print("36500 dictations, narrowing:", {k: round(v, 4) for k, v in seconds.items()})

    # A period takes two narrowings (in and out) above, so it is held to twice the bound.
    assert seconds["a period"] < 0.2
    assert seconds["a word"] < 0.1
    assert seconds["a longer word"] < 0.1
    assert seconds["two dates"] < 0.1
