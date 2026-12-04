"""The routing decision: which of the two models produced the delivered text.

Nothing here loads a model.  Both passes are fakes that record what they were
asked, so what is being tested is the decision and the report it produces —
which is all :mod:`tersio.route` is.

The question every test below asks is the one GitHub issue #23 states: given a
first pass reporting language X, whose text came out, and what did the report
say about the language?
"""

from __future__ import annotations

import logging

import numpy as np
import pytest

from tersio import route
from tersio.route import RoutedTranscriber, best_allowed
from tersio.transcribe import TranscriberError, Transcription

AUDIO = np.full(16000, 0.3, dtype=np.float32)


class FakePass:
    """One model, without the model.

    Records every call so a test can assert that the second pass did *not*
    happen, which is half of what routing means.
    """

    def __init__(
        self,
        text: str,
        language: str | None = None,
        confidence: float | None = None,
        detected: bool = False,
        model: str = "fake/model",
        error: Exception | None = None,
        language_scores: "tuple[tuple[str, float], ...] | None" = None,
        forced: "dict[str, str] | None" = None,
    ) -> None:
        self._report = Transcription(
            text,
            language=language,
            confidence=confidence,
            detected=detected,
            model=model,
            language_scores=language_scores,
        )
        #: What this pass returns when it is locked to a language for one call,
        #: keyed by that language.  A re-hearing is a different hearing and must
        #: be able to produce different words — the whole of what GitHub issue
        #: #101 buys is a second set of words for the same audio.
        self._forced = forced or {}
        self._error = error
        self.model = model
        self.calls = 0
        #: Every language this pass was locked to, in order; ``None`` for a call
        #: that passed no lock.  Asserting on it is how "the re-hearing was
        #: forced to the language that was chosen" is checked rather than
        #: assumed.
        self.asked: list[str | None] = []

    def transcribe(self, audio, *, language: str | None = None):  # noqa: ANN001, ANN201
        self.calls += 1
        self.asked.append(language)
        if self._error is not None:
            raise self._error
        if language is None:
            return self._report
        # A locked call reports the setting back: no confidence, nothing
        # detected, no scores — exactly what tersio/transcribe.py returns for
        # one, and what makes carrying its report forward a lie.
        return Transcription(
            self._forced.get(language, self._report.text),
            language=language,
            model=self.model,
        )


def _router(
    detecting: FakePass, swedish: FakePass, allowed: "tuple[str, ...]" = ()
) -> RoutedTranscriber:
    """A router over two fakes, with no loading anywhere.

    ``build`` is the only seam: it is what turns a model id into a loaded
    model, so replacing it is how a test gets a router without a gigabyte of
    weights.  The ids are still passed through, because a load failure has to
    be able to name which of the two failed.
    """
    ready = {"detecting/model": detecting, "swedish/model": swedish}
    return RoutedTranscriber(
        detecting_model="detecting/model",
        swedish_model="swedish/model",
        allowed_languages=allowed,
        build=lambda model_id, language: ready[model_id],  # noqa: ARG005
    )


# ---------------------------------------------------------------------------
# The routing decision
# ---------------------------------------------------------------------------

def test_english_is_transcribed_once_by_the_detecting_model() -> None:
    """One pass, and the Swedish model is never woken up."""
    detecting = FakePass("open the terminal", language="en", confidence=0.97,
                         detected=True, model="detecting/model")
    swedish = FakePass("öppna terminalen", language="sv", model="swedish/model")

    result = _router(detecting, swedish).transcribe(AUDIO)

    assert result.text == "open the terminal"
    assert result.model == "detecting/model"
    assert swedish.calls == 0


def test_swedish_is_transcribed_twice_and_delivered_from_the_swedish_model() -> None:
    detecting = FakePass("öppna terminalen på halvpast två", language="sv",
                         confidence=0.99, detected=True, model="detecting/model")
    swedish = FakePass("öppna terminalen klockan halv två", language="sv",
                       model="swedish/model")

    result = _router(detecting, swedish).transcribe(AUDIO)

    assert result.text == "öppna terminalen klockan halv två"
    assert result.model == "swedish/model"
    assert detecting.calls == 1
    assert swedish.calls == 1


