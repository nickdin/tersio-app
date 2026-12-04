"""The split markers, and the guarantee that the bench cannot move one.

Two different things are proved here, and the second is the one that matters.

The first is ordinary: a split reads back as what was written, an unknown word
is refused rather than absorbed, and every corpus entry carries one.

The second is that **nothing in the bench can write a split**.  That is the rule
the whole held-out arrangement rests on — whatever proposes a change must not be
able to move the standard it is judged by — and it is not the kind of rule a
unit test catches, because the failure is a line of code somebody adds later.
So :func:`test_no_bench_module_writes_a_split` reads every bench module as text
and fails on one that grows a write.  Text rather than behaviour, so no module
is imported and no GTK thread, network or clock is involved.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from cleanup_corpus import CORPUS
from scripts import cleanup_splits
from scripts.cleanup_splits import HOLDOUT, TUNE, UNASSIGNED, SplitError

_REPO = Path(__file__).resolve().parent.parent

#: Every module of the two benches.  Named rather than globbed, so a new bench
#: module is added here deliberately — a glob would let one arrive unguarded and
#: nothing would say so.
_BENCH_MODULES = (
    "scripts/bench_cleanup.py",
    "scripts/bench_cleanup_report.py",
    "scripts/bench_models.py",
    "scripts/bench_report.py",
    "scripts/benchfile.py",
    "scripts/cleanup_changes.py",
    "scripts/cleanup_splits.py",
    "scripts/cleanup_variants.py",
)


# ----------------------------------------------------------------------
# Reading a split
# ----------------------------------------------------------------------


@pytest.mark.parametrize("written", ["tune", "TUNE", " tune\n", "Tune"])
def test_a_split_reads_back_whatever_case_it_was_written_in(written: str) -> None:
    assert cleanup_splits.normalise(written, where="x") == TUNE


def test_nothing_recorded_is_no_split_rather_than_a_split() -> None:
    assert cleanup_splits.normalise(None, where="x") is None
    assert cleanup_splits.normalise("   ", where="x") is None


def test_an_unknown_split_is_refused_and_the_message_says_where() -> None:
    """``hold-out`` absorbed as unassigned would silently shrink the held-out set."""
    with pytest.raises(SplitError) as caught:
        cleanup_splits.normalise("hold-out", where="clips/clip-01.split")
    assert "clips/clip-01.split" in str(caught.value)
    assert "hold-out" in str(caught.value)


def test_a_split_that_is_not_a_string_is_refused() -> None:
    with pytest.raises(SplitError):
        cleanup_splits.normalise(1, where="x")


def test_a_clip_split_is_read_from_the_sidecar(tmp_path: Path) -> None:
    (tmp_path / "clip-01.split").write_text("holdout\n", encoding="utf-8")
    assert cleanup_splits.clip_split("clip-01", tmp_path) == HOLDOUT


def test_a_clip_with_no_sidecar_has_no_split(tmp_path: Path) -> None:
    assert cleanup_splits.clip_split("clip-99", tmp_path) is None


def test_counts_always_carries_all_three_keys() -> None:
    """A report that printed ``holdout`` only when non-empty would look complete."""
    tally = cleanup_splits.counts([TUNE, TUNE, None])
    assert tally == {TUNE: 2, HOLDOUT: 0, UNASSIGNED: 1}


# ----------------------------------------------------------------------
# The corpus carries splits
# ----------------------------------------------------------------------


def test_every_corpus_entry_carries_a_valid_split() -> None:
    missing = [entry["id"] for entry in CORPUS if cleanup_splits.corpus_split(entry) is None]
    assert missing == [], f"corpus entries with no split: {missing}"


def test_roughly_a_quarter_of_the_corpus_is_held_out() -> None:
    """A number, not a rule re-run: the split is a literal on each entry now.

    The bar is loose on purpose — this asserts that a held-out set *exists* and
    is neither trivial nor most of the corpus.  A future case assigned by hand
    is meant to move this figure without breaking the test.
    """
    held = [e["id"] for e in CORPUS if cleanup_splits.corpus_split(e) == HOLDOUT]
    assert 0.15 <= len(held) / len(CORPUS) <= 0.35, f"{len(held)} of {len(CORPUS)}"


def test_the_held_out_cases_are_spread_across_the_categories() -> None:
    """Held out from one category only would hide that category, not a quarter of the work."""
    categories = {
        entry["category"] for entry in CORPUS if cleanup_splits.corpus_split(entry) == HOLDOUT
    }
    assert len(categories) >= 5


# ----------------------------------------------------------------------
# The bench cannot move a case between splits
# ----------------------------------------------------------------------


#: A line that writes a split.  Two shapes: writing a ``.split`` file, and
#: assigning to a record's or an entry's ``split`` key.  Reading either is
#: fine and is what the bench does all day, so the patterns look for the
#: write side specifically.
_WRITES_A_SPLIT = (
    re.compile(r"""\.split['"]?\s*\)?\s*\.write_text"""),
    re.compile(r"""write_text\([^)]*\b(tune|holdout)\b"""),
    re.compile(r"""\[['"]split['"]\]\s*="""),
    re.compile(r"""\bSPLIT_SUFFIX\b[^\n]*write"""),
)


@pytest.mark.parametrize("module", _BENCH_MODULES)
def test_no_bench_module_writes_a_split(module: str) -> None:
    """Read as text: a module that grows a split write fails here, not in review.

    The bench proposes changes to the cleanup and is judged by the held-out
    cases.  A bench that could reassign a case could make any variant confirmed,
    and the report would look exactly the same.
    """
    source = (_REPO / module).read_text(encoding="utf-8")
    offenders = [
        f"{module}:{number}: {line.strip()}"
        for number, line in enumerate(source.splitlines(), 1)
        if any(pattern.search(line) for pattern in _WRITES_A_SPLIT)
    ]
    assert offenders == [], "a bench module writes a split:\n" + "\n".join(offenders)


def test_the_splits_module_offers_no_way_to_write_one() -> None:
    """Its public surface is four readers and a tally — no writer to reach for."""
    assert set(cleanup_splits.__all__) == {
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
    }
