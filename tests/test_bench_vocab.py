"""The word-list bench's bookkeeping — no model is loaded here.

:mod:`scripts.bench_vocab` answers GitHub issue #1's question by running two
real Whisper models over Nicklas's own clips, which no test may do.  What is
testable is everything around that: which clips the run selects, the shape of
the word list it feeds the models, and the table it prints — because that table
is what gets posted on the ticket as the evidence, and a table that mislabels a
column would misreport a decision.

**A run that did not finish is the same failure in a quieter form** (GitHub
issue #92), so it has its own block below: an absent measurement must read as
absent rather than as a zero, and the table must say it is partial.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from scripts import bench_vocab
from scripts.clip_corpus import SCRIPTS_BY_LANGUAGE
from scripts.clipstore import write_clip


def _clips(tmp_path: Path) -> Path:
    """Three clips on disk: two Swedish with scripts, one English."""
    audio = np.zeros(16_000, dtype=np.float32)
    write_clip(tmp_path, 1, audio, said="hej på dig", language="sv")
    write_clip(tmp_path, 2, audio, said="hello there", language="en")
    write_clip(tmp_path, 3, audio, said="god morgon", language="sv")
    return tmp_path


# ----------------------------------------------------------------------
# Which clips are measured
# ----------------------------------------------------------------------


def test_only_swedish_clips_are_measured(tmp_path: Path) -> None:
    """The list is Swedish-clip vocabulary and the model under test is the Swedish one."""
    assert [c.clip_id for c in bench_vocab.swedish_clips(_clips(tmp_path))] == [
        "clip-01",
        "clip-03",
    ]


def test_a_clip_with_no_language_written_down_is_left_out(tmp_path: Path) -> None:
    """Unknown is not Swedish — the same rule the router turns on."""
    write_clip(tmp_path, 1, np.zeros(16_000, dtype=np.float32), said="hej")
    assert bench_vocab.swedish_clips(tmp_path) == []


def test_a_clip_with_no_script_is_left_out(tmp_path: Path) -> None:
    """An unscored clip contributes no word error, and counting it as zero would flatter."""
    write_clip(tmp_path, 1, np.zeros(16_000, dtype=np.float32), language="sv")
    assert bench_vocab.swedish_clips(tmp_path) == []


# ----------------------------------------------------------------------
# The word list
# ----------------------------------------------------------------------


def test_the_word_list_holds_no_duplicates() -> None:
    """A repeated entry is a longer prompt buying nothing."""
    assert len(bench_vocab.VOCABULARY) == len(set(bench_vocab.VOCABULARY))


def test_both_prompted_conditions_send_the_same_words() -> None:
    """The conditions differ in *where* the words go, and in nothing else."""
    prompted = [
        kwargs
        for name, kwargs in bench_vocab.CONDITIONS
        if name in ("initial_prompt", "hotwords")
    ]
    assert len(prompted) == 2
    assert {tuple(kwargs["vocabulary"]) for kwargs in prompted} == {
        tuple(bench_vocab.VOCABULARY)
    }
    assert len({kwargs["hints_as"] for kwargs in prompted}) == 2


def test_the_unprompted_condition_passes_no_word_list() -> None:
    """`none` has to be the call Tersio made before this ticket, or it is not a baseline."""
    assert dict(bench_vocab.CONDITIONS)["none"] == {}


# ----------------------------------------------------------------------
# The table that gets posted on the ticket
# ----------------------------------------------------------------------


def _record(model: str, condition: str, clip_id: str, errors: int, words: int = 10) -> dict:
    return {
        "model": model,
        "model_id": bench_vocab.MODELS[model],
        "condition": condition,
        "clip_id": clip_id,
        "said": "hej",
        "heard": "hej",
        "errors": errors,
        "reference_words": words,
    }


def test_the_table_totals_every_condition(tmp_path: Path) -> None:
    clips = bench_vocab.swedish_clips(_clips(tmp_path))
    records = [
        _record("kb-small", "none", "clip-01", 3),
        _record("kb-small", "none", "clip-03", 2),
        _record("kb-small", "initial_prompt", "clip-01", 1),
        _record("kb-small", "initial_prompt", "clip-03", 0),
        _record("kb-small", "hotwords", "clip-01", 2),
        _record("kb-small", "hotwords", "clip-03", 2),
        _record("kb-small", "control", "clip-01", 4),
        _record("kb-small", "control", "clip-03", 1),
    ]

    table = bench_vocab.render(records, clips)

    # The full header, closed with its final pipe — a substring check that
    # stopped one column short passed while the decoy column was wrong (wave
    # review of 5c2ee36..HEAD, 2026-08-27), and the decoy is the column the
    # ticket's whole conclusion rests on.
    assert "| clip | words | none | initial_prompt | hotwords | control |" in table
    assert "| clip-01 | 10 | 3 | 1 | 2 | 4 |" in table
    assert (
        "| **total** | **20** | **5** (25.0%) | **1** (5.0%) | **4** (20.0%) "
        "| **5** (25.0%) |" in table
    )


def test_a_model_that_was_not_run_gets_no_row(tmp_path: Path) -> None:
    """A half-finished run must not print a model's name over an empty table."""
    clips = bench_vocab.swedish_clips(_clips(tmp_path))
    table = bench_vocab.render([_record("kb-small", "none", "clip-01", 1)], clips)
    assert "stock-small" not in table


