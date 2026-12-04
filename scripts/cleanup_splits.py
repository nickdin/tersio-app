"""Which cases the cleanup bench may tune on, and which it may only be judged by.

A bench that reports one number over one set of cases cannot tell an
improvement from a memorisation.  Every case therefore carries a **split**:
``tune`` for the cases a variant may be developed against, ``holdout`` for the
ones kept back to confirm it.  :mod:`scripts.bench_cleanup_report` prints the
two side by side and refuses to call a variant better when only the tuning
column moved (GitHub issue #26, and ``docs/cleanup-bench.md`` § The splits).

**The split is stored beside the case, never computed here.**  A rule applied
at run time would move a case to the other side the moment the rule, the case
order or the case count changed, and every one of those looks identical to
progress from inside the loop.  So a clip's split is a ``.split`` file next to
its audio and a corpus entry's split is a ``"split"`` key in
``tests/cleanup_corpus.py`` — both written by hand, both read here.

**Nothing in this module writes a split, and that is the point.**  The bench
must not be able to move a case between splits: whatever proposes a change may
not move the standard it is judged by.  Changing a split is a commit of its
own, made by a person, with its own reason.
:func:`scripts.bench_cleanup.written_splits_are_impossible` is not a function —
the guard is a test, ``test_cleanup_splits.py``, which reads every bench module
as text and fails if one of them writes to a split.

**A case with no split is not in either column.**  It is reported as
*unassigned* and scored in neither, because putting it in ``tune`` by default
would grow the tuning set silently and putting it in ``holdout`` would let a
case nobody chose decide a verdict.  The report names them so the omission is
fixed by a person rather than absorbed.

**The report scores by the sidecar as it is today**, not by the split a result
record stored when it was measured — ``docs/cleanup-bench.md`` § The splits,
GitHub issue #292.
"""

from __future__ import annotations

from pathlib import Path

#: The cases a variant may be developed against.
TUNE = "tune"

#: The cases kept back.  A variant is *confirmed* by these and by nothing else.
HOLDOUT = "holdout"

#: The only two splits there are.  A third would need a reason and a place in
#: the report; a typo must not be able to invent one.
SPLITS = (TUNE, HOLDOUT)

#: What a case with no split recorded is called in the report.  Not a split —
#: it is the absence of one, and it is scored in neither column.
UNASSIGNED = "unassigned"

#: The sidecar naming a clip's split, beside ``clip-01.wav`` and
#: ``clip-01.txt``.  Its own file for the same reason ``.lang`` is
#: (:mod:`scripts.clipstore`): the ``.txt`` is compared word for word against a
#: transcription and anything else in it would corrupt the comparison.
SPLIT_SUFFIX = ".split"


class SplitError(Exception):
    """A split was recorded as something that is not a split."""


def normalise(value: object, *, where: str) -> str | None:
    """*value* as one of :data:`SPLITS`, or ``None`` when nothing was recorded.

    A missing split is ``None`` — an absence, which the report names.  A split
    that is *present and unrecognised* is an error naming *where* it was found,
    because it is a typo in a decision somebody made deliberately: ``"hold-out"``
    silently read as unassigned would quietly shrink the held-out set, which is
    exactly the way a bar moves while a score climbs.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        raise SplitError(f"{where}: split must be a string, got {type(value).__name__}")
    text = value.strip().lower()
    if not text:
        return None
    if text not in SPLITS:
        raise SplitError(f"{where}: unknown split {value!r} — expected {' or '.join(SPLITS)}")
    return text


def corpus_split(entry: dict) -> str | None:
    """The split recorded on one ``tests/cleanup_corpus.py`` entry.

    The corpus is committed, so its splits are committed with it — a literal
    ``"split"`` key on each case rather than a file beside it.  That keeps the
    decision in the same review as the case it belongs to, and it adds no
    dictation text to the repository that the corpus does not already carry.
    """
    return normalise(entry.get("split"), where=f"corpus entry {entry.get('id', '<no id>')!r}")


def clip_split(clip_id: str, directory: Path) -> str | None:
    """The split recorded beside clip *clip_id* in *directory*.

    ``clips/`` is gitignored — it is Nicklas's own voice — so a clip's split
    lives there with it and is never committed.  No sidecar means no split, and
    the clip is reported as unassigned.
    """
    sidecar = directory / f"{clip_id}{SPLIT_SUFFIX}"
    if not sidecar.exists():
        return None
    return normalise(sidecar.read_text(encoding="utf-8"), where=str(sidecar))


def counts(splits: list[str | None]) -> dict[str, int]:
    """How many cases fall in each split, with the unassigned ones counted too.

    Every key is always present, including the zeroes: a report that printed
    ``holdout`` only when it was non-empty would look complete on a run that
    had no held-out set at all, which is the run whose verdict is worth least.
    """
    tally = {TUNE: 0, HOLDOUT: 0, UNASSIGNED: 0}
    for split in splits:
        tally[split or UNASSIGNED] += 1
    return tally


__all__ = [
    "HOLDOUT",
    "SPLITS",
    "SPLIT_SUFFIX",
    "SplitError",
    "TUNE",
    "UNASSIGNED",
    "clip_split",
    "corpus_split",
    "counts",
    "normalise",
]
