"""The error-tolerance table, checked branch by branch.

This is the module that decides what happens to the user's sentence when
something goes wrong, and every row of its table is a promise made in the
docstring.  A promise nothing exercises is a promise that quietly stops being
true — which is what Phase 4's review found twice, in code that documented a
refusal nobody called.

Nothing here touches a microphone, the network, Whisper or the desktop.  Every
collaborator is a fake that records what it was asked to do, so what is being
tested is the sequencing and the decisions, which is all this module is.
"""

from __future__ import annotations

import asyncio
import inspect

import numpy as np
import pytest

from tersio import audiostore, box, emplog, pipeline
from tersio.cleanup import NO_PROMPT_REASON, CleanerError, build_system_prompt
from tersio.config import Config, default_profile
from tersio.desktop import DeliveryError
from tersio.desktop import Window
from tersio.present import Delivered, FinishedDictation, PastingPresenter
from tersio.transcribe import Substitution, Transcription


#: What the fake transcriber below calls the model that hears every dictation
#: first, and what an entry names when no model got as far as reporting one.
FIRST_PASS_MODEL = "fake/detecting"

#: What it calls the model that re-hears Swedish.  The two are distinct so a
#: test can tell "the log named the model that produced the text" apart from
#: "the log named the first model it could find".
SECOND_PASS_MODEL = "fake/swedish"


class FakeTranscriber:
    """Whisper, without Whisper — and both of Whisper's roles at once.

    Stands in for :class:`tersio.route.RoutedTranscriber`, which is what the
    pipeline is handed: one object with a ``first_pass_model`` naming the pass
    that goes first, and a transcription naming the pass whose text came out.
    Those are different models for every Swedish dictation, and the log has to
    record the second.

    The defaults are Swedish with no confidence, which is what a locked pass
    reports — Whisper repeating the setting back rather than the speaker
    (``tersio/transcribe.py``).  The language arguments are what the English
    decision at the bottom of this file is driven by, and what every entry's
    language pair is read from.
    """

    def __init__(
        self,
        text: str = "öh det här är en mening",
        error: Exception | None = None,
        language: str | None = "sv",
        confidence: float | None = None,
        detected: bool = False,
        model: str = FIRST_PASS_MODEL,
        delivered_by: str | None = None,
        substituted: "Substitution | None" = None,
    ):
        self._text = text
        self._error = error
        self._language = language
        self._confidence = confidence
        self._detected = detected
        self._delivered_by = delivered_by if delivered_by is not None else model
        #: The guess ``tersio.route`` refused, when this dictation was heard as
        #: a language the user does not allow and heard again as one they do
        #: (GitHub issue #101).  ``None`` on every ordinary dictation.  The
        #: routing decision itself is ``tests/test_route.py``'s; what is being
        #: driven here is what this module does with the fact.
        self._substituted = substituted
        self.first_pass_model = model
        self.calls = 0

    def transcribe(self, audio):  # noqa: ANN001, ANN201
        self.calls += 1
        if self._error is not None:
            raise self._error
        return Transcription(
            self._text,
            language=self._language,
            confidence=self._confidence,
            detected=self._detected,
            model=self._delivered_by,
            substituted=self._substituted,
        )


class FakeCleaner:
    """The cleanup, without a network.

    ``language`` is keyword-only and required, exactly as the real
    :meth:`tersio.cleanup.Cleaner.clean` has it since GitHub issue #40 — a fake
    that tolerated its absence would let the pipeline stop passing it without
    a single test noticing, and which prompt cleaned a dictation is the whole
    subject of that ticket.

    ``translate`` is keyword-only and required on the same terms, since GitHub
    issue #327: the pipeline passes it on every road, and a fake that defaulted
    it would let a road stop passing it unnoticed.
    """

    def __init__(self, text: str = "Det här är en mening.", error: Exception | None = None):
        self._text = text
        self._error = error
        self.calls: list[tuple[str, str, str | None]] = []
        # What the pipeline passed as ``translate``, one entry per call: the
        # pipeline passes it on every road (GitHub issue #327).
        self.translate_flags: list[bool] = []

    def clean(self, text, profile, *, language, translate):  # noqa: ANN001, ANN201
        self.calls.append((text, profile.name, language))
        self.translate_flags.append(translate)
        if self._error is not None:
            raise self._error
        return self._text


class LanguageAwareCleaner(FakeCleaner):
    """A fake that refuses exactly the languages the real cleanup refuses.

    It asks :func:`tersio.cleanup.build_system_prompt` — the real decision,
    which is the whole of what GitHub issue #40 moved out of the pipeline — and
    throws the prompt away.  No network is touched and no key is needed, and
    what the pipeline is exercised against is production's own refusal rather
    than a test's guess at what it would look like.
    """

    def clean(self, text, profile, *, language, translate):  # noqa: ANN001, ANN201
        build_system_prompt(profile, language)
        return super().clean(text, profile, language=language, translate=translate)


class FakeDelivery:
    """Records what was pasted and what was merely copied."""

    def __init__(self, deliver_error: Exception | None = None,
                 copy_error: Exception | None = None) -> None:
        self._deliver_error = deliver_error
        self._copy_error = copy_error
        self.pasted: list[str] = []
        self.copied: list[str] = []

    async def deliver(self, text: str) -> None:
        if self._deliver_error is not None:
            raise self._deliver_error
        self.pasted.append(text)

    async def copy(self, text: str) -> None:
        if self._copy_error is not None:
            raise self._copy_error
        self.copied.append(text)


class FakePresenter:
    """Records what the user was shown, and draws nothing.

    The stand-in for the one collaborator that owns the screen
    (:mod:`tersio.present`).  Every test that cares *what* the user was given
    rather than *how it got there* uses this; the tests that exercise the
    pasting and the focus guard use the real
    :class:`~tersio.present.PastingPresenter` over a :class:`FakeDelivery`,
    because that is the presenter Tersio actually ships today.
    """

    def __init__(self, error: Exception | None = None,
                 result: Delivered | None = None) -> None:
        self._error = error
        self._result = result if result is not None else Delivered(pasted=True)
        self.shown: list[FinishedDictation] = []
        self.states: list[str] = []
        self.stamps: list[str | None] = []

    async def listening(self) -> None:
        self.states.append("listening")

    async def transcribing(self) -> None:
        self.states.append("transcribing")

    async def cleaning(self) -> None:
        # Not added to ``states``: those are the endings and the daemon's
        # states, and the tests reading them predate the cleanup's own state.
        # ``tests/test_cleaning_sign.py`` records it (GitHub issue #293).
        return None

    async def translating(self) -> None:
        # Not added to ``states`` either: ``tests/test_translating_sign.py``
        # records it (GitHub issue #560).
        return None

    async def present(self, dictation: FinishedDictation) -> Delivered:
        if self._error is not None:
            raise self._error
        self.shown.append(dictation)
        return self._result

    async def ended(self) -> None:
        self.states.append("ended")

    async def recorded(self, stamp: str | None) -> None:
        self.stamps.append(stamp)


class FakeNotifier:
    """Collects every statement made to the user, kind by kind.

    It answers the whole of :class:`~tersio.notify.Notifier` because a fake
    that has lost a method does not fail a test — the caller catches the
    ``AttributeError`` and the message silently never happens (GitHub issue
    #76).  ``tests/test_notify.py`` is where the next omission is made to fail.
    """

    def __init__(self) -> None:
        self.said: list[str] = []
        self.stayed: list[str] = []

    async def start(self) -> None:
        return None

    async def say(self, message: str) -> None:
        self.said.append(message)

    async def stay(self, message: str) -> None:
        self.stayed.append(message)


def _replaced(kind: str) -> str:
    """The warning a fallback clipboard write earns, built as production builds it.

    Every road that writes the clipboard without pasting says its own sentence
    and then this one (GitHub issue #84).  It is composed here rather than
    written out, so that changing the wording is one edit rather than nine.
    """
    return pipeline.CLIPBOARD_REPLACED.format(kind=kind)


class FakeFocus:
    """Reports whichever window the test says has focus now."""

    def __init__(self, window: Window | None) -> None:
        self._window = window
        self.readings = 0

    async def start(self) -> bool:
        return True

    async def close(self) -> None:
        return None

    async def current(self) -> Window | None:
        self.readings += 1
        return self._window

    async def bring_forward(self, window):  # noqa: ANN001, ANN202
        from tersio.desktop import front

        return front.done() if window else front.nothing_to_do()

    async def wait_for_focus(self, window, timeout=1.0):  # noqa: ANN001, ANN202
        from tersio.desktop import front

        return await front.wait_until_focused(self.current, window, timeout=timeout)


#: The real writer's signature, so the fake below fills in the same defaults —
#: and so a pipeline that passes an argument the real writer does not take
#: fails here rather than at the first dictation.
_WRITE_ENTRY_SIGNATURE = inspect.signature(emplog.write_entry)


@pytest.fixture(autouse=True)
def _forget_the_quiet_announcement() -> None:
    """The "said once per run" flag is module state, so a run is one test here.

    Without this, whichever test ran first would be the only one that ever saw
    the warning, and the rest would pass for the wrong reason.
    """
    return None


#: What the fake log writer below hands back in place of a real timestamp.  The
#: real :func:`tersio.emplog.write_entry` returns the line's timestamp, which is
#: what a later judgment points at; a fake stamp reads unmistakably as one.
STAMP = "stamp-1"


def _entries() -> tuple[list[dict], object]:
    """A log writer that keeps its entries in a list instead of a file."""
    written: list[dict] = []

    def write_entry(**entry: object) -> str:
        bound = _WRITE_ENTRY_SIGNATURE.bind(**entry)
        bound.apply_defaults()
        written.append(dict(bound.arguments))
        return f"stamp-{len(written)}"

    return written, write_entry


#: The real audio writer's signature, on the same terms as the log writer's
#: above: a pipeline that hands it an argument it does not take fails here
#: rather than on the first dictation of the next run.
_KEEP_AUDIO_SIGNATURE = inspect.signature(audiostore.keep)


class FakeAudioStore:
    """The kept audio, in a list instead of in Nicklas's state directory.

    Every test in this file goes through this. The real
    :func:`tersio.audiostore.keep` writes into the directory holding recordings
    of his voice, and a test suite has no business near it — the same standing
    rule the log has had since it existed.
    """

    def __init__(self) -> None:
        #: One entry per call, whether or not anything would have been written.
        self.kept: list[dict] = []

    def __call__(self, audio, stamp, **rest):  # noqa: ANN001, ANN002, ANN204
        bound = _KEEP_AUDIO_SIGNATURE.bind(audio, stamp, **rest)
        bound.apply_defaults()
        self.kept.append(dict(bound.arguments))
        return None if stamp is None else f"{stamp}.wav"