# ----------------------------------------------------------------------
# A run that did not finish
# ----------------------------------------------------------------------
#
# GitHub issue #92.  This table is posted on a ticket as the evidence, so a run
# that died halfway must not render as a full table with zeroes in it.  A zero
# in the ``words`` column is a clip with a script nobody counted; a zero in an
# errors column is a perfect transcription.  Neither is "not measured".


def _all_conditions(model: str, clip_id: str, errors: int = 1) -> list[dict]:
    return [_record(model, name, clip_id, errors) for name, _kwargs in bench_vocab.CONDITIONS]


def test_a_clip_no_condition_recorded_has_no_word_count(tmp_path: Path) -> None:
    """It printed ``0`` words beside four dashes, and the 0 was not a measurement."""
    clips = bench_vocab.swedish_clips(_clips(tmp_path))
    table = bench_vocab.render(_all_conditions("kb-small", "clip-01", 3), clips)
    assert "| clip-03 | — | — | — | — | — |" in table
    assert "| clip-03 | 0 " not in table


def test_the_totals_word_count_survives_a_missing_condition(tmp_path: Path) -> None:
    """It read the first condition alone, so a missing `none` claimed 0 words.

    The other three columns showed real counts against real words at the same
    time, each rate computed against its own denominator.
    """
    clips = bench_vocab.swedish_clips(_clips(tmp_path))
    records = [
        _record("kb-small", condition, clip_id, 1)
        for condition in ("initial_prompt", "hotwords", "control")
        for clip_id in ("clip-01", "clip-03")
    ]
    table = bench_vocab.render(records, clips)
    assert "| **total** | **20** |" in table


def test_a_condition_nothing_was_measured_under_totals_as_absent(tmp_path: Path) -> None:
    """``**0** (—)`` reads as a column that got everything right."""
    clips = bench_vocab.swedish_clips(_clips(tmp_path))
    records = [
        _record("kb-small", condition, clip_id, 1)
        for condition in ("initial_prompt", "hotwords", "control")
        for clip_id in ("clip-01", "clip-03")
    ]
    table = bench_vocab.render(records, clips)
    assert "| **total** | **20** | — | **2** (10.0%) | **2** (10.0%) | **2** (10.0%) |" in table


def test_a_partial_run_says_it_is_partial_and_names_what_is_missing(tmp_path: Path) -> None:
    clips = bench_vocab.swedish_clips(_clips(tmp_path))
    records = [
        _record("kb-small", condition, "clip-01", 1)
        for condition in ("none", "initial_prompt", "hotwords")
    ]
    table = bench_vocab.render(records, clips)
    assert "Partial run" in table
    assert "`none` is missing 1 of 2" in table
    assert "`control` is missing 2 of 2" in table


def test_a_complete_run_says_nothing_about_being_partial(tmp_path: Path) -> None:
    """The warning has to be absent from a full run, or it stops meaning anything."""
    clips = bench_vocab.swedish_clips(_clips(tmp_path))
    records = _all_conditions("kb-small", "clip-01", 3) + _all_conditions("kb-small", "clip-03", 2)
    assert "Partial run" not in bench_vocab.render(records, clips)


# ----------------------------------------------------------------------
# The control list
# ----------------------------------------------------------------------


def test_the_control_list_shares_no_word_with_the_real_one() -> None:
    """A shared word would make the control a partial answer key, not a control."""
    real = {word for entry in bench_vocab.VOCABULARY for word in entry.casefold().split()}
    decoy = {word for entry in bench_vocab.CONTROL_VOCABULARY for word in entry.casefold().split()}
    assert real & decoy == set()


def test_the_control_list_is_the_same_size_as_the_real_one() -> None:
    """A shorter decoy would be a shorter prompt, which is a second thing changed."""
    assert len(bench_vocab.CONTROL_VOCABULARY) == len(bench_vocab.VOCABULARY)


def test_the_control_is_delivered_the_same_way_as_the_real_list() -> None:
    """Otherwise the control answers a question about delivery, not about the words."""
    conditions = dict(bench_vocab.CONDITIONS)
    assert conditions["control"]["hints_as"] == conditions["hotwords"]["hints_as"]


def test_no_control_word_appears_in_any_clip_script() -> None:
    """A control word the audio says is a real hint, so the control stops being one.

    A substring match, not a whole-word one: a script can hold a word inside a
    compound (*Kubernetes-klustret*, or *flag* in *flagga*).  The scripts are
    read from the corpus itself, every language of it, so a script added later
    is checked too.
    """
    scripts = [script.casefold() for texts in SCRIPTS_BY_LANGUAGE.values() for script in texts]
    decoy = {word for entry in bench_vocab.CONTROL_VOCABULARY for word in entry.casefold().split()}
    spoken = {word for word in decoy for script in scripts if word in script}
    assert spoken == set()
