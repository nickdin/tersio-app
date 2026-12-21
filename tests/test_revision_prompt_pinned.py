"""The revision prompt Nicklas approved is pinned (ticket #631).

The revision's prompt shipped on 2026-12-14 with Nicklas's yes, after the
revision bench met its hard bar on 59 open and 16 held-back cases (report:
``docs/research/revision-bench-2026-12-14.md``; the prompt as of commit
3ac0f3d).  ``docs/revision-bench.md`` § After shipping: every later change to
it is measured on the same bench and ships only with his yes.  These pins make
a change impossible to land by accident: changing a word turns them red, and
the new checksums belong in the same commit as the new report and his yes.

Two things were measured together and are pinned together: the system prompt
:data:`~tersio.revision_prompt.REVISION_PROMPT`, and the framing
:func:`~tersio.revision_prompt.build_revision_user_prompt` puts round the text
and the instruction (its order and its words were part of what the bench
tuned).  The framing's marker code is made fresh per request, so it is
replaced by ``CODE`` before the checksum is taken.
"""

from __future__ import annotations

import hashlib
import re

from tersio.revision_prompt import REVISION_PROMPT, build_revision_user_prompt

#: SHA-256 of :data:`REVISION_PROMPT` as measured and approved (3ac0f3d).
APPROVED_PROMPT_SHA256 = "e296b1ccae977fdf4664e5dd5728a7b6cee6a8e4ea4e44cdb8256769ac24ab93"

#: SHA-256 of the framing of the text ``Hej.`` and the instruction
#: ``gör det kortare``, its code replaced by ``CODE``, as measured (3ac0f3d).
APPROVED_FRAMING_SHA256 = "b71ad9e2f79684e0cf6348b469ff7f52fd9db0e20231ad1c673132f174f817f3"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_the_revision_prompt_is_the_one_approved() -> None:
    """Break: any edit to the revision prompt's words, however small, landing
    without the bench and Nicklas's yes (docs/revision-bench.md § After
    shipping)."""
    assert _sha(REVISION_PROMPT) == APPROVED_PROMPT_SHA256


def test_the_framing_is_the_one_approved() -> None:
    """Break: the user message reordered (the instruction back before the
    text) or its lead reworded, either of which the bench measured as letting
    a forged marker or a misheard name through (#631)."""
    framed = build_revision_user_prompt("Hej.", "gör det kortare")
    code = re.search(r"<<<TEXT ([0-9a-f]+)>>>", framed).group(1)

    assert _sha(framed.replace(code, "CODE")) == APPROVED_FRAMING_SHA256
