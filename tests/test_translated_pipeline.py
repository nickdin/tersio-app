"""The translated mode, from a recording to the record (GitHub issue #298).

Heard exactly as a Swedish dictation is, then sent to the engine to be rendered
in English.  What is driven here is what the pipeline does with that: which
dictations are translations, what the record line and the presenter are told,
and that every refusal takes the roads cleaned mode already has.  The prompt
itself is ``tests/test_translation_prompt.py``'s.
"""

from __future__ import annotations

import pytest

from tersio import pipeline
from tersio.cleanup import (
    NO_PROMPT_REASON,
    CleanerError,
    CleanupUnavailable,
    build_system_prompt,
)
from tersio.present import Delivered

from test_pipeline import (
    FIRST_PASS_MODEL,
    SECOND_PASS_MODEL,
    FakeCleaner,
    FakePresenter,
    FakeTranscriber,
    _run,
)

_SWEDISH = "jag tänkte att vi skulle ses klockan 40 på fredag"
_ENGLISH = "I was thinking that we should meet at 40 on Friday."


class TranslatingCleaner(FakeCleaner):
    """A cleaner that asks the real prompt choice with ``translate`` as well.

    It calls :func:`tersio.cleanup.build_system_prompt` with the ``language`` and
    ``translate`` it was given, so a pair the real cleanup refuses is refused
    here too; plain ``FakeCleaner`` only records what it was passed.  Like ``LanguageAwareCleaner`` it throws the prompt away: what matters is that
    the production refusal is the one the pipeline meets.
    """

    def __init__(self, text: str = _ENGLISH, error: Exception | None = None) -> None:
        super().__init__(text, error)

    def clean(self, text, profile, *, language, translate):  # noqa: ANN001, ANN201
        build_system_prompt(profile, language, translate=translate)
        return super().clean(text, profile, language=language, translate=translate)


def _translate(
    *,
    language: str | None = "sv",
    text: str = _SWEDISH,
    cleaner=None,  # noqa: ANN001
    **overrides,  # noqa: ANN003
):  # noqa: ANN201
    presenter = FakePresenter(result=Delivered(pasted=False, boxed=True))
    cleaner = cleaner if cleaner is not None else TranslatingCleaner()
    transcriber = FakeTranscriber(
        text=text,
        language=language,
        confidence=None if language == "sv" else 0.97,
        detected=language != "sv",
        delivered_by=SECOND_PASS_MODEL if language == "sv" else FIRST_PASS_MODEL,
    )
    outcome, parts, written = _run(
        pipeline.MODE_TRANSLATED,
        presenter=presenter,
        cleaner=cleaner,
        transcriber=transcriber,
        **overrides,
    )
    return outcome, parts, written, presenter, cleaner


def test_a_swedish_dictation_is_translated_and_recorded_as_sv_to_en() -> None:
    outcome, parts, written, presenter, cleaner = _translate()

    assert outcome == "boxed_cleaned"
    assert cleaner.translate_flags == [True]
    assert [shown.text for shown in presenter.shown] == [_ENGLISH]
    (entry,) = written
    assert entry["mode"] == pipeline.MODE_TRANSLATED
    assert entry["language"] == "sv"
    assert entry["target_language"] == "en"
    assert entry["raw_text"] == _SWEDISH
    assert entry["cleaned_text"] == _ENGLISH


def test_the_swedish_translation_is_heard_by_the_swedish_model() -> None:
    _, parts, written, _, _ = _translate()

    assert written[0]["whisper_model"] == SECOND_PASS_MODEL
    assert parts["transcriber"].calls == 1


def test_the_presenter_is_told_the_mode_and_the_target() -> None:
    _, _, _, presenter, _ = _translate()

    (shown,) = presenter.shown
    assert shown.mode == pipeline.MODE_TRANSLATED
    assert shown.language == "sv"
    assert shown.target_language == "en"


def test_the_translated_mode_keeps_the_cleaned_outcome_names_and_the_profile_on_the_line() -> None:
    _, parts, written, _, _ = _translate()

    (entry,) = written
    assert entry["profile"] is parts["profile"]
    assert entry["cleanup_provider"] == parts["cfg"].cleanup_provider
    assert entry["cleanup_model"] == parts["cfg"].cleanup_model
    assert entry["cleanup_s"] is not None


def test_english_in_translated_mode_is_cleaned_and_not_marked_a_translation() -> None:
    outcome, _, written, presenter, cleaner = _translate(
        language="en", text="so um i was thinking we could meet at 40 on friday"
    )

    assert outcome == "boxed_cleaned"
    assert cleaner.translate_flags == [True], "asked on the translate key, cleaned as English"
    (entry,) = written
    assert entry["mode"] == pipeline.MODE_TRANSLATED
    assert entry["language"] == "en"
    assert entry["target_language"] is None
    assert presenter.shown[0].target_language is None
    assert presenter.shown[0].mode == pipeline.MODE_TRANSLATED


@pytest.mark.parametrize("language", ["de", None])
def test_german_and_an_unnamed_language_are_refused_and_delivered_raw_with_the_card(
    language: str | None,
) -> None:
    outcome, parts, written, presenter, _ = _translate(
        language=language, text="guten tag alle zusammen", cleaner=TranslatingCleaner()
    )

    assert outcome == "boxed_fallback_raw"
    assert [shown.text for shown in presenter.shown] == ["guten tag alle zusammen"]
    (entry,) = written
    assert NO_PROMPT_REASON in entry["fallback_reason"]
    assert entry["target_language"] is None
    assert entry["cleaned_text"] is None
    assert presenter.shown[0].target_language is None
    assert parts["notifier"].said == [
        pipeline.OUTCOME_NOTICE["boxed_fallback_raw"],
    ]


