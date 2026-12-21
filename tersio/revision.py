"""The revision: a text that already exists, one instruction, and a revised text.

GitHub issue #629, spec #624.  The user marks text in any window, presses the
revision key (``tersio-revise``), says what to change, and the revised text
comes back in the box.

**A revision has a flow of its own, beside the dictation pipeline and never
inside it** (spec #624 § The revision's flow).  :mod:`tersio.pipeline` decides
what happens to a dictation; this module decides what happens to a revision,
from the checks at the press to the line in the record.  Nothing here goes into
the pipeline's language selection, and no language branch goes into the
pipeline.  The daemon keeps the one thing both share, the microphone, and hands
this module the instruction's samples when the recording ends.

The outcomes and their words
----------------------------
Every revision ends in one of :data:`OUTCOMES`, and :data:`REVISION_NOTICE`
holds the fixed words each one shows (spec § *Every message, fixed*; Nicklas
approves any change).  Guarded as the pipeline's ``OUTCOME_NOTICE`` is: an
outcome without a row fails ``tests/test_revision_notice.py``.  **Tersio shows
only its own fixed words**; the engine never writes a message, and the one
quoted part (*One part could not be done*) is shown only when
:func:`tersio.revision_reply.read_revision_reply` found those exact words in
the user's own instruction.

Where the words appear
----------------------
Once the box is up, a refusal or failure is said in **the box's one message
place** and nowhere else (GitHub issue #635): the box stays, with the picked-up
text and the instruction, and Enter or the revision key tries again.  The cards
at the press (nothing marked, middle-click off, unreadable, too long, no key, a
dictation underway) are cards for good: no box comes up for them.  The one
refusal at the press that is not a card is a box text over the limit, said in
the box that holds it (GitHub issue #636).  A box that
cannot be drawn leaves a card as the one place left to say anything.
"""

from __future__ import annotations

import asyncio
import functools
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from tersio import audiostore, emplog
from tersio.box import (
    PROGRESS_LISTENING,
    PROGRESS_REVISING,
    PROGRESS_TRANSCRIBING,
    TypedInstructionHooks,
)
from tersio.cleanup import KIND_SERVER_UNREACHABLE, CleanupUnavailable
from tersio.cleanup_reply import CleanerError
from tersio.desktop import Marked, MiddleClickOff, NothingMarked, Unreadable
from tersio.emplog import VERDICT_NEVER_SHOWN
from tersio.exception_text import exception_text
from tersio.notify_from_thread import notify_from_thread
from tersio.present import PASTED_UNCHECKED_NOTICE
from tersio.revision_reply import (
    CASE_ONE_PART,
    REFUSAL_CASES,
    Broken,
    NothingToChange,
    Refusal,
    Revised,
)

if TYPE_CHECKING:
    import numpy as np

    from tersio.box import BoxPresenter, BoxTextToRevise
    from tersio.cleanup import Cleaner, CleanupSource
    from tersio.config import Config
    from tersio.desktop import Focus, MarkedText, Window
    from tersio.notify import Notifier
    from tersio.present import PastingPresenter
    from tersio.route import RoutedTranscriber
    from tersio.transcribe import Transcription
    from tersio.tray import CleanupState
    from tersio.verdict import Marker

logger = logging.getLogger(__name__)

#: The most characters the text may have, spaces included (spec #624 § Reading
#: the marked text, decided on #621): about a page.  Over it, nothing is sent
#: and nothing is cut.
TEXT_LIMIT = 4000
#: The most characters an instruction may have, checked before sending.
INSTRUCTION_LIMIT = 1000
#: How long the box is given to give the keyboard back and be gone before the
#: focus is read again and the revised text pasted (GitHub issue #637).  The
#: drawing is only queued to hide, and fades for 120 ms before its window goes.
PASTE_AFTER_BOX_GONE_S = 0.3

#: How long a press waits for the window reading when nothing is pasted
#: (GitHub issue #727).  A reading is about 9 ms or one socket request, but one
#: that times out takes up to a second and a half; past this the window is
#: *unknown*, which never refuses or delays a dictation.
#: With pasting on the guard's own reading is awaited as it always was.
WINDOW_READING_WAIT_S = 0.5

# --- The outcomes -------------------------------------------------------------

#: The engine answered with a revised text, for the box or the marking.
REVISED = "revised"
#: The user dismissed the box before anything was sent.
ABANDONED = "abandoned"
#: No cleanup key, or the own server unreachable at the press: refused with the
#: existing no-key message, which names the running road's setup command.  A key
#: missing at a second send is told in the box, in the same words.
NO_CLEANUP_KEY = "no_cleanup_key"
#: A dictation is still being transcribed or cleaned: refused at the press,
#: because its box would replace the revision's and take the instruction with
#: it (GitHub issue #642).
DICTATION_UNDERWAY = "dictation_underway"
#: The four answers of the read at the press that are not a text, and the length.
NOTHING_MARKED = "nothing_marked"
MIDDLE_CLICK_OFF = "middle_click_off"
UNREADABLE = "unreadable"
TEXT_TOO_LONG = "text_too_long"
#: The box's own text over the limit (GitHub issue #636 reaches it).
BOX_TEXT_TOO_LONG = "box_text_too_long"
#: The engine's answer: the text already is as the instruction asks.
NOTHING_TO_CHANGE = "nothing_to_change"
#: The engine could not be reached, answered with an error, or timed out.
ENGINE_UNREACHABLE = "engine_unreachable"
#: The engine answered with nothing usable: broken form, an unknown kind, or a
#: reply cut at the ceiling.
UNUSABLE_ANSWER = "unusable_answer"
#: Silence, or an empty typed line.
NO_INSTRUCTION = "no_instruction"
#: The microphone or the transcription failed.
INSTRUCTION_UNHEARD = "instruction_unheard"
#: The instruction over :data:`INSTRUCTION_LIMIT`.
INSTRUCTION_TOO_LONG = "instruction_too_long"

#: Every outcome a revision can end in.  The six refusal cases are outcomes of
#: their own, named as :data:`tersio.revision_reply.REFUSAL_CASES` names them.
OUTCOMES = (
    REVISED,
    ABANDONED,
    NO_CLEANUP_KEY,
    DICTATION_UNDERWAY,
    NOTHING_MARKED,
    MIDDLE_CLICK_OFF,
    UNREADABLE,
    TEXT_TOO_LONG,
    BOX_TEXT_TOO_LONG,
    *sorted(REFUSAL_CASES),
    NOTHING_TO_CHANGE,
    ENGINE_UNREACHABLE,
    UNUSABLE_ANSWER,
    NO_INSTRUCTION,
    INSTRUCTION_UNHEARD,
    INSTRUCTION_TOO_LONG,
)

#: What the log says of a revision the shutdown took, which is no outcome of
#: :data:`OUTCOMES`: the record never sees it (GitHub issue #737).
LOST_AT_SHUTDOWN_OUTCOME = "lost_at_shutdown"