#: The window every dictation of :func:`_run` is spoken into and delivered to.
_THE_WINDOW = Window("uuid-default", "org.kde.kate", "notes.md — Kate")


def _run(mode: str = pipeline.MODE_CLEANED, **overrides):  # noqa: ANN201
    """Run one dictation through the pipeline and hand back everything it used.

    The presenter is built from the fake delivery and the fake focus guard
    unless a test passes its own, so the whole error-tolerance table is still
    driven through the presenter Tersio ships — which is what makes "nothing
    the user notices changed" a thing these tests can check rather than claim.
    """
    parts = {
        # Not zeros: a recording of pure silence that a transcriber then turns
        # into words cannot happen, and since 2026-08-22 the pipeline says so —
        # speech at a level this low is a broken microphone, and it warns.
        # 0.3 is an ordinary peak for speech into a healthy microphone; the
        # clips Nicklas recorded measure 0.29 to 0.52.
        "audio": np.full(16000, 0.3, dtype=np.float32),
        "cfg": Config._defaults(),
        "profile": default_profile(),
        "transcriber": FakeTranscriber(),
        "cleaner": FakeCleaner(),
        "delivery": FakeDelivery(),
        "notifier": FakeNotifier(),
        "focus": None,
        "target_window": None,
        # Passed on every run rather than only where a test looks at it: the
        # default would write a WAV into the real state directory.
        "keep_audio": FakeAudioStore(),
    }
    # A paste is guarded by default (GitHub issue #247): one with no focus
    # reading now carries the note "Pasted without checking the window", and the
    # tests that use this helper are about everything but that.  Only where the
    # helper builds the pasting presenter itself, and neither the guard nor the
    # window was given: a test that hands over its own presenter, or its own
    # reading, gets exactly that, and the log's window fields stay what the
    # test set.  The window is the same before and after, so nothing is
    # withheld.  A test about the unchecked paste passes ``focus=None``.
    if "presenter" not in overrides and not {"focus", "target_window"} & overrides.keys():
        parts["focus"] = FakeFocus(_THE_WINDOW)
        parts["target_window"] = _THE_WINDOW
    parts.update(overrides)
    written, write_entry = _entries()
    audio = parts.pop("audio")
    # The focus guard belongs to the presenter now, so it is not passed to the
    # pipeline at all — it is put back below only so tests can still read it.
    focus = parts.pop("focus")
    presenter = parts.pop("presenter", None)
    parts["presenter"] = (
        PastingPresenter(delivery=parts["delivery"], focus=focus)
        if presenter is None
        else presenter
    )
    outcome = asyncio.run(pipeline.process(audio, mode, write_entry=write_entry, **parts))
    parts["focus"] = focus
    return outcome, parts, written


# ---------------------------------------------------------------------------
# The table itself
# ---------------------------------------------------------------------------

def test_every_outcome_has_a_row_in_the_notice_table() -> None:
    """An outcome with no row is a dictation that ends in silence.

    The rows that are deliberately ``None`` are checked by name, so that adding
    another silent outcome has to be a decision rather than an omission.  Four
    of them are the successes, where there is nothing to say — the two pastes,
    and since GitHub issue #41 the two boxes, whose own window on screen is the
    feedback.  The fifth, ``no_cleanup_key``, is a decision taken on 2026-08-24
    for GitHub issue #59: it says its own line from the credential error's
    remedy, because that remedy differs by what is wrong with the key and a
    static table cannot hold it.  ``tests/test_no_cleanup_key.py`` pins that
    the line is actually said.
    """
    assert set(pipeline.OUTCOMES) == set(pipeline.OUTCOME_NOTICE)
    silent = {k for k, v in pipeline.OUTCOME_NOTICE.items() if v is None}
    assert silent == {
        "boxed_raw",
        "boxed_cleaned",
        "pasted_raw",
        "pasted_cleaned",
        "no_cleanup_key",
        "cleanup_server_unreachable",
    }


def test_every_outcome_is_reachable_from_somewhere_in_process() -> None:
    """A name in the vocabulary that no branch can produce is dead vocabulary.

    The table above proves every outcome has something to *say*; this proves
    every outcome has something that *reaches* it.  They are opposite failures
    and only the pair catches both — a branch deleted while its name stayed in
    the list reads, to anyone counting the log, as an outcome that simply never
    happens rather than one that cannot.

    It is read off the source because that is where the names are: ``process``
    spells each one out at the site that returns it, deliberately, rather than
    computing it in a helper (``tersio/pipeline.py``, Step 2's comment).
    GitHub issue #40 is why this exists — it deleted two outcomes, and nothing
    would have failed had it deleted only the branch.
    """
    body = inspect.getsource(pipeline.process)
    unreachable = [name for name in pipeline.OUTCOMES if f'"{name}"' not in body]

    assert unreachable == []


def test_a_cleaned_dictation_pastes_the_cleaned_text_and_says_nothing() -> None:
    outcome, parts, written = _run()
    assert outcome == "pasted_cleaned"
    assert parts["delivery"].pasted == ["Det här är en mening."]
    assert parts["notifier"].said == []
    assert written[0]["cleaned_text"] == "Det här är en mening."
    assert written[0]["raw_text"] == "öh det här är en mening"


def test_a_raw_dictation_pastes_what_whisper_heard_and_says_nothing() -> None:
    outcome, parts, written = _run(pipeline.MODE_RAW)
    assert outcome == "pasted_raw"
    assert parts["delivery"].pasted == ["öh det här är en mening"]
    assert parts["notifier"].said == []
    assert written[0]["cleaned_text"] is None


def test_raw_mode_never_consults_the_cleaner() -> None:
    """AC12's promise, from the inside: no cleanup and no network call.

    The cleaner is handed in and left untouched.  The entry records no provider
    and no model either, so the log cannot later be read as though something
    had been sent somewhere.
    """
    outcome, parts, written = _run(pipeline.MODE_RAW)
    assert outcome == "pasted_raw"
    assert parts["cleaner"].calls == []
    assert written[0]["cleanup_provider"] is None
    assert written[0]["cleanup_model"] is None
    assert written[0]["profile"] is None


def test_a_failed_cleanup_delivers_the_raw_text_and_says_so_once() -> None:
    outcome, parts, written = _run(
        cleaner=FakeCleaner(error=CleanerError("Cannot connect to the API"))
    )
    assert outcome == "fallback_raw"
    assert parts["delivery"].pasted == ["öh det här är en mening"]
    assert parts["notifier"].said == [pipeline.OUTCOME_NOTICE["fallback_raw"]]
    assert "Cannot connect" in written[0]["fallback_reason"]


def test_an_unexpected_cleanup_crash_degrades_the_same_way() -> None:
    """Not only ``CleanerError``: anything at all falls back to the raw text."""
    outcome, parts, _ = _run(cleaner=FakeCleaner(error=RuntimeError("boom")))
    assert outcome == "fallback_raw"
    assert parts["delivery"].pasted == ["öh det här är en mening"]


def test_a_cleanup_that_returns_nothing_falls_back_rather_than_delivering_it() -> None:
    """An empty reply is not cleaned text; delivering it looks like a lost dictation."""
    outcome, parts, written = _run(cleaner=FakeCleaner(text="   "))
    assert outcome == "fallback_raw"
    assert parts["delivery"].pasted == ["öh det här är en mening"]
    assert "empty" in written[0]["fallback_reason"]


def test_cleaned_mode_with_no_cleaner_falls_back_instead_of_raising() -> None:
    """The daemon refuses to start without one, so this is the belt to that brace."""
    outcome, parts, _ = _run(cleaner=None)
    assert outcome == "fallback_raw"
    assert parts["delivery"].pasted == ["öh det här är en mening"]


def test_a_failed_transcription_delivers_nothing_and_says_so() -> None:
    outcome, parts, written = _run(
        transcriber=FakeTranscriber(error=RuntimeError("whisper fell over"))
    )
    assert outcome == "transcription_error"
    assert parts["delivery"].pasted == []
    assert parts["notifier"].said == [pipeline.OUTCOME_NOTICE["transcription_error"]]
    assert written[0]["raw_text"] is None


def test_silence_is_reported_rather_than_delivered() -> None:
    outcome, parts, _ = _run(transcriber=FakeTranscriber(text="   "))
    assert outcome == "empty"
    assert parts["delivery"].pasted == []
    assert parts["notifier"].said == [pipeline.OUTCOME_NOTICE["empty"]]


def test_no_audio_at_all_ends_as_empty_with_no_audio_duration() -> None:
    """No audio ends as ``empty``, and the log says there was no audio, not zero seconds.

    Turns red when the duration is computed from absent audio (``0.0`` instead
    of ``None``). That the transcriber never reaches the model for ``None``
    audio is its own test's claim (``test_transcribe.py``), not the pipeline's.
    """
    transcriber = FakeTranscriber(text="")
    outcome, _, written = _run(audio=None, transcriber=transcriber)
    assert outcome == "empty"
    assert written[0]["audio_duration_s"] is None


# ---------------------------------------------------------------------------
# The focus guard
# ---------------------------------------------------------------------------

def test_a_window_change_leaves_the_text_on_the_clipboard() -> None:
    started_in = Window("uuid-a", "org.kde.kate", "notes.md — Kate")
    now = Window("uuid-b", "firefox", "Inbox")
    outcome, parts, written = _run(focus=FakeFocus(now), target_window=started_in)
    assert outcome == "clipboard_cleaned"
    assert parts["delivery"].pasted == []
    assert parts["delivery"].copied == ["Det här är en mening."]
    assert parts["notifier"].said == [
        f"{pipeline.OUTCOME_NOTICE['clipboard_cleaned']}. {_replaced('cleaned')}"
    ]
    assert written[0]["target_window"] == "notes.md — Kate"
    assert written[0]["delivered_window"] == "Inbox"


def test_the_same_window_pastes_normally() -> None:
    window = Window("uuid-a", "org.kde.kate", "notes.md — Kate")
    outcome, parts, _ = _run(focus=FakeFocus(window), target_window=window)
    assert outcome == "pasted_cleaned"
    assert parts["delivery"].pasted == ["Det här är en mening."]


