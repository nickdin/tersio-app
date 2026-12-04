"""What the user made of a dictation, and every way that can go.

The feedback signal ``/evals`` step 9 asks for (GitHub issue #35), grown by
GitHub issue #42 into four judgments with exactly one per dictation.  Nothing
here touches the real log: every test passes its own ``path=``, because the real
file holds the text of things Nicklas said out loud.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path

import pytest

from tersio.emplog import (
    JUDGMENTS,
    VERDICT_COPIED,
    VERDICT_EDITED,
    VERDICT_UNJUDGED,
)
from tersio.verdict import MARKED, NOT_WRITTEN, Marker

#: "Now", for a dictation stamped 2026-08-23T10:00: five minutes on, so the key
#: finds it fresh (#480: the key refuses a dictation over an hour old).
_SOON_AFTER = lambda: datetime.fromisoformat("2026-08-23T10:05:00.000+02:00")  # noqa: E731


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_marking_after_a_dictation_writes_a_linked_line(tmp_path: Path) -> None:
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path, clock=_SOON_AFTER)
    marker.remember("2026-08-23T10:00:00.000+02:00")

    result = marker.mark()

    assert result.written is True
    assert _read(path) == [
        {
            "timestamp": _read(path)[0]["timestamp"],
            "kind": "verdict",
            "dictation": "2026-08-23T10:00:00.000+02:00",
            "verdict": "wrong",
            "reason": None,
            # Both added by GitHub issue #42, and both empty on a thumbs-down.
            "edited_text": None,
            "took_part": False,
        }
    ]


def test_the_message_says_the_mark_landed(tmp_path: Path) -> None:
    """A mark that vanishes silently teaches the user the key does nothing.

    Turns red when a successful mark answers ``MarkResult(True, "")``. The
    clock is pinned so the mark is fresh: left unpinned it is refused as too old,
    and the refusal's own message would satisfy a bare "the message is not empty".
    """
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path, clock=_SOON_AFTER)
    marker.remember("2026-08-23T10:00:00.000+02:00")

    result = marker.mark()

    assert result.written is True
    assert result.message == MARKED
    assert len(_read(path)) == 1


def test_marking_with_no_dictation_yet_writes_nothing_and_says_why(
    tmp_path: Path,
) -> None:
    path = tmp_path / "empirics.jsonl"
    result = Marker(path=path).mark()

    assert result.written is False
    assert "no dictation" in result.message.lower()
    assert not path.exists(), "nothing at all is written"


def test_marking_the_same_dictation_twice_writes_once(tmp_path: Path) -> None:
    """Otherwise a leaning finger turns one bad dictation into five signals."""
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path, clock=_SOON_AFTER)
    marker.remember("2026-08-23T10:00:00.000+02:00")

    first, second = marker.mark(), marker.mark()

    assert (first.written, second.written) == (True, False)
    assert "already" in second.message.lower()
    assert len(_read(path)) == 1


def test_a_new_dictation_can_be_marked_after_an_earlier_one_was(
    tmp_path: Path,
) -> None:
    """The already-marked guard is about one dictation, not about the run."""
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path, clock=_SOON_AFTER)
    marker.remember("2026-08-23T10:00:00.000+02:00")
    marker.mark()
    marker.remember("2026-08-23T10:01:00.000+02:00")

    assert marker.mark().written is True
    assert [line["dictation"] for line in _read(path)] == [
        "2026-08-23T10:00:00.000+02:00",
        "2026-08-23T10:01:00.000+02:00",
    ]


def test_a_dictation_whose_line_was_never_written_cannot_be_marked(
    tmp_path: Path,
) -> None:
    """``write_entry`` returns None when the log write failed.

    Remembering that as the thing to mark would point a verdict at a line that
    does not exist, which is worse than having no verdict.
    """
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)
    marker.remember(None)

    assert marker.mark().written is False
    assert not path.exists()


def test_a_failed_write_is_reported_rather_than_claimed(tmp_path: Path) -> None:
    """Fail loud: the user must not be told a mark landed when it did not."""
    blocked = tmp_path / "a-file"
    blocked.write_text("not a directory", encoding="utf-8")
    marker = Marker(path=blocked / "empirics.jsonl", clock=_SOON_AFTER)
    marker.remember("2026-08-23T10:00:00.000+02:00")

    result = marker.mark()

    assert result.written is False
    assert "not" in result.message.lower()


def test_a_dictation_stays_markable_after_a_failed_write(tmp_path: Path) -> None:
    """A write that failed did not consume the mark; pressing again may work.

    Turns red when ``Marker.mark`` stops releasing its claim on a failed write
    (the ``self.release(target)`` call on that road): the first press would
    then use the dictation up for good, and pressing again once the disk is
    cleared would write nothing.  The clock is pinned to ``_SOON_AFTER`` so the
    press passes the first-press age check (#480) and really reaches the write;
    an unpinned clock stops at ``TOO_OLD`` and never gets there.
    """
    blocked = tmp_path / "a-file"
    blocked.write_text("not a directory", encoding="utf-8")
    path = blocked / "empirics.jsonl"
    marker = Marker(path=path, clock=_SOON_AFTER)
    marker.remember("2026-08-23T10:00:00.000+02:00")

    first = marker.mark()

    assert first.written is False
    assert first.message == NOT_WRITTEN

    # Lift the block: the file in the way becomes a directory the line can go in.
    blocked.unlink()
    blocked.mkdir()

    second = marker.mark()

    assert second.written is True
    assert [line["dictation"] for line in _read(path)] == ["2026-08-23T10:00:00.000+02:00"]
    assert _read(path)[0]["verdict"] == "wrong"


# ---------------------------------------------------------------------------
# The two threads (found by review, 2026-08-23)
# ---------------------------------------------------------------------------

def test_a_dictation_landing_mid_mark_is_not_swallowed(tmp_path: Path) -> None:
    """``remember`` runs on the pipeline's worker thread; ``mark`` on the loop.

    The concrete failure: dictation A is logged, the user presses the key, and
    dictation B's log line is written while the verdict for A is still being
    written to disk.  Left unguarded, ``mark`` then set ``_marked`` — which by
    now belongs to B — and B could never be marked again: the next press
    answered "already marked" and wrote nothing.
    """
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)
    marker.remember("A")

    # Stand in for the worker thread arriving in the middle of the write.
    original = marker._write  # noqa: SLF001

    def write_then_interrupt(dictation: str) -> bool:
        written = original(dictation)
        marker.remember("B")
        return written

    marker._write = write_then_interrupt  # type: ignore[method-assign]  # noqa: SLF001
    marker.mark()
    marker._write = original  # type: ignore[method-assign]  # noqa: SLF001

    assert marker.mark().written is True, "B is still markable"
    assert [line["dictation"] for line in _read(path)] == ["A", "B"]


def test_a_dictation_landing_mid_mark_is_not_marked_by_mistake(
    tmp_path: Path,
) -> None:
    """The worse half: the verdict must name the dictation the user meant.

    If ``mark`` re-read ``self._last`` after the guard, a dictation that landed
    in between would be labelled wrong — a good dictation entering the eval
    corpus as a failure, which is the one error the corpus cannot survive.
    """
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)
    marker.remember("A")

    original = marker._write  # noqa: SLF001

    def interrupt_then_write(dictation: str) -> bool:
        marker.remember("B")
        return original(dictation)

    marker._write = interrupt_then_write  # type: ignore[method-assign]  # noqa: SLF001
    marker.mark()

    assert [line["dictation"] for line in _read(path)] == ["A"]


# ---------------------------------------------------------------------------
# Which dictation is being judged (GitHub issue #42)
# ---------------------------------------------------------------------------

def test_the_box_outranks_the_last_logged_dictation(tmp_path: Path) -> None:
    """The confusion GitHub issue #42 was chartered to remove.

    ``remember`` runs for every dictation the log writes — ``empty`` and
    ``transcription_error`` included — while the box goes on showing the
    previous dictation through those endings.  So an accidental empty press
    while the user was reading a sentence in the box used to move the mark key
    onto the empty one, and ``Ctrl+Alt+B`` filed a verdict against a dictation
    that was not on screen.  Reported on the ticket by the review of #41.
    """
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)
    marker.remember("the one in the box")
    marker.showing("the one in the box")
    marker.remember("the accidental empty press")

    assert marker.mark().written is True
    assert [line["dictation"] for line in _read(path)] == ["the one in the box"]


def test_with_no_box_the_last_logged_dictation_is_what_is_judged(
    tmp_path: Path,
) -> None:
    """The other half of the same rule, and today's ordinary road.

    ``paste_into_focused_window`` shows no box at all, and a box that has been
    copied or dismissed is not on screen either.  The mark key still has to
    work, and the last dictation the log wrote is the honest answer.
    """
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)
    marker.showing("the one that was in the box")
    marker.remember("the newest one")
    marker.showing(None)

    marker.mark()

    assert [line["dictation"] for line in _read(path)] == ["the newest one"]


def test_a_thumbs_down_on_the_key_takes_the_box_down_too(tmp_path: Path) -> None:
    """One gesture, one outcome, whichever way it was made.

    The button on the box closes it, so the key must too — otherwise the same
    judgment leaves the screen in two different states depending on how the
    user reached it.
    """
    closed: list[bool] = []
    marker = Marker(path=tmp_path / "empirics.jsonl")
    marker.showing("a dictation", close=lambda: closed.append(True))

    assert marker.mark().written is True
    assert closed == [True]


def test_a_thumbs_down_that_could_not_be_written_leaves_the_box_up(
    tmp_path: Path,
) -> None:
    """The record first, the screen after.

    A judgment that did not land must not also take the sentence off screen:
    the box is the only place that text is.
    """
    blocked = tmp_path / "a-file"
    blocked.write_text("not a directory", encoding="utf-8")
    closed: list[bool] = []
    marker = Marker(path=blocked / "empirics.jsonl")
    marker.showing("a dictation", close=lambda: closed.append(True))

    assert marker.mark().written is False
    assert closed == []


def test_a_box_that_will_not_close_never_costs_the_judgment(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """It is on disk by then; a window that will not go is the lesser thing."""
    marker = Marker(path=tmp_path / "empirics.jsonl")

    def refuse() -> None:
        raise RuntimeError("the surface is gone")

    marker.showing("a dictation", close=refuse)

    with caplog.at_level(logging.ERROR):
        assert marker.mark().written is True
    assert "the surface is gone" in caplog.text


# ---------------------------------------------------------------------------
# The judgments the box makes
# ---------------------------------------------------------------------------

def test_each_judgment_reaches_the_log_under_its_own_name(tmp_path: Path) -> None:
    """The four, written the way the box writes them."""
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)

    for index, judgment in enumerate(JUDGMENTS):
        assert marker.judge(f"dictation {index}", judgment) is True

    assert [line["verdict"] for line in _read(path)] == list(JUDGMENTS)


def test_an_edit_is_stored_as_the_sentence_that_was_copied(tmp_path: Path) -> None:
    """The ticket's second criterion, at this seam."""
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)

    marker.judge("a dictation", VERDICT_EDITED, edited_text="halv tre")

    assert _read(path)[0]["edited_text"] == "halv tre"