#: The fixed words for each outcome, ``None`` where the outcome says nothing of
#: its own (see :data:`OUTCOMES`' comments).  ``{setting}``, ``{reason}``,
#: ``{count}`` and ``{part}`` are filled by :func:`notice`.
REVISION_NOTICE: dict[str, str | None] = {
    REVISED: None,
    ABANDONED: None,
    # The no-key words differ by what is wrong with the key and name the
    # running road's setup command: they are the cleanup's own, said as given.
    NO_CLEANUP_KEY: None,
    DICTATION_UNDERWAY: (
        "A dictation is still being worked on. Press the key again when it is done."
    ),
    NOTHING_MARKED: "Nothing is marked. Mark the text to revise, then press the key.",
    MIDDLE_CLICK_OFF: (
        "Tersio cannot see marked text while middle-click paste is switched off. "
        "{setting}"
    ),
    UNREADABLE: "Tersio could not read the marked text. {reason}",
    TEXT_TOO_LONG: (
        "The marked text is too long to revise: {count:,} characters, and the "
        f"limit is {TEXT_LIMIT:,} (about a page). Mark less and press again."
    ),
    BOX_TEXT_TOO_LONG: (
        "The text is too long to revise: {count:,} characters, and the limit is "
        f"{TEXT_LIMIT:,} (about a page)."
    ),
    "does_not_fit": "The instruction does not fit this text. Nothing was changed.",
    "two_readings": "The instruction can be read two ways. Say it more exactly.",
    CASE_ONE_PART: 'One part could not be done: "{part}". Nothing was changed.',
    "question": "That is a question. A revision changes the text; it does not answer.",
    "new_text": "That asks for a new text. A revision only changes the text it is given.",
    "empty_result": "That would leave no text. Nothing was changed.",
    NOTHING_TO_CHANGE: "Nothing to change. The text is already as the instruction asks.",
    ENGINE_UNREACHABLE: "The engine could not be reached. Press Enter to try again.",
    UNUSABLE_ANSWER: "The engine's answer could not be used. Press Enter to try again.",
    NO_INSTRUCTION: "No instruction heard. Press the key and speak, or type.",
    INSTRUCTION_UNHEARD: "The instruction could not be heard. {reason}",
    INSTRUCTION_TOO_LONG: (
        "The instruction is too long: {count:,} characters, and the limit is "
        f"{INSTRUCTION_LIMIT:,}. Shorten it and send again."
    ),
}

#: *One part could not be done* when the part was not found in the user's own
#: instruction: the message without the quote (spec story 49).
ONE_PART_WITHOUT_QUOTE = "One part could not be done. Nothing was changed."


def notice(
    outcome: str,
    *,
    setting: str | None = None,
    reason: str | None = None,
    count: int | None = None,
    part: str | None = None,
) -> str | None:
    """The fixed words *outcome* shows, filled with the values it names.

    ``None`` for an outcome that says nothing of its own.  Raises ``KeyError``
    for an outcome that is not in the table: an unknown ending is a defect to
    hear about, not a silence.
    """
    words = REVISION_NOTICE[outcome]
    if words is None:
        return None
    if outcome == CASE_ONE_PART and part is None:
        return ONE_PART_WITHOUT_QUOTE
    return words.format(setting=setting, reason=reason, count=count, part=part)


#: Said when the box could not come up at the press, so the revision cannot
#: begin.  Not one of the spec's fixed messages: the spec has no case for a
#: box that will not draw, and the press must not end in silence.
BOX_NOT_SHOWN = "Tersio could not show the box, so the revision did not start."

#: Said on the shutdown's card when a revision was under way (GitHub issue
#: #643).  Not an outcome: the revision never reached an ending.  The words are
#: Nicklas's, 2026-12-10, for a revision of marked text.
LOST_AT_SHUTDOWN = (
    "Tersio was shut down during a revision, and it is lost. "
    "Your marked text was not changed."
)
#: The same card for a revision of the box's own text (GitHub issue #686):
#: nothing was marked, so the second sentence is another.  Nicklas's words,
#: 2026-12-11, in the board run's finish dialog.
LOST_AT_SHUTDOWN_BOX_TEXT = (
    "Tersio was shut down during a revision, and it is lost. "
    "The text in the box is gone; the dictation is in History."
)

#: Where the text came from, as the record names it: marked in a window, or the
#: box's own text (GitHub issue #636).
SOURCE_MARKED = "marked"
SOURCE_BOX = "box"
#: Why a card says the box's text could not be read.
BOX_TEXT_UNANSWERED = "The box did not answer."
#: How the instruction was given.
BY_SPOKEN = "spoken"
BY_TYPED = "typed"

#: The stages of one revision, in order.  Read on the drawing's thread by
#: :meth:`Revisions._left` and :meth:`Revisions._may_type`, written on the
#: event loop.
LISTENING = "listening"
TYPING = "typing"
HEARING = "hearing"
SENDING = "sending"
#: The box is going and the revised text is not yet pasted over the marking.
PASTING = "being pasted"
#: A refusal or failure stands in the box, awaiting Enter or the key.
MESSAGE = "message"
DONE = "done"

#: The stages the instruction field shows a graphic for; every other shows none.
_PROGRESS_OF_STAGE = {
    LISTENING: PROGRESS_LISTENING,
    HEARING: PROGRESS_TRANSCRIBING,
    SENDING: PROGRESS_REVISING,
}


@dataclass(frozen=True)
class StandingBox:
    """A box holds the keyboard, and *window* is the window it carries:
    ``None`` is unknown (:meth:`Revisions.window_of_a_standing_box`)."""

    window: "Window | None"


