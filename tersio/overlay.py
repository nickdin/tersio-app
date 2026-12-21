"""The sign: what Tersio is doing, while it is doing it.

A dictation used to be invisible until its text arrived.  That was tolerable
while the only failure was a slow one; it stopped being tolerable on
2026-08-24, when a press after a stranded dictation's lost release started a
second dictation nobody knew about, ran to the ten-minute recording cap and pasted ten
minutes of an empty room (GitHub issue #56, and the measurement is on issue
#33).  This module is the answer: a small sign says *Listening* while the
microphone is open, *Transcribing* while the models work and, while the text
is with the cleanup, *Cleaning* for a cleaned dictation (GitHub issue #293) or
*Translating* for a translated one (GitHub issue #560), and then it goes away.

**It shows every dictation, including one the user did not mean to start.**
That is the whole value of it — a sign that only appeared for presses Tersio
considered deliberate would have shown nothing on the day above.  So the
overlay is fed by :class:`tersio.present.Presenter`'s states and by nothing
else: there is no judgement here about which dictations are worth a sign.

Where the sign goes, and why it is not negotiable
-------------------------------------------------
Centred at the bottom of the screen, always, and never anywhere else.  This
appears dozens of times a day, so predictable beats close: a sign that never
covers what you were reading is worth more than a shorter glance.

It was bottom right until GitHub issue #100.  Sharing that corner with the box
meant sitting above the tallest box there could be, and on a laptop screen that
put it in the middle of the right edge (the hand-drive of issue #97,
2026-09-17).  Nicklas decided then that the sign goes centred at the bottom and
the box keeps the corner.

A place on screen is not something a Wayland client can ask for from an ordinary
window — a Wayland client cannot position itself at all.  That is why the
drawing uses the layer-shell protocol (:mod:`tersio.desktop.layershell`), which is
also, and not by coincidence, the one thing that gives the other three
properties this sign has to have: it takes no keyboard, it stays above a
full-screen window, and it is not a task the switcher can reach.

**It never takes the keyboard.**  The window the user was typing in keeps its
cursor.  This is not a preference: GitHub issue #41 turns this same sign into a
box whose text is pasted afterwards, and a sign that moved focus would send
that paste somewhere else.

Counting, and why the sign is not a single flag
-----------------------------------------------
Two dictations overlap routinely: the microphone is free again the moment the
key is released, so the next sentence can be spoken while the last one is still
in the models.  If the sign came down whenever *a* dictation ended, the older
one finishing would take down the sign belonging to the one being spoken right
now — the exact invisible dictation this module exists to prevent, reintroduced
by the fix for it.

So the overlay counts.  :meth:`~OverlayPresenter.listening` is one dictation
arriving, :meth:`~OverlayPresenter.present` and :meth:`~OverlayPresenter.ended`
are one leaving, and **the sign comes down only when the last one has left**.
What it says in the meantime is simply the most recent thing anyone said about
any dictation, which is what a user wants: the newest dictation is the one they
are looking at.

That leans on one promise, stated in :mod:`tersio.present`: every dictation
told *listening* is told exactly one of *present* or *ended* afterwards.  A
count that goes negative means that promise was broken somewhere, so it is
logged as an error rather than quietly clamped — the tree's fail-loud rule, and
the only way a missing ending would ever be found.

Failure
-------
**A sign that cannot be drawn costs a sign and nothing else.**  Two rules, in
two places:

* Building it can fail — the system package may be absent, or there may be no
  display.  :func:`wrap` then hands back the presenter it was given, undecorated
  and working, and says so in the log.  Tersio without an overlay is Tersio as
  it was last week; Tersio that refuses to start because it could not draw a
  sign is worse than either.
* Drawing can fail once it is built.  Every call into the sign is caught here
  and logged, so a broken sign can never reach :mod:`tersio.pipeline`'s
  presenter-failed path and turn a paste into a clipboard-only delivery.  The
  dictation is worth more than the sign, every time.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Protocol

from tersio import road
from tersio.exception_text import exception_text

if TYPE_CHECKING:
    from tersio.microphone_level import MicrophoneLevel
    from tersio.present import Delivered, FinishedDictation, Presenter

logger = logging.getLogger(__name__)

#: What the sign says while the microphone is open.  It is true rather than
#: hopeful: the daemon says it after the readiness gate has passed, which is
#: after the sound card has delivered its first block (GitHub issue #30,
#: ``tersio/audio.py``).  Before that gate existed this word would have been a
#: confident lie in the one place the user looks to check.
LISTENING = "Listening"

#: What it says once the speech is over and the models are working.
TRANSCRIBING = "Transcribing"

#: What it says while a cleaned dictation's text is with the cleanup (GitHub
#: issue #293).  Only :func:`tersio.pipeline.process` says it, and only for a
#: dictation that really reaches the cleanup, so a raw one never shows it.
CLEANING = "Cleaning"

#: What it says while a translated dictation's text is with the cleanup
#: (GitHub issue #560).  The mode decides it, not the result.
TRANSLATING = "Translating"


class OverlayError(RuntimeError):
    """The sign cannot be drawn on this desktop.

    Carries the fix in its message wherever there is one, the way
    :class:`tersio.audio.RecorderError` does for a missing PortAudio: this is
    the failure a user meets on a machine that is missing one system package,
    and a stack trace does not tell them which.
    """


class Sign(Protocol):
    """The drawing, reduced to the two things the state machine needs.

    Both are synchronous and both must be cheap — they are called from the
    event loop that serves D-Bus, so anything that waits would stop the hotkeys
    answering.  :class:`tersio.desktop.layershell.GtkSign` satisfies that by queueing
    the work for its own thread and returning immediately.
    """

    def show(self, words: str) -> None:
        """Put *words* on the sign, replacing whatever is there."""
        ...

    def hide(self) -> None:
        """Take the sign off screen.  Harmless when nothing is on it."""
        ...


def _import_sign() -> "type[Sign]":
    """Import and return the class that actually draws.

    A module-level function on purpose, and in the same shape as
    :func:`tersio.audio._import_sounddevice`: the tests replace it, so the state
    machine below is driven without GTK, without a compositor and without
    anything appearing on anybody's screen.  No test in this repository reaches
    for a widget.

    **The failure is a missing system package, not a missing Python one.**
    ``gi`` is Debian's ``python3-gi`` and the layer-shell binding is
    ``gir1.2-gtk4layershell-1.0``; neither arrives with ``pip install``.  A
    missing typelib surfaces from ``gi.require_version`` as ``ValueError`` and
    from the import itself as ``ImportError``, and a missing shared library as
    ``OSError`` — all three are turned into one :class:`OverlayError` carrying
    the command that fixes it.
    """
    try:
        from tersio.desktop import sign_surface  # noqa: PLC0415

        GtkSign = sign_surface()
    except (ImportError, OSError, ValueError) as exc:
        raise OverlayError(
            f"the overlay cannot be drawn: {exc}. Tersio needs GTK's Python bindings "
            f"and gtk4-layer-shell from the system, and the virtual environment has "
            f"to be able to see them. {road.cannot_draw_remedy()}"
        ) from exc

    return GtkSign


class OverlayPresenter:
    """Keeps the sign true, and passes everything else through untouched.

    A decorator rather than a replacement, because the sign is only half of
    what the user sees: the finished text still has to reach them, and how it
    does is *inner*'s business.  GitHub issue #41 swaps *inner* for the box
    without this class changing — the counting and the four words above are the
    same either way.

    Parameters
    ----------
    inner:
        The presenter that gives the user their text.
    sign:
        The drawing (:class:`Sign`).
    """

    def __init__(self, inner: "Presenter", sign: Sign) -> None:
        self._inner = inner
        self._sign = sign
        #: Dictations that have been told *listening* and not yet told
        #: *present* or *ended*.  See the module docstring, "Counting".
        self._live = 0

    async def listening(self) -> None:
        """A dictation has the microphone: claim the sign and say so."""
        self._live += 1
        self._draw(LISTENING)
        await self._inner.listening()

    async def transcribing(self) -> None:
        """The speech is over.  No claim changes hands — the same dictation
        still holds the sign, it is only doing something else now."""
        self._draw(TRANSCRIBING)
        await self._inner.transcribing()

    async def cleaning(self) -> None:
        """The text is with the cleanup.  A redraw like :meth:`transcribing`:
        no claim changes hands, so the count does not move."""
        self._draw(CLEANING)
        await self._inner.cleaning()

    async def translating(self) -> None:
        """The text is with the cleanup and the dictation is a translation.  A
        redraw like :meth:`cleaning`: no claim changes hands."""
        self._draw(TRANSLATING)
        await self._inner.translating()

    async def present(self, dictation: "FinishedDictation") -> "Delivered":
        """One dictation is leaving with its text.  Release the sign first.

        Before *inner*, not after, and that ordering is the point: *inner* is
        allowed to fail — the pipeline catches it and puts the text on the
        clipboard — and a sign left up by a failed paste would be a sign left
        up for ever.
        """
        self._release()
        return await self._inner.present(dictation)

    async def ended(self) -> None:
        """One dictation is leaving with nothing.  Release the sign.

        The state GitHub issue #33 had to add before it could draw anything:
        without it a dictation into a muted microphone leaves *Transcribing* on
        screen with no dictation coming.  :mod:`tersio.present` has the three
        paths that take it.
        """
        self._release()
        await self._inner.ended()

    async def recorded(self, stamp: str | None) -> None:
        """Nothing on the sign to link — pass it straight through."""
        await self._inner.recorded(stamp)

    def _draw(self, words: str) -> None:
        """Put *words* on the sign, and never let that cost the dictation."""
        try:
            self._sign.show(words)
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "the sign could not be made to say %r: %s", words, exception_text(exc)
            )

    def _release(self) -> None:
        """One dictation has finished; take the sign down if it was the last.

        The count going negative means some dictation was ended twice, or ended
        without ever having been started — either way a caller has broken the
        promise :mod:`tersio.present` states, and the sign is the least of it.
        Said out loud and then clamped, because refusing to carry on would cost
        the dictation that is on screen right now.
        """
        self._live -= 1
        if self._live < 0:
            logger.error(
                "a dictation ended that never started — the overlay was told an "
                "ending it has no beginning for, so some caller is not pairing "
                "listening() with present() or ended(). The count is being reset "
                "to zero and the sign taken down.",
            )
            self._live = 0
        if self._live > 0:
            # A newer dictation still holds the sign.  Leaving it alone is the
            # whole reason this is a count.
            return
        try:
            self._sign.hide()
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "the sign could not be taken off screen: %s", exception_text(exc)
            )


def wrap(
    inner: "Presenter",
    *,
    sign: Sign | None = None,
    level: "MicrophoneLevel | None" = None,
) -> "Presenter":
    """Put the overlay in front of *inner*, or hand *inner* back as it is.

    The one call :mod:`tersio.daemon` makes, so that "there is no overlay on
    this machine" is decided in this module rather than in the middle of
    starting up.

    Built at startup rather than at the first dictation, for the reason the
    keyboard grant is: a failure found now is a line in the log a user can read,
    and a failure found mid-sentence is a sentence.

    *sign* is for the tests, which pass one that records instead of drawing.

    *level* is the recorder's own :class:`tersio.microphone_level.MicrophoneLevel`
    (GitHub issue #403), handed to the sign so Listening's bars follow the
    microphone.  It is the same object the recorder writes, never a copy.
    ``None`` builds a sign with nothing to follow, which draws the stand-in loop.
    """
    if sign is None:
        try:
            sign_class = _import_sign()
            sign = sign_class() if level is None else sign_class(level)
        except OverlayError as exc:
            logger.error(
                "%s — Tersio is starting without the overlay, so a dictation "
                "will show nothing on screen until it delivers its text.",
                exception_text(exc),
            )
            return inner
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "the overlay could not be built (%s) — Tersio is starting without "
                "it, so a dictation will show nothing on screen until it delivers "
                "its text.",
                exception_text(exc),
            )
            return inner
    return OverlayPresenter(inner, sign)


__all__ = [
    "CLEANING",
    "TRANSLATING",
    "LISTENING",
    "TRANSCRIBING",
    "OverlayError",
    "OverlayPresenter",
    "Sign",
    "wrap",
]