def test_a_dictation_is_judged_once(tmp_path: Path) -> None:
    """Every dictation ends in exactly one of the four.

    A second judgment would leave a reader two answers and no rule for choosing
    between them.
    """
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)

    assert marker.judge("a dictation", VERDICT_COPIED) is True
    assert marker.judge("a dictation", VERDICT_UNJUDGED) is False
    assert len(_read(path)) == 1


def test_a_claimed_copy_is_not_overwritten_by_the_box_it_replaced(
    tmp_path: Path,
) -> None:
    """The race the claim exists for.

    The copy press crosses from the drawing's thread onto Tersio's event loop,
    and a dictation can finish inside that crossing.  Without the claim the
    replaced box's absence would be written first and the copy the user really
    made would arrive to find its dictation already judged — the log then says
    a dictation nobody looked at, about one the user copied.
    """
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)

    assert marker.claim("a dictation") is True          # the press, on the spot
    assert marker.judge("a dictation", VERDICT_UNJUDGED) is False  # the newer box
    assert marker.write("a dictation", VERDICT_COPIED) is True     # the copy lands

    assert [line["verdict"] for line in _read(path)] == ["copied"]


def test_a_press_that_achieved_nothing_gives_its_claim_back(tmp_path: Path) -> None:
    """A clipboard that refused leaves the box open, so the judgment is open too."""
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)

    marker.claim("a dictation")
    marker.release("a dictation")

    assert marker.judge("a dictation", VERDICT_COPIED) is True
    assert len(_read(path)) == 1