@dataclass(eq=False)
class Session:
    """One revision, from the press to its end.

    ``eq=False``: each of these *is* one revision, compared by identity.
    """

    #: The picked-up text, exactly as read.
    text: str
    #: The engine to ask: the one that answered at the press, where its key was
    #: checked, and replaced at every send after a message.
    cleaner: "Cleaner"
    source: str = SOURCE_MARKED
    #: With :data:`SOURCE_BOX`, the box the text was read from: its line is what
    #: this revision points at, and *Dismiss* brings it back.
    box_text: "BoxTextToRevise | None" = None
    #: The last instruction typed or heard, or the line as the user has since
    #: changed it, kept in the field after a message.  Never what was sent.
    instruction: str = ""
    #: A message has stood on this revision's box: later sends ask for the
    #: cleaner afresh, and the key listens again without reading the desktop.
    told: bool = False
    #: What :meth:`Revisions.open` was given, for the box a message goes up on.
    hooks: "TypedInstructionHooks | None" = None
    left: "Callable[[], None] | None" = None
    stage: str = LISTENING
    #: Set when the box left the screen before the revision was done: the user
    #: walked away.  A plain attribute written from the drawing's thread; the
    #: loop reads it at each step, and a step that reads it late at worst sends
    #: nothing it should have sent, never the reverse.
    abandoned: bool = False
    #: The first character was typed: the recording is thrown away, whenever it
    #: ends (GitHub issue #632).
    typed: bool = False
    #: The key ended the recording, so a spoken instruction is on its way and
    #: the field takes nothing.
    listening_over: bool = False
    #: The window focused at the press, before the box took the keyboard; what
    #: the revised text may be pasted into.  ``None`` with pasting or the guard
    #: off, or when it could not be read.  **The pasting target, and the window
    #: a dictation begun while this instruction is heard is guarded against**
    #: (GitHub issue #722): over the box's own text it is the reading at *this*
    #: press, never the window the old text came from.
    paste_window: "Window | None" = None
    #: The window the revised text *belongs in*, which the box carries for the
    #: Paste button (GitHub issues #711, #712).  A marking's is the window read
    #: at the press (the same as :attr:`paste_window`); a revision of the box's
    #: own text inherits the one its dictation carried.  ``None`` is unknown.
    carried_window: "Window | None" = None
    #: The spoken instruction was ended while a key may still be held, so its
    #: revised text is never pasted.
    paste_key_held: bool = False
    #: Asked at the paste: whether any Tersio key is down or a recording runs,
    #: either of which would swallow Ctrl+V (GitHub issue #661).  The daemon's
    #: word; ``None`` when nobody gave it, which withholds nothing.
    keys_in_use: "Callable[[], bool] | None" = None
    #: The same question for a typed instruction (GitHub issue #708): the
    #: revision key's own reading is left out, since a line entered by hand
    #: means its release was lost, not that the key is down.  ``None`` falls
    #: back to :attr:`keys_in_use`.
    keys_in_use_typed: "Callable[[], bool] | None" = None
    #: Made as a paste over the marking begins, and answers whether the text
    #: went into the window; a dictation to be pasted waits for it.
    over_marking: "asyncio.Future[bool] | None" = None