def test_a_translation_that_failed_delivers_the_raw_swedish_and_claims_no_translation() -> None:
    outcome, _, written, presenter, _ = _translate(
        cleaner=TranslatingCleaner(error=CleanerError("Claude API request timed out"))
    )

    assert outcome == "boxed_fallback_raw"
    (entry,) = written
    assert entry["mode"] == pipeline.MODE_TRANSLATED
    assert entry["language"] == "sv"
    assert entry["target_language"] is None
    assert presenter.shown[0].text == _SWEDISH
    assert presenter.shown[0].target_language is None


def test_a_cleaned_swedish_dictation_leaves_the_target_empty_and_is_not_asked_to_translate() -> None:
    cleaner = TranslatingCleaner(text="Jag tänkte att vi skulle ses klockan 40 på fredag.")
    presenter = FakePresenter(result=Delivered(pasted=False, boxed=True))
    _, _, written = _run(
        pipeline.MODE_CLEANED, presenter=presenter, cleaner=cleaner
    )

    assert cleaner.translate_flags == [False]
    assert written[0]["target_language"] is None
    assert presenter.shown[0].target_language is None


def test_a_raw_dictation_leaves_the_target_empty() -> None:
    presenter = FakePresenter(result=Delivered(pasted=False, boxed=True))
    _, _, written = _run(pipeline.MODE_RAW, presenter=presenter, cleaner=None)

    assert written[0]["target_language"] is None
    assert presenter.shown[0].target_language is None


def test_the_cleaner_of_a_cleaned_dictation_is_asked_with_translate_false() -> None:
    """The keyword goes on every road, so the cleaned road says ``False`` outright (#327)."""
    cleaner = FakeCleaner()
    _run(pipeline.MODE_CLEANED, cleaner=cleaner)

    assert len(cleaner.calls) == 1
    assert cleaner.translate_flags == [False]


def test_the_cleaner_of_a_translated_dictation_is_asked_with_translate_true() -> None:
    cleaner = TranslatingCleaner()
    _translate(cleaner=cleaner)

    assert cleaner.translate_flags == [True]


def test_with_no_cleanup_key_translated_mode_delivers_nothing_and_says_why() -> None:
    unavailable = CleanupUnavailable("No key is stored.", "Run ./run.sh setup")
    outcome, parts, written, presenter, _ = _translate(cleaner=unavailable)

    assert outcome == "no_cleanup_key"
    assert presenter.shown == []
    assert parts["notifier"].said == [unavailable.dictation_notice]
    assert written[0]["mode"] == pipeline.MODE_TRANSLATED
    assert written[0]["target_language"] is None


def test_the_numbers_guard_runs_on_the_translation_and_marks_it() -> None:
    outcome, _, written, presenter, _ = _translate(
        cleaner=TranslatingCleaner(text="I was thinking that we should meet at 41 on Friday.")
    )

    assert outcome == "boxed_cleaned", "marked, never refused"
    assert written[0]["numbers_changed"] is True
    assert presenter.shown[0].numbers_changed is True


def test_a_translation_that_kept_its_numbers_is_not_marked() -> None:
    _, _, written, presenter, _ = _translate()

    assert written[0]["numbers_changed"] is False
    assert presenter.shown[0].numbers_changed is False


def test_a_translation_may_render_halv_fyra_as_the_afternoon() -> None:
    """*halv fyra* names 03:30 and 15:30 alike; English has to pick one (#320, #332)."""
    _, _, written, presenter, _ = _translate(
        text="vi ses halv fyra", cleaner=TranslatingCleaner(text="See you at 15:30.")
    )

    assert written[0]["target_language"] == "en"
    assert written[0]["numbers_changed"] is False
    assert presenter.shown[0].numbers_changed is False


def test_a_swedish_cleanup_that_chose_the_afternoon_is_marked() -> None:
    """The Swedish road has no clock to pick, so ``15.30`` is a fact nobody said (#332)."""
    presenter = FakePresenter(result=Delivered(pasted=False, boxed=True))
    transcriber = FakeTranscriber(
        text="vi ses halv fyra",
        language="sv",
        confidence=None,
        detected=False,
        delivered_by=SECOND_PASS_MODEL,
    )
    outcome, _, written = _run(
        pipeline.MODE_CLEANED,
        presenter=presenter,
        cleaner=TranslatingCleaner(text="Vi ses 15.30."),
        transcriber=transcriber,
    )

    assert outcome == "boxed_cleaned", "marked, never refused"
    assert written[0]["target_language"] is None
    assert written[0]["numbers_changed"] is True
    assert presenter.shown[0].numbers_changed is True


def test_the_mode_is_a_cleaning_mode_and_the_translate_key_carries_it() -> None:
    """#299 added the fourth hotkey, which carries the translated mode."""
    from tersio import daemon

    assert pipeline.MODE_TRANSLATED in pipeline.CLEANING_MODES
    assert pipeline.MODE_CLEANED in pipeline.CLEANING_MODES
    assert pipeline.MODE_RAW not in pipeline.CLEANING_MODES
    assert daemon.MODE_BY_SHORTCUT["tersio-translate"] == pipeline.MODE_TRANSLATED
