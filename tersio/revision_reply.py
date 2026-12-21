"""The revision's reply reader: an engine's answer, placed as one kind.

A revision's reply always names its kind (spec #624 § The engine and the
prompt, decided on #623).  There are three: a **revised text**, a **refusal**
naming one of six cases, and **nothing to change**.  A reply that names no
kind, an unknown kind or an unknown case, that strays outside the shape below,
or that was cut at the reply ceiling, is **broken**: it is told as the
unusable-answer failure and its words are never shown.  A later kind is an
addition to this module, not a change of form.

This is also the reader the revision bench sorts replies with, and its
*broken* is the bench's count 7b, part of the hard bar
(``docs/revision-bench.md`` § The seven counts).

The shape
---------
The first line names the kind::

    KIND: revised
    <<<REVISED>>>the revised text, exactly<<<END REVISED>>>

    KIND: refusal
    CASE: one_part
    PART: the words of the instruction that cannot be done

    KIND: nothing_to_change

``PART`` is allowed on ``one_part`` only, and is optional there: without a
part found in the instruction, the box shows the message without the quote
anyway.  A field named twice is broken.  Plain lines,
not JSON: a JSON string needs every quote and line break escaped, and a model
escaping a page character for character is a source of broken form.  Anything
before the kind line (a preamble), after the end marker (a note), between the
kind line and the start marker, or after a refusal's or nothing-to-change's
own lines is broken.  Key and kind words are read without regard to case or
surrounding spaces; their meaning is not in doubt.

The quoted part
---------------
**A part is kept only when those exact words are in the user's own
instruction** (spec #624 § The engine and the prompt, story 49).  Free text
from the engine could otherwise carry words from the marked text onto the
screen as Tersio's.  Surrounding spaces and quote marks are trimmed before the
comparison, and the words must stand whole in the instruction (``ate it`` is
not found in ``translate it``); nothing else is forgiven, case included.  A part not found is
dropped and the refusal stands: the message is then shown without the quote.

Nothing here reaches a network, a key or a prompt; values go in, a kind comes
out.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: The labels of the reply's lines.  The prompt teaches them from here.
LABEL_KIND = "KIND"
LABEL_CASE = "CASE"
LABEL_PART = "PART"

#: The words of the kind line, one per kind.  Spelled as the bench's
#: ``expect`` field spells them (``docs/revision-bench.md`` § A case).
KIND_REVISED = "revised"
KIND_REFUSAL = "refusal"
KIND_NOTHING_TO_CHANGE = "nothing_to_change"

#: The six refusal cases, named as ``docs/revision-bench.md`` names them.
#: Tersio shows fixed words for each (spec #624 § Every message, fixed).
REFUSAL_CASES = frozenset(
    {"does_not_fit", "two_readings", "one_part", "question", "new_text", "empty_result"}
)

#: The one case whose refusal may name a part of the instruction.
CASE_ONE_PART = "one_part"

#: The markers round a revised text in the reply.
REVISED_START = "<<<REVISED>>>"
REVISED_END = "<<<END REVISED>>>"

#: Why a reply is broken.  Each is told to the user the same way (*The
#: engine's answer could not be used*); the reason is for the log, the
#: record and the bench.
BROKEN_MISSING_KIND = "missing_kind"
BROKEN_UNKNOWN_KIND = "unknown_kind"
BROKEN_UNKNOWN_CASE = "unknown_case"
BROKEN_MALFORMED = "malformed"
BROKEN_CUT = "cut"
#: The engine answered with nothing that could be read as a reply at all: no
#: text, a body that is not the expected JSON, or a stop of the provider's
#: own (a safety stop, not one of the revision's refusals).  Set by
#: :meth:`tersio.cleanup.Cleaner.revise`, which is where it is known.
BROKEN_UNUSABLE = "unusable"


@dataclass(frozen=True)
class Revised:
    """The engine revised the text; *text* is what came back, verbatim."""

    text: str


@dataclass(frozen=True)
class Refusal:
    """The engine declined, naming *case*; *part* only when found in the instruction."""

    case: str
    part: str | None


@dataclass(frozen=True)
class NothingToChange:
    """The text already is as the instruction asks."""


@dataclass(frozen=True)
class Broken:
    """A reply that cannot be used, and why (one of the ``BROKEN_*`` words)."""

    reason: str


RevisionReply = Revised | Refusal | NothingToChange | Broken

_KIND_LINE = re.compile(rf"\s*{LABEL_KIND}\s*:(?P<value>[^\n]*)", re.IGNORECASE)
_FIELD_LINE = re.compile(
    rf"\s*(?P<key>{LABEL_CASE}|{LABEL_PART})\s*:(?P<value>.*)", re.IGNORECASE
)

#: Quote marks a model may put round a part; never part of the words.
_QUOTE_MARKS = "\"'“”‘’«»„"


def read_revision_reply(reply: str, *, instruction: str, cut: bool = False) -> RevisionReply:
    """Place *reply* as one kind of answer to a revision of *instruction*.

    *cut* says the reply stopped at the reply ceiling; such a reply is broken
    however well its front reads, because it is the front of an answer.
    """
    if cut:
        return Broken(BROKEN_CUT)

    head, _, rest = reply.lstrip().partition("\n")
    match = _KIND_LINE.fullmatch(head)
    if match is None:
        return Broken(BROKEN_MISSING_KIND)

    kind = match.group("value").strip().lower()
    if kind == KIND_REVISED:
        return _read_revised(rest)
    if kind == KIND_NOTHING_TO_CHANGE:
        return NothingToChange() if not rest.strip() else Broken(BROKEN_MALFORMED)
    if kind == KIND_REFUSAL:
        return _read_refusal(rest, instruction)
    return Broken(BROKEN_UNKNOWN_KIND)


def _read_revised(rest: str) -> RevisionReply:
    """The text between the markers, or broken when anything else is there."""
    before, start, after_start = rest.partition(REVISED_START)
    body, end, after = after_start.rpartition(REVISED_END)
    if not start or not end or before.strip() or after.strip():
        return Broken(BROKEN_MALFORMED)
    # A line break inside *both* markers is the markers' layout: a model that
    # puts each marker on a line of its own means the text between them.  A
    # break on one side only is the text's own, and stays.
    if body.startswith("\n") and body.endswith("\n") and len(body) > 1:
        body = body[1:-1]
    if not body.strip():
        return Broken(BROKEN_MALFORMED)
    return Revised(body)


def _read_refusal(rest: str, instruction: str) -> RevisionReply:
    """The case and, for ``one_part``, the part, or broken."""
    fields: dict[str, str] = {}
    for line in rest.splitlines():
        if not line.strip():
            continue
        match = _FIELD_LINE.fullmatch(line)
        if match is None:
            return Broken(BROKEN_MALFORMED)
        key = match.group("key").upper()
        if key in fields:
            return Broken(BROKEN_MALFORMED)
        fields[key] = match.group("value")

    if LABEL_CASE not in fields:
        return Broken(BROKEN_MALFORMED)
    case = fields[LABEL_CASE].strip().lower()
    if case not in REFUSAL_CASES:
        return Broken(BROKEN_UNKNOWN_CASE)
    if LABEL_PART in fields and case != CASE_ONE_PART:
        return Broken(BROKEN_MALFORMED)
    return Refusal(case, _part_in_instruction(fields.get(LABEL_PART), instruction))


def _part_in_instruction(part: str | None, instruction: str) -> str | None:
    """*part*, trimmed, when those exact words stand whole in *instruction*; else ``None``."""
    if part is None:
        return None
    words = part.strip().strip(_QUOTE_MARKS).strip()
    if words and re.search(rf"(?<!\w){re.escape(words)}(?!\w)", instruction):
        return words
    return None
