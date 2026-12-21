"""The sign says *Cleaning* while a cleaned dictation is with the cleanup (GitHub issue #293).

Asked for by Nicklas on 2026-10-30.  Until then *Transcribing* stayed up through
the cleanup as well, so a cleaned dictation and a raw one looked the same on
screen.  The pipeline now tells the presenter :meth:`~tersio.present.Presenter.cleaning`
just before the text goes to the cleanup, and only then: a dictation that never
reaches that call never says it.

Driven at two seams: :func:`tersio.pipeline.process` with a presenter that
records the order it was told things in, and
:class:`tersio.overlay.OverlayPresenter` over a fake sign.
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path

import pytest

from test_overlay import _dictation, _parts
from test_pipeline import FakeCleaner, FakeDelivery, FakePresenter, FakeTranscriber, _run
from tersio import daemon, overlay, pipeline
from tersio.verdict import Marker
from tersio.cleanup import KIND_SERVER_UNREACHABLE, CleanerError, CleanupUnavailable
from tersio.present import Delivered, FinishedDictation


class OrderedPresenter(FakePresenter):
    """Records every state and every delivery in one list, in the order told."""

    def __init__(self, cleaning_error: Exception | None = None) -> None:
        super().__init__()
        self._cleaning_error = cleaning_error
        self.order: list[str] = []

    # The base class is imported, so the surface guard in ``tests/test_present.py``
    # cannot see it: this class answers the whole surface on its own.
    async def listening(self) -> None:
        await super().listening()

    async def recorded(self, stamp: str | None) -> None:
        await super().recorded(stamp)

    async def transcribing(self) -> None:
        self.order.append("transcribing")
        await super().transcribing()

    async def cleaning(self) -> None:
        self.order.append("cleaning")
        if self._cleaning_error is not None:
            raise self._cleaning_error
        await super().cleaning()

    async def translating(self) -> None:
        self.order.append("translating")
        await super().translating()

    async def present(self, dictation: FinishedDictation) -> Delivered:
        self.order.append("present")
        return await super().present(dictation)

    async def ended(self) -> None:
        self.order.append("ended")
        await super().ended()


# ---------------------------------------------------------------------------
# The pipeline says it, and only where the cleanup is really reached
# ---------------------------------------------------------------------------

def test_a_cleaned_dictation_says_cleaning_before_its_text_is_shown() -> None:
    """The sign says *Cleaning* before the cleanup runs, and then the text is shown.

    Turns red when ``presenter.cleaning()`` is called after ``cleaner.clean``
    has returned instead of before it: the cleaner writes into the same order
    list as the presenter, so the moment it ran is part of what is compared.
    """
    presenter = OrderedPresenter()

    class OrderRecordingCleaner(FakeCleaner):
        def clean(self, text, profile, *, language, translate):  # noqa: ANN001, ANN201
            presenter.order.append("clean")
            return super().clean(text, profile, language=language, translate=translate)

    outcome, parts, _ = _run(presenter=presenter, cleaner=OrderRecordingCleaner())

    assert outcome == "pasted_cleaned"
    assert presenter.order == ["cleaning", "clean", "present"]
    assert parts["cleaner"].calls != []


@pytest.mark.parametrize(
    ("mode", "overrides", "outcome"),
    [
        (pipeline.MODE_RAW, {}, "pasted_raw"),
        (
            pipeline.MODE_CLEANED,
            {"cleaner": CleanupUnavailable("no key stored", "Store one.")},
            "no_cleanup_key",
        ),
        (
            pipeline.MODE_CLEANED,
            {
                "cleaner": CleanupUnavailable(
                    "the server did not answer", "Start it.", KIND_SERVER_UNREACHABLE
                )
            },
            "cleanup_server_unreachable",
        ),
        (pipeline.MODE_CLEANED, {"cleaner": None}, "fallback_raw"),
        (pipeline.MODE_CLEANED, {"transcriber": FakeTranscriber(text="")}, "empty"),
        (
            pipeline.MODE_CLEANED,
            {"transcriber": FakeTranscriber(error=RuntimeError("boom"))},
            "transcription_error",
        ),
    ],
    ids=["raw", "no-key", "server-unreachable", "no-cleaner", "empty", "transcription-error"],
)
def test_a_dictation_that_never_reaches_the_cleanup_never_says_cleaning(
    mode: str, overrides: dict, outcome: str
) -> None:
    presenter = OrderedPresenter()

    got, _, _ = _run(mode, presenter=presenter, **overrides)

    assert got == outcome
    assert "cleaning" not in presenter.order


def test_a_presenter_that_falls_over_on_cleaning_changes_nothing_else(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The cleanup still runs and the user gets the cleaned text, as before.

    The breakage is in the log rather than swallowed (the tree's fail-loud rule).
    """
    presenter = OrderedPresenter(cleaning_error=RuntimeError("the sign fell over"))

    with caplog.at_level("ERROR", logger="tersio.pipeline"):
        outcome, parts, written = _run(presenter=presenter)

    assert outcome == "pasted_cleaned"
    assert parts["cleaner"].calls == [("öh det här är en mening", "Standard", "sv")]
    assert [d.text for d in presenter.shown] == ["Det här är en mening."]
    assert written[0]["cleaned_text"] == "Det här är en mening."
    assert parts["notifier"].said == []
    assert "could not be told the cleanup started" in caplog.text
    assert "the sign fell over" in caplog.text