def test_the_language_and_confidence_come_from_the_detecting_pass() -> None:
    """The second pass is locked to Swedish, so its own report is not evidence.

    Issue #23's constraint, and #16/#18's before it: a confidence is a
    measurement only where ``detected`` is true.  The locked pass returns
    ``detected=False`` and no confidence at all, and if that report were the one
    carried forward every Swedish dictation would log a language nobody
    measured.
    """
    detecting = FakePass("hej", language="sv", confidence=0.94, detected=True,
                         model="detecting/model")
    swedish = FakePass("hej", language="sv", confidence=None, detected=False,
                       model="swedish/model")

    result = _router(detecting, swedish).transcribe(AUDIO)

    assert result.language == "sv"
    assert result.confidence == 0.94
    assert result.detected is True


def test_a_language_nobody_decided_about_is_delivered_by_the_first_pass() -> None:
    """German is not Swedish, and the Swedish model cannot hear it.

    Only Swedish takes the second pass.  Everything else is delivered as the
    detecting model heard it, which is the same asymmetry the pipeline's English
    decision runs on: a model that did not say Swedish has not said Swedish.
    """
    detecting = FakePass("guten Tag", language="de", confidence=0.8,
                         detected=True, model="detecting/model")
    swedish = FakePass("gutten tack", model="swedish/model")

    result = _router(detecting, swedish).transcribe(AUDIO)

    assert result.text == "guten Tag"
    assert result.language == "de"
    assert swedish.calls == 0


def test_an_unreported_language_is_delivered_by_the_first_pass() -> None:
    """``None`` means the model said nothing, and unknown is not Swedish."""
    detecting = FakePass("something", language=None, model="detecting/model")
    swedish = FakePass("nånting", model="swedish/model")

    result = _router(detecting, swedish).transcribe(AUDIO)

    assert result.text == "something"
    assert swedish.calls == 0


@pytest.mark.parametrize("reported", ["sv", "SV", " sv "])
def test_the_swedish_code_is_matched_however_whisper_spells_it(reported: str) -> None:
    """The spelling is Whisper's, not ours, so it is normalised before matching."""
    detecting = FakePass("hej", language=reported, model="detecting/model")
    swedish = FakePass("hej då", model="swedish/model")

    assert _router(detecting, swedish).transcribe(AUDIO).text == "hej då"


def test_an_empty_first_pass_is_not_re_transcribed() -> None:
    """Nothing was heard, so there is nothing for a second model to hear better.

    This is also the empty-audio path: the detecting pass returns an empty
    transcription with no language at all when it is handed no samples.
    """
    detecting = FakePass("", language="sv", model="detecting/model")
    swedish = FakePass("hej", model="swedish/model")

    result = _router(detecting, swedish).transcribe(None)

    assert result.text == ""
    assert swedish.calls == 0


# ---------------------------------------------------------------------------
# What the second pass returning nothing means
# ---------------------------------------------------------------------------

