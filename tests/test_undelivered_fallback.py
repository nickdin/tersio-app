"""A failed cleanup whose raw text then reaches nowhere is a lost dictation.

GitHub issue #603.  ``deliver_fallback`` in ``tersio/pipeline.py`` picks the
outcome, and ``"undelivered"`` is the one name there that does not claim the
text arrived somewhere.
"""

from __future__ import annotations

from tersio import pipeline
from tersio.cleanup import CleanerError
from tersio.desktop import DeliveryError
from test_pipeline import FakeCleaner, FakeDelivery, FakeDrawing, _run, _run_boxed


def test_a_failed_cleanup_whose_paste_reaches_nowhere_is_undelivered() -> None:
    """With ``paste_into_focused_window`` on, and the clipboard refusing the text.

    The break this forbids: ``deliver_fallback`` recording ``"fallback_raw"``
    for a text that arrived nowhere.
    """
    outcome, parts, written = _run(
        cleaner=FakeCleaner(error=CleanerError("no answer")),
        delivery=FakeDelivery(
            deliver_error=DeliveryError("wl-copy failed", text_saved=False)
        ),
    )

    assert outcome == "undelivered"
    assert written[0]["outcome"] == "undelivered"
    assert parts["notifier"].said == [pipeline.CLIPBOARD_UNREACHABLE]


def test_a_failed_cleanup_with_no_box_and_no_clipboard_is_undelivered() -> None:
    """On the box road, where both the box and the clipboard fail.

    The break this forbids: ``deliver_fallback`` recording ``"fallback_raw"``
    for a text that arrived nowhere.
    """
    outcome, parts, written, drawing = _run_boxed(
        cleaner=FakeCleaner(error=CleanerError("no answer")),
        drawing=FakeDrawing(appears=False),
        delivery=FakeDelivery(
            copy_error=DeliveryError("wl-copy failed", text_saved=False)
        ),
    )

    assert len(drawing.shown) == 1, "the box was tried before the clipboard"
    assert outcome == "undelivered"
    assert written[0]["outcome"] == "undelivered"
    assert parts["notifier"].said == [pipeline.CLIPBOARD_UNREACHABLE]
