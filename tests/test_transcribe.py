"""What one recording comes back as: the text, and the language Whisper heard.

The control-token assertions are Dikta's, carried over with the code they test
(``Dikta/scripts/test_guards.py`` scenario 4).  They exist because a whole
dictation once came back as the literal string ``<|nospeech|>`` — model
bookkeeping that faster-whisper leaked into a segment's text.  Pasted into a
document, it looks like Tersio inventing words.  The expected strings are
written out literally rather than derived from the regular expression under
test: a test that builds its expectation from the code it is testing cannot
fail.

"The language report" is Tersio's own, from GitHub issue #18.  Whisper has
always said which language it heard; this module used to throw that away.  What
those tests are really guarding is the difference between a detection and an
echo — a locked language comes back with a confidence of 1.0 that measured
nothing, and passing that on as a measurement would put a fabricated number in
the dictation log.
"""

from __future__ import annotations

import numpy as np
import pytest

from tersio import transcribe
from tersio.transcribe import (
    LANGUAGE_AUTO,
    Transcriber,
    TranscriberError,
    Transcription,
    _strip_control_tokens,
    _whisper_language,
)


class _StubSegment:
    """A bare segment carrying only ``.text`` — all ``transcribe()`` reads."""

    def __init__(self, text: str) -> None:
        self.text = text


class _StubInfo:
    """Stands in for faster-whisper's ``TranscriptionInfo``.

    Only the two fields this module reads are here.  The defaults are what the
    real thing returns for a language-locked run: the locked code back, and a
    probability of 1.0 that measured nothing.
    """

    def __init__(
        self,
        language: str | None = "sv",
        language_probability: float = 1.0,
        all_language_probs: object = None,
    ) -> None:
        self.language = language
        self.language_probability = language_probability
        #: What the real thing carries for a call that passed no language: the
        #: score for every language it knows, its own order, winner first.  It
        #: is ``None`` on a locked call, because a locked call skips detection
        #: altogether (verified against faster-whisper 1.2.1).
        self.all_language_probs = all_language_probs


class _StubModel:
    """Stands in for WhisperModel: canned segments, no audio model, no download."""

    def __init__(self, texts: list[str], info: object = None) -> None:
        self._texts = texts
        self._info = _StubInfo() if info is None else info
        self.calls: list[dict] = []

    def transcribe(self, audio: object, **kwargs: object) -> tuple[object, object]:
        self.calls.append({"audio": audio, **kwargs})
        return iter(_StubSegment(t) for t in self._texts), self._info


#: The model id every stubbed Transcriber below claims to be.  Every
#: transcription is stamped with the model that produced it, and a stub is no
#: exception — the field is how the dictation log answers "which of the two
#: models heard this", so a stub that left it empty would let a bug in that
#: stamping pass unnoticed here.
STUB_MODEL = "stub/model"


def _stub_transcriber(
    segment_texts: list[str],
    language: str | None = "sv",
    info: object = None,
    vocabulary: list[str] | None = None,
    hints_as: str = transcribe.HINTS_AS_PROMPT,
) -> Transcriber:
    """A Transcriber whose model is a stub.

    ``__init__`` is bypassed on purpose: it loads a real several-hundred-megabyte
    Whisper model, which no test may depend on.  *language* is what ``__init__``
    would have stored — already translated, so ``None`` is what "auto" becomes,
    and *vocabulary* is turned into the hint keywords the same way ``__init__``
    turns it.

    Bypassing ``__init__`` has a price: every field ``__init__`` sets has to be
    set here too, or a Transcriber built by a test is missing something the real
    one always has.  That is why the word list of GitHub issue #1 arrives here
    rather than only in the tests that care about it.
    """
    t = object.__new__(Transcriber)
    t._language = language
    t._beam_size = 5
    t._model_id = STUB_MODEL
    t._hints = transcribe._hint_kwargs(vocabulary or (), hints_as)
    t._model = _StubModel(segment_texts, info)
    return t


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("<|nospeech|>", ""),
        ("hej <|nospeech|> då", "hej då"),
        ("<|sv|> hej", "hej"),
        ("hej då", "hej då"),
        ("a < b > c", "a < b > c"),
    ],
)
def test_strip_control_tokens(raw: str, expected: str) -> None:
    assert _strip_control_tokens(raw) == expected