def test_a_changed_caption_in_the_same_window_still_pastes() -> None:
    """Typing in a window changes its title; the guard must not fire on that.

    ``Window`` compares as its uuid precisely so this cannot happen — a guard
    that refused to paste into the very window the dictation was spoken into
    would be worse than no guard at all.
    """
    started_in = Window("uuid-a", "org.kde.kate", "notes.md — Kate")
    now = Window("uuid-a", "org.kde.kate", "notes.md [modified] — Kate")
    outcome, parts, _ = _run(focus=FakeFocus(now), target_window=started_in)
    assert outcome == "pasted_cleaned"
    assert parts["delivery"].pasted == ["Det här är en mening."]


def test_an_unknown_window_now_pastes_rather_than_withholds() -> None:
    """Never guard on a missing fact — the asymmetry the module argues for."""
    started_in = Window("uuid-a", "org.kde.kate", "Kate")
    outcome, parts, _ = _run(focus=FakeFocus(None), target_window=started_in)
    assert outcome == "pasted_cleaned"
    assert parts["delivery"].pasted == ["Det här är en mening."]


def test_an_unknown_window_at_the_start_never_reads_the_guard_at_all() -> None:
    focus = FakeFocus(Window("uuid-b", "firefox", "Inbox"))
    outcome, parts, _ = _run(focus=focus, target_window=None)
    assert outcome == "pasted_cleaned"
    assert focus.readings == 0
    assert parts["delivery"].pasted == ["Det här är en mening."]


def test_a_failed_cleanup_and_a_window_change_make_one_statement_not_two() -> None:
    """Both surprises at once collapse into one sentence about the text."""
    started_in = Window("uuid-a", "org.kde.kate", "Kate")
    outcome, parts, written = _run(
        cleaner=FakeCleaner(error=CleanerError("timed out")),
        focus=FakeFocus(Window("uuid-b", "firefox", "Inbox")),
        target_window=started_in,
    )
    assert outcome == "clipboard_fallback_raw"
    assert parts["delivery"].copied == ["öh det här är en mening"]
    assert len(parts["notifier"].said) == 1
    assert written[0]["fallback_reason"] == "timed out"


# ---------------------------------------------------------------------------
# Delivery that fails
# ---------------------------------------------------------------------------

def test_a_clipboard_that_refuses_the_text_reports_the_dictation_lost() -> None:
    outcome, parts, _ = _run(
        delivery=FakeDelivery(deliver_error=DeliveryError("wl-copy failed", text_saved=False))
    )
    assert outcome == "undelivered"
    assert parts["notifier"].said == [pipeline.CLIPBOARD_UNREACHABLE]


def test_a_failed_keystroke_says_the_text_is_on_the_clipboard() -> None:
    """The other half of the same failure, and a different piece of news.

    ``text_saved`` is what tells them apart, and it is the difference between
    the user pressing Ctrl+V themselves and starting over.
    """
    outcome, parts, _ = _run(
        delivery=FakeDelivery(deliver_error=DeliveryError("no keystroke", text_saved=True))
    )
    assert outcome == "pasted_cleaned"
    assert parts["notifier"].said == [pipeline.PASTE_FAILED]


def test_an_unexpected_delivery_error_never_claims_the_text_was_saved() -> None:
    outcome, parts, _ = _run(delivery=FakeDelivery(deliver_error=RuntimeError("?")))
    assert outcome == "undelivered"
    assert parts["notifier"].said == [pipeline.CLIPBOARD_UNREACHABLE]


def test_a_clipboard_only_delivery_that_fails_is_undelivered_too() -> None:
    started_in = Window("uuid-a", "org.kde.kate", "Kate")
    outcome, parts, _ = _run(
        delivery=FakeDelivery(copy_error=DeliveryError("wl-copy failed")),
        focus=FakeFocus(Window("uuid-b", "firefox", "Inbox")),
        target_window=started_in,
    )
    assert outcome == "undelivered"
    assert parts["notifier"].said == [pipeline.CLIPBOARD_UNREACHABLE]


# ---------------------------------------------------------------------------
# The log entry
# ---------------------------------------------------------------------------

def test_every_dictation_writes_exactly_one_entry() -> None:
    """AC13, from the inside: one line per dictation, whatever became of it."""
    for kwargs in (
        {},
        {"transcriber": FakeTranscriber(text="")},
        {"transcriber": FakeTranscriber(error=RuntimeError("x"))},
        {"cleaner": FakeCleaner(error=CleanerError("x"))},
        {"delivery": FakeDelivery(deliver_error=DeliveryError("x"))},
    ):
        _, _, written = _run(**kwargs)
        assert len(written) == 1, kwargs


def test_the_entry_records_the_intended_mode_not_what_happened() -> None:
    """A cleaned dictation that fell back is still a cleaned dictation.

    ``outcome`` is what says it fell back.  Reading ``mode`` as "was it
    cleaned in the end" would make the pilot's counts wrong in the one
    direction that matters.
    """
    _, _, written = _run(cleaner=FakeCleaner(error=CleanerError("x")))
    assert written[0]["mode"] == pipeline.MODE_CLEANED
    assert written[0]["outcome"] == "fallback_raw"


def test_the_entry_names_the_cleanup_model_from_the_config() -> None:
    cfg = Config._defaults()
    cfg.cleanup_model = "claude-something"
    _, _, written = _run(cfg=cfg)
    assert written[0]["cleanup_model"] == "claude-something"


def test_the_entry_names_the_model_that_produced_the_delivered_text() -> None:
    """Not the model that went first, and not the one in the config.

    Tersio holds two models and routes between them per dictation
    (``tersio/route.py``), so the configuration can no longer answer "which
    model heard this".  One line per dictation naming the delivering model is
    GitHub issue #23's requirement, and two log lines would make every Swedish
    dictation look like two dictations.
    """
    _, _, written = _run(
        transcriber=FakeTranscriber(delivered_by=SECOND_PASS_MODEL)
    )
    assert len(written) == 1
    assert written[0]["whisper_model"] == SECOND_PASS_MODEL


def test_a_failed_transcription_names_the_model_that_hears_first() -> None:
    """No model reported anything, so the honest answer is the one that tried."""
    _, _, written = _run(transcriber=FakeTranscriber(error=RuntimeError("x")))
    assert written[0]["whisper_model"] == FIRST_PASS_MODEL


def test_the_entry_times_both_slow_steps() -> None:
    _, _, written = _run()
    assert written[0]["transcribe_s"] is not None
    assert written[0]["cleanup_s"] is not None


def test_a_raw_dictation_times_no_cleanup() -> None:
    _, _, written = _run(pipeline.MODE_RAW)
    assert written[0]["cleanup_s"] is None