@pytest.mark.parametrize(
    "error",
    [CleanerError("the API said no"), RuntimeError("the cleanup fell over")],
    ids=["cleaner-error", "any-other-error"],
)
def test_a_cleanup_that_fails_after_cleaning_still_ends_through_the_raw_delivery(
    error: Exception,
) -> None:
    """The fallback's own ``present`` is the ending, exactly as before #293."""
    presenter = OrderedPresenter()

    outcome, _, _ = _run(presenter=presenter, cleaner=FakeCleaner(error=error))

    assert outcome == "fallback_raw"
    assert presenter.order == ["cleaning", "present"]
    assert [d.text for d in presenter.shown] == ["öh det här är en mening"]


# ---------------------------------------------------------------------------
# The overlay draws the word, and its count does not move
# ---------------------------------------------------------------------------

def test_the_third_word_is_cleaning() -> None:
    """Checked by value, because the sign is the only place it appears."""
    assert overlay.CLEANING == "Cleaning"


def test_a_cleaned_dictation_says_listening_transcribing_cleaning_then_goes_away() -> None:
    presenter, sign, inner = _parts()

    async def go() -> None:
        await presenter.listening()
        await presenter.transcribing()
        await presenter.cleaning()
        await presenter.present(_dictation())

    asyncio.run(go())

    assert sign.drawn == [overlay.LISTENING, overlay.TRANSCRIBING, overlay.CLEANING, None]
    assert inner.calls == ["listening", "transcribing", "cleaning", "present"]


def test_cleaning_claims_nothing_so_an_older_dictation_still_cannot_take_the_sign() -> None:
    """Two in flight: the older one is cleaned and finishes, the newer is spoken.

    Had *Cleaning* counted as a dictation arriving, the sign would stay up after
    both left; had it counted as one leaving, the older one finishing would take
    the newer one's sign down.
    """
    presenter, sign, _ = _parts()

    async def go() -> None:
        await presenter.listening()
        await presenter.transcribing()
        await presenter.listening()
        await presenter.cleaning()
        await presenter.present(_dictation())
        assert sign.drawn[-1] == overlay.CLEANING
        await presenter.ended()

    asyncio.run(go())

    assert sign.drawn[-1] is None
    assert sign.drawn.count(None) == 1


def test_a_sign_that_cannot_draw_cleaning_costs_the_sign_and_nothing_else(
    caplog: pytest.LogCaptureFixture,
) -> None:
    presenter, _, inner = _parts(show_error=RuntimeError("the compositor went away"))

    async def go() -> Delivered:
        await presenter.listening()
        await presenter.cleaning()
        return await presenter.present(_dictation())

    with caplog.at_level(logging.ERROR, logger="tersio.overlay"):
        delivered = asyncio.run(go())

    assert delivered == Delivered(pasted=True)
    assert inner.calls == ["listening", "cleaning", "present"]
    assert "'Cleaning'" in caplog.text


# ---------------------------------------------------------------------------
# The daemon's wrappers hand it through to the presenter that draws
# ---------------------------------------------------------------------------

def test_the_clipboard_only_wrapper_passes_cleaning_through() -> None:
    """A stranded cleaned dictation still shows *Cleaning* on the sign."""
    inner = OrderedPresenter()
    delivery = FakeDelivery()

    outcome, _, _ = _run(
        delivery=delivery, presenter=daemon._ClipboardOnlyPresenter(inner, delivery)  # noqa: SLF001
    )

    assert outcome == "clipboard_cleaned"
    assert inner.order == ["cleaning", "ended"]


def test_the_delivery_noting_wrapper_passes_cleaning_through(tmp_path: Path) -> None:
    inner = OrderedPresenter()
    record = daemon._InFlight(mode="cleaned", samples=1, captured=time.monotonic())  # noqa: SLF001
    wrapper = daemon._DeliveryNotingPresenter(  # noqa: SLF001
        inner, record, marker=Marker(path=tmp_path / "empirics.jsonl")
    )

    outcome, _, _ = _run(presenter=wrapper)

    assert outcome == "pasted_cleaned"
    assert inner.order == ["cleaning", "present"]
