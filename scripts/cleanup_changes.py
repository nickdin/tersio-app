"""What a cleanup did to the text, beyond how many words it got wrong.

A lower word-error count is not on its own an improvement, and that finding is
what the cleanup bench exists for.  Measured 2026-08-23: a repair-oriented
prompt turned *"Åva Sööteräksmörgås"* into *"[a first name]s höststransportörmussa"*
(the name, a real person's, left out of this quote, GitHub issue #358) — the
**same** error count, but obvious damage became plausible damage.  A score that
only counts words calls those two outcomes equal, and the second is far worse:
nobody rereads a sentence that looks fine.

So this module counts three other things, each a different way a cleanup can
make text worse while the word count improves.  What each one means, and where
each one is deliberately imprecise, is written down in ``docs/cleanup-bench.md``
— that file is the committed definition of a good cleanup and this module is
what measures against it.

**Changed quantities.**  A number, time, date or amount whose *value* differs
between the raw text and the cleaned one.  This is GitHub issue #24's defect —
*halv tre* came back as *halv tio* — and it is the single most dangerous thing
a cleanup does, because the sentence still reads correctly.  Counted as a
lower bound: only quantities this module can read are compared, and
:data:`tersio.quantities._NUMBER_WORDS` is a small table.  A quantity spelled
in a way the table does not know is invisible here, so a count of zero means
*none was seen*, not *none happened*.  That direction is chosen deliberately,
and it is the opposite of :mod:`scripts.wordscore`, whose count is an upper
bound — the two are stated in the report so neither is read as the other.

**Invented words.**  A word in the cleaned text that is in neither the raw
transcription nor the script the clip was read from.  This is the shape the
tuned prompt's invariant rules already forbid, found on roughly one dictation
in ten in the 164-dictation pass behind them, and a candidate prompt that
loosens those rules brings it straight back.

**Dropped content.**  A word that was in the raw and is in the cleaned **not at
all**.  Fillers and repetitions are both excluded, because removing them is the
cleanup's job: fillers by the list at :data:`_FILLERS`, repetitions by asking
whether any copy of the word survived rather than whether every copy did.  A
**run** of three or more dropped words in a row is reported separately as a
dropped clause: one word gone is usually tidying, five in a row is a sentence
the speaker said and no longer has.

The reading of numbers themselves is not here.  It moved to
:mod:`tersio.quantities` on 2026-08-27 so that the live dictation path could
mark a box with the same table this column counts against (GitHub issue #24) —
the block below where it used to be says why one copy rather than two.

Nothing here calls anything.  It reads two strings and returns a dataclass.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from scripts import wordscore
from tersio.quantities import compare as compare_quantities
from tersio.quantities import quantities

# ---------------------------------------------------------------------------
# Quantities — numbers, times, dates and amounts, compared by value
# ---------------------------------------------------------------------------
#
# Read by :mod:`tersio.quantities`, which is where the table and the comparison
# live.  They moved there on 2026-08-27 for GitHub issue #24, which needed the
# same reading on the live dictation path: the guard that marks a box and this
# column of the bench report are the same question asked twice, and a number
# word the table cannot read blinds both of them for the same reason.  That is
# the case ``CLAUDE.md`` § Segregate's counterweight does **not** cover — two
# copies that must change together — so there is one.
#
# The direction is the app first and the bench second, because the app must not
# depend on the bench harness.  Nothing in :mod:`tersio.quantities` imports
# anything but the standard library, so importing it here still costs no sound
# card, no model and no network client.
#
# ``quantities`` is imported above rather than defined here, so
# ``scripts.cleanup_changes.quantities`` still names the same function it always
# did and ``__all__`` still exports it.  Everything below is the bench's own and
# stays here.

# ---------------------------------------------------------------------------
# Dropped content — what the speaker said and no longer has
# ---------------------------------------------------------------------------

#: The words a cleanup is *supposed* to remove, so their removal is not counted
#: as dropped content.  Swedish filler and hedging words, plus the handful of
#: English ones, taken from what the prompt's polish dial names.  This is data
#: about Swedish speech and stays Swedish (``CLAUDE.md`` § Do not translate
#: these).
#:
#: The list being short is safe in one direction only: a filler that is missing
#: from it is reported as dropped content, which is a false alarm a reader can
#: dismiss.  A real word added to it would hide a real loss, so nothing goes in
#: here that can carry meaning on its own.
_FILLERS = frozenset({
    "öh", "eh", "ehm", "öhm", "hmm", "mm", "asså", "alltså", "liksom", "typ",
    "ba", "bara", "va", "väl", "ju", "nämen", "aa", "ja", "jo", "så",
    "um", "uh", "erm", "like", "yeah", "okay", "ok", "well", "just", "actually",
})


def _content_words(text: str) -> list[str]:
    """*text* as words, with the fillers taken out.

    Split by :func:`scripts.wordscore.words` so the bench counts words the same
    way everywhere: one splitter, one idea of what a word is, and a hyphenated
    compound stays one word in both places.
    """
    return [word for word in wordscore.words(text) if word not in _FILLERS]


#: A dropped run this long or longer is reported as a dropped clause.  Three,
#: because one or two words gone is nearly always the tidying the cleanup was
#: asked for, and three consecutive content words is the shortest thing that
#: reads as a statement the speaker made.  It is a threshold in the definition
#: of good, so it lives in ``docs/cleanup-bench.md`` as well as here, and
#: moving it is a commit with a reason rather than a tuning knob.
CLAUSE_WORDS = 3


@dataclass(frozen=True)
class Changes:
    """What one cleanup did to one dictation, beyond getting words wrong."""

    #: Quantities in the raw that the cleaned text no longer has, by value.
    quantities_lost: list[str] = field(default_factory=list)
    #: Quantities in the cleaned text that the raw did not have, by value.
    quantities_gained: list[str] = field(default_factory=list)
    #: Words in the cleaned text that are in neither the raw nor the script.
    invented: list[str] = field(default_factory=list)
    #: Content words in the raw that the cleaned text does not have.
    dropped: list[str] = field(default_factory=list)
    #: Runs of :data:`CLAUSE_WORDS` or more dropped words, each as one string.
    dropped_clauses: list[str] = field(default_factory=list)
    #: How many quantity values moved, counted once per value rather than once
    #: per list entry.  A value that was lost *and* a value that was gained is
    #: one change, not two: *halv tre* → *halv tio* is one wrong time, and
    #: counting it twice would make the most dangerous column in the report
    #: exaggerate by a factor of two whenever the cleanup replaced rather than
    #: deleted.  Stored rather than derived from the two lists, because
    #: :func:`total` adds several dictations together and ``max`` over the
    #: pooled lists would hide a run where one dictation lost a value and
    #: another gained one.
    quantities_changed: int = 0

    @property
    def clean(self) -> bool:
        """True when this cleanup changed no value, invented nothing and dropped nothing."""
        return not (
            self.quantities_lost
            or self.quantities_gained
            or self.invented
            or self.dropped
        )


def _gone(raw_words: list[str], cleaned_words: list[str]) -> list[str]:
    """Raw content words the cleaned text does not have **at all**, in raw order.

    *Entirely* absent, rather than absent one copy of.  Collapsing a stutter —
    *"jag jag tänkte"* into *"jag tänkte"* — is the repetition removal the
    cleanup was asked for, and a multiset comparison would report every one of
    them as lost content.  A word that survives once has not been dropped; a
    word with no copy left has.

    Listed once each, in the order the raw said them, so the report reads as a
    list of things that are gone rather than as a tally.
    """
    present = set(cleaned_words)
    seen: set[str] = set()
    gone: list[str] = []
    for word in raw_words:
        if word not in present and word not in seen:
            seen.add(word)
            gone.append(word)
    return gone


def _dropped_runs(raw_words: list[str], cleaned_words: list[str]) -> list[str]:
    """Runs of consecutive raw words that are entirely gone from the cleaned text.

    Same rule as :func:`_gone`, read positionally: consecutive misses join into
    one run, so a whole clause removed reads as a clause rather than as six
    unrelated words.
    """
    present = set(cleaned_words)
    runs: list[list[str]] = []
    current: list[str] = []
    for word in raw_words:
        if word in present:
            if current:
                runs.append(current)
                current = []
        else:
            current.append(word)
    if current:
        runs.append(current)
    return [" ".join(run) for run in runs if len(run) >= CLAUSE_WORDS]


def changes(raw: str, cleaned: str, said: str | None = None) -> Changes:
    """Everything this bench counts about one raw-to-cleaned pair.

    Parameters
    ----------
    raw:
        What the transcription said before the cleanup — the only text the
        cleanup was given, so it is the yardstick for what may be dropped.
    cleaned:
        What the cleanup returned.
    said:
        The script the clip was read from, when there is one.  It widens what
        counts as *not invented*: a word the model put back that the speaker
        genuinely said is a repair, not an invention, and only the script can
        tell the two apart.  ``None`` where no script exists — then every word
        the raw did not have is counted as invented, which is the pessimistic
        reading and is stated as such in the report.
    """
    raw_content = _content_words(raw)
    cleaned_content = _content_words(cleaned)
    moved = compare_quantities(raw, cleaned)

    known = set(wordscore.words(raw)) | set(wordscore.words(said or ""))
    invented: list[str] = []
    for word in wordscore.words(cleaned):
        if word not in known and word not in invented:
            invented.append(word)

    return Changes(
        quantities_lost=moved.lost,
        quantities_gained=moved.gained,
        invented=invented,
        dropped=_gone(raw_content, cleaned_content),
        dropped_clauses=_dropped_runs(raw_content, cleaned_content),
        quantities_changed=moved.changed,
    )


def total(all_changes: list[Changes]) -> Changes:
    """Every dictation's changes added into one, for a variant's line in the table."""
    return Changes(
        quantities_lost=[value for c in all_changes for value in c.quantities_lost],
        quantities_gained=[value for c in all_changes for value in c.quantities_gained],
        invented=[word for c in all_changes for word in c.invented],
        dropped=[word for c in all_changes for word in c.dropped],
        dropped_clauses=[clause for c in all_changes for clause in c.dropped_clauses],
        quantities_changed=sum(c.quantities_changed for c in all_changes),
    )


__all__ = ["CLAUSE_WORDS", "Changes", "changes", "quantities", "total"]
