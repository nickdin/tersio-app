"""Everything the user sees, behind one collaborator.

A dictation shows the user three things: that Tersio is *listening*, that it is
*transcribing*, and then the finished text itself.  Today the first two are
nothing at all and the third is a paste into the focused window.  Milestone 1
replaces all three with an overlay and a box (GitHub issues #33 and #41), and
this module exists so that replacement happens in one place rather than in the
middle of :mod:`tersio.pipeline` and :mod:`tersio.daemon`.

**Nothing here changes what Tersio does.**  :class:`PastingPresenter` is the
only implementation, and it pastes exactly as the pipeline used to — focus
guard, clipboard fallback, outcome names and all.  This is the "make the change
easy" half of GitHub issue #38; the easy change comes after it.

The surface, in what the user sees
----------------------------------
Stated in what appears on screen rather than in widgets, because the widgets do
not exist yet and the two callers must not learn about them when they do::

    listening()     the microphone is open and audio is arriving
    transcribing()  the speech is over and the models are working
    cleaning()      the text is with the cleanup (a cleaned dictation only)
    translating()   the text is with the cleanup (a translated dictation only)
    present(...)    here is the finished dictation
    ended()         this dictation is over and produced nothing
    recorded(...)   the line that dictation was written to the log as

Why there is a state for a dictation that produced nothing
---------------------------------------------------------
:meth:`Presenter.ended` was added on 2026-08-24 for GitHub issue #33, and it
exists because of what the overlay turns a missing state into.  Until then a
dictation had two endings the presenter could hear — the finished text, and the
log line beside it — and a third that it could not: the dictation that stops
without producing anything.  Three paths take it.  Two are in
:mod:`tersio.pipeline`, a transcription that failed and a transcription that
came back empty; one is in :mod:`tersio.daemon`, a recording the microphone
would not close.

With nothing on screen that cost nothing, which is why it survived #38.  The
moment a sign is drawn it becomes the worst failure this program has: dictating
into a muted microphone leaves *transcribing* on screen for ever, with no
dictation coming and nothing the user can do to dismiss it.  Found by the
independent review of #38 and closed here, before the sign was drawn rather
than after.

**Every dictation that was told :meth:`~Presenter.listening` is told exactly one
of :meth:`~Presenter.present` or :meth:`~Presenter.ended` afterwards.**  That
pairing is what lets :class:`tersio.overlay.OverlayPresenter` count how many
dictations are in flight, and counting is what stops one dictation's ending
taking down the sign belonging to the next one.

A **judgment** travels the other way — the user saying the text was right,
correcting it, or thumbing it down.  Nothing calls for one yet and its shape is
GitHub issue #42's to fix, so it is deliberately absent here rather than guessed
at.

Why the log timestamp arrives separately
----------------------------------------
:func:`tersio.pipeline.process` cannot hand the timestamp over with the text.
The log line records the *outcome*, the outcome is what became of the text, and
what became of the text is not known until the presenter has been given it — so
the line cannot be written until after :meth:`Presenter.present` has returned.
:meth:`Presenter.recorded` is that ordering made explicit: the box appears
first, and a moment later it learns which line it belongs to.  Issue #42 needs
that link, because a judgment is a second line pointing at the first.

Failure
-------
**Never at the cost of a dictation.**  The overlay and the box will live inside
Tersio rather than in a second program, so a crash while drawing must not take
the user's sentence with it.  Two rules follow, and both are held by the
callers rather than by any presenter:

* :meth:`~Presenter.listening`, :meth:`~Presenter.transcribing`,
  :meth:`~Presenter.cleaning`, :meth:`~Presenter.translating` and
  :meth:`~Presenter.ended` raising costs a sign on screen and nothing else —
  :mod:`tersio.daemon` catches it for the first two, :mod:`tersio.pipeline` for
  the last three.
* :meth:`~Presenter.present` raising costs the paste but not the text —
  :mod:`tersio.pipeline` puts the text on the clipboard and says so.  That is
  the row GitHub issue #38 adds to the error-tolerance table.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, NamedTuple, Protocol

from tersio.desktop import DeliveryError
from tersio.exception_text import exception_text
from tersio.verdict import Marker

if TYPE_CHECKING:
    from tersio.desktop import Delivery
    from tersio.desktop import Window

logger = logging.getLogger(__name__)

#: What a *failed* delivery says instead of the outcome's own line.  Both are
#: about the user's text rather than about Tersio, and they say different things
#: because they are different: the first means the dictation is gone, the second
#: means it is one keystroke away.
#:
#: They live here rather than beside :data:`tersio.pipeline.OUTCOME_NOTICE`
#: because this module is the one that discovers which of them happened.
#: :mod:`tersio.pipeline` re-exports both, so ``pipeline.PASTE_FAILED`` still
#: names this string.
CLIPBOARD_UNREACHABLE = "The clipboard refused the text — this dictation is lost"
PASTE_FAILED = "The keystroke failed — your text is on the clipboard, press Ctrl+V"

#: What the user is told when the presenter itself fell over.  The text is
#: safe — it is on the clipboard — and the sentence says so first, because that
#: is the part the user is standing there waiting for.  Tersio's own breakage
#: is the second half of the line, and it is said out loud rather than swallowed
#: (the tree's fail-loud rule).
PRESENTER_FAILED = "Tersio could not show the text — it is on the clipboard, press Ctrl+V"

#: The warning every fallback clipboard write earns, added to the end of
#: whatever that road was already going to say.  ``{kind}`` is what landed —
#: *cleaned* or *raw* — because "your clipboard changed" and "it changed into
#: the raw transcription" are different pieces of news and only the second
#: tells the user whether to press Ctrl+V or go and copy again.
#:
#: It is one sentence appended rather than a second card, because
#: :mod:`tersio.pipeline` allows a dictation exactly one statement and the
#: desktop replaces a card with the next one anyway ("One dictation, one
#: statement"; :mod:`tersio.notify`).  Where it is joined on is
#: :func:`tersio.pipeline.process`'s ``finish``, which is the only place that
#: knows both which road was taken and which kind of text took it.
CLIPBOARD_REPLACED = "Your previous copy is gone — this is the {kind} text."

#: The number-and-time guard's caution, for every road that has no box to
#: carry the amber mark (GitHub issue #24; the mark itself is
#: :data:`tersio.box.NUMBERS_CHANGED`).  Without this, a marked dictation
#: taking a clipboard fallback or the pasting road reached the user with no
#: warning at all — the mark was computed and then shown nowhere (wave review
#: of c021483..HEAD; the pasting road by Nicklas's decision on GitHub issue
#: #93, both 2026-08-27).  Where it joins the road's statement is
#: :func:`tersio.pipeline._caution_if_the_numbers_moved`.
NUMBERS_CHANGED_NOTICE = "Check the numbers — a number or time is not what was heard."

#: The one-off note on a paste that went ahead with no reading of which window
#: had focus (GitHub issue #247): the guard is off, or it could not read the
#: window for this delivery, or no window had focus.  **Unknown is not changed**
#: — the paste is not withheld — but the user is told, because the text may have
#: landed in a window they had left.  Joined to the road's own statement by
#: :func:`tersio.pipeline._note_if_pasted_unchecked`.
PASTED_UNCHECKED_NOTICE = "Pasted without checking the window."

#: What the start-up card and the tray say while pasting is on and the wrong-window
#: check could not start (GitHub issue #247).  One sentence for both, so the card
#: and the line a day later cannot disagree.  Written without "focus guard", the
#: developer's word for it; the setting is named because turning it off is the
#: way back to the box.
UNGUARDED_PASTE_WORDS = (
    "Tersio pastes your text into the window that has focus, and it could not "
    "check that you are still in the window you spoke into. Text can land in "
    "the wrong window. Set paste_into_focused_window to false to get the box "
    "back."
)


class FinishedDictation(NamedTuple):
    """One dictation, ready for the user, described in what they will see.

    *text* is the one text the mode asked for — cleaned under the cleaned
    hotkey, raw under the raw one, and the raw text again whenever the cleanup
    did not produce anything usable.  There is deliberately never a second text
    here: the log keeps both, and asking the user to compare two sentences
    mid-dictation is what GitHub issue #41 rejected.

    *language* and *confidence* are what Whisper reported.  They are carried
    because a destroyed sentence and a mislabelled language look identical
    without them — issue #41 puts both on screen for exactly that reason — and
    ``None`` in either means the model said nothing, never that the answer was
    English or that the guess was poor.

    *target_window* is the window the dictation was spoken into, or ``None``
    when that was never known.  It is here for one reader only,
    :class:`PastingPresenter`'s focus guard; a presenter that shows a box has
    no use for it — and since GitHub issue #85 a run that shows boxes does not
    read a window at all, so this is ``None`` on every dictation of it.

    *numbers_changed* is the number-and-time guard's finding: the cleanup
    returned a number, time or amount that is not the one Whisper heard
    (:mod:`tersio.quantities`, GitHub issue #24).  ``False`` covers both *they
    held* and *nobody compared them* — raw mode compares nothing, and neither
    does a dictation whose cleanup never ran.  Collapsing those two is
    deliberate and is the safe direction: this field only ever adds a caution
    to the screen, so *no comparison* has to read as *nothing to say* rather
    than as a warning nobody has evidence for (``CLAUDE.md`` § Traps: never
    guard on a missing fact).  The log keeps the three states apart, because a
    reading counting how often the guard fires has to know how often it ran
    (``tersio/emplog.py``).

    **It never changes where the text goes.**  It marks, it never refuses —
    Nicklas's decision, 2026-08-23: in the founding case the raw text was
    already broken, so refusing would have delivered nonsense instead of a
    wrong hour.

    *substituted_from* is the language this dictation was **first** heard as,
    when that was one the user does not allow and it was heard again as one they
    do (:mod:`tersio.route`, GitHub issue #101).  ``None`` on every ordinary
    dictation, which is nearly all of them.

    It is here for the same reason *language* is: without it a substituted
    dictation is indistinguishable from an ordinary one, and the number beside
    it — *language*'s **own** score, deliberately not rescaled — would read as a
    poor detection rather than as a guess that was replaced.  It marks and
    changes nothing else, exactly as *numbers_changed* does.

    *too_quiet* is the pipeline's own verdict that the recording peaked under
    :data:`tersio.pipeline.QUIET_PEAK` (GitHub issue #135).  The box says so
    and changes nothing else, exactly as *numbers_changed* does; ``False`` also
    covers a recording whose level was never measured.

    *microphone_lost_after_s* is the seconds the recorder kept when the
    microphone disappeared mid-dictation (GitHub issue #245); ``None`` — the
    device stayed — reaches the screen as *no mark*.

    *mode* is the hotkey's mode as :mod:`tersio.pipeline` names it --
    ``cleaned``, ``raw`` or, since GitHub issue #298, ``translated`` -- so a
    presenter is told the mode without any method of :class:`Presenter`
    changing.  *target_language* is the narrower fact the box actually shows:
    the language *text* is a translation into (``"en"``), or ``None`` for
    every dictation whose text is not one.  It is set only when a translation
    was delivered, so a translated-mode dictation that fell back to the raw
    Swedish, and English cleaned on the translate key, both carry ``None`` and
    the box does not claim a translation that did not happen.
    """

    text: str
    mode: str
    language: str | None = None
    confidence: float | None = None
    target_window: "Window | None" = None
    numbers_changed: bool = False
    substituted_from: str | None = None
    too_quiet: bool = False
    microphone_lost_after_s: float | None = None
    target_language: str | None = None


class Delivered(NamedTuple):
    """What became of the text: which road was taken, and whether it arrived.

    There are **three roads**, and two flags name them because each answers a
    separate question the log has to keep apart.  *boxed* outranks *pasted*:
    a box does not paste, and :mod:`tersio.pipeline` asks about it first.

    *pasted* classifies the road **chosen** — Ctrl+V, or clipboard-only because
    the focus guard saw a different window.  A delivery that then failed does
    not change it: "we tried to paste and could not" is a different fact from
    "we deliberately did not paste".

    *boxed* is the road GitHub issue #41 added and the one Tersio takes by
    default: the text is on screen in a box the user copies from, so it is
    neither pasted nor on the clipboard.  Saying so is what stops a boxed
    dictation being logged as ``clipboard_cleaned`` — a name that claims the
    text is one Ctrl+V away when it is not.

    *reached* is whether the text ended up anywhere the user can get at it, and
    it is a **separate question from the road**.  Keeping the two apart is the
    point: without it, a clipboard that refused the text was logged as
    ``pasted_cleaned`` — the log recording a dictation as delivered when the
    user never saw a character of it.  Dikta learned this on its own log, which
    is the only place "how often does delivery actually work" can be answered
    from.

    *failure* replaces the outcome's ordinary statement when what happened is
    not what the outcome's line describes; ``None`` means there is nothing to
    say beyond the outcome itself.

    *window* is the window that had focus when the text was handed over, or
    ``None`` when nobody looked — which is every road but pasting, the box
    included, and is therefore the ordinary case (GitHub issue #85).  It
    becomes the log's ``delivered_window``.  On a pasted dictation it differs
    from that dictation's ``target_window`` exactly when the focus guard fired;
    on every other road ``delivered_window`` is empty while ``target_window``
    holds the window read at the press, and ``tersio/emplog.py`` says what a
    reading of the log may conclude from each.

    *unchecked* is set on a paste that **went through** with no focus reading
    to compare (GitHub issue #247): the guard is off or could not read, or no
    window had focus.  :mod:`tersio.pipeline` adds
    :data:`PASTED_UNCHECKED_NOTICE` to the one statement the dictation makes.
    A paste that failed, and a delivery the guard withheld, are not unchecked:
    the first has its own sentence and the second did look.
    """

    pasted: bool
    boxed: bool = False
    reached: bool = True
    failure: str | None = None
    window: "Window | None" = None
    unchecked: bool = False


class Presenter(Protocol):
    """What :mod:`tersio.daemon` and :mod:`tersio.pipeline` need from the screen.

    Stated as a protocol so a test can hand over something that records what it
    was told and draws nothing — the same reason :class:`tersio.route._Pass`
    is one.  No test in this repository reaches for a widget.
    """

    async def listening(self) -> None:
        """The microphone is open; the user may speak."""
        ...

    async def transcribing(self) -> None:
        """The speech is over and the models are working."""
        ...

    async def cleaning(self) -> None:
        """The text is with the cleanup.

        Said only by :func:`tersio.pipeline.process`, and only for a cleaned
        dictation that really reaches the cleanup (GitHub issue #293).  It
        claims nothing: the dictation already told :meth:`listening` still owes
        exactly one ending.
        """
        ...

    async def translating(self) -> None:
        """The text is with the cleanup, and the dictation is a translation.

        Said instead of :meth:`cleaning`, never beside it, by
        :func:`tersio.pipeline.process` for ``MODE_TRANSLATED`` (GitHub issue
        #560).  It names the mode, decided before the cleanup answers, and
        claims nothing about the result.
        """
        ...

    async def present(self, dictation: FinishedDictation) -> Delivered:
        """Give the user their finished text, and say what became of it."""
        ...

    async def ended(self) -> None:
        """This dictation is over and there is no text to give.

        The other ending, and the one a presenter that draws must hear: a
        transcription that failed, one that came back empty, or a recording the
        microphone would not close.  Told instead of :meth:`present`, never as
        well as it, so that exactly one of the two follows every
        :meth:`listening`.
        """
        ...

    async def recorded(self, stamp: str | None) -> None:
        """Name the log line the dictation just presented was written as.

        ``None`` means the write failed, and it is passed on rather than hidden:
        a judgment with nothing to point at is better refused than linked to the
        wrong dictation.
        """
        ...


class PastingPresenter:
    """The presenter Tersio has today: no overlay, no box, it pastes.

    Every line of :meth:`present` came from :mod:`tersio.pipeline`'s private
    ``_deliver`` on 2026-08-23 and is unchanged in behaviour, which is what
    makes GitHub issue #38 invisible.  It stays after the box is built: GitHub
    issue #41 keeps pasting as a setting that is off by default, and this is
    what that setting turns back on.

    Parameters
    ----------
    delivery:
        The granted keyboard (:class:`tersio.desktop.Delivery`).
    focus:
        The :class:`tersio.desktop.Focus`, or ``None`` for no guard.
        ``None`` means the reading is skipped entirely rather than attempted
        and failed, which is what the daemon hands over when the guard could
        not be turned on.
    marker:
        Where a dictation that was never shown is noted (GitHub issue #102).
        **The daemon's own**, the one the mark key reads — a second one would
        never be flushed.  ``None`` builds a private one, which is only ever
        right for a test that drives the paste alone, as the box does.
    """

    def __init__(
        self,
        delivery: "Delivery",
        focus: object | None = None,
        marker: Marker | None = None,
    ) -> None:
        self._delivery = delivery
        self._focus = focus
        self._marker = marker if marker is not None else Marker()

    async def listening(self) -> None:
        """Nothing on screen — this is the presenter that shows nothing.

        The overlay is GitHub issue #33.  Until then the user learns that
        recording started the way they always have: by the text arriving.
        """
        logger.debug("listening")

    async def transcribing(self) -> None:
        """Nothing on screen, for the same reason as :meth:`listening`."""
        logger.debug("transcribing")

    async def cleaning(self) -> None:
        """Nothing on screen, for the same reason as :meth:`listening`."""
        logger.debug("cleaning")

    async def translating(self) -> None:
        """Nothing on screen, for the same reason as :meth:`listening`."""
        logger.debug("translating")

    async def present(self, dictation: FinishedDictation) -> Delivered:
        """Paste the text, or leave it on the clipboard if focus has moved.

        The focus guard, in full::

            either reading unknown  →  paste normally
            same window             →  paste normally
            different window        →  clipboard only, and say where the text is

        **Never guard on a missing fact.**  An unknown window means paste, not
        withhold.  The asymmetry is deliberate: pasting into the wrong window
        can destroy someone's work, while an unnecessary clipboard-only
        delivery costs one keystroke.

        **Nothing is said from here.**  This reports; the pipeline speaks,
        once, for the whole dictation.  Dikta's equivalent used to speak for
        itself, and that is how one dictation came to produce two cards.
        """
        text = dictation.text
        target_window = dictation.target_window
        current, moved = await self.focus_moved(target_window)
        if moved:
            logger.info(
                "focus moved from %r to %r — leaving the text on the clipboard rather "
                "than pasting it into the wrong window",
                target_window.describe() if target_window else None,
                current.describe() if current else None,
            )
            return await to_clipboard(text, self._delivery, window=current)

        return await self.paste(text, current)

    async def window_now(self) -> "Window | None":
        """The window focused now: ``None`` with no guard, or no reading."""
        if self._focus is None:
            return None
        return await self._focus.current()  # type: ignore[attr-defined]

    async def focus_moved(
        self, target_window: "Window | None"
    ) -> "tuple[Window | None, bool]":
        """The guard's decision: the window read now, and whether to withhold.

        Only two known and different windows withhold; every missing fact means
        paste (:meth:`present`).  Nothing is read without a *target_window*.
        The revision asks this too (GitHub issue #637), so there is one guard.
        """
        current = None if target_window is None else await self.window_now()
        return current, current is not None and current != target_window

    async def paste(self, text: str, current: "Window | None") -> Delivered:
        """Send *text* to the focused window, :meth:`focus_moved` having said it may.

        *current* is the reading that said so.  Never raises for a delivery that
        failed: the answer says what happened.
        """
        try:
            await self._delivery.deliver(text)
        except DeliveryError as exc:
            # Which of the two failures it was decides what the user is told,
            # and only `deliver()` knows: it writes the clipboard first and
            # sends Ctrl+V second.
            logger.error(
                "delivery failed (text on the clipboard: %s): %s",
                exc.text_saved,
                exception_text(exc),
            )
            return Delivered(
                pasted=True,
                reached=exc.text_saved,
                failure=PASTE_FAILED if exc.text_saved else CLIPBOARD_UNREACHABLE,
                window=current,
            )
        except Exception as exc:  # noqa: BLE001
            # Nothing here establishes that the text reached the clipboard, so
            # the statement does not claim it did — the safe direction to be
            # wrong in.
            logger.error("unexpected delivery failure: %s", exception_text(exc))
            return Delivered(
                pasted=True, reached=False, failure=CLIPBOARD_UNREACHABLE, window=current
            )
        # Nothing was compared when either reading is missing, and the paste goes
        # ahead anyway — the rule above — so the user is told it was unchecked.
        return Delivered(pasted=True, window=current, unchecked=current is None)

    async def ended(self) -> None:
        """Nothing to take down: this presenter never put anything up.

        It is here because the protocol has it, and because
        :class:`tersio.overlay.OverlayPresenter` wraps this object rather than
        replacing it — the count that keeps the sign honest is kept out there,
        and this end of it only has to not fall over.
        """
        logger.debug("ended with nothing to show")

    async def recorded(self, stamp: str | None) -> None:
        """Note that this dictation was never shown: there is no box to judge.

        The paste reached the user and left nothing on screen to say anything
        about, so the dictation ends as
        :data:`~tersio.emplog.VERDICT_NEVER_SHOWN` — filed later, so that
        ``Ctrl+Alt+B`` can still judge it first (GitHub issue #102).
        """
        logger.debug("this dictation was recorded as %s", stamp)
        self._marker.never_shown(stamp)


async def to_clipboard(
    text: str,
    delivery: "Delivery",
    *,
    failure: str | None = None,
    window: "Window | None" = None,
) -> Delivered:
    """Put *text* on the clipboard and report whether it got there.

    The one road every failure in this program falls back to, so it is written
    once: the focus guard uses it when the window changed, and
    :mod:`tersio.pipeline` uses it when the presenter itself fell over.

    *failure* is what the user should be told instead of the outcome's own
    line, for a caller whose news is not "you changed window".  A clipboard
    that refuses the text overrides it — that dictation is lost, and no other
    sentence is worth saying about it.

    Why this destroys what the user had copied, and says so
    -------------------------------------------------------
    Writing here overwrites whatever was on the clipboard, and since GitHub
    issue #41 that is routinely something the user put there seconds ago: the
    box is the channel every dictation travels on, so *copy from the box, reach
    for Ctrl+V* is the ordinary gesture, and a second dictation finishing on a
    fallback road in between replaces what the first one left.  The text then
    pasted is the wrong sentence, and the right one is gone from everywhere —
    its box has already closed.

    **The write still happens, unconditionally, and Nicklas decided that on
    2026-08-27** (GitHub issue #84).  This is the road every failure in this
    program falls back to; a fallback that declined to write would be holding
    back the only copy of the sentence that is left, and no failure road in
    Tersio is allowed to lose a dictation.  Preserving-and-restoring the old
    clipboard was rejected with it: it would mean deciding *when* to put the
    old contents back, and every answer to that either strands the dictation or
    guesses at what the user is doing.

    **What is paid instead is a warning**, :data:`CLIPBOARD_REPLACED`, and it
    is added to the one statement the dictation makes so the user learns at
    once that the clipboard changed and what into.  It is raised for **every**
    successful write on this road rather than only when a fresh copy is
    plausibly at risk.  Scoping it would need Tersio to know that the user had
    copied something and had not yet pasted it, and Tersio records neither —
    guarding on a fact nobody measured is what ``CLAUDE.md`` § Traps forbids,
    and the honest direction here is to warn.  The cost is one extra sentence
    on a card the user is already being shown, on a road that is a failure
    anyway.

    A clipboard that *refused* the text is not warned about: nothing was
    replaced, and the news is that the dictation is lost.  The pasting road is
    not warned about either — it writes the clipboard too, but it is the road
    the user turned on (``paste_into_focused_window``) and its own line already
    says the text is there.

    The sentence is joined on in :func:`tersio.pipeline.process`'s ``finish``,
    which is the only place that knows both that this road was taken and which
    kind of text took it.  ``tests/test_pipeline.py`` drives it there, road by
    road.
    """
    try:
        await delivery.copy(text)
    except DeliveryError as exc:
        logger.error("the clipboard refused the text: %s", exception_text(exc))
        return Delivered(
            pasted=False, reached=False, failure=CLIPBOARD_UNREACHABLE, window=window
        )
    except Exception as exc:  # noqa: BLE001
        logger.error("unexpected clipboard failure: %s", exception_text(exc))
        return Delivered(
            pasted=False, reached=False, failure=CLIPBOARD_UNREACHABLE, window=window
        )
    return Delivered(pasted=False, failure=failure, window=window)


__all__ = [
    "CLIPBOARD_REPLACED",
    "CLIPBOARD_UNREACHABLE",
    "NUMBERS_CHANGED_NOTICE",
    "PASTED_UNCHECKED_NOTICE",
    "UNGUARDED_PASTE_WORDS",
    "PASTE_FAILED",
    "PRESENTER_FAILED",
    "Delivered",
    "FinishedDictation",
    "PastingPresenter",
    "Presenter",
    "to_clipboard",
]