class Revisions:
    """The revision's flow (module docstring).  The daemon holds one.

    Parameters
    ----------
    cfg:
        The running config: the road and the model the record names, and the
        recorder's sample rate.
    transcriber:
        The same routed transcriber a dictation is heard with: the detecting
        model, ``allowed_languages``, Swedish or English (spec § The revision's
        flow).  No cleanup runs on the instruction.
    cleanup:
        The same source a cleaned dictation asks, **asked afresh at every
        press**: an absent or failed read of the key is never remembered.
    box:
        The box presenter, which shows both of a revision's boxes and judges
        the revised text through the one *marker*.
    notifier:
        Where the cards are said: refusals at the press, a paste that failed or
        went unchecked, and a box that could not be drawn.
    read_marked_text:
        The desktop layer's reader (:attr:`tersio.desktop.Desktop.read_marked_text`),
        asked at the press and never earlier.
    marker:
        The one :class:`~tersio.verdict.Marker` the box and the thumbs-down key
        share.
    cleanup_state:
        The tray's record of whether a key is there; told every answer, as a
        cleaned dictation tells it.
    paste:
        With ``paste_into_focused_window`` on, the paster whose focus guard
        decides, and which pastes the revised text over the marking (GitHub
        issue #637).  ``None`` with pasting off: the text goes in the box.
    logged:
        Told the stamp of every revision line, on the loop, once the line and
        the recording are written; ``None`` for a line that was not.
    """

    def __init__(
        self,
        *,
        cfg: "Config",
        transcriber: "RoutedTranscriber",
        cleanup: "CleanupSource",
        box: "BoxPresenter",
        notifier: "Notifier",
        read_marked_text: "Callable[[], Awaitable[MarkedText]]",
        marker: "Marker",
        cleanup_state: "CleanupState | None" = None,
        paste: "PastingPresenter | None" = None,
        logged: "Callable[[str | None], None] | None" = None,
        window_reader: "Focus | None" = None,
    ) -> None:
        self._cfg = cfg
        self._transcriber = transcriber
        self._cleanup = cleanup
        self._box = box
        self._notifier = notifier
        self._read = read_marked_text
        self._marker = marker
        self._cleanup_state = cleanup_state
        self._paste = paste
        self._logged = logged
        #: The started window reading, whatever the paste setting (GitHub issue
        #: #711); ``None`` when it could not start, which reads as unknown.
        self._window_reader = window_reader
        #: The revision whose box is up and whose instruction is awaited, or
        #: ``None``.  One at a time, because there is one microphone.
        self._session: Session | None = None
        #: The newest revision, from its box coming up until it ends, for the
        #: shutdown to name (:meth:`report_lost`).  :attr:`_session` is given
        #: up when the recording ends, and a revision can be lost long after.
        #: One is enough: a newer revision's box replaces the older one's,
        #: which is the older one abandoned; none begins once a revised text is
        #: on its way into the window, because the keys are dead then.
        self._under_way: Session | None = None
        #: Whether a revision's box has stood over a box text this run: only
        #: then has a shutdown any such text to file (GitHub issue #636).
        self._stood_over_box_text = False
        #: The typed instructions being sent, held until they finish.
        self._typed_sends: "set[asyncio.Task]" = set()

    # --- the press ----------------------------------------------------------

    async def press(self) -> "Session | None":
        """The checks at the press, after the pause: the key, the read, the length.

        While the box holds a text, that is the text, and the desktop is not
        read (GitHub issue #636).

        Answers the revision to begin, or ``None`` when one of the checks
        refused it, having said why on a card, or in the box for a box text over
        the limit.  Nothing is recorded or written for a refusal here (spec §
        Reading the marked text).
        """
        cleaner = await self._ask_for_the_cleaner()
        if isinstance(cleaner, CleanupUnavailable):
            logger.info("the revision key was refused at the press: %s", cleaner.reason)
            await self._say(cleaner.dictation_notice)
            return None
        again = self._box_text_again()
        if again is not None:
            # The key pressed again while the instruction is typed or heard:
            # the same box text is listened for again, and the desktop is not
            # read (GitHub issue #675).
            # The box's own text: no marking, so the window is the one the
            # dictation carried, not a new reading (GitHub issue #711).
            return Session(
                text=again.text, cleaner=cleaner, source=SOURCE_BOX,
                box_text=again, paste_window=await self._paste_target_over_a_box(),
                carried_window=again.window,
            )
        await self._box.wait_for_box_text_back()
        if self._box.box_text_up():
            return await self._press_on_the_box_text(cleaner)
        marked = await self._read()
        if isinstance(marked, NothingMarked):
            return await self._refuse(NOTHING_MARKED)
        if isinstance(marked, MiddleClickOff):
            return await self._refuse(MIDDLE_CLICK_OFF, setting=marked.setting)
        if isinstance(marked, Unreadable):
            return await self._refuse(UNREADABLE, reason=marked.reason)
        if not isinstance(marked, Marked):
            # The four answers are the whole of MarkedText; anything else is a
            # desktop layer that broke its promise, and it is said, not guessed.
            return await self._refuse(UNREADABLE, reason=f"the desktop answered {marked!r}")
        if len(marked.text) > TEXT_LIMIT:
            return await self._refuse(TEXT_TOO_LONG, count=len(marked.text))
        # Last, and before the box: the box takes the keyboard.  Read whatever
        # the paste setting says, and carried to the box (GitHub issue #711).
        window = await self._window_at_the_press()
        return Session(
            text=marked.text, cleaner=cleaner, paste_window=window,
            carried_window=window,
        )

    async def _paste_target_over_a_box(self) -> "Window | None":
        """The window a dictation begun while a box-text revision is heard is
        guarded against: read at this press when pasting is on, as before
        #711 (GitHub issue #722), and not read with pasting off, where nothing
        is pasted and the box has the keyboard."""
        return None if self._paste is None else await self._paste.window_now()

    async def _window_at_the_press(self) -> "Window | None":
        """The focused window, read at the press; ``None`` is *unknown* (#711).

        Never raises for a desktop's failure, which its reading already turns
        into ``None``, and never refuses or delays the revision on it.  One
        reading with the paster's own when pasting is on, since both come from
        the same started focus.
        """
        if self._window_reader is not None:
            if self._paste is not None:
                return await self._window_reader.current()
            # Nothing is pasted: a reading that is slow to answer is unknown,
            # and the box and the microphone do not wait for it (issue #727).
            try:
                return await asyncio.wait_for(
                    self._window_reader.current(), WINDOW_READING_WAIT_S
                )
            except asyncio.TimeoutError:
                logger.warning(
                    "the window was not read within %.1f s at the revision "
                    "key's press — it is unknown, and the revision goes on",
                    WINDOW_READING_WAIT_S,
                )
                return None
        if self._paste is not None:
            return await self._paste.window_now()
        return None

    def _box_text_again(self) -> "BoxTextToRevise | None":
        """The box text a live revision stands over while its instruction is
        typed or heard, or ``None`` (GitHub issue #675)."""
        session = self._under_way
        if (
            session is None
            or session.abandoned
            or session.box_text is None
            or session.stage not in (TYPING, HEARING)
            or not self._box.box_text_held_by_revision(session.box_text)
        ):
            return None
        return session.box_text

    async def _press_on_the_box_text(self, cleaner: "Cleaner") -> "Session | None":
        """:meth:`press` over the box's own text, as it stands in the field.

        Never pasted from here.  Two windows ride the session: the one the
        box's text carries on to the revised text (:attr:`Session.carried_window`),
        and, with pasting on, the one read at this press, which a dictation
        begun while this instruction is heard is guarded against
        (:meth:`instruction_in_flight`, GitHub issue #722).
        """
        box_text = await self._box.read_box_text()
        if box_text is None:
            return await self._refuse(UNREADABLE, reason=BOX_TEXT_UNANSWERED)
        if not box_text.text.strip():
            return await self._refuse(NOTHING_MARKED)
        if len(box_text.text) > TEXT_LIMIT:
            words = notice(BOX_TEXT_TOO_LONG, count=len(box_text.text))
            assert words is not None
            logger.info("the revision key was refused at the press: %s", BOX_TEXT_TOO_LONG)
            if not await self._box.say_on_box_text(box_text, words):
                await self._say(words)
            return None
        # The box's own text carries the window of the dictation it came from
        # (GitHub issue #711).  The pasting target is read as it always was,
        # with pasting on only (GitHub issue #722).
        return Session(
            text=box_text.text, cleaner=cleaner, source=SOURCE_BOX,
            box_text=box_text, paste_window=await self._paste_target_over_a_box(),
            carried_window=box_text.window,
        )

    async def _ask_for_the_cleaner(self) -> "Cleaner | CleanupUnavailable":
        """The cleaner as it is now, with the tray told what was found."""
        ticket = (
            self._cleanup_state.begin() if self._cleanup_state is not None else None
        )
        # Off the loop: a lookup that finds nothing waits up to seven seconds.
        cleaner = await asyncio.to_thread(self._cleanup.current)
        if self._cleanup_state is not None:
            await self._cleanup_state.record(cleaner, ticket)
        return cleaner

    def revising(self) -> bool:
        """Whether *Revising* shows (an instruction is sent and unanswered, and
        its box is up), or the revised text is on its way into the window.
        Every Tersio key does nothing meanwhile (GitHub issues #635, #663)."""
        session = self._under_way
        return (
            session is not None
            and session.stage in (SENDING, PASTING)
            and not session.abandoned
        )

    def told_session(self) -> "Session | None":
        """The revision whose message stands in the box, for the key to take a
        new spoken instruction for, or ``None``."""
        session = self._under_way
        if (
            session is None
            or not session.told
            or session.abandoned
            or session.stage not in (MESSAGE, TYPING)
        ):
            return None
        return session

    def window_of_a_standing_box(self) -> "StandingBox | None":
        """What a dictation begun *now* may carry as its window while a box
        holds the keyboard, or ``None`` when no box stands (GitHub issues #723,
        #725).

        A reading taken while a box stands names the box, so none is taken: a
        revision under way carries the window read at its own press, and a box
        standing alone the window it carries.  ``StandingBox(None)`` is
        *unknown*, which is never guessed and never refuses anything.
        """
        session = self._under_way
        if (
            session is not None
            and not session.abandoned
            and session.stage not in (MESSAGE, DONE)
        ):
            return StandingBox(session.carried_window)
        if self._box.standing_box_to_put_away() is not None:
            return StandingBox(self._box.window_carried())
        return None

    def instruction_in_flight(self) -> "Session | None":
        """The revision whose spoken instruction is being heard, its box up, or
        ``None``.  The keys are alive then, so a dictation can begin over it."""
        session = self._under_way
        if session is None or session.abandoned or session.stage != HEARING:
            return None
        return session

    async def may_replace_the_box(self) -> bool:
        """Whether a dictation's box may come up, pasting off: never over an
        instruction being typed, which would be lost (GitHub issue #672)."""
        return not self.being_typed()

    async def make_way_for_a_paste(self) -> bool:
        """Whether a dictation may be pasted now (GitHub issue #660).

        Never while a box of the revision's holds the keyboard: a message or a
        revised text standing there is put away and its fade waited out; while
        the instruction is heard, typed or sent the box is left alone and the
        answer is no.  A revised text on its way into the window goes first.
        """
        while True:
            session = self._under_way
            if session is not None and session.abandoned:
                session = None
            if session is not None:
                pasting = session.over_marking
                if pasting is not None and not pasting.done():
                    if not await asyncio.shield(pasting):
                        return False
                    return True
                if session.stage not in (MESSAGE, DONE):
                    return False
            put_away = self._box.standing_box_to_put_away()
            if put_away is None:
                # A revised text under way and not yet in its box is about to
                # take the keyboard.
                return (
                    session is None
                    or session.stage == MESSAGE
                    or (pasting is not None and pasting.result())
                )
            await put_away()
            await asyncio.sleep(PASTE_AFTER_BOX_GONE_S)

    def box_to_put_away(self) -> "Callable[[], Awaitable[None]] | None":
        """How to put away the box a dictation about to begin would paste into:
        a message or a revised text on screen, or ``None``.

        With pasting on, no dictation's box comes to replace it, and it holds
        the keyboard.  The box of an instruction in flight is left alone.
        """
        session = self._under_way
        if (
            session is not None
            and not session.abandoned
            and session.stage not in (MESSAGE, DONE)
        ):
            return None
        return self._box.standing_box_to_put_away()

    async def refuse_for_a_dictation(self) -> None:
        """Say that a dictation is still being worked on (GitHub issue #642).

        Whether one is, only the daemon knows; the words are this module's.
        """
        await self._refuse(DICTATION_UNDERWAY)

    def _show_progress(self, session: Session) -> None:
        """Tell the box which graphic *session*'s stage has (GitHub issue #633).

        Only for the newest revision whose box is still up: an older one
        finishing late says nothing about the box that replaced its own.
        """
        if session is self._under_way and not session.abandoned:
            self._box.show_revision_progress(_PROGRESS_OF_STAGE.get(session.stage))

    async def open(
        self,
        session: Session,
        abandon: "Callable[[], None]",
        *,
        key_held: "Callable[[], bool]",
        losing_modifiers: "Callable[[], frozenset[str]]",
        hand_over: "Callable[[Callable[[], None]], None]",
    ) -> bool:
        """Put the picked-up text in the box and wait for the instruction.

        *session* is a new one from :meth:`press`, or the one
        :meth:`told_session` answers, whose message the listening box replaces.

        *abandon* is the daemon's: called from any thread when the box leaves
        the screen while the instruction is still being heard, so the
        recording is stopped and thrown away.  Answers whether the box came up;
        when it did not, the user is told and nothing else happens.

        *key_held* says whether the revision key is down; while it is, the
        field takes nothing, unless the character arrived with none of
        *losing_modifiers* down: those are the ones whose release first loses
        the key's release, so it only looks held.  *hand_over* runs a function on the event loop,
        from the drawing's thread.  *abandon* also throws the recording away at
        the first typed character.
        """
        again = session.told
        before = session.stage
        box_text = None if again else session.box_text
        if box_text is not None and not (
            self._box.box_text_still_up(box_text)
            or self._box.box_text_held_by_revision(box_text)
        ):
            logger.info("revision: the box left while the key was checked — not begun")
            return False
        if again:
            if session.abandoned:
                return False
            session.stage = LISTENING
            session.typed = session.listening_over = False
        self._session = self._under_way = session
        self._stood_over_box_text = self._stood_over_box_text or box_text is not None
        session.left = functools.partial(self._left, session, abandon)
        session.hooks = TypedInstructionHooks(
            may_type=functools.partial(
                self._may_type, session, key_held, losing_modifiers
            ),
            typed=lambda refused: hand_over(
                functools.partial(self._first_typed, session, abandon, refused)
            ),
            entered=lambda line: hand_over(
                functools.partial(self._entered, session, line)
            ),
            changed=lambda line: hand_over(
                functools.partial(self._line_changed, session, line)
            ),
        )
        if await self._box.open_revision(
            session.text, session.left, session.hooks, again=again,
            box_text=box_text,
        ):
            self._show_progress(session)
            logger.info(
                "revision: %d characters picked up, waiting for the instruction",
                len(session.text),
            )
            return True
        self._session = None
        if again:
            # The box with the message still stands.
            session.stage = before
        else:
            self._under_way = None
            session.stage = DONE
        await self._say(BOX_NOT_SHOWN)
        return False

    async def not_heard(self, reason: str) -> None:
        """The instruction's recording never began: *reason* goes in the box.

        *reason* is the microphone's own line (:data:`INSTRUCTION_UNHEARD`).
        """
        session, self._session = self._session, None
        if session is None or session.typed:
            # A user who is typing needs no microphone: the box stays.
            return
        logger.info("revision: no instruction was recorded (%s)", reason)
        await self._fail(session, INSTRUCTION_UNHEARD, reason=reason)

    def _left(self, session: Session, abandon: "Callable[[], None]") -> None:
        """The revision's box at the press left the screen.  Any thread.

        Before the instruction is sent, that is the user walking away: the
        revision is abandoned with nothing sent (spec § The revision's flow).
        While it is still being heard, the daemon is asked to stop the
        recording and throw it away.
        """
        if session.stage in (DONE, PASTING) or session.abandoned:
            return
        session.abandoned = True
        logger.info("revision: the box was taken down while %s", session.stage)
        if session.stage == TYPING and not session.told:
            # A typed line nobody will send: Enter finds the revision
            # abandoned and does nothing, and no road after this one writes the
            # revision's ending (GitHub issue #734).  A revision that was told
            # a message already ended through ``_fail``.
            logger.info("revision ended: %s", ABANDONED)
        if session.stage == LISTENING:
            abandon()

    # --- the typed instruction (GitHub issue #632) --------------------------

    def being_typed(self) -> bool:
        """Whether an instruction is being typed, with its box up and unsent."""
        session = self._under_way
        return (
            session is not None
            and session.stage == TYPING
            and not session.abandoned
        )

    def instruction_recording_ended(self) -> None:
        """The revision key's recording is ending.  Closes the field to typing."""
        if self._session is not None:
            self._session.listening_over = True

    @staticmethod
    def _may_type(
        session: Session,
        key_held: "Callable[[], bool]",
        losing_modifiers: "Callable[[], frozenset[str]]",
        modifiers: "frozenset[str] | None" = None,
        paste: bool = False,
    ) -> bool:
        """Whether the field takes a character now.  The drawing's thread.

        Only after a tap (spec #624 § The revision's flow): not while the key
        is held, and not once a held or tapped key has ended the recording.

        *modifiers* are those down as the character arrived, ``None`` when no
        key press says.  A key whose release the desktop lost reads as held
        (GitHub issue #645), but a character with none of the shortcut's
        modifiers down cannot come from a held one.  A key with no modifier
        loses no release that way, so its state is believed.  A *paste* (the
        paste key, GitHub issue #688) carries Ctrl by nature, so it shows the
        key released when one of the shortcut's other modifiers is up; with a
        Ctrl-only shortcut there is no other, and the paste is taken with all
        of them down.
        """
        if session.abandoned:
            return False
        if session.stage in (TYPING, MESSAGE):
            return True
        return (
            session.stage == LISTENING
            and not session.listening_over
            and (not key_held() or _shows_released(losing_modifiers(), modifiers, paste))
        )

    def _first_typed(
        self,
        session: Session,
        discard: "Callable[[], None]",
        refused: "Callable[[], None]",
    ) -> None:
        """The first typed character: stop listening and throw the sound away.

        *refused* is called when the recording ended some other way between the
        field's question and this: the spoken instruction is on its way, so the
        field must not go on showing the character (GitHub issue #654).
        """
        if (
            session.told
            and not session.abandoned
            and session.stage in (MESSAGE, TYPING)
        ):
            # A message stands: nothing is being recorded, so nothing is
            # thrown away.
            session.stage = TYPING
            self._show_progress(session)
            return
        if (
            session.abandoned
            or session.stage != LISTENING
            or session.listening_over
        ):
            logger.info("revision: the typed character is not taken")
            refused()
            return
        session.stage = TYPING
        self._show_progress(session)
        session.typed = True
        logger.info("revision: the instruction is being typed")
        discard()

    @staticmethod
    def _line_changed(session: Session, line: str) -> None:
        """Keep the field's line, for the box that comes back (GitHub issue #666).

        Only while a message or a typed line stands: an instruction that was
        never sent is never written to the record.
        """
        if not session.abandoned and session.stage in (TYPING, MESSAGE):
            session.instruction = line

    def _entered(self, session: Session, line: str) -> None:
        """Enter in the field: send the typed line, once."""
        if session.abandoned or session.stage not in (TYPING, MESSAGE):
            return
        # Before the task runs, so a second Enter finds nothing to send.
        session.stage = SENDING
        self._show_progress(session)
        task = asyncio.ensure_future(self._send_typed(session, line))
        self._typed_sends.add(task)
        task.add_done_callback(self._typed_sent)

    def _typed_sent(self, task: "asyncio.Task") -> None:
        self._typed_sends.discard(task)
        if not task.cancelled() and task.exception() is not None:
            logger.error(
                "the typed instruction failed: %s",
                exception_text(task.exception()),
                exc_info=task.exception(),
            )

    async def _send_typed(self, session: Session, line: str) -> None:
        try:
            await self._hear_and_send(
                session, None, lost=None, lock=None, typed=line
            )
        except BaseException:
            session.stage = DONE
            await self._box.take_down_revision()
            raise
        finally:
            self._ended(session)

    def _ended(self, session: Session) -> None:
        """Forget *session* for the shutdown and the key, if it is over."""
        if self._under_way is session and session.stage == DONE:
            self._under_way = None

    # --- the instruction ----------------------------------------------------

    async def heard(
        self,
        audio: "np.ndarray | None",
        *,
        lost: str | None,
        lock: asyncio.Lock,
        key_may_be_held: bool = False,
    ) -> "str | None":
        """The instruction's recording has ended: hear it, send it, show the answer.

        *lost* is why the recording could not be handed over, or ``None``.
        *lock* is the daemon's pipeline lock, held around the transcription so
        a revision and a dictation never use a Whisper model at once.
        *key_may_be_held*: the recording was ended while a key may still be
        down, so the revised text is not pasted.

        Returns the outcome (:data:`OUTCOMES`), or ``None`` for a recording
        thrown away because the instruction is typed.
        """
        session, self._session = self._session, None
        if session is None:
            # The daemon starts an instruction's recording only after open()
            # stored a session, and only heard() or not_heard() clears it: a
            # defect, logged as one.  Nothing was sent and nothing is written.
            logger.error(
                "an instruction ended with no revision waiting for it — "
                "nothing sent; this is a defect"
            )
            return ABANDONED
        if session.typed:
            logger.info("revision: the recording is thrown away, as the line is typed")
            return None
        session.paste_key_held = key_may_be_held
        try:
            return await self._hear_and_send(session, audio, lost=lost, lock=lock)
        except BaseException:
            # A defect or a cancellation: the box must not stand with nothing
            # coming.  The exception goes on to be heard.
            session.stage = DONE
            await self._box.take_down_revision()
            raise
        finally:
            self._ended(session)

    def report_lost(self) -> str | None:
        """Name the revision this shutdown takes with it, and answer the card's words.

        GitHub issue #643.  ``None`` when none is under way, or when the user
        had already walked away from it, or only a message stands in the box.  **Synchronous**, as the dictations'
        report is (:meth:`tersio.daemon.Dictation.report_lost_dictations`), so
        it can never become waiting for the engine.
        """
        # The text a revision's box stands over goes with it, filed unjudged
        # (GitHub issue #636), whatever the revision's stage.
        if self._stood_over_box_text:
            self._box.judge_box_text_at_shutdown()
        session = self._under_way
        if (
            session is None
            or session.abandoned
            or session.stage in (DONE, MESSAGE)
            or (session.told and session.stage == TYPING)
        ):
            return None
        logger.error(
            "a revision was lost when Tersio was shut down: it was %s, with %d "
            "characters of %s. %s",
            session.stage,
            len(session.text),
            "the box's own text" if session.source == SOURCE_BOX else "marked text",
            "Its line is written, but the text had not reached the window."
            if session.stage == PASTING
            else "Its line and its instruction's recording are written only once "
            "the engine has answered.",
        )
        # The one ``revision ended`` line of a revision the shutdown takes
        # (GitHub issue #737).  No word of :data:`OUTCOMES` fits: the user did
        # not walk away and nothing was answered.  The word is for the log
        # only; the record (``empirics.jsonl``) never gets a line for it.
        logger.info("revision ended: %s", LOST_AT_SHUTDOWN_OUTCOME)
        if session.source == SOURCE_BOX:
            return LOST_AT_SHUTDOWN_BOX_TEXT
        return LOST_AT_SHUTDOWN

    async def _hear(
        self,
        session: Session,
        audio: "np.ndarray | None",
        *,
        lost: str | None,
        lock: asyncio.Lock,
    ) -> "str | Transcription":
        """Hear a spoken instruction: what was heard, or the outcome that ends it."""
        if lost is not None:
            return await self._fail(session, INSTRUCTION_UNHEARD, reason=lost)
        if audio is None or len(audio) == 0:
            return await self._fail(session, NO_INSTRUCTION)
        session.stage = HEARING
        self._show_progress(session)
        try:
            async with lock:
                transcription = await asyncio.to_thread(
                    self._transcriber.transcribe, audio
                )
        except Exception as exc:  # noqa: BLE001 — said in the box, not swallowed
            logger.error("revision: the instruction could not be transcribed: %s",
                         exception_text(exc))
            if session.abandoned:
                return self._walked_away(session)
            return await self._fail(
                session, INSTRUCTION_UNHEARD, reason=exception_text(exc)
            )
        # A user who dismissed the box while the instruction was heard has
        # walked away: no card follows them, whatever was heard (plan on #629).
        if session.abandoned:
            return self._walked_away(session)
        return transcription

    async def _hear_and_send(
        self,
        session: Session,
        audio: "np.ndarray | None",
        *,
        lost: str | None,
        lock: "asyncio.Lock | None",
        typed: str | None = None,
    ) -> str:
        """Send the instruction and show the answer.  *typed* is a typed line,
        which has no *audio* and nothing to hear."""
        if session.abandoned:
            return self._walked_away(session)
        transcription = None
        if typed is None:
            heard = await self._hear(session, audio, lost=lost, lock=lock)
            if isinstance(heard, str):
                return heard
            transcription = heard
        instruction = (typed if transcription is None else transcription.text).strip()
        # What the field holds after a message.  Silence leaves the last
        # instruction there; an emptied typed line stays empty.
        if typed is not None or instruction:
            session.instruction = instruction
        if not instruction:
            return await self._fail(session, NO_INSTRUCTION)
        if len(instruction) > INSTRUCTION_LIMIT:
            return await self._fail(
                session, INSTRUCTION_TOO_LONG, count=len(instruction)
            )
        # Nothing has left the machine until here (spec story 70).
        session.stage = SENDING
        self._show_progress(session)
        #: Why a second send found no engine to ask, which is an engine that
        #: could not be reached and not a missing key (GitHub issue #670).
        unreached: str | None = None
        if session.told:
            # The old message comes down while the engine is asked again.
            await self._show_in_the_box(session, None)
            cleaner = await self._ask_for_the_cleaner()
            if session.abandoned:
                return self._walked_away(session)
            if not isinstance(cleaner, CleanupUnavailable):
                session.cleaner = cleaner
            elif cleaner.kind == KIND_SERVER_UNREACHABLE:
                unreached = cleaner.reason
            else:
                return await self._fail(
                    session, NO_CLEANUP_KEY, words=cleaner.dictation_notice
                )
        reply = None
        failure = unreached
        if unreached is None:
            try:
                reply = await asyncio.to_thread(
                    session.cleaner.revise, session.text, instruction
                )
            except CleanerError as exc:
                failure = exception_text(exc)
        if failure is not None:
            logger.error("revision: the engine could not be reached: %s", failure)
        outcome, revised_text, part = _place(reply)
        if isinstance(reply, Broken):
            failure = reply.reason
        # A revision of the box's text points at that box's line, waited for if
        # it is not written yet (GitHub issue #636).
        points_at = (
            None
            if session.box_text is None
            else await self._box.line_of_box_text(session.box_text)
        )
        # A lost line or recording is said once per run, as a dictation's is.
        say = notify_from_thread(self._notifier)
        stamp = await asyncio.to_thread(
            emplog.write_revision,
            source=session.source,
            points_at=points_at,
            text=session.text,
            instruction_heard=None if transcription is None else instruction,
            instruction_sent=instruction,
            instruction_by=BY_TYPED if transcription is None else BY_SPOKEN,
            outcome=outcome,
            revised_text=revised_text,
            refusal_part=part,
            failure=failure,
            cleanup_provider=self._cfg.cleanup_provider,
            cleanup_model=self._cfg.cleanup_model,
            whisper_model=getattr(transcription, "model", None),
            language=getattr(transcription, "language", None),
            confidence=getattr(transcription, "confidence", None),
            audio_duration_s=(
                None if audio is None else len(audio) / self._cfg.sample_rate
            ),
            notify=say,
        )
        # The spoken instruction is kept as a dictation's recording is, under
        # the line's timestamp, and not at all without one (spec story 76).
        if audio is not None:
            await asyncio.to_thread(
                audiostore.keep,
                audio,
                stamp,
                sample_rate=self._cfg.sample_rate,
                notify=say,
            )
        if self._logged is not None:
            self._logged(stamp)
        if outcome != REVISED:
            if session.abandoned:
                logger.info("revision ended: %s", outcome)
                session.stage = DONE
                return outcome
            # ``_fail`` logs how the revision ended, as it does for every road
            # that never got this far; a line here too would double it.
            return await self._fail(session, outcome, part=part)
        logger.info("revision ended: %s", outcome)

        # The fallback target for the thumbs-down key, as a dictation's line is
        # — but never for a revision the user has left: its answer is thrown
        # away, and the key must keep meaning what they last saw (GitHub issue
        # #682).  A revision left during the write below is given back.
        if not session.abandoned:
            await asyncio.to_thread(self._marker.remember, stamp)
        # Compared here, off the loop, so that nothing waits between the check
        # below and the box going up (GitHub issue #653).
        from tersio.word_changes import compare  # noqa: PLC0415

        changes = await asyncio.to_thread(compare, session.text, revised_text or "")
        # The stage stays SENDING until here, after the last wait: a Dismiss
        # up to this point is seen, and the answer is never brought back up
        # for a user who has just put the box away (spec § The revision's
        # flow: "a late answer is discarded").
        if session.abandoned:
            session.stage = DONE
            # Dismissed while the engine answered: the answer is never shown,
            # and the record says so honestly (spec story 79).  Nothing is
            # awaited between the check above and here (GitHub issue #682).
            await asyncio.to_thread(self._marker.forget, stamp)
            await asyncio.to_thread(self._marker.judge, stamp, VERDICT_NEVER_SHOWN)
            return outcome
        session.stage = DONE
        self._show_progress(session)
        # A typed line was entered by hand just now: no key of the recording's
        # ending can still be down for it.
        held = session.paste_key_held and typed is None
        # The box's own text is never pasted: no marking in a window is its
        # (spec #624 § The revision's flow).
        if self._paste is not None and not held and session.source != SOURCE_BOX:
            if await self._paste_over_marking(
                session, revised_text or "", stamp, typed_line=typed is not None
            ):
                return REVISED
        elif self._paste is not None:
            # Pasting is on and the text still goes to the box: say why
            # (GitHub issue #692).  Pasting off is the ordinary road, no line.
            if session.source == SOURCE_BOX:
                logger.info(
                    "revision: the text revised was the box's own text — "
                    "it stays in the box"
                )
            else:
                logger.info(
                    "revision: the key may still have been down when the "
                    "spoken instruction ended — the text stays in the box"
                )
        delivered = await self._box.present_revision(
            revised_text or "", changes, instruction,
            window=session.carried_window,
        )
        if not delivered.boxed:
            # ``reached`` is true only when the clipboard really took the text.
            self._marker.never_shown(stamp, clipboard=delivered.reached)
            # The box with the marked text goes, and what happened is said
            # (GitHub issue #668).  A newer revision's box is left alone.
            if self._under_way is session:
                # The revised text is on the clipboard now; the text under the
                # box does not overwrite it (GitHub issue #677).
                await self._box.take_down_revision(
                    clipboard=not delivered.reached
                )
            if delivered.failure is not None:
                await self._say(delivered.failure)
        else:
            await self._box.recorded(stamp)
        return REVISED

    async def _paste_over_marking(
        self,
        session: Session,
        revised_text: str,
        stamp: "str | None",
        *,
        typed_line: bool = False,
    ) -> bool:
        """Paste the revised text over the marking (GitHub issue #637).

        ``False`` when it belongs in the box instead: the window changed, or the
        paste failed.  The stage is :data:`PASTING` until that is known, so the
        keys stay dead, the box's leaving is not the user walking away and a
        shutdown names the revision (GitHub issue #663).  Nothing is awaited
        before the box is told to go, so no Dismiss is lost.
        """
        went_in = asyncio.get_running_loop().create_future()
        session.over_marking = went_in
        try:
            sent = await self._send_over_marking(
                session, revised_text, stamp, typed_line=typed_line
            )
            went_in.set_result(sent)
            return sent
        finally:
            if not went_in.done():
                went_in.set_result(False)

    async def _send_over_marking(
        self,
        session: Session,
        revised_text: str,
        stamp: "str | None",
        *,
        typed_line: bool = False,
    ) -> bool:
        """:meth:`_paste_over_marking`'s paste itself.

        *typed_line*: the instruction was typed and entered by hand.  The gate
        then leaves the revision key's own held reading out (GitHub issue #708):
        a key still reading as held under a line typed after it is a release the
        desktop lost.  Every other key, and a recording, still keep the text in
        the box; a spoken instruction asks the full question.
        """
        paste = self._paste
        assert paste is not None
        session.stage = PASTING
        try:
            await self._box.take_down_revision()
            await asyncio.sleep(PASTE_AFTER_BOX_GONE_S)
            try:
                window, moved = await paste.focus_moved(session.paste_window)
                if moved:
                    logger.info(
                        "revision: the window changed — the text stays in the box"
                    )
                    return False
                # Nothing is awaited between this and the paste.
                in_use = (
                    session.keys_in_use_typed
                    if typed_line and session.keys_in_use_typed is not None
                    else session.keys_in_use
                )
                if in_use is not None and in_use():
                    logger.info(
                        "revision: a Tersio key is down or a recording runs — "
                        "the text stays in the box"
                    )
                    return False
                delivered = await paste.paste(revised_text, window)
            except Exception as exc:  # noqa: BLE001 — logged, and the text is shown
                logger.error("revision: the paste could not be made: %s",
                             exception_text(exc))
                return False
        finally:
            session.stage = DONE
        if delivered.failure is not None:
            # "Your text is on the clipboard" is said only when it is; a
            # clipboard that refused leaves the box as the text's one place.
            if delivered.reached:
                await self._say(delivered.failure)
            return False
        # No box to judge it in: filed later, so the thumbs-down key judges it
        # first, as a pasted dictation.  The line says it was pasted: it did
        # reach the user.
        self._marker.never_shown(stamp, pasted=True)
        if delivered.unchecked:
            await self._say(PASTED_UNCHECKED_NOTICE)
        return True

    @staticmethod
    def _walked_away(session: Session) -> str:
        """The user dismissed the box before sending: nothing sent, nothing said."""
        logger.info("revision: abandoned while %s — nothing sent", session.stage)
        # No road out of here passes ``_fail`` or the line after the engine's
        # answer, so this is the revision's one ``revision ended`` line
        # (GitHub issue #734).
        logger.info("revision ended: %s", ABANDONED)
        session.stage = DONE
        return ABANDONED

    async def _fail(
        self,
        session: Session,
        outcome: str,
        *,
        words: str | None = None,
        **values: object,
    ) -> str:
        """Say *outcome*'s words in the box's message place; the box stays.

        *words* are said as given (the no-key message is the cleanup's own).
        Nothing is retried, pasted or copied.  A user who has put the box away
        is told nothing.
        """
        logger.info("revision ended: %s", outcome)
        if session.abandoned:
            session.stage = DONE
            return outcome
        if words is None:
            words = notice(outcome, **values)  # type: ignore[arg-type]
        assert words is not None, f"{outcome} has no words to say in the box"
        # Both before the box is drawn: a Dismiss or a key during the draw is
        # about a message, not about a send.
        session.stage = MESSAGE
        self._show_progress(session)
        session.told = True
        if not await self._show_in_the_box(session, words):
            session.stage = DONE
            logger.error("the box could not show the message; saying it on a card")
            await self._say(words)
            await self._box.take_down_revision()
        return outcome

    async def _show_in_the_box(self, session: Session, words: str | None) -> bool:
        """The revision's box with *words* in its message place, or ``None``
        for none, and the instruction in the field."""
        assert session.left is not None and session.hooks is not None
        return await self._box.show_revision_message(
            session.text, words, session.instruction, session.left, session.hooks
        )

    async def _refuse(self, outcome: str, **values: object) -> None:
        """A refusal at the press: a card, and nothing else."""
        logger.info("the revision key was refused at the press: %s", outcome)
        words = notice(outcome, **values)  # type: ignore[arg-type]
        if words is not None:
            await self._say(words)
        return None

    async def _say(self, words: str) -> None:
        try:
            await self._notifier.say(words)
        except Exception as exc:  # noqa: BLE001
            logger.error("could not show %r: %s", words, exception_text(exc))