def test_an_outcome_with_no_row_is_reported_rather_than_passed_over(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A missing row is a bug in this module, not something the user can act on.

    It must be loud in the log and must still write the entry — a dictation
    losing its record over a missing string would be the worse failure.
    """
    monkeypatch.setitem(pipeline.OUTCOME_NOTICE, "pasted_cleaned", None)
    notices = dict(pipeline.OUTCOME_NOTICE)
    del notices["pasted_cleaned"]
    monkeypatch.setattr(pipeline, "OUTCOME_NOTICE", notices)
    with caplog.at_level("ERROR"):
        outcome, parts, written = _run()
    assert outcome == "pasted_cleaned"
    assert len(written) == 1
    assert parts["notifier"].said == []
    assert "no statement is written" in caplog.text


# ----------------------------------------------------------------------
# The input level — added 2026-08-22, after Phase 6's pilot spent a day
# blaming the model for what a microphone gain 30 dB down was doing.
# ----------------------------------------------------------------------


def _quiet(peak: float = 0.01) -> np.ndarray:
    """A recording at a level Whisper measurably loses words at."""
    return np.full(16000, peak, dtype=np.float32)


def test_the_recording_level_is_written_into_the_log() -> None:
    """Without it, the log cannot tell a misheard word from an unheard one."""
    _, _, written = _run(audio=np.full(16000, 0.42, dtype=np.float32))

    assert written[0]["audio_peak"] == pytest.approx(0.42, abs=1e-4)


def test_a_quiet_dictation_is_still_transcribed_and_still_delivered() -> None:
    """The level is a warning, never a refusal — losing the sentence is worse."""
    outcome, parts, _ = _run(audio=_quiet())

    assert outcome == "pasted_cleaned"
    assert parts["delivery"].pasted != []


def test_an_ordinary_level_says_nothing_about_the_microphone() -> None:
    _, parts, _ = _run()

    assert parts["notifier"].said == []


def test_a_recording_with_no_speech_in_it_never_blames_the_microphone() -> None:
    """A key pressed by accident is quiet for the innocent reason.

    The warning fires only once something *was* heard, so an empty dictation
    gets the "nothing was heard" line — which names the level as one of its two
    possible causes without asserting it was the cause.
    """
    _, parts, _ = _run(audio=_quiet(), transcriber=FakeTranscriber(text="   "))

    assert parts["notifier"].said == [pipeline.OUTCOME_NOTICE["empty"]]
    assert parts["notifier"].said == [pipeline.OUTCOME_NOTICE["empty"]]


# ----------------------------------------------------------------------
# The language — rewritten 2026-08-24 (GitHub issue #40).  It was added on
# 2026-08-22 (#19) to pin the opposite behaviour: the cleanup was a Swedish
# prompt with no English to offer, so this module skipped it for English and
# said why.  The cleanup has an English prompt now, and the decision moved
# into it — so what these tests pin is that the language is *carried* rather
# than read, and that a language the cleanup refuses degrades like every
# other cleanup failure.
# ----------------------------------------------------------------------


def _english(confidence: float | None = 0.93) -> FakeTranscriber:
    """A dictation Whisper detected as English."""
    return FakeTranscriber(
        text="this is a sentence",
        language="en",
        confidence=confidence,
        detected=True,
    )


def test_english_under_the_cleaned_hotkey_is_cleaned() -> None:
    """The whole of issue #40, from this module's side.

    Before it, this returned ``english_raw`` and put a notification on screen.
    Now English is an ordinary cleaned dictation: the text arrives and nothing
    is said, which is what a dictation that did what was asked looks like.
    """
    outcome, parts, written = _run(
        transcriber=_english(), cleaner=LanguageAwareCleaner("This is a sentence.")
    )

    assert outcome == "pasted_cleaned"
    assert parts["delivery"].pasted == ["This is a sentence."]
    assert parts["notifier"].said == []
    assert written[0]["cleaned_text"] == "This is a sentence."
    assert written[0]["fallback_reason"] is None


def test_the_language_is_handed_to_the_cleanup_unchanged() -> None:
    """The one thing this module still does with the language.

    It is passed as Whisper spelled it, not normalised on the way — the
    cleanup owns that too, so a second normalisation here would be a second
    place the language means something.
    """
    _, parts, _ = _run(transcriber=_english())

    assert parts["cleaner"].calls == [("this is a sentence", "Standard", "en")]


def test_a_swedish_dictation_is_cleaned_exactly_as_before() -> None:
    """The promise that costs the most if it is broken.

    The Swedish prompt is tuned data (``CLAUDE.md`` § Do not translate these),
    and #40 was not allowed to change what a Swedish dictation does.
    """
    outcome, parts, written = _run(
        transcriber=FakeTranscriber(language="sv", confidence=1.0, detected=True),
        cleaner=LanguageAwareCleaner(),
    )

    assert outcome == "pasted_cleaned"
    assert parts["delivery"].pasted == ["Det här är en mening."]
    assert parts["notifier"].said == []
    assert parts["cleaner"].calls == [("öh det här är en mening", "Standard", "sv")]


def test_a_language_the_cleanup_has_no_prompt_for_takes_the_raw_path() -> None:
    """A third language degrades like every other cleanup failure.

    It used to be cleaned by the Swedish prompt, because English was the only
    language anybody had decided about.  #40 decided about the rest of them:
    *unknown is not Swedish*, and a prompt written for somebody else's language
    is a rewrite rather than a cleanup.
    """
    outcome, parts, written = _run(
        transcriber=FakeTranscriber(text="guten tag alle", language="de", detected=True),
        cleaner=LanguageAwareCleaner(),
    )

    assert outcome == "fallback_raw"
    assert parts["delivery"].pasted == ["guten tag alle"]
    assert parts["notifier"].said == [pipeline.OUTCOME_NOTICE["fallback_raw"]]
    assert NO_PROMPT_REASON in written[0]["fallback_reason"]
    assert written[0]["cleaned_text"] is None


def test_a_dictation_with_no_language_at_all_takes_the_raw_path_too() -> None:
    """Never guard on a missing fact, applied to the prompt rather than the
    paste: a model that said nothing about the language has not said Swedish,
    and cleaning it with the Swedish prompt would be acting on a guess.

    This reverses what this file pinned until 2026-08-24, when there was one
    prompt and "the path it has always taken" meant the Swedish one.
    """
    outcome, parts, written = _run(
        transcriber=FakeTranscriber(language=None), cleaner=LanguageAwareCleaner()
    )

    assert outcome == "fallback_raw"
    assert parts["delivery"].pasted == ["öh det här är en mening"]
    assert NO_PROMPT_REASON in written[0]["fallback_reason"]


def test_an_unclean_able_language_with_a_window_change_makes_one_statement() -> None:
    """Cleanup skipped *and* focus moved is one sentence about where the text
    is, not two."""
    outcome, parts, _ = _run(
        transcriber=FakeTranscriber(language="de", detected=True),
        cleaner=LanguageAwareCleaner(),
        focus=FakeFocus(Window("uuid-b", "firefox", "Inbox")),
        target_window=Window("uuid-a", "org.kde.kate", "Kate"),
    )

    assert outcome == "clipboard_fallback_raw"
    assert parts["delivery"].copied == ["öh det här är en mening"]
    assert len(parts["notifier"].said) == 1


def test_a_barely_confident_english_dictation_is_cleaned_too() -> None:
    """There is no confidence threshold, and inventing one here would be a guess.

    A number to compare against has to be measured before it can be chosen, and
    that measurement is GitHub issue #17.  Until it exists, a reported English
    dictation is an English dictation — what that now costs when the report is
    wrong is a cleanup by the wrong prompt rather than a skipped cleanup, and
    the log carries the confidence so the reading can find them.
    """
    outcome, parts, written = _run(
        transcriber=_english(confidence=0.11), cleaner=LanguageAwareCleaner()
    )

    assert outcome == "pasted_cleaned"
    assert parts["cleaner"].calls[0][2] == "en"
    assert written[0]["confidence"] == 0.11


def test_english_under_the_raw_hotkey_behaves_exactly_as_today() -> None:
    """The raw hotkey never cleaned anything, so there is nothing to choose."""
    outcome, parts, written = _run(pipeline.MODE_RAW, transcriber=_english())

    assert outcome == "pasted_raw"
    assert parts["delivery"].pasted == ["this is a sentence"]
    assert parts["notifier"].said == []
    assert written[0]["fallback_reason"] is None
    assert parts["cleaner"].calls == []


# ----------------------------------------------------------------------
# The language in the log
# ----------------------------------------------------------------------


def test_every_entry_carries_the_language_and_the_confidence() -> None:
    _, _, written = _run(transcriber=_english())

    assert written[0]["language"] == "en"
    assert written[0]["confidence"] == 0.93
    assert written[0]["detected"] is True


def test_whether_the_language_was_detected_is_recorded_not_deduced() -> None:
    """A reader must not have to infer it from a missing confidence.

    ``tersio/transcribe.py`` reads Whisper's probability defensively, so a
    version that stopped reporting it would produce exactly this: a language
    the model detected, with no number beside it. Deducing "locked by the
    setting" from the empty confidence would record the opposite of what
    happened.
    """
    _, _, written = _run(transcriber=_english(confidence=None))

    assert written[0]["language"] == "en"
    assert written[0]["confidence"] is None
    assert written[0]["detected"] is True


def test_a_locked_language_is_logged_with_no_confidence_beside_it() -> None:
    """The pair is the point: a language with no confidence is a locked run.

    Whisper hands a locked language back with a probability of 1.0 whatever was
    said, and ``tersio/transcribe.py`` drops it rather than pass a measurement
    that never happened into this file.
    """
    _, _, written = _run()

    assert written[0]["language"] == "sv"
    assert written[0]["confidence"] is None
    assert written[0]["detected"] is False


def test_a_failed_transcription_claims_no_language() -> None:
    """Whisper was never asked, so the entry says nothing rather than guessing."""
    _, _, written = _run(transcriber=FakeTranscriber(error=RuntimeError("boom")))

    assert written[0]["language"] is None
    assert written[0]["confidence"] is None
    assert written[0]["detected"] is False


# ----------------------------------------------------------------------
# The presenter — added 2026-08-23 (GitHub issue #38).  Everything the
# user sees goes through one collaborator, so that the overlay and the box
# (#33, #41) replace one object rather than rewriting this module.
# ----------------------------------------------------------------------


def test_the_presenter_is_handed_the_finished_dictation() -> None:
    """The text the mode asked for, and the two facts that diagnose a bad one.

    The language and the confidence are on this object because a destroyed
    sentence and a mislabelled language look identical without them — which is
    what #41 puts on screen.  Nothing new is measured: both come straight off
    the transcription the log already records.
    """
    presenter = FakePresenter()
    outcome, _, _ = _run(
        presenter=presenter,
        transcriber=_english(),
        cleaner=LanguageAwareCleaner("this is a sentence"),
    )

    assert outcome == "pasted_cleaned"
    assert [d.text for d in presenter.shown] == ["this is a sentence"]
    assert presenter.shown[0].mode == pipeline.MODE_CLEANED
    assert presenter.shown[0].language == "en"
    assert presenter.shown[0].confidence == 0.93


def test_a_cleaned_dictation_shows_the_cleaned_text_and_a_raw_one_the_raw_text() -> None:
    """One text, whichever the hotkey asked for — never both."""
    cleaned = FakePresenter()
    _run(presenter=cleaned)
    raw = FakePresenter()
    _run(pipeline.MODE_RAW, presenter=raw)

    assert [d.text for d in cleaned.shown] == ["Det här är en mening."]
    assert [d.text for d in raw.shown] == ["öh det här är en mening"]


def test_a_failed_cleanup_shows_the_raw_text_instead() -> None:
    """The fallback is about which text the dictation ends with, not about the road."""
    presenter = FakePresenter()
    outcome, _, _ = _run(
        presenter=presenter, cleaner=FakeCleaner(error=CleanerError("timed out"))
    )

    assert outcome == "fallback_raw"
    assert [d.text for d in presenter.shown] == ["öh det här är en mening"]


def test_the_pipeline_never_reaches_the_keyboard_itself() -> None:
    """Pasting is the presenter's, and this is what says so from the outside."""
    presenter = FakePresenter()
    _, parts, _ = _run(presenter=presenter)

    assert parts["delivery"].pasted == []
    assert parts["delivery"].copied == []


def test_the_window_the_dictation_was_spoken_into_reaches_the_presenter() -> None:
    """It is the focus guard's only input, and the guard lives there now."""
    started_in = Window("uuid-a", "org.kde.kate", "Kate")
    presenter = FakePresenter()
    _run(presenter=presenter, target_window=started_in)

    assert presenter.shown[0].target_window == started_in


def test_nothing_is_shown_for_a_dictation_that_produced_no_text() -> None:
    """A failed transcription has no text to present — and says so.

    Nothing is *shown* and no log line is linked, because there is nothing to
    show and nothing to judge.  What the presenter is told instead is that the
    dictation ended, which is the state GitHub issue #33 added: a sign left
    saying *Transcribing* for a dictation that is never coming back is the one
    failure a drawn overlay cannot recover from.
    """
    presenter = FakePresenter()
    outcome, _, _ = _run(
        presenter=presenter, transcriber=FakeTranscriber(error=RuntimeError("boom"))
    )

    assert outcome == "transcription_error"
    assert presenter.shown == []
    assert presenter.stamps == []
    assert presenter.states == ["ended"]


# ----------------------------------------------------------------------
# The row this ticket adds to the table: a presenter that fails
# ----------------------------------------------------------------------


def test_a_presenter_that_raises_leaves_the_text_on_the_clipboard() -> None:
    """The box lives inside Tersio, so a crash while drawing must not cost a sentence.

    The outcome is the branch's clipboard name — the text really is on the
    clipboard — and the sentence the user is told is what carries the
    difference, because "you changed window" would be a lie here.
    """
    presenter = FakePresenter(error=RuntimeError("the box fell over"))
    outcome, parts, written = _run(presenter=presenter)

    assert outcome == "clipboard_cleaned"
    assert parts["delivery"].copied == ["Det här är en mening."]
    assert parts["delivery"].pasted == []
    assert parts["notifier"].said == [
        f"{pipeline.PRESENTER_FAILED}. {_replaced('cleaned')}"
    ]
    assert len(written) == 1
    assert written[0]["cleaned_text"] == "Det här är en mening."


def test_a_presenter_that_raises_under_the_raw_hotkey_degrades_the_same_way() -> None:
    presenter = FakePresenter(error=RuntimeError("the box fell over"))
    outcome, parts, _ = _run(pipeline.MODE_RAW, presenter=presenter)

    assert outcome == "clipboard_raw"
    assert parts["delivery"].copied == ["öh det här är en mening"]
    assert parts["notifier"].said == [f"{pipeline.PRESENTER_FAILED}. {_replaced('raw')}"]


def test_a_presenter_and_a_clipboard_that_both_fail_report_the_dictation_lost() -> None:
    """Two failures, one sentence — and it is the one that says the text is gone."""
    outcome, parts, _ = _run(
        presenter=FakePresenter(error=RuntimeError("the box fell over")),
        delivery=FakeDelivery(copy_error=DeliveryError("wl-copy failed")),
    )

    assert outcome == "undelivered"
    assert parts["notifier"].said == [pipeline.CLIPBOARD_UNREACHABLE]


def test_a_presenter_failure_is_still_one_line_in_the_log() -> None:
    """Every dictation writes exactly one entry, this row included."""
    _, _, written = _run(presenter=FakePresenter(error=RuntimeError("x")))

    assert len(written) == 1
    assert written[0]["outcome"] == "clipboard_cleaned"


# ----------------------------------------------------------------------
# The link a judgment will point at (GitHub issue #42)
# ----------------------------------------------------------------------


def test_the_presenter_is_told_which_log_line_the_dictation_became() -> None:
    """It cannot be told any earlier, and #42's judgment is a second line.

    The line records the outcome; the outcome is not known until the presenter
    has already been given the text.  So the stamp arrives after the text, and
    that ordering is why it is a call of its own rather than a field of the
    finished dictation.
    """
    presenter = FakePresenter()
    _run(presenter=presenter)

    assert presenter.stamps == [STAMP]


# ----------------------------------------------------------------------
# The audio kept beside the line (GitHub issue #32)
# ----------------------------------------------------------------------


def test_a_cleaned_dictation_keeps_its_audio_under_its_log_line() -> None:
    """The samples that were transcribed, named after the line they became.

    The stamp is the whole join between the two, so this asserts the writer was
    handed the same value the log line came back with rather than merely being
    called.
    """
    _, parts, _ = _run()
    kept = parts["keep_audio"].kept

    assert len(kept) == 1
    assert kept[0]["stamp"] == STAMP
    assert len(kept[0]["audio"]) == 16000


def test_a_raw_dictation_keeps_its_audio_too() -> None:
    """Raw mode's promise is that nothing leaves the machine, and this is on it.

    The file is on this machine, no network object is touched on the path that
    writes it, and a raw dictation that came back wrong is the one where what
    Whisper alone got wrong is all there is to hear.
    """
    _, parts, _ = _run(pipeline.MODE_RAW)

    assert [entry["stamp"] for entry in parts["keep_audio"].kept] == [STAMP]


def test_the_audio_is_kept_at_the_rate_it_was_recorded_at() -> None:
    """A WAV header holding the wrong rate plays back at the wrong pitch."""
    _, parts, _ = _run()

    assert parts["keep_audio"].kept[0]["sample_rate"] == parts["cfg"].sample_rate


def test_a_dictation_that_produced_no_text_still_keeps_its_audio() -> None:
    """The empty ones are the ones most worth listening to later.

    A dictation the log can say nothing about — no words, no language — is
    exactly the failure a person has to hear to explain.  So the audio is kept
    on every branch, not only the ones that reached the user.
    """
    _, parts, _ = _run(transcriber=FakeTranscriber(text="   "))

    assert [entry["stamp"] for entry in parts["keep_audio"].kept] == [STAMP]


def test_a_failed_transcription_still_keeps_its_audio() -> None:
    _, parts, _ = _run(transcriber=FakeTranscriber(error=RuntimeError("boom")))

    assert [entry["stamp"] for entry in parts["keep_audio"].kept] == [STAMP]


def test_a_dictation_with_no_log_line_keeps_no_audio() -> None:
    """Nothing to join it to, so nothing is kept — the writer decides that.

    The pipeline passes the ``None`` on rather than skipping the call, because
    which of the two is the right answer belongs to
    :mod:`tersio.audiostore`, and a skipped call would hide the case from it.
    """
    keep_audio = FakeAudioStore()

    def write_entry(**_entry: object) -> None:
        return None

    asyncio.run(
        pipeline.process(
            np.full(16000, 0.3, dtype=np.float32),
            pipeline.MODE_RAW,
            cfg=Config._defaults(),
            profile=default_profile(),
            transcriber=FakeTranscriber(),
            cleaner=None,
            presenter=FakePresenter(),
            delivery=FakeDelivery(),
            notifier=FakeNotifier(),
            write_entry=write_entry,
            keep_audio=keep_audio,
        )
    )

    assert [entry["stamp"] for entry in keep_audio.kept] == [None]


def test_the_audio_writer_can_reach_the_user_with_a_failure() -> None:
    """The newest row of the error-tolerance table needs a way to speak.

    Keeping the audio never raises — :mod:`tersio.audiostore` owns that promise
    and its own tests hold it — so what this module has to get right is the
    other half: handing over a way to say so once per run, the same way it does
    for the log writer.
    """
    _, parts, _ = _run()

    assert callable(parts["keep_audio"].kept[0]["notify"])


def test_the_audio_is_kept_after_the_line_that_names_it() -> None:
    """Ordering, asserted rather than assumed: the name comes from the line.

    Written as one shared list so that "the log line first" is a fact about the
    order the two happened in rather than about two objects agreeing.
    """
    order: list[str] = []

    def write_entry(**_entry: object) -> str:
        order.append("log")
        return STAMP

    def keep_audio(_audio, _stamp, **_rest):  # noqa: ANN001, ANN002, ANN202
        order.append("audio")
        return None

    asyncio.run(
        pipeline.process(
            np.full(16000, 0.3, dtype=np.float32),
            pipeline.MODE_RAW,
            cfg=Config._defaults(),
            profile=default_profile(),
            transcriber=FakeTranscriber(),
            cleaner=None,
            presenter=FakePresenter(),
            delivery=FakeDelivery(),
            notifier=FakeNotifier(),
            write_entry=write_entry,
            keep_audio=keep_audio,
        )
    )

    assert order == ["log", "audio"]


# ----------------------------------------------------------------------
# The ending a dictation that produced nothing gets (GitHub issue #33).
# Two of the three paths that take it are in this module; the third is the
# daemon's.  Until the overlay was drawn none of them cost anything, which
# is how the gap survived #38 — ``tersio/present.py`` has the argument.
# ----------------------------------------------------------------------


def test_an_empty_transcription_tells_the_presenter_the_dictation_ended() -> None:
    """Whisper heard nothing, so there is no text and no box — only a sign to
    take down."""
    presenter = FakePresenter()
    outcome, _, _ = _run(presenter=presenter, transcriber=FakeTranscriber(text="   "))

    assert outcome == "empty"
    assert presenter.shown == []
    assert presenter.states == ["ended"]


def test_a_dictation_that_reached_the_user_is_never_also_told_it_ended() -> None:
    """Exactly one of the two endings, never both.

    The count that keeps the sign honest
    (:class:`tersio.overlay.OverlayPresenter`) is built on that promise: told
    both, it would take the sign down for a dictation that is still being
    spoken.
    """
    for mode in (pipeline.MODE_CLEANED, pipeline.MODE_RAW):
        presenter = FakePresenter()
        _run(mode, presenter=presenter)
        assert presenter.shown != [], mode
        assert presenter.states == [], mode


def test_a_dictation_whose_delivery_failed_is_still_not_told_it_ended() -> None:
    """It reached :meth:`present`, so that is its ending.

    The pipeline catches the failure and puts the text on the clipboard, and
    the presenter has already released whatever it was showing.  A second
    ending here would be one more than the dictation is owed.
    """
    presenter = FakePresenter(error=RuntimeError("the box fell over"))
    outcome, parts, _ = _run(presenter=presenter)

    assert outcome == "clipboard_cleaned"
    assert parts["notifier"].said == [
        f"{pipeline.PRESENTER_FAILED}. {_replaced('cleaned')}"
    ]
    assert presenter.states == []


def test_the_ending_is_said_before_the_line_that_explains_it() -> None:
    """The sign is claiming Tersio is still working, so it is corrected first.

    Then the sentence arrives to say why.  The other order would put an
    explanation on screen next to a sign still insisting the dictation is in
    progress.
    """
    order: list[str] = []

    class OrderedPresenter(FakePresenter):
        async def ended(self) -> None:
            order.append("ended")
            await super().ended()

    class OrderedNotifier(FakeNotifier):
        async def say(self, message: str) -> None:
            order.append("said")
            await super().say(message)

    _run(
        presenter=OrderedPresenter(),
        notifier=OrderedNotifier(),
        transcriber=FakeTranscriber(error=RuntimeError("boom")),
    )

    assert order == ["ended", "said"]


def test_a_presenter_that_falls_over_at_the_ending_never_costs_the_dictation(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A sign is worth less than the record of what was said.

    The dictation still gets its sentence, its log line and its kept audio —
    which for a dictation that produced nothing is the only evidence there will
    ever be of what went wrong.  The breakage is in the log rather than
    swallowed (the tree's fail-loud rule).
    """
    class BrokenEnding(FakePresenter):
        async def ended(self) -> None:
            raise RuntimeError("the sign fell over")

    with caplog.at_level("ERROR", logger="tersio.pipeline"):
        outcome, parts, written = _run(
            presenter=BrokenEnding(),
            transcriber=FakeTranscriber(error=RuntimeError("boom")),
        )

    assert outcome == "transcription_error"
    assert parts["notifier"].said == [pipeline.OUTCOME_NOTICE["transcription_error"]]
    assert len(written) == 1
    assert len(parts["keep_audio"].kept) == 1
    assert "could not be told the dictation ended" in caplog.text


# ----------------------------------------------------------------------
# The box — GitHub issue #41.  A finished dictation appears in a box the
# user copies from, and nothing lands in a window on its own.  These are
# the ticket's eighth acceptance criterion: what the presenter was told to
# show, per outcome, at the seam where the outcome is decided.
#
# The real `tersio.box.BoxPresenter` is driven rather than a stand-in, for
# the reason the pasting tests above drive the real PastingPresenter: it is
# the presenter Tersio actually ships now, and "nothing the user notices
# changed" has to be checkable rather than claimable.
# ----------------------------------------------------------------------


class FakeDrawing:
    """The box's drawing: records what it was asked to put on screen.

    Not a presenter — it is what a presenter draws with — so it is deliberately
    outside the surface guard in ``tests/test_present.py``.
    """

    def __init__(
        self, show_error: Exception | None = None, appears: bool = True
    ) -> None:
        self._show_error = show_error
        #: What the confirmation answers — ``False`` is the producible failure:
        #: the draw failed later, on the GTK thread (GitHub issue #82).
        self._appears = appears
        #: One entry per box shown: the text, the line under it, and the
        #: caution about the text itself if there was one (GitHub issue #24).
        self.shown: list[tuple[str, str, str | None]] = []
        self.hides = 0

    def show(self, text: str, note: str, buttons, *, mark: str | None = None, layout=None):  # noqa: ANN001, ANN201
        self.shown.append((text, note, mark))
        if self._show_error is not None:
            raise self._show_error
        return lambda _timeout: self._appears

    def hide(self) -> None:
        self.hides += 1


def _run_boxed(mode: str = pipeline.MODE_CLEANED, *, drawing=None, **overrides):  # noqa: ANN001, ANN201
    """One dictation through the pipeline, into a real box over a fake drawing.

    The delivery is the same :class:`FakeDelivery` every other test here uses,
    so "nothing was pasted" and "nothing was copied" are readable afterwards.
    """
    delivery = overrides.pop("delivery", FakeDelivery())
    notifier = overrides.pop("notifier", FakeNotifier())
    drawing = FakeDrawing() if drawing is None else drawing
    presenter = box.BoxPresenter(
        delivery=delivery, notifier=notifier, box=drawing
    )
    outcome, parts, written = _run(
        mode,
        delivery=delivery,
        notifier=notifier,
        presenter=presenter,
        **overrides,
    )
    return outcome, parts, written, drawing


def test_a_cleaned_dictation_appears_in_the_box_and_is_logged_as_boxed() -> None:
    """The ticket's first criterion, at the seam that names the outcome."""
    outcome, parts, written, drawing = _run_boxed()

    assert outcome == "boxed_cleaned"
    assert [text for text, *_rest in drawing.shown] == ["Det här är en mening."]
    assert written[0]["outcome"] == "boxed_cleaned"
    assert parts["notifier"].said == [], "the box on screen is the feedback"


def test_a_raw_dictation_appears_in_the_box_too() -> None:
    outcome, _, written, drawing = _run_boxed(pipeline.MODE_RAW)

    assert outcome == "boxed_raw"
    assert [text for text, *_rest in drawing.shown] == ["öh det här är en mening"]
    assert written[0]["outcome"] == "boxed_raw"


def test_nothing_is_pasted_into_any_window_when_the_box_is_shown() -> None:
    """The point of the whole ticket, said from outside the presenter.

    The clipboard is untouched as well: the button is what writes it, and the
    button has not been pressed.
    """
    _, parts, _, _ = _run_boxed()

    assert parts["delivery"].pasted == []
    assert parts["delivery"].copied == []


def test_a_boxed_dictation_records_neither_window() -> None:
    """The log's rule about the two window fields, at the seam that writes it.

    ``tersio/emplog.py`` says ``target_window`` and ``delivered_window`` differ
    exactly when the focus guard fired.  A box is copied from rather than
    pasted into, so on this road neither field is ever filled — nothing reads a
    window before the microphone and nothing records one at the hand-over.
    That is what makes the rule readable at all: a line carrying no
    ``delivered_window`` is a dictation the guard was never asked about, not
    one where it fired (GitHub issue #85).
    """
    _, _, written, _ = _run_boxed()

    assert written[0]["target_window"] is None
    assert written[0]["delivered_window"] is None


def test_a_boxed_dictation_with_a_window_reading_still_records_no_delivery() -> None:
    """The half the test above cannot check — its helper defaults the reading.

    If the daemon ever reads a window on the box road again, ``target_window``
    fills — and ``delivered_window`` must still stay empty, because the box
    pastes nothing.  The wave-4 review found the plain assertion above vacuous
    for that regression (the helper's default is already ``None``), so this one
    hands a real reading in.
    """
    window = Window("uuid-a", "org.kde.kate", "notes.md — Kate")
    _, _, written, _ = _run_boxed(target_window=window)

    assert written[0]["target_window"] == "notes.md — Kate"
    assert written[0]["delivered_window"] is None


def test_the_box_is_told_the_language_and_the_confidence() -> None:
    """The ticket's second criterion, carried the whole way from the model."""
    _, _, _, drawing = _run_boxed(
        transcriber=_english(0.79), cleaner=LanguageAwareCleaner("this is a sentence")
    )

    assert drawing.shown == [("this is a sentence", "English · 79% sure", None)]


def test_a_failed_cleanup_puts_the_raw_text_in_the_box_and_says_so() -> None:
    """Criterion 8's own clause: which text won when the cleanup failed.

    The raw text — the same text the paste fallback has always delivered — and
    the outcome is the box's spelling of that fallback so a later reading can
    still count the cleanup failures apart from the successes.
    """
    outcome, parts, written, drawing = _run_boxed(
        cleaner=FakeCleaner(error=CleanerError("timed out"))
    )

    assert outcome == "boxed_fallback_raw"
    assert [text for text, *_rest in drawing.shown] == ["öh det här är en mening"]
    assert written[0]["fallback_reason"] == "timed out"
    assert parts["notifier"].said == [
        pipeline.OUTCOME_NOTICE["boxed_fallback_raw"]
    ]


def test_a_language_the_cleanup_cannot_clean_also_ends_up_in_the_box() -> None:
    """The other road into the fallback, and it takes the same one."""
    outcome, _, written, drawing = _run_boxed(
        transcriber=FakeTranscriber(text="guten tag alle", language="de", detected=True),
        cleaner=LanguageAwareCleaner(),
    )

    assert outcome == "boxed_fallback_raw"
    assert [text for text, *_rest in drawing.shown] == ["guten tag alle"]
    assert NO_PROMPT_REASON in written[0]["fallback_reason"]


def test_a_boxed_dictation_is_never_logged_as_a_clipboard_one() -> None:
    """The reason ``boxed`` exists on :class:`~tersio.present.Delivered`.

    ``clipboard_cleaned`` tells a later reading the text is one Ctrl+V away.
    For a boxed dictation it is on screen and nowhere else, and the difference
    is what the eval loop will count corrections against.
    """
    outcome, _, written, _ = _run_boxed()

    assert "clipboard" not in outcome
    assert "pasted" not in outcome
    assert written[0]["outcome"] == outcome


def test_the_box_outranks_the_paste_when_a_presenter_reports_both() -> None:
    """A fixed order at every site, pinned so a reordering has to be a decision.

    Nothing Tersio ships reports both; a presenter that did would otherwise be
    logged as a paste, which is the one of the two that claims a keystroke was
    sent into somebody's window.
    """
    outcome, _, _ = _run(
        presenter=FakePresenter(result=Delivered(pasted=True, boxed=True))
    )

    assert outcome == "boxed_cleaned"


def test_a_box_that_cannot_be_drawn_falls_back_to_the_clipboard_names() -> None:
    """The ticket's seventh criterion, at the seam.

    The text really is on the clipboard, so the outcome is the clipboard's
    name — and the sentence the user is told is the box's, because "the box
    could not be drawn" is not "you changed window".
    """
    outcome, parts, written, drawing = _run_boxed(
        drawing=FakeDrawing(show_error=RuntimeError("the compositor went away"))
    )

    assert outcome == "clipboard_cleaned"
    assert parts["delivery"].copied == ["Det här är en mening."]
    assert parts["delivery"].pasted == []
    assert parts["notifier"].said == [f"{box.BOX_FAILED}. {_replaced('cleaned')}"]
    assert written[0]["outcome"] == "clipboard_cleaned"


def test_a_box_that_never_appears_falls_back_to_the_clipboard_too() -> None:
    """The failure the real drawing produces, at the seam (GitHub issue #82).

    ``GtkBox.show`` queues and returns, so a draw that fails does it later, on
    the GTK thread — the raise the test above drives cannot happen there.
    What production sees is a confirmation answering False, and the dictation
    must take the same clipboard road with the same one line, never be logged
    as ``boxed_*`` with ``reached=true`` while the screen shows nothing.
    """
    outcome, parts, written, _ = _run_boxed(drawing=FakeDrawing(appears=False))

    assert outcome == "clipboard_cleaned"
    assert parts["delivery"].copied == ["Det här är en mening."]
    assert parts["notifier"].said == [f"{box.BOX_FAILED}. {_replaced('cleaned')}"]
    assert written[0]["outcome"] == "clipboard_cleaned"


def test_a_failed_cleanup_and_a_box_that_will_not_draw_make_one_statement() -> None:
    """Two things went wrong and the user is told where their text is, once."""
    outcome, parts, written, _ = _run_boxed(
        drawing=FakeDrawing(show_error=RuntimeError("no compositor")),
        cleaner=FakeCleaner(error=CleanerError("timed out")),
    )

    assert outcome == "clipboard_fallback_raw"
    assert parts["notifier"].said == [f"{box.BOX_FAILED}. {_replaced('raw')}"]
    assert written[0]["fallback_reason"] == "timed out"


def test_a_dictation_that_produced_nothing_leaves_the_box_alone() -> None:
    """A key pressed by accident must not throw away the last sentence."""
    outcome, _, _, drawing = _run_boxed(
        transcriber=FakeTranscriber(error=RuntimeError("boom"))
    )

    assert outcome == "transcription_error"
    assert drawing.shown == []
    assert drawing.hides == 0


def test_the_box_still_gets_told_which_log_line_the_dictation_became() -> None:
    """The link GitHub issue #42 needs is laid here and read there.

    Nothing in this ticket judges anything; what is pinned is that the
    ordering survives — the box appears, then learns which line it belongs to.
    """
    class RecordingBox(box.BoxPresenter):
        def __init__(self, **kwargs) -> None:  # noqa: ANN003
            super().__init__(**kwargs)
            self.stamps: list[str | None] = []

        async def recorded(self, stamp: str | None) -> None:
            self.stamps.append(stamp)
            await super().recorded(stamp)

    presenter = RecordingBox(
        delivery=FakeDelivery(), notifier=FakeNotifier(), box=FakeDrawing()
    )
    _run(presenter=presenter)

    assert presenter.stamps == [STAMP]


# ---------------------------------------------------------------------------
# The clipboard the user had already copied into (GitHub issue #84)
# ---------------------------------------------------------------------------
#
# Every fallback road writes the clipboard, and since the box arrived that
# clipboard routinely holds a sentence the user copied out of an earlier box
# and has not pasted yet.  The write still happens — it is the last place the
# text can go — so what is driven here is the warning that goes with it.  The
# decision and its reason are written beside ``tersio.present.to_clipboard``.


def test_every_clipboard_outcome_names_the_kind_of_text_it_leaves_there() -> None:
    """A clipboard outcome with no kind is a warning that cannot name the text.

    Read off :data:`pipeline.OUTCOMES` rather than listed here, so that a new
    clipboard-only outcome fails this test instead of quietly falling through
    to :data:`pipeline.UNKNOWN_TEXT_KIND`.
    """
    clipboard_outcomes = {o for o in pipeline.OUTCOMES if o.startswith("clipboard_")}

    assert set(pipeline.CLIPBOARD_TEXT_KIND) == clipboard_outcomes
    assert set(pipeline.CLIPBOARD_TEXT_KIND.values()) == {"cleaned", "raw"}


def test_a_window_change_warns_that_the_clipboard_was_replaced() -> None:
    """The focus guard's road, which is the oldest of the four."""
    started_in = Window("uuid-a", "org.kde.kate", "Kate")
    _, parts, _ = _run(
        focus=FakeFocus(Window("uuid-b", "firefox", "Inbox")),
        target_window=started_in,
    )

    assert parts["notifier"].said == [
        f"{pipeline.OUTCOME_NOTICE['clipboard_cleaned']}. {_replaced('cleaned')}"
    ]


def test_a_box_that_could_not_be_drawn_warns_about_the_clipboard_too() -> None:
    """The road GitHub issue #84 was filed about, driven through a real box."""
    _, parts, _, _ = _run_boxed(
        drawing=FakeDrawing(show_error=RuntimeError("the compositor went away"))
    )

    assert parts["notifier"].said == [f"{box.BOX_FAILED}. {_replaced('cleaned')}"]


def test_a_presenter_that_fell_over_warns_about_the_clipboard_too() -> None:
    """The pipeline's own fallback, the one road it writes the clipboard from."""
    _, parts, _ = _run(presenter=FakePresenter(error=RuntimeError("boom")))

    assert parts["notifier"].said == [
        f"{pipeline.PRESENTER_FAILED}. {_replaced('cleaned')}"
    ]


def test_a_stranded_dictation_warns_about_the_clipboard_too() -> None:
    """The stranded road, driven at this seam with the daemon's own presenter.

    A dictation whose key never reported a release is never pasted — the
    modifier may still be under a finger — so it goes to the clipboard by the
    same road as the rest, and destroys a fresh copy exactly as they do.
    """
    from tersio.daemon import RESCUED_ON_CLIPBOARD, _ClipboardOnlyPresenter

    delivery = FakeDelivery()
    presenter = _ClipboardOnlyPresenter(FakePresenter(), delivery)
    outcome, parts, _ = _run(delivery=delivery, presenter=presenter)

    assert outcome == "clipboard_cleaned"
    assert parts["notifier"].said == [
        f"{RESCUED_ON_CLIPBOARD}. {_replaced('cleaned')}"
    ]


def test_the_warning_names_the_raw_text_when_the_raw_text_is_what_landed() -> None:
    """The kind is what was written, not what the hotkey asked for.

    A cleaned dictation whose cleanup failed ends with the raw transcription on
    the clipboard.  Calling that "the cleaned text" would be a sentence the log
    line beside it contradicts.
    """
    started_in = Window("uuid-a", "org.kde.kate", "Kate")
    outcome, parts, _ = _run(
        cleaner=FakeCleaner(error=CleanerError("timed out")),
        focus=FakeFocus(Window("uuid-b", "firefox", "Inbox")),
        target_window=started_in,
    )

    assert outcome == "clipboard_fallback_raw"
    assert parts["notifier"].said == [
        f"{pipeline.OUTCOME_NOTICE['clipboard_fallback_raw']}. {_replaced('raw')}"
    ]


def test_a_raw_dictation_on_the_clipboard_is_named_raw() -> None:
    started_in = Window("uuid-a", "org.kde.kate", "Kate")
    outcome, parts, _ = _run(
        pipeline.MODE_RAW,
        focus=FakeFocus(Window("uuid-b", "firefox", "Inbox")),
        target_window=started_in,
    )

    assert outcome == "clipboard_raw"
    assert parts["notifier"].said[0].endswith(_replaced("raw"))


def test_the_warning_is_part_of_the_one_statement_not_a_second_card() -> None:
    """Two cards is what Dikta did, and the second erased the first.

    The rule is this module's ("One dictation, one statement"), and the
    warning is deliberately inside it rather than beside it.
    """
    started_in = Window("uuid-a", "org.kde.kate", "Kate")
    _, parts, _ = _run(
        cleaner=FakeCleaner(error=CleanerError("timed out")),
        focus=FakeFocus(Window("uuid-b", "firefox", "Inbox")),
        target_window=started_in,
    )

    assert len(parts["notifier"].said) == 1


def test_a_dictation_that_reached_the_box_is_not_warned_about() -> None:
    """Nothing was written, so nothing was replaced — and nothing is said."""
    outcome, parts, _, _ = _run_boxed()

    assert outcome == "boxed_cleaned"
    assert parts["delivery"].copied == []
    assert parts["notifier"].said == []


def test_a_pasted_dictation_is_not_warned_about() -> None:
    """The road the user turned on, and the one this warning is not for.

    Pasting writes the clipboard as well, but the user asked for that with
    ``paste_into_focused_window`` and the keystroke follows immediately.
    """
    window = Window("uuid-a", "org.kde.kate", "Kate")
    outcome, parts, _ = _run(focus=FakeFocus(window), target_window=window)

    assert outcome == "pasted_cleaned"
    assert parts["notifier"].said == []


def test_a_failed_keystroke_is_not_told_the_clipboard_was_replaced() -> None:
    """Still the pasting road: chosen, tried, and only the keystroke missing."""
    outcome, parts, _ = _run(
        delivery=FakeDelivery(deliver_error=DeliveryError("no keystroke", text_saved=True))
    )

    assert outcome == "pasted_cleaned"
    assert parts["notifier"].said == [pipeline.PASTE_FAILED]


def test_a_clipboard_that_refused_the_text_is_not_told_it_was_replaced() -> None:
    """Nothing was written, so the user's own copy is still there.

    Claiming otherwise would send them looking for a sentence that never left
    Tersio, on top of losing the dictation.
    """
    started_in = Window("uuid-a", "org.kde.kate", "Kate")
    outcome, parts, _ = _run(
        delivery=FakeDelivery(copy_error=DeliveryError("wl-copy failed")),
        focus=FakeFocus(Window("uuid-b", "firefox", "Inbox")),
        target_window=started_in,
    )

    assert outcome == "undelivered"
    assert parts["notifier"].said == [pipeline.CLIPBOARD_UNREACHABLE]


def test_a_clipboard_road_with_no_kind_still_warns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unknown means warn — never guard on a missing fact.

    A table gap is Tersio's mistake, not the user's, and the clipboard was
    replaced whether or not Tersio can name what with.  It is logged loudly and
    the warning is still said, without claiming a kind it does not know.
    """
    kinds = dict(pipeline.CLIPBOARD_TEXT_KIND)
    del kinds["clipboard_cleaned"]
    monkeypatch.setattr(pipeline, "CLIPBOARD_TEXT_KIND", kinds)
    started_in = Window("uuid-a", "org.kde.kate", "Kate")
    _, parts, _ = _run(
        focus=FakeFocus(Window("uuid-b", "firefox", "Inbox")),
        target_window=started_in,
    )

    assert parts["notifier"].said == [
        f"{pipeline.OUTCOME_NOTICE['clipboard_cleaned']}. "
        f"{_replaced(pipeline.UNKNOWN_TEXT_KIND)}"
    ]


def test_a_road_whose_sentence_ends_in_a_full_stop_is_not_given_a_second_one() -> None:
    """The separator is chosen from the sentence, so two never run together."""
    joined = pipeline._warn_if_the_clipboard_was_replaced(
        "clipboard_raw",
        Delivered(pasted=False, reached=True),
        "The box would not draw.",
    )

    assert joined == f"The box would not draw. {_replaced('raw')}"


# ---------------------------------------------------------------------------
# The number-and-time guard — GitHub issue #24
#
# The cleanup is told not to change numbers and changes them anyway: *halv
# trea* came back as *halv tio*, a fluent sentence with a wrong hour in it.
# The comparison itself is driven in ``tests/test_quantities.py``; what is
# checked here is the seam — that a dictation whose numbers moved is marked,
# logged and delivered exactly as it would have been.
# ---------------------------------------------------------------------------

#: The founding pair, as Whisper heard it and as the cleanup returned it.
FOUNDING_RAW = "vi ses halv trea på fredag"
FOUNDING_CLEANED = "Vi ses halv tio på fredag."


def _founding(**overrides):  # noqa: ANN003, ANN201
    """One dictation whose cleanup moved the hour, through a fake presenter."""
    return _run(
        transcriber=FakeTranscriber(FOUNDING_RAW),
        cleaner=FakeCleaner(FOUNDING_CLEANED),
        presenter=FakePresenter(),
        **overrides,
    )


def test_the_founding_pair_is_marked_on_the_way_to_the_user() -> None:
    """The ticket's first criterion, at the seam."""
    _, parts, _ = _founding()

    assert parts["presenter"].shown[0].numbers_changed is True


def test_the_founding_pair_is_recorded_as_the_guard_firing() -> None:
    """The eval loop counts these, so the line has to say it fired."""
    _, _, written = _founding()

    assert written[0]["numbers_changed"] is True


def test_a_marked_dictation_is_delivered_exactly_as_an_unmarked_one() -> None:
    """It marks, it never refuses — Nicklas's decision, 2026-08-23.

    Same outcome, same text, same road.  This test used to pin "no statement
    at all" on the pasted road too; Nicklas reversed that half on 2026-08-27
    (GitHub issue #93): a wrong number pasted straight into a document with
    nobody rereading it is the exact silent corruption #24 was filed about,
    so a marked *pasted* dictation now makes exactly one statement — the
    caution — while everything about the delivery itself stays identical.
    """
    outcome, parts, written = _founding()

    assert outcome == "pasted_cleaned"
    assert parts["presenter"].shown[0].text == FOUNDING_CLEANED
    assert written[0]["cleaned_text"] == FOUNDING_CLEANED
    assert parts["notifier"].said == [pipeline.NUMBERS_CHANGED_NOTICE]


def test_an_unmarked_pasted_dictation_still_says_nothing_at_all() -> None:
    """#93 broke the silence only for moved numbers — success stays quiet."""
    _, parts, _ = _run(
        transcriber=FakeTranscriber("vi ses klockan tre"),
        cleaner=FakeCleaner("Vi ses klockan tre."),
        presenter=FakePresenter(),
    )

    assert parts["notifier"].said == []


def test_numbers_that_held_are_recorded_as_the_guard_finding_nothing() -> None:
    """The ticket's second criterion: identical numbers produce no mark."""
    _, parts, written = _run(
        transcriber=FakeTranscriber("vi ses klockan tre"),
        cleaner=FakeCleaner("Vi ses klockan tre."),
        presenter=FakePresenter(),
    )

    assert parts["presenter"].shown[0].numbers_changed is False
    assert written[0]["numbers_changed"] is False


def test_a_dictation_with_no_numbers_at_all_produces_no_mark() -> None:
    _, parts, written = _run(presenter=FakePresenter())

    assert parts["presenter"].shown[0].numbers_changed is False
    assert written[0]["numbers_changed"] is False


def test_raw_mode_compares_nothing_and_the_line_says_so() -> None:
    """Nothing cleaned it, so there is no second text to compare against.

    ``None`` rather than ``False``: *never ran* and *ran and found nothing* are
    different facts, and a reading counting how often the guard fires has to
    know how often it looked.
    """
    _, parts, written = _run(
        pipeline.MODE_RAW,
        transcriber=FakeTranscriber(FOUNDING_RAW),
        presenter=FakePresenter(),
    )

    assert parts["presenter"].shown[0].numbers_changed is False
    assert written[0]["numbers_changed"] is None


def test_a_cleanup_that_failed_compares_nothing_either() -> None:
    """The raw text is delivered unchanged, so nothing changed its numbers."""
    _, parts, written = _run(
        transcriber=FakeTranscriber(FOUNDING_RAW),
        cleaner=FakeCleaner(error=CleanerError("the provider is unreachable")),
        presenter=FakePresenter(),
    )

    assert parts["presenter"].shown[0].numbers_changed is False
    assert written[0]["numbers_changed"] is None


def test_a_dictation_that_produced_nothing_records_no_comparison() -> None:
    _, _, written = _run(
        transcriber=FakeTranscriber(""), presenter=FakePresenter()
    )

    assert written[0]["outcome"] == "empty"
    assert written[0]["numbers_changed"] is None


def test_the_founding_pair_reaches_the_box_marked() -> None:
    """The ticket's third criterion, end to end over the real box presenter."""
    outcome, _, written, drawing = _run_boxed(
        transcriber=FakeTranscriber(FOUNDING_RAW),
        cleaner=FakeCleaner(FOUNDING_CLEANED),
    )

    assert drawing.shown == [
        (FOUNDING_CLEANED, "Swedish", box.NUMBERS_CHANGED)
    ]
    assert outcome == "boxed_cleaned"
    assert written[0]["numbers_changed"] is True


def test_an_unmarked_dictation_reaches_the_box_with_no_mark() -> None:
    outcome, _, _, drawing = _run_boxed()

    assert drawing.shown[0][2] is None
    assert outcome == "boxed_cleaned"


def test_the_guard_never_asks_the_cleanup_anything() -> None:
    """Mechanical, not a prompt instruction — which is the point of the ticket.

    The corpus work already found prompt instructions unreliable here, so the
    check cannot be another sentence in the prompt.  The cleanup is called
    exactly once, with exactly the raw text, and nothing else is sent.
    """
    _, parts, _ = _founding()

    assert parts["cleaner"].calls == [
        (FOUNDING_RAW, parts["profile"].name, "sv")
    ]


def test_a_marked_dictation_on_a_fallback_road_carries_the_caution() -> None:
    """No box means no amber mark, so the road's own statement says it.

    Found by the wave review of c021483..HEAD: the mark was computed and
    logged, and then shown nowhere on the clipboard roads.  One statement,
    per the standing rule — the caution rides on the sentence the road
    already says.
    """
    _, parts, written = _run(
        transcriber=FakeTranscriber(FOUNDING_RAW),
        cleaner=FakeCleaner(FOUNDING_CLEANED),
        presenter=FakePresenter(error=RuntimeError("boom")),
    )

    assert parts["notifier"].said == [
        f"{pipeline.PRESENTER_FAILED}. {_replaced('cleaned')} "
        f"{pipeline.NUMBERS_CHANGED_NOTICE}"
    ]
    assert written[0]["numbers_changed"] is True


def test_a_marked_dictation_in_the_box_needs_no_card_beside_the_mark() -> None:
    """The box carries the caution itself, so the notifier stays quiet."""
    _, parts, _, drawing = _run_boxed(
        transcriber=FakeTranscriber(FOUNDING_RAW),
        cleaner=FakeCleaner(FOUNDING_CLEANED),
    )

    assert drawing.shown[0][2] == box.NUMBERS_CHANGED
    assert parts["notifier"].said == []


# ---------------------------------------------------------------------------
# The language rule, carried and never re-decided — GitHub issue #101
# ---------------------------------------------------------------------------
#
# Which languages may reach the user is ``tersio/route.py``'s decision, and by
# the time a dictation arrives here it has already been made.  What this module
# owes it is two things: the refused guess on the log line, and the mark on the
# box.  Neither changes where the text goes.


def _substituted_transcriber() -> FakeTranscriber:
    """A dictation heard as German at 0.80 and delivered as Swedish at 0.15.

    The ticket's own numbers.  The delivered confidence is Swedish's **real**
    score, which is what ``tersio/route.py`` promises and what everything below
    reads.
    """
    return FakeTranscriber(
        text="god morgon",
        language="sv",
        confidence=0.15,
        detected=True,
        substituted=Substitution(language="de", confidence=0.80),
    )


def test_the_log_records_the_guess_that_was_refused() -> None:
    """A substituted dictation must be findable later."""
    _outcome, _parts, written = _run(transcriber=_substituted_transcriber())

    assert written[0]["substituted_from"] == "de"
    assert written[0]["substituted_from_confidence"] == 0.80


def test_the_logged_confidence_is_the_delivered_languages_own() -> None:
    """Never a rescaled one — the promise is ``tersio/route.py``'s and this
    module must not tidy it on the way past."""
    _outcome, _parts, written = _run(transcriber=_substituted_transcriber())

    assert written[0]["language"] == "sv"
    assert written[0]["confidence"] == 0.15


def test_an_ordinary_dictation_records_no_substitution() -> None:
    _outcome, _parts, written = _run()

    assert written[0]["substituted_from"] is None
    assert written[0]["substituted_from_confidence"] is None


def test_every_line_records_the_languages_that_were_allowed() -> None:
    """The denominator.  A ``null`` ``substituted_from`` covers two facts —
    nothing was configured, and the language was allowed — and a reading
    counting how often the rule fires has to know which.  It is the lesson
    ``numbers_changed`` learned one field up.
    """
    cfg = Config._defaults()
    cfg.allowed_languages = ["sv", "en"]

    _outcome, _parts, written = _run(cfg=cfg)

    assert written[0]["allowed_languages"] == ["sv", "en"]


def test_a_run_with_no_configured_languages_records_an_empty_list() -> None:
    _outcome, _parts, written = _run()

    assert written[0]["allowed_languages"] == []


def test_a_transcription_that_failed_records_no_substitution() -> None:
    """Nothing was heard, so nothing was substituted — and the entry says
    "never asked" rather than guessing."""
    _outcome, _parts, written = _run(
        transcriber=FakeTranscriber(error=RuntimeError("model exploded"))
    )

    assert written[0]["outcome"] == "transcription_error"
    assert written[0]["substituted_from"] is None


def test_the_box_is_told_the_language_was_substituted() -> None:
    """The mark's whole road, from the transcription to the drawing."""
    _outcome, _parts, _written, drawing = _run_boxed(
        transcriber=_substituted_transcriber()
    )

    _text, note, mark = drawing.shown[-1]
    assert mark is not None
    assert "Heard as another language (de) first" in mark
    assert note == "Swedish · 15% sure", "the number is not rescaled on the way"


def test_a_substituted_dictation_is_delivered_by_the_road_it_would_have_taken() -> None:
    """It marks, it never refuses — the same shape as the number-and-time
    guard, and for the same reason."""
    outcome, _parts, written, _drawing = _run_boxed(
        transcriber=_substituted_transcriber()
    )

    assert outcome == "boxed_cleaned"
    assert written[0]["outcome"] == "boxed_cleaned"


def test_a_substituted_raw_dictation_is_marked_too() -> None:
    """Raw mode never cleans anything, but the language rule is not about the
    cleanup — it decided which words these are."""
    _outcome, _parts, _written, drawing = _run_boxed(
        pipeline.MODE_RAW, transcriber=_substituted_transcriber()
    )

    assert "Heard as another language (de) first" in drawing.shown[-1][2]


def test_an_ordinary_boxed_dictation_carries_no_mark() -> None:
    _outcome, _parts, _written, drawing = _run_boxed()

    assert drawing.shown[-1][2] is None


def test_the_cleanup_is_still_told_the_delivered_language() -> None:
    """A substituted Swedish dictation is cleaned by the Swedish prompt, because
    Swedish is what it is.  The cleanup's own language rule is untouched by any
    of this (GitHub issue #40)."""
    cleaner = FakeCleaner()

    _run(transcriber=_substituted_transcriber(), cleaner=cleaner)

    assert [language for _text, _profile, language in cleaner.calls] == ["sv"]
