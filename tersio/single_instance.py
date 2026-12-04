"""Whether another Tersio already has the desktop, asked before anything is taken.

**What two Tersios do to each other.**  Measured 2026-08-23 and written up in
GitHub issue #11: two instances ran side by side for nearly two hours, because
one was started without stopping the other.  Both held the same three shortcut
ids and both received every press, so every dictation was recorded twice,
transcribed twice and pasted twice into the field — one pair twelve
milliseconds apart.  ``~/.local/state/tersio/empirics.jsonl`` gained two lines
per sentence with no way to tell which process wrote which, which is the
evidence base for every later measurement made wrong by an unknown factor.
Nothing anywhere said so: from inside either instance the run looked perfectly
healthy.  That is the same shape as the ``BindShortcuts`` trap in ``CLAUDE.md``
§ Traps — the desktop hands one thing to two owners and reports success to
both.

So the answer the ticket settles on is **refuse, not degrade**.  A second
Tersio says what is already running and stops; the first one is not touched,
not asked, and not told.

Why this is a module rather than three lines in the start-up
------------------------------------------------------------
The claim is one question, but it has three answers and only two of them are
obvious.  Owning the name and finding it taken are the obvious two.  The third
is *the question could not be asked* — a bus that refused, a bus that never
answered — and **that answer is "start"**, not "refuse".  Never guard on a
missing fact (``CLAUDE.md`` § Traps, and the focus guard before it):
being wrong in the refusing direction costs the user a Tersio that will not run
and gives them no way to tell it apart from a broken one, while being wrong in
this direction costs exactly what the day before this ticket already cost.

The name
--------
:data:`SERVICE_NAME` is the focus guard's own, deliberately, rather than
a new name meaning "a Tersio is running".  A Tersio built before this ticket
claims that one and nothing else, so a fresh name would look at an older
running instance and see an empty desktop.  The name that detects every version
of Tersio is the one every version already takes.

Claiming it here does not take it away from the focus guard: the claim is made
on the same connection, so the focus guard's own ``start`` asks for a name this process already owns and is answered ``ALREADY_OWNER``, which it
already treats as success.  What changes for the guard is that the name is now
held from start-up rather than from the moment the guard turns on — which is
strictly more detection, since a guard that never turns on used to leave the
name free for a second Tersio to take.

What the refusal must never do
------------------------------
Call ``BindShortcuts``.  That call replaces this component's whole shortcut
set, so a refusing instance that reached it would delete all three of the
running instance's keys on its way out (``CLAUDE.md`` § Traps).  Nothing here
prevents that by checking; it is prevented by *where* the question is asked —
above the hotkey listener, the models, the microphone and the start-up sweep,
so there is nothing built yet that could speak to the desktop at all.
"""
from __future__ import annotations

import asyncio
import logging

from dbus_fast import NameFlag, RequestNameReply

from tersio.exception_text import exception_text

logger = logging.getLogger(__name__)

#: **This name is the lock**, and it is defined here because of that.
#:
#: It is spelled ``FocusGuard`` for history, not for meaning: the first focus
#: guard claimed it first, and every Tersio ever built claims it.  **Renaming it
#: silently turns the refusal off** — a Tersio built before GitHub issue #11
#: claims this name and no other, so a new name would look at an older running
#: instance and see an empty desktop (§ The name, above).  That focus guard
#: (``tersio/desktop/``) borrows it as the address its desktop
#: hook calls back to; a focus guard for another desktop must not take it with it,
#: and nothing may move it out of this module (GitHub issue #98).
SERVICE_NAME = "org.tersio.FocusGuard"

#: How long to wait for the bus to answer the claim.  The same bound the
#: focus guard puts on the same call and for the same reason: an
#: unanswered D-Bus call has no timeout of its own, and a start-up that waits
#: for ever is the failure this module exists to prevent, in another form.
#: Exceeding it is an unknown answer, and an unknown answer starts Tersio.
_CALL_TIMEOUT_S = 1.0

#: What the user is told, in the log and on the card alike — one string, so the
#: two can never say different things.
#:
#: Long, because the card that carries it is raised with no expiry and this is
#: the whole of "discoverable without a terminal" for a refusal: the process
#: saying it is gone a moment later.  It has to say what happened, why it
#: matters, and which of the two Tersios the user still has.
ALREADY_RUNNING = (
    "Tersio is already running, so this second one has stopped. Two of them "
    "share one microphone and both answer every hotkey press, which delivers "
    "each dictation twice. The Tersio that was already running is untouched "
    "and still answers its keys."
)


async def claim(bus: object) -> bool:
    """Take the name that says "a Tersio is running here", if it is free.

    Returns whether this process may go on starting.  **True on every answer
    but one**: it owns the name, it already owned the name, or the question
    could not be asked at all.  False means the name is held by somebody else,
    which on this desktop means another Tersio.

    Never raises.  A start-up cannot be ended by the check that was meant to
    protect it, and every way this call can fail is a fact that went missing
    rather than a second instance being found.
    """
    try:
        reply = await asyncio.wait_for(
            bus.request_name(SERVICE_NAME, NameFlag.DO_NOT_QUEUE),  # type: ignore[attr-defined]
            timeout=_CALL_TIMEOUT_S,
        )
    except Exception as exc:  # noqa: BLE001 — unknown is not taken
        logger.warning(
            "could not tell whether another Tersio is running: the bus did not "
            "answer a claim on %s (%s). Starting anyway — an unknown answer is "
            "not a second Tersio, and refusing on one would stop a Tersio that "
            "has done nothing wrong.",
            SERVICE_NAME,
            exception_text(exc),
        )
        return True

    # `request_name` does NOT raise when the name is taken — it answers, and
    # discarding the answer is exactly the defect once found in the focus
    # guard: it requested the name, ignored the reply, and served happily as
    # second in the queue while another process owned the name (the v1 plan's
    # Phase 5 review, 2026-08-20).  DO_NOT_QUEUE turns "you may inherit it later" into an answer this
    # process can act on now; without the flag, IN_QUEUE would arrive and mean
    # a wait a start-up cannot make.
    if reply in (RequestNameReply.PRIMARY_OWNER, RequestNameReply.ALREADY_OWNER):
        return True

    logger.debug("the bus answered %s for %s", reply.name, SERVICE_NAME)
    return False


__all__ = ["ALREADY_RUNNING", "SERVICE_NAME", "claim"]