def test_token_only_transcription_comes_back_empty() -> None:
    """The 'nothing was heard' path, which the caller turns into a quiet no-op."""
    audio = np.zeros(16_000, dtype=np.float32)
    assert _stub_transcriber(["<|nospeech|>"]).transcribe(audio).text == ""


def test_mixed_segments_keep_their_words() -> None:
    audio = np.zeros(16_000, dtype=np.float32)
    assert _stub_transcriber(["hej", " <|nospeech|> ", "då"]).transcribe(audio).text == "hej då"


def test_swedish_letters_survive() -> None:
    """Text passes through as text — the letters that break elsewhere are fine here."""
    audio = np.zeros(16_000, dtype=np.float32)
    assert _stub_transcriber(["Tersio levererar åäö."]).transcribe(audio).text == (
        "Tersio levererar åäö."
    )


@pytest.mark.parametrize("audio", [None, np.zeros(0, dtype=np.float32)])
def test_empty_audio_never_reaches_the_model(audio: np.ndarray | None) -> None:
    """No audio means no transcription call at all — seconds saved, not spent."""
    t = _stub_transcriber(["should not be reached"])
    assert t.transcribe(audio).text == ""
    assert t._model.calls == []


def test_float64_audio_is_converted_to_float32() -> None:
    """CTranslate2 only accepts float32, and float64 converts cleanly."""
    t = _stub_transcriber(["hej"])
    t.transcribe(np.zeros(16_000, dtype=np.float64))
    assert t._model.calls[0]["audio"].dtype == np.float32


@pytest.mark.parametrize("dtype", [np.int16, np.int32, np.uint8])
def test_integer_audio_is_refused_rather_than_converted(dtype: type) -> None:
    """Fail loud: converting int16 leaves samples 32768× too loud.

    ``astype(float32)`` would succeed, Whisper would return confident nonsense,
    and nothing anywhere would report an error.
    """
    t = _stub_transcriber(["hej"])
    with pytest.raises(transcribe.TranscriberError, match="integer samples"):
        t.transcribe(np.zeros(16_000, dtype=dtype))
    assert t._model.calls == []


def test_language_and_beam_size_reach_the_model() -> None:
    """The Swedish lock is a parameter, so a silent default cannot replace it."""
    t = _stub_transcriber(["hej"])
    t.transcribe(np.zeros(16_000, dtype=np.float32))
    call = t._model.calls[0]
    assert call["language"] == "sv"
    assert call["beam_size"] == 5
    assert call["vad_filter"] is True


def test_a_failing_model_raises_rather_than_returning_nothing() -> None:
    """Fail loud: a transcription that broke must not look like silence."""

    class _Broken:
        def transcribe(self, audio, **kwargs):  # noqa: ANN001, ANN003, ARG002
            raise RuntimeError("the model fell over")

    t = object.__new__(Transcriber)
    t._language, t._beam_size, t._model = "sv", 5, _Broken()
    t._hints = {}  # what __init__ builds from an empty word list
    with pytest.raises(transcribe.TranscriberError, match="the model fell over"):
        t.transcribe(np.zeros(16_000, dtype=np.float32))


def test_the_two_default_models_are_the_ones_that_were_measured() -> None:
    """Pins two decisions, not a behaviour.

    Nicklas chose the Swedish model on 2026-08-19 from five measured on his own
    voice (the plan's Phase 3), and the detecting one arrived on 2026-08-23 from
    the 24-clip measurement in GitHub issue #17.  Either may well change — that
    is what a measurement is for — but changing one should mean editing this
    line deliberately, not discovering afterwards that a default drifted.
    """
    assert transcribe.DEFAULT_SWEDISH_MODEL == "KBLab/kb-whisper-small"
    assert transcribe.DEFAULT_DETECTING_MODEL == "Systran/faster-whisper-small"


# ---------------------------------------------------------------------------
# The language report — GitHub issue #18
# ---------------------------------------------------------------------------
# A transcription now carries the language Whisper heard alongside the words.
# Nothing acts on it yet: the pipeline decision is issue #19 and flipping the
# default to "auto" is issue #20.  These tests are about what is reported, and
# above all about what is NOT reported — a locked language's confidence is
# Whisper agreeing with the setting, not with the speaker.