def test_a_release_never_takes_a_claim_that_is_not_its_own(tmp_path: Path) -> None:
    """A dictation that arrived meanwhile owns the slot now."""
    marker = Marker(path=tmp_path / "empirics.jsonl")

    marker.claim("the newer one")
    marker.release("the older one")

    assert marker.claim("the newer one") is False, "the newer claim survived"


def test_a_dictation_with_no_line_of_its_own_is_never_claimed(tmp_path: Path) -> None:
    """``write_entry`` answers ``None`` when the log write failed."""
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)

    assert marker.claim(None) is False
    assert marker.write(None, VERDICT_COPIED) is False
    assert not path.exists()


# ---------------------------------------------------------------------------
# A piece taken out of a dictation (the amendment, 2026-08-27)
# ---------------------------------------------------------------------------

def test_a_piece_taken_rides_onto_the_judgment_that_follows(tmp_path: Path) -> None:
    """A dictation used in pieces is not a dictation nobody looked at.

    ``Ctrl+C`` on a selection is not a judgment and ends nothing, so what it
    leaves is a field on whichever of the four is written later.
    """
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)

    marker.took_part("a dictation")
    marker.judge("a dictation", VERDICT_UNJUDGED)

    line = _read(path)[0]
    assert (line["verdict"], line["took_part"]) == ("unjudged", True)


def test_a_piece_taken_out_of_one_dictation_never_marks_another(
    tmp_path: Path,
) -> None:
    """It belongs to the dictation it was taken from and to no other."""
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)

    marker.took_part("the one a piece came out of")
    marker.judge("a different one", VERDICT_COPIED)

    assert _read(path)[0]["took_part"] is False


def test_a_piece_taken_from_a_dictation_with_no_line_is_dropped_quietly(
    tmp_path: Path,
) -> None:
    """There is nothing to attach it to, and nothing here to fail."""
    path = tmp_path / "empirics.jsonl"
    marker = Marker(path=path)

    marker.took_part(None)
    marker.judge("a dictation", VERDICT_COPIED)

    assert _read(path)[0]["took_part"] is False