def test_an_empty_second_pass_is_delivered_and_logged_loudly(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The Swedish model is trusted, and the disagreement is written down.

    Two models with silence trimming on, given the same audio, disagreeing
    about whether there was speech in it at all: the likeliest reading is that
    the first model hallucinated on near-silence, which is a Whisper failure
    Dikta has seen produce a whole dictation of ``<|nospeech|>``.  Delivering
    the hallucination would be worse than delivering nothing — so the second
    pass wins, and the WARNING is there because "worse than nothing" is a
    judgement that should be checkable against the log rather than assumed.
    """
    detecting = FakePass("hej på dig", language="sv", model="detecting/model")
    swedish = FakePass("", model="swedish/model")

    with caplog.at_level(logging.WARNING, logger=route.__name__):
        result = _router(detecting, swedish).transcribe(AUDIO)

    assert result.text == ""
    assert result.model == "swedish/model"
    assert any("heard nothing" in r.getMessage() for r in caplog.records)


def test_a_second_pass_that_raises_loses_the_dictation_rather_than_degrading_it(
) -> None:
    """Chosen, not overlooked — and pinned here so it cannot be quietly reversed.

    The first pass's Swedish words are in hand and are deliberately NOT
    delivered instead.  They are the 17.5%-word-error hearing where the Swedish
    model manages 9.1%, and nothing in this module can put a notice on the
    screen, so substituting them would be degrading the dictation in silence —
    the exact failure GitHub issue #23 names.  Raising loses the dictation
    loudly instead: the pipeline turns it into ``transcription_error`` and the
    user is told.
    """
    detecting = FakePass("hej på dig", language="sv", model="detecting/model")
    swedish = FakePass("", model="swedish/model",
                       error=TranscriberError("the model fell over"))

    with pytest.raises(TranscriberError, match="fell over"):
        _router(detecting, swedish).transcribe(AUDIO)


def test_the_confidence_is_not_weighed_only_the_language() -> None:
    """A barely-confident Swedish reading still takes the second pass.

    A threshold needs a measured number and nobody has one — detection was
    right on 23 to 24 of 24 clips, too few misses to set it from.  The same
    decision, for the same reason, as ``tersio.pipeline``'s English branch.
    """
    detecting = FakePass("hej", language="sv", confidence=0.11, detected=True,
                         model="detecting/model")
    swedish = FakePass("hej då", model="swedish/model")

    result = _router(detecting, swedish).transcribe(AUDIO)

    assert result.text == "hej då"
    assert result.confidence == 0.11
    assert swedish.calls == 1


# ---------------------------------------------------------------------------
# Loading, and failing to
# ---------------------------------------------------------------------------

def test_both_models_load_at_construction() -> None:
    """Never on demand: a lazy load puts a pause into the first Swedish
    dictation after every start, which is the moment trust is decided."""
    built: list[tuple[str, str]] = []

    RoutedTranscriber(
        detecting_model="a/model",
        swedish_model="b/model",
        build=lambda model_id, language: built.append((model_id, language))  # noqa: ARG005
        or FakePass("", model=model_id),
    )

    assert built == [("a/model", "auto"), ("b/model", "sv")]


def test_the_detecting_model_is_never_locked_and_the_swedish_one_always_is() -> None:
    """The KB models answer ``sv`` at confidence 1.00 for everything, so asking
    one to detect returns a fabricated certainty; and a detecting pass that is
    locked cannot route.  Neither language is configurable for that reason, and
    ``test_both_models_load_at_construction`` pins the pair that actually
    reaches the models."""
    assert route.DETECTING_LANGUAGE == "auto"
    assert route.SWEDISH == "sv"


def test_a_detecting_model_that_will_not_load_names_itself() -> None:
    def build(model_id, language):  # noqa: ANN001, ANN202, ARG001
        raise TranscriberError(f"could not load the Whisper model {model_id!r}: nope")

    with pytest.raises(TranscriberError) as caught:
        RoutedTranscriber(detecting_model="a/model", swedish_model="b/model",
                          build=build)

    assert "a/model" in str(caught.value)
    assert "detect" in str(caught.value)


def test_a_swedish_model_that_will_not_load_stops_everything(
) -> None:
    """Fail loud.  Carrying on with only the detecting model would hand Nicklas
    Swedish at 17.5% word errors instead of 9.1% with nothing said about it —
    the exact silent degradation this ticket exists to prevent."""
    def build(model_id, language):  # noqa: ANN001, ANN202, ARG001
        if model_id == "b/model":
            raise TranscriberError(f"could not load the Whisper model {model_id!r}: nope")
        return FakePass("", model=model_id)

    with pytest.raises(TranscriberError) as caught:
        RoutedTranscriber(detecting_model="a/model", swedish_model="b/model",
                          build=build)

    assert "b/model" in str(caught.value)
    assert "Swedish" in str(caught.value)


def test_the_router_names_the_model_that_hears_first() -> None:
    """The narrower question a router can answer before it has routed anything —
    which model *tried*.  It is the name the dictation log falls back to when
    transcription failed outright and no transcription was ever produced."""
    router = _router(FakePass("", model="detecting/model"),
                     FakePass("", model="swedish/model"))
    assert router.first_pass_model == "detecting/model"


# ---------------------------------------------------------------------------
# Only the languages the user allows — GitHub issue #101
# ---------------------------------------------------------------------------
#
# Nicklas speaks two languages, so a Swedish sentence heard as German arrives as
# German words: a destroyed dictation that looks like a foreign one.  The rule
# is that nothing outside his configured set reaches him, and the dictation is
# heard again as the best-scoring language inside it.
#
# Nothing here loads a model.  The scores are what a real detecting pass hands
# back (`all_language_probs`), handed to a fake instead.

#: What a first pass reports when it heard German loudly and Swedish quietly —
#: the shape of the failure this ticket is about, and the numbers the ticket
#: itself uses.  Whisper's own order, winner first.
GERMAN_OVER_SWEDISH = (("de", 0.80), ("sv", 0.15), ("en", 0.03), ("nl", 0.02))


def test_a_language_inside_the_set_costs_nothing_extra() -> None:
    """The common case, and the one this must not slow down.

    Nearly every dictation is in a language the user allows, and on those the
    ticket promises nothing extra runs at all.
    """
    detecting = FakePass("open the terminal", language="en", confidence=0.97,
                         detected=True, model="detecting/model",
                         language_scores=(("en", 0.97), ("sv", 0.02)))
    swedish = FakePass("nej", model="swedish/model")

    result = _router(detecting, swedish, allowed=("sv", "en")).transcribe(AUDIO)

    assert result.text == "open the terminal"
    assert result.language == "en"
    assert result.confidence == 0.97
    assert result.substituted is None
    assert detecting.calls == 1, "the dictation was heard once and only once"
    assert swedish.calls == 0


def test_no_configured_set_allows_every_language() -> None:
    """An absent or empty list means today's behaviour, so no existing config
    file changes meaning."""
    detecting = FakePass("Guten Morgen", language="de", confidence=0.80,
                         detected=True, model="detecting/model",
                         language_scores=GERMAN_OVER_SWEDISH)
    swedish = FakePass("god morgon", model="swedish/model")

    result = _router(detecting, swedish).transcribe(AUDIO)

    assert result.text == "Guten Morgen"
    assert result.language == "de"
    assert result.substituted is None
    assert detecting.calls == 1


def test_a_language_outside_the_set_is_heard_again_as_the_best_one_inside_it() -> None:
    """German at 0.80 beside Swedish at 0.15: the dictation is Swedish, so the
    Swedish model hears it again and its words are the ones delivered."""
    detecting = FakePass("Guten Morgen", language="de", confidence=0.80,
                         detected=True, model="detecting/model",
                         language_scores=GERMAN_OVER_SWEDISH)
    swedish = FakePass("god morgon", model="swedish/model")

    result = _router(detecting, swedish, allowed=("sv", "en")).transcribe(AUDIO)

    assert result.text == "god morgon"
    assert result.model == "swedish/model"
    assert result.language == "sv"
    assert swedish.calls == 1


def test_the_delivered_score_is_the_delivered_languages_own_and_is_not_rescaled() -> None:
    """The single thing this ticket is most likely to get wrong.

    Swedish scored 0.15.  Its share of the allowed set is 0.15/(0.15+0.03) =
    0.833, and Tersio must never show that: a rescaled number lies in exactly
    the direction that hides the dangerous case.  GitHub issue #34's destroyed
    sentence was a wrong guess at 0.79, higher than a harmless mislabel at 0.41,
    so the number is only worth showing while it can be embarrassing.
    """
    detecting = FakePass("Guten Morgen", language="de", confidence=0.80,
                         detected=True, model="detecting/model",
                         language_scores=GERMAN_OVER_SWEDISH)
    swedish = FakePass("god morgon", model="swedish/model")

    result = _router(detecting, swedish, allowed=("sv", "en")).transcribe(AUDIO)

    assert result.confidence == 0.15


def test_the_refused_guess_is_kept_with_its_own_score() -> None:
    """A substituted dictation must be findable later, and a wrong guess is
    dangerous in proportion to how sure it was."""
    detecting = FakePass("Guten Morgen", language="de", confidence=0.80,
                         detected=True, model="detecting/model",
                         language_scores=GERMAN_OVER_SWEDISH)
    swedish = FakePass("god morgon", model="swedish/model")

    result = _router(detecting, swedish, allowed=("sv", "en")).transcribe(AUDIO)

    assert result.substituted is not None
    assert result.substituted.language == "de"
    assert result.substituted.confidence == 0.80


def test_a_substitution_to_english_is_re_heard_by_the_detecting_model() -> None:
    """Swedish is the only language with a second model.  Every other allowed
    language is re-heard by the model that hears everything, with the language
    locked for that one call — which is why the Swedish model stays asleep."""
    detecting = FakePass(
        "Guten Morgen", language="de", confidence=0.80, detected=True,
        model="detecting/model",
        language_scores=(("de", 0.80), ("en", 0.14), ("sv", 0.02)),
        forced={"en": "good morning"},
    )
    swedish = FakePass("god morgon", model="swedish/model")

    result = _router(detecting, swedish, allowed=("sv", "en")).transcribe(AUDIO)

    assert result.text == "good morning"
    assert result.model == "detecting/model"
    assert result.language == "en"
    assert result.confidence == 0.14
    assert detecting.asked == [None, "en"], "the re-hearing was locked to English"
    assert swedish.calls == 0


def test_a_substituted_swedish_dictation_still_goes_to_the_swedish_model() -> None:
    """Routing is unchanged, and that is load-bearing rather than tidy.

    The detecting model hears Swedish at 17.5% word errors against the Swedish
    model's 9.1%.  Re-hearing a substituted Swedish dictation with the detecting
    model would hand Nicklas visibly worse Swedish while everything looked
    healthy — the exact silent degrade this module exists to prevent.
    """
    detecting = FakePass(
        "Guten Morgen", language="de", confidence=0.80, detected=True,
        model="detecting/model", language_scores=GERMAN_OVER_SWEDISH,
        forced={"sv": "the detecting model's worse Swedish"},
    )
    swedish = FakePass("god morgon", model="swedish/model")

    result = _router(detecting, swedish, allowed=("sv", "en")).transcribe(AUDIO)

    assert result.text == "god morgon"
    assert detecting.asked == [None], "the detecting model was never asked again"


def test_the_detected_flag_survives_a_substitution() -> None:
    """The delivered score was measured from the audio by the pass that
    detected, so it is a measurement and says so.  ``detected=False`` would make
    the box drop the number entirely."""
    detecting = FakePass("Guten Morgen", language="de", confidence=0.80,
                         detected=True, model="detecting/model",
                         language_scores=GERMAN_OVER_SWEDISH)
    swedish = FakePass("god morgon", model="swedish/model")

    result = _router(detecting, swedish, allowed=("sv", "en")).transcribe(AUDIO)

    assert result.detected is True


def test_an_empty_dictation_is_never_substituted() -> None:
    """There is nothing for a second hearing to hear better, in either sense."""
    detecting = FakePass("", language="de", confidence=0.80, detected=True,
                         model="detecting/model",
                         language_scores=GERMAN_OVER_SWEDISH)
    swedish = FakePass("god morgon", model="swedish/model")

    result = _router(detecting, swedish, allowed=("sv", "en")).transcribe(AUDIO)

    assert result.text == ""
    assert result.substituted is None
    assert detecting.calls == 1
    assert swedish.calls == 0


def test_a_guess_that_cannot_be_replaced_is_delivered_and_said_out_loud(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """No scores means nothing to choose from, and choosing anyway would be
    inventing a detection nothing measured — worse than the German sentence it
    would be covering up.  It is never silent."""
    detecting = FakePass("Guten Morgen", language="de", confidence=0.80,
                         detected=True, model="detecting/model",
                         language_scores=None)
    swedish = FakePass("god morgon", model="swedish/model")

    with caplog.at_level(logging.WARNING):
        result = _router(detecting, swedish, allowed=("sv", "en")).transcribe(AUDIO)

    assert result.text == "Guten Morgen"
    assert result.language == "de"
    assert result.substituted is None
    assert "nothing could be substituted" in caplog.text


def test_scores_naming_no_allowed_language_change_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A full score list with none of the user's languages in it is the same
    dead end as no list at all."""
    detecting = FakePass("Guten Morgen", language="de", confidence=0.80,
                         detected=True, model="detecting/model",
                         language_scores=(("de", 0.80), ("nl", 0.20)))
    swedish = FakePass("god morgon", model="swedish/model")

    with caplog.at_level(logging.WARNING):
        result = _router(detecting, swedish, allowed=("sv", "en")).transcribe(AUDIO)

    assert result.text == "Guten Morgen"
    assert result.substituted is None
    assert "nothing could be substituted" in caplog.text


def test_the_comparison_ignores_case_and_whitespace() -> None:
    """The codes come from Whisper and from a hand-edited config.json, so
    ``"SV"``, ``" sv "`` and ``"sv"`` all arrive and all mean Swedish.  A
    comparison that missed on whitespace would substitute a dictation that was
    already in one of the user's own languages."""
    detecting = FakePass("hej", language=" SV ", confidence=0.99, detected=True,
                         model="detecting/model",
                         language_scores=((" SV ", 0.99),))
    swedish = FakePass("hej", model="swedish/model")

    result = _router(detecting, swedish, allowed=(" Sv ", "EN")).transcribe(AUDIO)

    assert result.substituted is None, "it was already an allowed language"
    assert result.text == "hej"


# ---------------------------------------------------------------------------
# best_allowed on its own
# ---------------------------------------------------------------------------

def test_best_allowed_picks_the_highest_scoring_allowed_language() -> None:
    assert best_allowed(GERMAN_OVER_SWEDISH, ("sv", "en")) == ("sv", 0.15)


def test_best_allowed_ignores_whispers_own_order() -> None:
    """Whisper hands the list back winner-first, and the winner is exactly the
    language that is not allowed here.  The answer is the best of the allowed
    ones wherever they sit in the list."""
    assert best_allowed((("de", 0.8), ("en", 0.05), ("sv", 0.15)), ("sv", "en")) == (
        "sv",
        0.15,
    )


def test_best_allowed_has_no_answer_without_scores() -> None:
    assert best_allowed(None, ("sv", "en")) is None
    assert best_allowed((), ("sv", "en")) is None


def test_best_allowed_has_no_answer_without_an_allowed_set() -> None:
    assert best_allowed(GERMAN_OVER_SWEDISH, ()) is None


# ---------------------------------------------------------------------------
# A configured language the model does not know — refused at startup
# ---------------------------------------------------------------------------

def _no_models(model_id, language):  # noqa: ANN001, ANN202, ARG001
    return FakePass("", model=model_id)


def test_a_language_whisper_does_not_know_is_refused_at_startup() -> None:
    """Not at the first dictation that needed it, by which time the user has
    spoken a sentence and lost it."""
    with pytest.raises(TranscriberError) as caught:
        RoutedTranscriber(
            detecting_model="a/model",
            swedish_model="b/model",
            allowed_languages=("sv", "swedish"),
            build=_no_models,
        )

    assert "'swedish'" in str(caught.value)
    assert "config.json" in str(caught.value)


def test_the_refusal_names_every_bad_code_rather_than_the_first() -> None:
    """A user who wrote three of them should fix three in one edit rather than
    restart three times."""
    with pytest.raises(TranscriberError) as caught:
        RoutedTranscriber(
            detecting_model="a/model",
            swedish_model="b/model",
            allowed_languages=("swedish", "sv", "engelska"),
            build=_no_models,
        )

    assert "'swedish'" in str(caught.value)
    assert "'engelska'" in str(caught.value)


def test_the_languages_are_checked_before_either_model_loads() -> None:
    """A mistyped code should cost a second, not the ten a model load takes."""
    built: list[str] = []

    def build(model_id, language):  # noqa: ANN001, ANN202, ARG001
        built.append(model_id)
        return FakePass("", model=model_id)

    with pytest.raises(TranscriberError):
        RoutedTranscriber(
            detecting_model="a/model",
            swedish_model="b/model",
            allowed_languages=("swedish",),
            build=build,
        )

    assert built == [], "nothing was loaded before the configuration was refused"


def test_a_check_that_cannot_run_is_skipped_out_loud_rather_than_refusing(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """``known_languages`` answers ``None`` when the list itself could not be
    read.  Refusing the user's configuration on the strength of a list nobody
    could read would be guarding on a missing fact — but going quiet about it
    would break the tree's fail-loud rule, so the skip is announced.

    Turns red when the WARNING ``transcribe.known_languages()`` logs on a list
    it could not read is removed. The real ``known_languages`` runs here, with
    only the ``faster_whisper.tokenizer`` import blocked (``faster_whisper`` as
    a whole is not stubbed), so the warning's own code is what is exercised.
    """
    import builtins

    real_import = builtins.__import__

    def refuse(name, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003, ANN202
        if name == "faster_whisper.tokenizer":
            raise ImportError("no such module")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", refuse)

    with caplog.at_level(logging.INFO):
        router = RoutedTranscriber(
            detecting_model="a/model",
            swedish_model="b/model",
            allowed_languages=("nonsense",),
            build=_no_models,
        )

    assert router is not None, "the configuration was not refused"
    assert "list of languages Whisper knows" in caplog.text, (
        "the skipped check was not announced"
    )


def test_blank_entries_are_dropped_rather_than_refused() -> None:
    """A trailing ``""`` in a hand-edited list is a typo with an obvious
    meaning, and there is nothing to name in a refusal about it."""
    router = RoutedTranscriber(
        detecting_model="a/model",
        swedish_model="b/model",
        allowed_languages=("sv", "", "   ", "en"),
        build=_no_models,
    )

    assert router._allowed == ("sv", "en")


def test_a_list_of_nothing_but_blanks_allows_every_language() -> None:
    router = RoutedTranscriber(
        detecting_model="a/model",
        swedish_model="b/model",
        allowed_languages=("", "  "),
        build=_no_models,
    )

    assert router._allowed == route.EVERY_LANGUAGE


def test_duplicates_collapse() -> None:
    router = RoutedTranscriber(
        detecting_model="a/model",
        swedish_model="b/model",
        allowed_languages=("sv", "SV", " sv "),
        build=_no_models,
    )

    assert router._allowed == ("sv",)


def test_a_dictation_with_no_language_at_all_is_never_substituted() -> None:
    """*Unknown is not outside the set* — the same asymmetry the focus guard and
    the Swedish branch run on.  ``None`` means the model said nothing, and
    substituting on that would invent a hearing on no evidence."""
    detecting = FakePass("mmm", language=None, model="detecting/model")
    swedish = FakePass("hm", model="swedish/model")

    result = _router(detecting, swedish, allowed=("sv", "en")).transcribe(AUDIO)

    assert result.text == "mmm"
    assert result.language is None
    assert result.substituted is None
    assert detecting.calls == 1
    assert swedish.calls == 0