@pytest.mark.parametrize(
    ("setting", "expected"),
    [
        ("auto", None),
        ("AUTO", None),
        ("  auto  ", None),
        ("sv", "sv"),
        ("en", "en"),
        ("xx", "xx"),
    ],
)
def test_the_auto_setting_becomes_no_language_lock(setting: str, expected: str | None) -> None:
    """"auto" is how a config file spells Whisper's own "no language given".

    An unknown code such as "xx" passes straight through on purpose: policing
    language codes here would only duplicate — worse — what faster-whisper
    already refuses with a better message.
    """
    assert _whisper_language(setting) == expected


def test_the_auto_setting_reaches_the_model_as_no_language() -> None:
    """The whole point of "auto": Whisper is asked, not told."""
    t = _stub_transcriber(["hello"], language=None, info=_StubInfo("en", 0.97))
    t.transcribe(np.zeros(16_000, dtype=np.float32))
    assert t._model.calls[0]["language"] is None


def test_a_detected_language_is_reported_with_its_confidence() -> None:
    t = _stub_transcriber(["hello there"], language=None, info=_StubInfo("en", 0.97))
    result = t.transcribe(np.zeros(16_000, dtype=np.float32))
    assert result == Transcription(
        "hello there", language="en", confidence=0.97, detected=True, model=STUB_MODEL
    )


def test_a_locked_language_is_reported_without_a_confidence() -> None:
    """The echo, and the reason this test exists.

    Whisper hands a locked language back with a probability of 1.0 whatever was
    said — measured against faster-whisper 1.2.1.  Carrying that number forward
    would write "the model was certain it was Swedish" into the dictation log
    about a dictation whose language was never examined.
    """
    t = _stub_transcriber(["hej"], language="sv", info=_StubInfo("sv", 1.0))
    result = t.transcribe(np.zeros(16_000, dtype=np.float32))
    assert result == Transcription(
        "hej", language="sv", confidence=None, detected=False, model=STUB_MODEL
    )


def test_a_low_confidence_detection_is_reported_as_it_stands() -> None:
    """An unsure guess is still a language plus a number, never a blank.

    Whoever reads the log decides what a bad guess means; this module does not
    get to round it off to "unknown".
    """
    t = _stub_transcriber(["ja"], language=None, info=_StubInfo("da", 0.31))
    result = t.transcribe(np.zeros(16_000, dtype=np.float32))
    assert (result.language, result.confidence, result.detected) == ("da", 0.31, True)


@pytest.mark.parametrize("audio", [None, np.zeros(0, dtype=np.float32)])
def test_no_audio_means_no_language_either(audio: np.ndarray | None) -> None:
    """Whisper was never asked, so there is nothing to report — not even a guess."""
    result = _stub_transcriber(["should not be reached"]).transcribe(audio)
    assert result == Transcription(
        "", language=None, confidence=None, detected=False, model=STUB_MODEL
    )


def test_a_model_that_reports_no_language_still_delivers_the_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Fail loud, but not fatally: the words are worth more than the label.

    This is the shape a faster-whisper version bump would take.  Losing a
    dictation the user has already spoken, over a missing language code that
    nothing acts on yet, would be the worse failure — so it is logged as a
    warning and the language is left honestly unknown.
    """
    t = _stub_transcriber(["hej"], language=None, info=_StubInfo(None, 0.0))
    with caplog.at_level("WARNING"):
        result = t.transcribe(np.zeros(16_000, dtype=np.float32))
    assert result == Transcription(
        "hej", language=None, confidence=None, detected=False, model=STUB_MODEL
    )
    assert "reported no language" in caplog.text


def test_construction_translates_the_setting_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """The config value goes through the translation on its way in.

    ``_load`` is replaced because the real one pulls a several-hundred-megabyte
    model off disk.  What is under test is the line above it: every transcription
    this Transcriber runs must ask Whisper the same, already-translated question.
    """
    monkeypatch.setattr(
        Transcriber, "_load", staticmethod(lambda *args, **kwargs: _StubModel(["hej"]))
    )
    assert Transcriber("some/model", language="auto")._language is None
    assert Transcriber("some/model", language="sv")._language == "sv"


def test_the_auto_constant_is_the_word_the_config_file_holds() -> None:
    """Pins the spelling, which a config file on disk already depends on."""
    assert LANGUAGE_AUTO == "auto"


# ---------------------------------------------------------------------------
# Loading offline, which is backlog OQ6's answer
# ---------------------------------------------------------------------------
# huggingface_hub asks huggingface.co whether the cached model is current on
# every load, even with every file already on disk.  Tersio asks the cache
# first and only reaches out when the model is genuinely not there — so a
# machine with no network pays nothing, and "your voice never leaves this
# machine" is easier to defend when nothing reaches out at all.


class _RecordingWhisperModel:
    """Stands in for ``WhisperModel``, remembering how it was asked for."""

    calls: list[dict] = []

    def __init__(self, model_size, **kwargs):  # noqa: ANN001, ANN204
        type(self).calls.append({"model_size": model_size, **kwargs})
        if kwargs.get("local_files_only") and getattr(type(self), "uncached", False):
            raise _FakeLocalEntryNotFound("not in the cache")
        if getattr(type(self), "download_fails", False):
            raise RuntimeError("404 Client Error")


class _FakeLocalEntryNotFound(Exception):
    """Stands in for huggingface_hub's ``LocalEntryNotFoundError``."""