def _shows_released(
    losing: "frozenset[str]", modifiers: "frozenset[str] | None", paste: bool = False
) -> bool:
    """Whether *modifiers* show that a key reading as held has been let go.

    A *paste* carries Ctrl itself, so Ctrl proves nothing: it shows the key
    released when one of the other modifiers is up (Ctrl+V while Ctrl+Alt+R
    reads as held: Alt is up).  A key whose only modifier is Ctrl has no other
    to be up, so its paste is always taken, with Ctrl down too.  A paste
    cannot be told from a character the held key itself produced there, and
    issue #688 accepts taking it so that Ctrl+V into the field is never lost.
    Any other character shows it when none of the combination is down.
    """
    if not losing or modifiers is None:
        return False
    if paste:
        others = losing - {"CTRL"}
        return not others or bool(others - modifiers)
    return not losing & modifiers


def _place(reply: object) -> "tuple[str, str | None, str | None]":
    """The outcome a reply is, with the revised text and the refusal's part."""
    if reply is None:
        return ENGINE_UNREACHABLE, None, None
    if isinstance(reply, Revised):
        return REVISED, reply.text, None
    if isinstance(reply, Refusal):
        return reply.case, None, reply.part
    if isinstance(reply, NothingToChange):
        return NOTHING_TO_CHANGE, None, None
    return UNUSABLE_ANSWER, None, None


__all__ = [
    "ABANDONED",
    "BOX_NOT_SHOWN",
    "BOX_TEXT_TOO_LONG",
    "DICTATION_UNDERWAY",
    "ENGINE_UNREACHABLE",
    "INSTRUCTION_LIMIT",
    "INSTRUCTION_TOO_LONG",
    "INSTRUCTION_UNHEARD",
    "LOST_AT_SHUTDOWN",
    "LOST_AT_SHUTDOWN_BOX_TEXT",
    "MIDDLE_CLICK_OFF",
    "NOTHING_MARKED",
    "NOTHING_TO_CHANGE",
    "NO_CLEANUP_KEY",
    "NO_INSTRUCTION",
    "ONE_PART_WITHOUT_QUOTE",
    "OUTCOMES",
    "REVISED",
    "REVISION_NOTICE",
    "Revisions",
    "Session",
    "TEXT_LIMIT",
    "TEXT_TOO_LONG",
    "UNREADABLE",
    "UNUSABLE_ANSWER",
    "notice",
]
