"""Finding #308: a translated dictation really goes to the Swedish model.

``tests/test_translated_pipeline.py`` drives the pipeline with a fake
transcriber, so it would pass identically if the real router sent a translated
dictation to the detecting model — which ``tersio/route.py`` and
``docs/internals/prompts-and-routing.md`` measure as 17.5 % word errors against
9.1 %, with nothing said about it.  Here the router is the
real :class:`tersio.route.RoutedTranscriber`; only the two models behind it are
stubs (the ``build=`` seam ``tests/test_route.py`` uses), one per model id, so
"which model heard it" is read off the stubs' own call lists.
"""

from __future__ import annotations

from tersio import pipeline
from tersio.present import Delivered

from test_pipeline import FakePresenter, _run
from test_route import FakePass, GERMAN_OVER_SWEDISH, _router
from test_translated_pipeline import TranslatingCleaner, _ENGLISH, _SWEDISH


def _translate_through(router):  # noqa: ANN001, ANN201
    cleaner = TranslatingCleaner()
    outcome, _parts, written = _run(
        pipeline.MODE_TRANSLATED,
        transcriber=router,
        cleaner=cleaner,
        presenter=FakePresenter(result=Delivered(pasted=False, boxed=True)),
    )
    return outcome, written, cleaner


def test_a_swedish_dictation_in_translated_mode_is_re_heard_by_the_swedish_model() -> None:
    detecting = FakePass(
        "jag tänkte att vi skulle se klockan", language="sv", confidence=0.95,
        detected=True, model="detecting/model",
    )
    swedish = FakePass(_SWEDISH, model="swedish/model")

    outcome, written, cleaner = _translate_through(_router(detecting, swedish))

    assert outcome == "boxed_cleaned"
    assert detecting.asked == [None], "the detecting model only detected"
    assert swedish.calls == 1, "the second pass went to the Swedish model"
    (entry,) = written
    assert entry["whisper_model"] == "swedish/model"
    assert entry["raw_text"] == _SWEDISH
    assert entry["cleaned_text"] == _ENGLISH
    assert entry["target_language"] == "en"
    assert cleaner.translate_flags == [True]


def test_a_refused_language_substituted_into_swedish_still_goes_to_the_swedish_model() -> None:
    detecting = FakePass(
        "Guten Morgen", language="de", confidence=0.80, detected=True,
        model="detecting/model", language_scores=GERMAN_OVER_SWEDISH,
        forced={"sv": "the detecting model's worse Swedish"},
    )
    swedish = FakePass(_SWEDISH, model="swedish/model")

    outcome, written, _cleaner = _translate_through(
        _router(detecting, swedish, allowed=("sv", "en"))
    )

    assert outcome == "boxed_cleaned"
    assert detecting.asked == [None], "the detecting model was never asked again"
    assert swedish.calls == 1
    (entry,) = written
    assert entry["whisper_model"] == "swedish/model"
    assert entry["raw_text"] == _SWEDISH
    assert entry["target_language"] == "en"
