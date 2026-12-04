"""An empty re-hearing must not send the user to the microphone (GitHub issue #110).

A dictation heard as a language the user does not allow is heard again, locked
to one they do.  When that second hearing comes back empty, speech *was* heard —
the first pass produced words, which is what caused the substitution — so
"check the microphone level" is false.  The pipeline holds the refused language
at that point and is the one that speaks (``tersio/route.py`` makes no
statement of its own), so the card is the pipeline's.

Driven at the pipeline seam with a fake transcriber; no model is loaded.
"""

from __future__ import annotations

from test_pipeline import FakeNotifier, FakeTranscriber, _run

from tersio import pipeline
from tersio.transcribe import Substitution


def _empty_after_substitution() -> FakeTranscriber:
    return FakeTranscriber(
        text="",
        language="sv",
        confidence=0.15,
        detected=True,
        substituted=Substitution(language="de", confidence=0.80),
    )


def test_an_empty_rehearing_after_a_substitution_does_not_blame_the_microphone() -> None:
    notifier = FakeNotifier()
    outcome, _parts, _written = _run(
        transcriber=_empty_after_substitution(), notifier=notifier
    )

    assert outcome == "empty"
    assert len(notifier.said) == 1
    assert "microphone" not in notifier.said[0].lower()
    assert "level" not in notifier.said[0].lower()
    assert notifier.said[0] == pipeline.EMPTY_AFTER_SUBSTITUTION_NOTICE


def test_the_notice_says_what_happened_and_blames_nobody() -> None:
    notice = pipeline.EMPTY_AFTER_SUBSTITUTION_NOTICE

    assert "not allowed" in notice
    assert "again" in notice
    assert "you " not in notice.lower()


def test_an_empty_dictation_with_no_substitution_still_says_what_it_did() -> None:
    notifier = FakeNotifier()
    outcome, _parts, _written = _run(
        transcriber=FakeTranscriber(text="   "), notifier=notifier
    )

    assert outcome == "empty"
    assert notifier.said == ["Nothing was heard — check the microphone level"]