def _load(monkeypatch: pytest.MonkeyPatch, **flags):  # noqa: ANN003, ANN202
    model = type("Model", (_RecordingWhisperModel,), {"calls": [], **flags})
    monkeypatch.setattr(
        "huggingface_hub.errors.LocalEntryNotFoundError", _FakeLocalEntryNotFound
    )
    return model


def test_a_cached_model_is_loaded_without_reaching_the_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = _load(monkeypatch)
    Transcriber._load(model, "some/model", "cpu", "int8")
    assert len(model.calls) == 1
    assert model.calls[0]["local_files_only"] is True


def test_a_model_that_is_not_cached_is_downloaded_after_all(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A first run has to work; it is only announced first, because it is slow."""
    model = _load(monkeypatch, uncached=True)
    with caplog.at_level("WARNING"):
        Transcriber._load(model, "some/model", "cpu", "int8")
    assert [c.get("local_files_only") for c in model.calls] == [True, None]
    assert "not in the local cache" in caplog.text


def test_a_download_that_fails_is_reported_as_a_transcriber_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = _load(monkeypatch, uncached=True, download_fails=True)
    with pytest.raises(TranscriberError, match="could not download"):
        Transcriber._load(model, "some/model", "cpu", "int8")


def test_a_failure_that_is_not_a_missing_cache_is_never_retried_online(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A download would not fix it, and would spend minutes finding that out."""
    model = _load(monkeypatch, download_fails=True)
    with pytest.raises(TranscriberError, match="could not load"):
        Transcriber._load(model, "some/model", "cpu", "int8")
    assert len(model.calls) == 1


# --------------------------------------------------------------------------
# The word list — GitHub issue #1
# --------------------------------------------------------------------------
#
# What these guard is the one thing the measurement cannot: that a list of
# words reaches Whisper by the route it was measured through, and that an empty
# list changes nothing at all.  Nothing in Tersio passes a word list — the
# wiring was declined when the measurement came back, and ``tersio/transcribe.py``
# says why beside the constants.  These stay because ``scripts/bench_vocab.py``
# asks the question through this seam, and a seam nobody checks is a seam that
# silently stops working.  No test here loads a model, so none of them can
# re-measure anything.


def test_no_vocabulary_sends_nothing_extra_to_whisper() -> None:
    """The unprompted call is the call Tersio has always made — no new keyword."""
    t = _stub_transcriber(["hej"])
    t.transcribe(np.zeros(16_000, dtype=np.float32))
    call = t._model.calls[0]
    assert "initial_prompt" not in call
    assert "hotwords" not in call


def _constructed_transcriber(monkeypatch: pytest.MonkeyPatch, **kwargs: object) -> Transcriber:
    """A Transcriber built through its real ``__init__``, with only the model load replaced.

    ``_load`` is the one seam: the real one pulls a several-hundred-megabyte model
    off disk.  Everything ``__init__`` does with *kwargs* — the line that turns a
    word list into Whisper's keywords included — runs for real, which is the
    point: ``_stub_transcriber`` skips it.
    """
    monkeypatch.setattr(
        Transcriber, "_load", staticmethod(lambda *args, **kw: _StubModel(["hej"]))
    )
    return Transcriber("some/model", language="sv", **kwargs)  # type: ignore[arg-type]


def test_a_vocabulary_reaches_whisper_as_an_initial_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Break it guards: a constructor that drops the word list.

    With ``self._hints = {}`` in ``Transcriber.__init__`` the model is called with
    no ``initial_prompt`` and this fails.  The Transcriber is built through its
    real constructor, so that line runs.
    """
    t = _constructed_transcriber(monkeypatch, vocabulary=["Anthropic", "Trygghetskassan"])
    t.transcribe(np.zeros(16_000, dtype=np.float32))
    assert t._model.calls[0]["initial_prompt"] == "Anthropic, Trygghetskassan"


def test_a_vocabulary_can_be_sent_as_hotwords_instead(monkeypatch: pytest.MonkeyPatch) -> None:
    """The second of the two deliveries measured on issue #1.

    Break it guards: a constructor that drops the word list.  With
    ``self._hints = {}`` in ``Transcriber.__init__`` the model gets no ``hotwords``
    and this fails.
    """
    t = _constructed_transcriber(
        monkeypatch,
        vocabulary=["Anthropic", "Trygghetskassan"],
        hints_as=transcribe.HINTS_AS_HOTWORDS,
    )
    t.transcribe(np.zeros(16_000, dtype=np.float32))
    call = t._model.calls[0]
    assert call["hotwords"] == "Anthropic, Trygghetskassan"
    assert "initial_prompt" not in call


@pytest.mark.parametrize("words", [[], ["", "   "], ["  ", ""]])
def test_a_list_of_nothing_is_the_same_as_no_list(words: list[str]) -> None:
    """Blank entries are not a vocabulary — a config file full of them prompts nothing."""
    assert transcribe._hint_kwargs(words, transcribe.HINTS_AS_PROMPT) == {}


def test_blank_entries_are_dropped_from_a_real_list() -> None:
    assert transcribe._hint_kwargs(["Åse", "  ", "KWrite"], transcribe.HINTS_AS_PROMPT) == {
        "initial_prompt": "Åse, KWrite"
    }


def test_an_unknown_delivery_is_refused_rather_than_silently_ignored() -> None:
    """A typo in the setting must not turn the vocabulary off without saying so."""
    with pytest.raises(TranscriberError):
        transcribe._hint_kwargs(["Åse"], "shout-it")


# ---------------------------------------------------------------------------
# The per-language scores, and locking one call — GitHub issue #101
# ---------------------------------------------------------------------------

def test_a_detecting_call_keeps_the_score_of_every_language() -> None:
    """Whisper works the whole list out on the way to picking a winner and has
    always handed it back.  This module used to keep the winner and throw the
    rest away; ``tersio/route.py`` needs the rest."""
    info = _StubInfo(
        language="de",
        language_probability=0.80,
        all_language_probs=[("de", 0.80), ("sv", 0.15), ("en", 0.05)],
    )
    t = _stub_transcriber(["Guten Morgen"], language=None, info=info)

    result = t.transcribe(np.zeros(16000, dtype=np.float32))

    assert result.language_scores == (("de", 0.80), ("sv", 0.15), ("en", 0.05))


def test_the_scores_keep_whispers_own_order_and_values() -> None:
    """Untidied on purpose.  ``tersio/route.py`` reads them to find the best
    language the user allows, and the score it finds there is the number the box
    shows — so anything sorted, rounded or rescaled here would be a lie one
    module further on."""
    info = _StubInfo(
        language="de",
        language_probability=0.8034,
        all_language_probs=[("de", 0.8034), ("sv", 0.1502)],
    )
    t = _stub_transcriber(["Guten Morgen"], language=None, info=info)

    assert t.transcribe(np.zeros(16000, dtype=np.float32)).language_scores == (
        ("de", 0.8034),
        ("sv", 0.1502),
    )


def test_a_locked_call_reports_no_scores() -> None:
    """It skipped detection, so there is nothing it could have scored.  An empty
    tuple would say "it scored nothing", which is a different and impossible
    thing."""
    t = _stub_transcriber(["hej"], language="sv")

    assert t.transcribe(np.zeros(16000, dtype=np.float32)).language_scores is None


def test_a_model_that_reports_no_scores_still_delivers_its_dictation() -> None:
    """Read as defensively as the language beside it: a version bump that
    dropped the attribute must cost the scores rather than the sentence."""
    t = _stub_transcriber(["hej"], language=None, info=_StubInfo("sv", 0.9))

    result = t.transcribe(np.zeros(16000, dtype=np.float32))

    assert result.text == "hej"
    assert result.language_scores is None


def test_one_malformed_score_does_not_take_the_list_with_it() -> None:
    info = _StubInfo(
        language="de",
        language_probability=0.8,
        all_language_probs=[("de", 0.8), (None, "nonsense"), ("sv", 0.15)],
    )
    t = _stub_transcriber(["Guten Morgen"], language=None, info=info)

    assert t.transcribe(np.zeros(16000, dtype=np.float32)).language_scores == (
        ("de", 0.8),
        ("sv", 0.15),
    )


def test_a_call_can_be_locked_to_a_language_for_that_call_only() -> None:
    """The re-hearing a substitution needs: the model is already loaded and is
    being asked the same question with the language fixed, which is a keyword
    argument rather than a second gigabyte of weights."""
    t = _stub_transcriber(["god morgon"], language=None)

    t.transcribe(np.zeros(16000, dtype=np.float32), language="sv")

    assert t._model.calls[-1]["language"] == "sv"


def test_the_override_does_not_change_the_next_call() -> None:
    """It is a lock for one call.  A Transcriber that stayed locked would detect
    nothing for the rest of the run and say nothing about it."""
    t = _stub_transcriber(["god morgon"], language=None)
    audio = np.zeros(16000, dtype=np.float32)

    t.transcribe(audio, language="sv")
    t.transcribe(audio)

    assert [call["language"] for call in t._model.calls] == ["sv", None]


def test_a_locked_call_reports_the_setting_back_rather_than_a_measurement() -> None:
    """Exactly what a locked Transcriber reports.  Whisper hands a locked
    language back with a probability of 1.0 that measured nothing, and passing
    that on would put a fabricated number in the dictation log."""
    info = _StubInfo(language="sv", language_probability=1.0)
    t = _stub_transcriber(["god morgon"], language=None, info=info)

    result = t.transcribe(np.zeros(16000, dtype=np.float32), language="sv")

    assert result.language == "sv"
    assert result.detected is False
    assert result.confidence is None
    assert result.language_scores is None


def test_auto_as_an_override_unlocks_a_locked_transcriber() -> None:
    """``None`` means *no override* and ``"auto"`` means *detect*, and they are
    not the same instruction — a Transcriber locked to Swedish stays locked
    unless it is handed a language."""
    t = _stub_transcriber(["hej"], language="sv")
    audio = np.zeros(16000, dtype=np.float32)

    t.transcribe(audio)
    t.transcribe(audio, language=LANGUAGE_AUTO)

    assert [call["language"] for call in t._model.calls] == ["sv", None]


# ---------------------------------------------------------------------------
# The list of languages Whisper knows
# ---------------------------------------------------------------------------
#
# This reads a module-level tuple out of faster-whisper.  No model is loaded and
# nothing is downloaded — the import is the whole cost, measured at 0.15 s once
# per process on 2026-08-27.

def test_whisper_knows_the_two_languages_tersio_has_prompts_for() -> None:
    known = transcribe.known_languages()

    assert known is not None
    assert {"sv", "en"} <= known


def test_a_word_is_not_a_language_code() -> None:
    """What the startup check is for: ``"swedish"`` is a plausible thing to
    write in a config file and is not a code Whisper knows."""
    known = transcribe.known_languages()

    assert known is not None
    assert "swedish" not in known


def test_a_list_that_cannot_be_read_answers_none_rather_than_an_empty_set(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """An empty set would say *the model knows no languages*, which would refuse
    every configuration there is.  ``None`` says the question could not be
    answered, and the WARNING is what stops that being silent."""
    import builtins

    real_import = builtins.__import__

    def refuse(name, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003, ANN202
        if name == "faster_whisper.tokenizer":
            raise ImportError("no such module")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", refuse)

    with caplog.at_level("WARNING"):
        assert transcribe.known_languages() is None

    assert "list of languages Whisper knows" in caplog.text
