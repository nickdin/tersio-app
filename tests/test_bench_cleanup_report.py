"""The rendering half — the verdicts, and the two words the whole split arrangement is for.

Three failures are what this file guards against, and all of them are silent.

**Ranking on word count alone.**  A variant that lowered the errors and raised
the damage would read as the winner, and the sentence it produced is worse:
obvious damage a reader catches has become plausible damage a reader does not.
That is the finding behind GitHub issue #26, so it is asserted rather than
assumed.

**Reporting a tuning win as a win.**  A variant that improved on the cases it
was developed against and not on the held-out ones has to be reported as **not
confirmed**, in those words.  Reported as a smaller win, a memorised
improvement gets shipped.

**Comparing two different populations without saying so.**  Three of the four
measures are absolute counts, so a variant whose cleanups failed on half its
clips has half the opportunity to do damage and reads as the winner on strictly
less evidence.  The verdict cell qualifies and the confirmation refuses — GitHub
issue #88.

Nothing here calls anything: :func:`render_report` reads records and returns a
string.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from benchrecords import clip
from scripts.bench_cleanup_report import (
    LESS_BEYOND_THE_SPREAD,
    MORE_BEYOND_THE_SPREAD,
    NOT_CONFIRMED,
    UNMADE,
    WITHIN_THE_SPREAD,
    Tally,
    baseline_name,
    compare,
    confirmation,
    render_report,
    spread_verdict,
    spreads,
    tallies,
    verdict,
)
from scripts.cleanup_variants import expand
from tersio.config import default_profile

MODEL = "claude-haiku-4-5"

BASELINE = expand({"name": "baseline"}, model=MODEL)[0]
CANDIDATE = expand({"name": "repair", "prompt": "r"}, prompts={"r": "REPARERA"}, model=MODEL)[0]


def record(
    variant,
    clip_id: str,
    split: str | None,
    *,
    raw: str = "vi ses halv tre",
    cleaned: str | None = "Vi ses halv tre.",
    error: str | None = None,
) -> dict:
    return {
        "kind": "cleanup",
        "variant": variant.name,
        "fingerprint": variant.fingerprint(),
        "clip": clip_id,
        "split": split,
        "raw": raw,
        "cleaned": cleaned,
        "error": error,
    }


CLIPS = [clip("clip-01", said="vi ses halv tre"), clip("clip-02", said="vi ses halv tre")]


def as_stored(records: list[dict]) -> dict[str, str | None]:
    """Today's splits when no sidecar changed since measuring: what the records stored."""
    return {r["clip"]: r["split"] for r in records}


# ----------------------------------------------------------------------
# One split's verdict
# ----------------------------------------------------------------------


def _tally(errors: int, words: int = 10, **damage: int) -> Tally:
    return Tally(
        cases=1,
        word_errors=errors,
        reference_words=words,
        quantities_changed=damage.get("quantities_changed", 0),
        invented=["x"] * damage.get("invented", 0),
        dropped_clauses=["x y z"] * damage.get("dropped_clauses", 0),
    )


def test_fewer_word_errors_and_no_more_damage_is_better() -> None:
    assert verdict(_tally(4), _tally(2)) == "better"


def test_more_word_errors_is_worse() -> None:
    assert verdict(_tally(2), _tally(4)) == "worse"


def test_the_same_errors_is_the_same() -> None:
    assert verdict(_tally(2), _tally(2)) == "same"


def test_fewer_word_errors_with_a_changed_number_is_more_damage() -> None:
    """The Åva Sööteräksmörgås finding: obvious damage turned into plausible damage."""
    assert verdict(_tally(4), _tally(2, quantities_changed=1)).startswith("more damage")


@pytest.mark.parametrize("kind", ["quantities_changed", "invented", "dropped_clauses"])
def test_any_of_the_three_damages_beats_a_lower_word_count(kind: str) -> None:
    assert verdict(_tally(4), _tally(1, **{kind: 2})).startswith("more damage")


def test_an_unmade_comparison_is_a_dash_and_never_a_no_change() -> None:
    """The two look identical in a table and mean opposite things."""
    assert verdict(_tally(2), None) == "—"
    assert verdict(_tally(2), Tally(cases=1, word_errors=0, reference_words=0)) == "—"


# ----------------------------------------------------------------------
# The two sides of a comparison, and how many cases each rests on
# ----------------------------------------------------------------------
#
# GitHub issue #88.  Three of the four measures are absolute counts, so a
# variant whose cleanups failed on half its clips has half the opportunity to
# do damage and can read as the winner on strictly less evidence.  The verdict
# qualifies and the confirmation refuses; both are asserted here.


def _population(scored: int, failures: int = 0, *, errors: int = 4, **damage: int) -> Tally:
    """A tally of *scored* cases that produced numbers, plus *failures* that did not."""
    return Tally(
        cases=scored + failures,
        failures=failures,
        word_errors=errors,
        reference_words=10 * scored,
        quantities_changed=damage.get("quantities_changed", 0),
        invented=["x"] * damage.get("invented", 0),
        dropped_clauses=["x y z"] * damage.get("dropped_clauses", 0),
    )


def test_equal_populations_leave_the_verdict_as_the_bare_word() -> None:
    """The ordinary run says nothing extra — the caveat is not a permanent footnote."""
    assert verdict(_population(4, errors=8), _population(4, errors=4)) == "better"


def test_a_variant_that_scored_fewer_cases_is_never_just_better() -> None:
    """Half its clips failed, so its damage counts are lower for a reason that is not a win."""
    said = verdict(_population(4, errors=8), _population(2, failures=2, errors=2))
    assert said.startswith("better")
    assert "2 scored here, 4 for the baseline" in said


def test_the_same_and_worse_carry_the_counts_too() -> None:
    """A reader acts on all three words, so all three say what they rest on."""
    base = _population(4, errors=8)
    assert "2 scored here, 4 for the baseline" in verdict(base, _population(2, failures=2, errors=4))
    assert "2 scored here, 4 for the baseline" in verdict(base, _population(2, failures=2, errors=8))


def test_more_damage_on_fewer_cases_says_so_as_well() -> None:
    """This is the direction where the guard goes quiet, so the counts matter most."""
    said = verdict(
        _population(4, errors=8), _population(2, failures=2, errors=2, quantities_changed=1)
    )
    assert said.startswith("more damage")
    assert "2 scored here, 4 for the baseline" in said


def test_a_variant_that_scored_more_cases_is_qualified_in_the_same_words() -> None:
    """More cases is more opportunity for damage — a false alarm is still a false sentence."""
    said = verdict(_population(2, errors=4), _population(4, errors=4))
    assert "4 scored here, 2 for the baseline" in said


def test_an_unmade_comparison_gains_no_caveat() -> None:
    """``—`` already says the comparison was not made; a population note would read as one."""
    assert verdict(_population(4), None) == "—"


def test_a_failure_shrinks_the_population_at_the_tallies_seam() -> None:
    """The counts the verdict names come off real records, not only off a hand-built Tally."""
    records = [
        record(BASELINE, "clip-01", "tune"),
        record(BASELINE, "clip-02", "tune"),
        record(CANDIDATE, "clip-01", "tune"),
        record(CANDIDATE, "clip-02", "tune", cleaned=None, error="a guard fired"),
    ]
    totals = tallies(records, {c.clip_id: c for c in CLIPS}, as_stored(records))
    assert totals["baseline"]["tune"].scored == 2
    assert totals["repair"]["tune"].scored == 1
    assert compare(totals["baseline"]["tune"], totals["repair"]["tune"]).caveat == (
        "1 scored here, 2 for the baseline"
    )


# ----------------------------------------------------------------------
# Confirmation across the two splits
# ----------------------------------------------------------------------


def test_better_on_tuning_and_not_on_held_out_is_not_confirmed() -> None:
    base = {"tune": _tally(4), "holdout": _tally(4)}
    other = {"tune": _tally(2), "holdout": _tally(6)}
    assert NOT_CONFIRMED in confirmation(base, other)
    assert "worse" in confirmation(base, other)


def test_better_on_both_is_confirmed() -> None:
    base = {"tune": _tally(4), "holdout": _tally(4)}
    other = {"tune": _tally(2), "holdout": _tally(2)}
    assert confirmation(base, other) == "confirmed on the held-out clips"


def test_better_on_tuning_with_nothing_held_out_is_not_confirmed() -> None:
    """A run with no held-out set has the verdict worth least, and must say so."""
    base = {"tune": _tally(4)}
    other = {"tune": _tally(2)}
    assert NOT_CONFIRMED in confirmation(base, other)
    assert "nothing held out" in confirmation(base, other)


def test_a_variant_that_did_not_improve_gets_no_confirmation_line() -> None:
    base = {"tune": _tally(2), "holdout": _tally(2)}
    other = {"tune": _tally(4), "holdout": _tally(4)}
    assert confirmation(base, other) == ""


def test_better_on_both_but_on_fewer_held_out_cases_is_not_confirmed() -> None:
    """The verdict qualifies; this refuses.

    "Confirmed" is a promise that the improvement held on cases the variant was
    not developed against. A variant that scored fewer of them has shown a
    smaller experiment, not a survival.
    """
    base = {"tune": _population(4, errors=8), "holdout": _population(4, errors=8)}
    other = {
        "tune": _population(4, errors=4),
        "holdout": _population(2, failures=2, errors=2),
    }
    said = confirmation(base, other)
    assert NOT_CONFIRMED in said
    assert "2 scored here, 4 for the baseline" in said


def test_a_smaller_tuning_population_also_blocks_the_confirmation() -> None:
    """The improvement being confirmed is the tuning one, so its population counts too."""
    base = {"tune": _population(4, errors=8), "holdout": _population(4, errors=8)}
    other = {
        "tune": _population(2, failures=2, errors=2),
        "holdout": _population(4, errors=4),
    }
    assert NOT_CONFIRMED in confirmation(base, other)


# ----------------------------------------------------------------------
# Totals
# ----------------------------------------------------------------------


def test_a_case_measured_twice_is_counted_once_as_the_newest() -> None:
    records = [
        record(BASELINE, "clip-01", "tune", cleaned="Vi ses halv tio."),
        record(BASELINE, "clip-01", "tune", cleaned="Vi ses halv tre."),
    ]
    totals = tallies(records, {c.clip_id: c for c in CLIPS}, as_stored(records))
    assert totals["baseline"]["tune"].cases == 1
    assert totals["baseline"]["tune"].quantities_changed == 0


def test_an_edited_prompt_does_not_mix_with_its_own_past() -> None:
    """One fingerprint per name in the table — the newest.

    Editing a prompt changes the fingerprint (the resume design working) but
    keeps the name, and a table grouped by name alone counted every clip
    twice, yesterday's prompt mixed into today's row while the texts under
    the table showed today's only.  Found by the wave review of
    ``42e7f45..HEAD``, 2026-08-27.
    """
    old = expand({"name": "repair", "prompt": "r"}, prompts={"r": "REPARERA"}, model=MODEL)[0]
    new = expand(
        {"name": "repair", "prompt": "r"}, prompts={"r": "REPARERA ALLT"}, model=MODEL
    )[0]
    records = [
        record(old, "clip-01", "tune", cleaned="Vi ses halv tio."),
        record(new, "clip-01", "tune", cleaned="Vi ses halv tre."),
    ]
    totals = tallies(records, {c.clip_id: c for c in CLIPS}, as_stored(records))
    assert totals["repair"]["tune"].cases == 1
    assert totals["repair"]["tune"].quantities_changed == 0


def test_the_two_splits_are_totalled_apart() -> None:
    records = [
        record(BASELINE, "clip-01", "tune"),
        record(BASELINE, "clip-02", "holdout", cleaned="Vi ses halv tio."),
    ]
    totals = tallies(records, {c.clip_id: c for c in CLIPS}, as_stored(records))
    assert totals["baseline"]["tune"].quantities_changed == 0
    assert totals["baseline"]["holdout"].quantities_changed == 1


def test_a_failure_is_counted_as_a_failure_and_scored_as_nothing() -> None:
    records = [record(BASELINE, "clip-01", "tune", cleaned=None, error="a guard fired")]
    tally = tallies(records, {c.clip_id: c for c in CLIPS}, as_stored(records))["baseline"]["tune"]
    assert tally.failures == 1
    assert tally.reference_words == 0


def test_the_shipped_prompt_with_no_word_list_is_the_baseline() -> None:
    assert baseline_name([CANDIDATE, BASELINE], ["repair", "baseline"], {}) == "baseline"


def test_with_no_shipped_variant_the_first_one_is_the_baseline() -> None:
    assert baseline_name([CANDIDATE], ["repair"], {}) == "repair"


# ----------------------------------------------------------------------
# The whole report
# ----------------------------------------------------------------------


def _report(records: list[dict], variants: list | None = None) -> str:
    return render_report(records, CLIPS, variants or [BASELINE, CANDIDATE], as_stored(records))


def test_nothing_measured_says_so_rather_than_rendering_an_empty_table() -> None:
    assert "Nothing has been measured yet." in _report([])


def test_two_prompts_appear_in_one_table() -> None:
    """The acceptance criterion, read off the rendered report."""
    rendered = _report(
        [record(BASELINE, "clip-01", "tune"), record(CANDIDATE, "clip-01", "tune")]
    )
    assert "`baseline`" in rendered
    assert "`repair`" in rendered
    assert "*baseline*" in rendered


def _baseline_row(rendered: str) -> str:
    """The variant name on the one table row whose verdict cell says *baseline*."""
    rows = [line for line in rendered.splitlines() if line.endswith("| *baseline* |")]
    assert len(rows) == 1, rows
    return rows[0].split("`")[1]


def test_a_shipped_prompt_under_a_profile_with_an_addition_is_not_the_baseline() -> None:
    """The user's own text under the shipped prompt is not the instrument Tersio ships.

    GitHub issue #25 carries a names list in the profile's Swedish addition, and
    that variant has the shipped prompt and no word list too.  Listed first, it
    used to be taken as the baseline, and every verdict then measured the plain
    shipped prompt against it.
    """
    with_names = expand(
        {"name": "names", "profile": "Namn"},
        profiles={"Namn": replace(default_profile(), name="Namn", addition_swedish="- Anthropic")},
        model=MODEL,
    )[0]
    rendered = _report(
        [record(with_names, "clip-01", "tune"), record(BASELINE, "clip-01", "tune")],
        [with_names, BASELINE],
    )
    assert _baseline_row(rendered) == "baseline"


def test_the_baseline_is_found_under_the_name_it_was_measured_under() -> None:
    """A renamed variant is not measured again, so its records keep the old name.

    The resume is by fingerprint, and the report files rows by the name on each
    record.  A baseline renamed in the variants file used to go unrecognised,
    and the next shipped variant took its place without a word.
    """
    renamed = expand({"name": "issue25"}, model=MODEL)[0]
    assert renamed.fingerprint() == BASELINE.fingerprint()
    rendered = _report(
        [record(BASELINE, "clip-01", "tune"), record(CANDIDATE, "clip-01", "tune")],
        [CANDIDATE, renamed],
    )
    assert _baseline_row(rendered) == "baseline"


def test_a_name_reused_for_another_prompt_does_not_carry_the_baseline_with_it() -> None:
    """Each row is tallied from its name's newest fingerprint only.

    The shipped prompt measured as ``baseline`` and that name later given to a
    candidate prompt: the ``baseline`` row now holds the candidate's numbers,
    and marking it *baseline* would compare the candidate with itself.
    """
    reused = expand({"name": "baseline", "prompt": "r2"}, prompts={"r2": "REPARERA MER"}, model=MODEL)[0]
    shipped = expand({"name": "shipped"}, model=MODEL)[0]
    rendered = _report(
        [
            record(BASELINE, "clip-01", "tune"),
            record(CANDIDATE, "clip-01", "tune"),
            record(reused, "clip-01", "tune"),
        ],
        [CANDIDATE, reused, shipped],
    )
    # No row holds the shipped prompt any more, so the first variant is the
    # baseline, as it is for any run without one.
    assert _baseline_row(rendered) == "repair"


def test_the_table_carries_all_four_counts_for_both_splits() -> None:
    rendered = _report([record(BASELINE, "clip-01", "tune")])
    for column in ("tune", "holdout"):
        for measure in ("word errors", "numbers changed", "invented", "dropped clauses"):
            assert f"{column}: {measure}" in rendered


def test_the_report_says_not_confirmed_in_those_words() -> None:
    records = [
        record(BASELINE, "clip-01", "tune", cleaned="Vi halv tre."),
        record(BASELINE, "clip-02", "holdout", cleaned="Vi ses halv tre."),
        record(CANDIDATE, "clip-01", "tune", cleaned="Vi ses halv tre."),
        record(CANDIDATE, "clip-02", "holdout", cleaned="Vi halv tre."),
    ]
    assert NOT_CONFIRMED in _report(records)


def test_a_clip_with_no_split_is_named_rather_than_absorbed() -> None:
    rendered = _report([record(BASELINE, "clip-01", None)])
    assert "no split and were scored in neither column" in rendered
    assert "`baseline` on 1" in rendered


def test_the_split_counts_are_stated_before_the_table() -> None:
    rendered = _report([record(BASELINE, "clip-01", "tune"), record(BASELINE, "clip-02", "holdout")])
    assert "`clips/`: 1 tuning, 1 held out, 0 with no split recorded." in rendered
    assert rendered.index("## The splits") < rendered.index("## The comparison")


def test_the_corpus_splits_are_counted_when_the_corpus_is_handed_over() -> None:
    corpus = [{"id": "a", "split": "tune"}, {"id": "b", "split": "holdout"}, {"id": "c"}]
    records = [record(BASELINE, "clip-01", "tune")]
    rendered = render_report(records, CLIPS, [BASELINE], as_stored(records), corpus=corpus)
    assert "`tests/cleanup_corpus.py`: 1 tuning, 1 held out, 1 with no split recorded." in rendered


def test_every_cleaned_text_appears_beside_its_raw_and_its_script() -> None:
    rendered = _report([record(BASELINE, "clip-01", "tune", cleaned="Vi ses halv tre.")])
    assert "**Script he read:** vi ses halv tre" in rendered
    assert "**Raw:** vi ses halv tre" in rendered
    assert "Vi ses halv tre." in rendered


def test_a_changed_number_is_listed_under_the_clip_not_only_counted() -> None:
    rendered = _report([record(BASELINE, "clip-01", "tune", cleaned="Vi ses halv tio.")])
    assert "1 number(s) changed" in rendered
    assert "3 → 10" in rendered


def test_a_failed_case_says_what_failed_under_the_clip() -> None:
    rendered = _report(
        [record(BASELINE, "clip-01", "tune", cleaned=None, error="output guard: ALL CAPS")]
    )
    assert "*failed:* output guard: ALL CAPS" in rendered


def test_the_rendered_table_names_the_two_populations_it_compared() -> None:
    """The verdict cell is the sentence a reader acts on, so the counts live in it."""
    records = [
        record(BASELINE, "clip-01", "tune", cleaned="Vi halv tre."),
        record(BASELINE, "clip-02", "tune", cleaned="Vi halv tre."),
        record(CANDIDATE, "clip-01", "tune", cleaned="Vi ses halv tre."),
        record(CANDIDATE, "clip-02", "tune", cleaned=None, error="a guard fired"),
    ]
    rendered = _report(records)
    assert "1 scored here, 2 for the baseline" in rendered
    assert "measured on two different sets" in rendered


def test_a_variant_in_the_file_but_not_in_the_run_still_appears() -> None:
    """A variant measured under an earlier variants file must not vanish from the report."""
    stray = expand({"name": "gone"}, model=MODEL)[0]
    records = [record(stray, "clip-01", "tune")]
    rendered = render_report(records, CLIPS, [BASELINE], as_stored(records))
    assert "`gone`" in rendered


# ----------------------------------------------------------------------
# Today's split, not the one stored when the clip was measured (#292)
# ----------------------------------------------------------------------


def test_a_split_written_after_measuring_counts_everywhere_the_report_names_a_split() -> None:
    """The ``.split`` sidecar is the one source; the stored value is history."""
    records = [record(BASELINE, "clip-01", None)]
    rendered = render_report(records, CLIPS, [BASELINE], {"clip-01": "tune", "clip-02": None})
    assert "`clips/`: 1 tuning, 0 held out, 0 with no split recorded." in rendered
    assert "### clip-01 — tune" in rendered
    assert "scored in neither column:" not in rendered
    row = next(line for line in rendered.splitlines() if line.startswith("| `baseline`"))
    assert row.split(" | ")[3] == "0 of 4 (0.0%)"


def test_variants_measured_either_side_of_a_new_sidecar_are_scored_on_the_same_clips() -> None:
    """Production's clip-44 to clip-47: the baseline stored no split, the next variant ``tune``."""
    records = [
        record(BASELINE, "clip-01", "tune"),
        record(BASELINE, "clip-02", None),
        record(CANDIDATE, "clip-01", "tune"),
        record(CANDIDATE, "clip-02", "tune"),
    ]
    today = {"clip-01": "tune", "clip-02": "tune"}
    totals = tallies(records, {c.clip_id: c for c in CLIPS}, today)
    assert totals["baseline"]["tune"].cases == totals["repair"]["tune"].cases == 2
    rendered = render_report(records, CLIPS, [BASELINE, CANDIDATE], today)
    assert "for the baseline" not in rendered
    assert "scored in neither column:" not in rendered


def test_a_clip_whose_split_changed_since_measuring_is_named_once_with_both_splits() -> None:
    records = [
        record(BASELINE, "clip-01", None),
        record(CANDIDATE, "clip-01", None),
        record(BASELINE, "clip-02", "tune"),
        record(CANDIDATE, "clip-02", "tune"),
    ]
    rendered = render_report(
        records, CLIPS, [BASELINE, CANDIDATE], {"clip-01": "holdout", "clip-02": "tune"}
    )
    summary = rendered[rendered.index("## The splits") : rendered.index("## The comparison")]
    named = [line for line in summary.splitlines() if "`clip-01`" in line]
    assert named == ["- `clip-01`: measured with no split, scored as `holdout` now."]
    assert "`clip-02`" not in summary


def test_a_clip_measured_under_two_splits_names_both_on_its_one_line() -> None:
    records = [record(BASELINE, "clip-01", None), record(CANDIDATE, "clip-01", "holdout")]
    rendered = render_report(records, CLIPS, [BASELINE, CANDIDATE], {"clip-01": "tune"})
    assert "- `clip-01`: measured with no split and as `holdout`, scored as `tune` now." in rendered


def test_a_clip_moved_between_splits_or_out_of_both_is_named_in_words() -> None:
    records = [record(BASELINE, "clip-01", "holdout"), record(BASELINE, "clip-02", "tune")]
    rendered = render_report(records, CLIPS, [BASELINE], {"clip-01": "tune"})
    assert "- `clip-01`: measured as `holdout`, scored as `tune` now." in rendered
    assert "- `clip-02`: measured as `tune`, scored in neither column now." in rendered


def test_a_report_where_no_split_changed_says_nothing_about_changes() -> None:
    rendered = _report([record(BASELINE, "clip-01", "tune")])
    assert "different split today" not in rendered
    assert "- `clip-01`:" not in rendered


# ----------------------------------------------------------------------
# Repeats: several draws of one variant on one clip (GitHub issue #295)
# ----------------------------------------------------------------------

CLEAN = "Vi ses halv tre."
#: One changed number against the raw ``vi ses halv tre`` — two units of damage,
#: because the number's new word (*tio*) is also an invented word.
DAMAGED = "Vi ses halv tio."


def drawn(variant, clip_id: str, split: str | None, draw: int, **kwargs: object) -> dict:
    return record(variant, clip_id, split, **kwargs) | {"draw": draw}


def _spreads(records: list[dict], splits: dict[str, str | None] | None = None):
    return spreads(records, {c.clip_id: c for c in CLIPS}, splits or as_stored(records))


def _spread_section(rendered: str) -> str:
    return rendered[rendered.index("## The spread across draws") : rendered.index("## What each variant returned")]


def _spread_row(rendered: str, name: str, split: str) -> str:
    (row,) = [
        line
        for line in _spread_section(rendered).splitlines()
        if line.startswith(f"| `{name}` | {split} |")
    ]
    return row


def test_later_draws_leave_the_existing_table_on_draw_one() -> None:
    records = [
        drawn(BASELINE, "clip-01", "tune", 1, cleaned=CLEAN),
        drawn(BASELINE, "clip-01", "tune", 2, cleaned=DAMAGED),
    ]
    totals = tallies(records, {c.clip_id: c for c in CLIPS}, as_stored(records))
    assert totals["baseline"]["tune"].cases == 1
    assert totals["baseline"]["tune"].quantities_changed == 0


def test_a_record_with_no_draw_is_draw_one_beside_a_record_that_says_one() -> None:
    """#25's records and a retried first draw are the same cell; the newest wins."""
    records = [
        record(BASELINE, "clip-01", "tune", cleaned=DAMAGED),
        drawn(BASELINE, "clip-01", "tune", 1, cleaned=CLEAN),
    ]
    totals = tallies(records, {c.clip_id: c for c in CLIPS}, as_stored(records))
    assert totals["baseline"]["tune"].cases == 1
    assert totals["baseline"]["tune"].quantities_changed == 0


def test_the_texts_under_the_table_are_draw_ones_like_the_table() -> None:
    records = [
        drawn(BASELINE, "clip-01", "tune", 1, cleaned=CLEAN),
        drawn(BASELINE, "clip-01", "tune", 2, cleaned=DAMAGED),
    ]
    texts = _report(records).split("## What each variant returned")[1]
    assert CLEAN in texts
    assert DAMAGED not in texts


def test_a_report_with_one_draw_everywhere_has_no_spread_section() -> None:
    assert "spread" not in _report([record(BASELINE, "clip-01", "tune")]).lower()


def test_more_damage_beyond_the_spread_when_the_lowest_draw_beats_the_baselines_highest() -> None:
    records = [
        drawn(BASELINE, "clip-01", "tune", 1, cleaned=CLEAN),
        drawn(BASELINE, "clip-01", "tune", 2, cleaned=CLEAN),
        drawn(CANDIDATE, "clip-01", "tune", 1, cleaned=DAMAGED),
        drawn(CANDIDATE, "clip-01", "tune", 2, cleaned=DAMAGED),
    ]
    found = _spreads(records)
    said = spread_verdict(found["baseline"]["tune"], found["repair"]["tune"])
    assert said.outcome == MORE_BEYOND_THE_SPREAD


def test_less_damage_beyond_the_spread_when_the_highest_draw_is_below_the_baselines_lowest() -> None:
    records = [
        drawn(BASELINE, "clip-01", "tune", 1, cleaned=DAMAGED),
        drawn(BASELINE, "clip-01", "tune", 2, cleaned=DAMAGED),
        drawn(CANDIDATE, "clip-01", "tune", 1, cleaned=CLEAN),
        drawn(CANDIDATE, "clip-01", "tune", 2, cleaned=CLEAN),
    ]
    found = _spreads(records)
    said = spread_verdict(found["baseline"]["tune"], found["repair"]["tune"])
    assert said.outcome == LESS_BEYOND_THE_SPREAD


def test_overlapping_ranges_are_within_the_spread_even_when_one_draw_is_worse() -> None:
    """The baseline ranged 0 to 2 and the candidate sat at 2: the difference is the spread's."""
    records = [
        drawn(BASELINE, "clip-01", "tune", 1, cleaned=CLEAN),
        drawn(BASELINE, "clip-01", "tune", 2, cleaned=DAMAGED),
        drawn(CANDIDATE, "clip-01", "tune", 1, cleaned=DAMAGED),
        drawn(CANDIDATE, "clip-01", "tune", 2, cleaned=DAMAGED),
    ]
    found = _spreads(records)
    said = spread_verdict(found["baseline"]["tune"], found["repair"]["tune"])
    assert said.outcome == WITHIN_THE_SPREAD


def test_the_spread_verdict_names_how_many_draws_each_side_rests_on() -> None:
    records = [
        drawn(BASELINE, "clip-01", "tune", draw, cleaned=CLEAN) for draw in (1, 2, 3)
    ] + [drawn(CANDIDATE, "clip-01", "tune", draw, cleaned=CLEAN) for draw in (1, 2)]
    found = _spreads(records)
    said = spread_verdict(found["baseline"]["tune"], found["repair"]["tune"])
    assert said.caveat == "2 draws here, 3 for the baseline"


def test_a_draw_that_scored_fewer_cases_is_named_in_the_spread_verdict() -> None:
    splits = {"clip-01": "tune", "clip-02": "tune"}
    records = [
        drawn(BASELINE, clip_id, "tune", draw, cleaned=CLEAN)
        for draw in (1, 2)
        for clip_id in ("clip-01", "clip-02")
    ] + [
        drawn(CANDIDATE, "clip-01", "tune", 1, cleaned=CLEAN),
        drawn(CANDIDATE, "clip-02", "tune", 1, cleaned=CLEAN),
        drawn(CANDIDATE, "clip-01", "tune", 2, cleaned=CLEAN),
        drawn(CANDIDATE, "clip-02", "tune", 2, cleaned=None, error="timed out"),
    ]
    found = _spreads(records, splits)
    said = spread_verdict(found["baseline"]["tune"], found["repair"]["tune"])
    assert said.caveat == (
        "2 draws here, 2 for the baseline; draws scored 1 to 2 cases here, 2 for the baseline"
    )


def test_a_draw_whose_every_case_failed_is_a_dash_and_not_a_draw_of_no_damage() -> None:
    records = [
        drawn(BASELINE, "clip-01", "tune", 1, cleaned=DAMAGED),
        drawn(BASELINE, "clip-01", "tune", 2, cleaned=DAMAGED),
        drawn(CANDIDATE, "clip-01", "tune", 1, cleaned=DAMAGED),
        drawn(CANDIDATE, "clip-01", "tune", 2, cleaned=None, error="output guard: ALL CAPS"),
    ]
    found = _spreads(records)
    said = spread_verdict(found["baseline"]["tune"], found["repair"]["tune"])
    assert said.outcome == WITHIN_THE_SPREAD
    assert said.caveat.startswith("1 draw here, 2 for the baseline")
    assert "| 2 · — | 2–2 |" in _spread_row(_report(records), "repair", "tune")


def test_a_side_with_no_scored_draw_on_a_split_is_an_unmade_spread_verdict() -> None:
    records = [
        drawn(BASELINE, "clip-01", "tune", 1, cleaned=CLEAN),
        drawn(BASELINE, "clip-01", "tune", 2, cleaned=CLEAN),
    ]
    assert spread_verdict(_spreads(records)["baseline"]["tune"], None).outcome == UNMADE


def test_the_spread_section_shows_each_draw_and_both_ranges_per_split() -> None:
    records = [
        drawn(BASELINE, "clip-01", "tune", 1, cleaned=CLEAN),
        drawn(BASELINE, "clip-01", "tune", 2, cleaned=DAMAGED),
        drawn(BASELINE, "clip-02", "holdout", 1, cleaned=CLEAN),
        drawn(BASELINE, "clip-02", "holdout", 2, cleaned=CLEAN),
        drawn(CANDIDATE, "clip-01", "tune", 1, cleaned=DAMAGED),
        drawn(CANDIDATE, "clip-01", "tune", 2, cleaned=DAMAGED),
        drawn(CANDIDATE, "clip-02", "holdout", 1, cleaned=DAMAGED),
        drawn(CANDIDATE, "clip-02", "holdout", 2, cleaned=DAMAGED),
    ]
    rendered = _report(records)
    assert _spread_row(rendered, "baseline", "tune") == (
        "| `baseline` | tune | 0 · 2 | 0–2 | 0.0%–25.0% | *baseline* |"
    )
    assert _spread_row(rendered, "repair", "tune") == (
        f"| `repair` | tune | 2 · 2 | 2–2 | 25.0%–25.0% | {WITHIN_THE_SPREAD} "
        "(2 draws here, 2 for the baseline) |"
    )
    assert _spread_row(rendered, "repair", "holdout") == (
        f"| `repair` | holdout | 2 · 2 | 2–2 | 25.0%–25.0% | {MORE_BEYOND_THE_SPREAD} "
        "(2 draws here, 2 for the baseline) |"
    )


# ----------------------------------------------------------------------
# A renamed variant's draws (GitHub issue #296)
# ----------------------------------------------------------------------

RENAMED = expand({"name": "issue25"}, model=MODEL)[0]
WITH_NAMES = expand(
    {"name": "names", "profile": "Namn"},
    profiles={"Namn": replace(default_profile(), name="Namn", addition_swedish="- Anthropic")},
    model=MODEL,
)[0]


def _renamed_between_draws() -> list[dict]:
    """Draw 1 of the plain shipped prompt filed as ``baseline``, draws 2–5 as ``issue25``.

    The bench resumes by fingerprint, so renaming the variant between draw 1 and
    the repeats files the later draws under the new name and never measures the
    first again.  Draw 1 is damaged and the rest clean, so whose text the
    section under the table shows can be told apart.
    """
    assert BASELINE.fingerprint() == RENAMED.fingerprint()
    records = [drawn(BASELINE, "clip-01", "tune", 1, cleaned=DAMAGED)]
    records += [drawn(RENAMED, "clip-01", "tune", draw, cleaned=CLEAN) for draw in range(2, 6)]
    for variant in (WITH_NAMES, CANDIDATE):
        records += [drawn(variant, "clip-01", "tune", draw, cleaned=CLEAN) for draw in range(1, 6)]
    return records


def _table_names(rendered: str) -> list[str]:
    table = rendered[rendered.index("## The comparison") : rendered.index("**More damage")]
    return [line.split("`")[1] for line in table.splitlines() if line.startswith("| `")]


def test_a_variant_renamed_between_draws_is_one_row_under_its_newer_name() -> None:
    rendered = _report(_renamed_between_draws(), [RENAMED, WITH_NAMES, CANDIDATE])
    assert _table_names(rendered) == ["issue25", "names", "repair"]
    assert _spread_row(rendered, "issue25", "tune").startswith(
        "| `issue25` | tune | 2 · 0 · 0 · 0 · 0 | 0–2 |"
    )
    # The spread table marks its baseline row the same way, so read the comparison alone.
    assert _baseline_row(rendered[: rendered.index("## The spread across draws")]) == "issue25"


def test_a_renamed_variants_first_draw_text_is_listed_under_its_newer_name() -> None:
    rendered = _report(_renamed_between_draws(), [RENAMED, WITH_NAMES, CANDIDATE])
    texts = rendered.split("## What each variant returned")[1]
    assert "- **`issue25`** — " in texts
    assert texts.split("- **`issue25`** — ")[1].splitlines()[0].endswith(DAMAGED)
    assert "`baseline`" not in rendered


def test_the_texts_show_an_edited_prompts_clips_only_as_the_table_counts_them() -> None:
    """The texts read the table's records, so an edited prompt's old text is not listed under it.

    Before #296 the texts took the newest record per name and clip from the
    whole file, so a clip the edited prompt had not reached yet showed the old
    prompt's text under a row that did not count it.
    """
    old = expand({"name": "repair", "prompt": "r"}, prompts={"r": "REPARERA"}, model=MODEL)[0]
    new = expand({"name": "repair", "prompt": "r"}, prompts={"r": "REPARERA ALLT"}, model=MODEL)[0]
    records = [
        record(old, "clip-01", "tune", cleaned=CLEAN),
        record(old, "clip-02", "holdout", cleaned=DAMAGED),
        record(new, "clip-01", "tune", cleaned=CLEAN),
    ]
    texts = _report(records, [new]).split("## What each variant returned")[1]
    assert DAMAGED not in texts
    assert "### clip-02" not in texts


def _stand_in_lines(rendered: str) -> list[str]:
    return [line for line in rendered.splitlines() if "plain shipped prompt" in line]


def test_a_plain_shipped_variant_asked_for_and_never_measured_names_its_stand_in() -> None:
    records = [record(WITH_NAMES, "clip-01", "tune"), record(CANDIDATE, "clip-01", "tune")]
    rendered = _report(records, [BASELINE, WITH_NAMES, CANDIDATE])
    assert _baseline_row(rendered) == "names"
    (line,) = _stand_in_lines(rendered)
    assert "`baseline`" in line
    assert "`names`" in line
    assert rendered.index(line) < rendered.index("| variant |")


def test_a_row_carrying_the_plain_variants_name_but_another_prompt_is_a_stand_in() -> None:
    """Found by fingerprint, never by name: the name may since belong to another prompt."""
    other = expand({"name": "baseline", "prompt": "o"}, prompts={"o": "ANNAT"}, model=MODEL)[0]
    records = [record(other, "clip-01", "tune"), record(CANDIDATE, "clip-01", "tune")]
    (line,) = _stand_in_lines(_report(records, [BASELINE, CANDIDATE]))
    assert "`baseline`" in line


def test_no_stand_in_line_when_no_plain_shipped_variant_was_asked_for() -> None:
    other = expand({"name": "other", "prompt": "o"}, prompts={"o": "ANNAT"}, model=MODEL)[0]
    records = [record(CANDIDATE, "clip-01", "tune"), record(other, "clip-01", "tune")]
    assert _stand_in_lines(_report(records, [CANDIDATE, other])) == []


def test_no_stand_in_line_when_the_plain_shipped_variant_was_found_under_another_name() -> None:
    rendered = _report(_renamed_between_draws(), [RENAMED, WITH_NAMES, CANDIDATE])
    assert _stand_in_lines(rendered) == []


# ----------------------------------------------------------------------
# A score made on an older transcription is marked, never re-measured (#303)
# ----------------------------------------------------------------------

#: The words the mark carries, so a reader searching a report for it finds it.
OLDER_TRANSCRIPTION = "fed an older transcription"


def _transcribed(candidate: str, clip_id: str, text: str, setting: str) -> dict:
    return {
        "kind": "clip",
        "candidate": candidate,
        "clip": clip_id,
        "text": text,
        "language": "sv",
        "language_setting": setting,
    }


def _scored_on(raw: str, candidate: str | None = "stock-small") -> dict:
    scored = record(BASELINE, "clip-01", "tune", raw=raw)
    return scored if candidate is None else scored | {"candidate": candidate}


def _marked_report(scored: dict, transcriptions: list[dict]) -> str:
    return render_report(
        [scored], CLIPS, [BASELINE], as_stored([scored]), transcriptions=transcriptions
    )


def test_a_score_whose_raw_differs_from_the_case_the_rule_picks_is_marked_and_counted() -> None:
    transcriptions = [_transcribed("stock-small", "clip-01", "vi ses halv tre", "auto")]
    rendered = _marked_report(_scored_on("vi ses halv tio"), transcriptions)
    (marked,) = [line for line in rendered.splitlines() if line.startswith("- **`baseline`**")]
    assert OLDER_TRANSCRIPTION in marked
    assert "1 score(s)" in rendered


def test_a_score_whose_raw_matches_the_case_the_rule_picks_is_not_marked() -> None:
    transcriptions = [_transcribed("stock-small", "clip-01", "vi ses halv tre", "auto")]
    rendered = _marked_report(_scored_on("vi ses halv tre"), transcriptions)
    assert OLDER_TRANSCRIPTION not in rendered
    assert "score(s) " not in rendered


def test_the_rule_picks_by_setting_so_a_newer_locked_run_does_not_make_a_match_look_stale() -> None:
    """The score was made on the `auto` text; the newer `sv` record is not the case."""
    transcriptions = [
        _transcribed("stock-small", "clip-01", "vi ses halv tre", "auto"),
        _transcribed("stock-small", "clip-01", "vi ses halv tio", "sv"),
    ]
    rendered = _marked_report(_scored_on("vi ses halv tre"), transcriptions)
    assert OLDER_TRANSCRIPTION not in rendered


def test_a_swedish_fine_tunes_score_is_compared_with_its_locked_run() -> None:
    kb = expand({"name": "baseline", "candidate": "kb-small"}, model=MODEL)[0]
    scored = record(kb, "clip-01", "tune", raw="vi ses halv tre") | {"candidate": "kb-small"}
    transcriptions = [
        _transcribed("kb-small", "clip-01", "vi ses halv tre", "sv"),
        _transcribed("kb-small", "clip-01", "something else", "auto"),
    ]
    rendered = render_report([scored], CLIPS, [kb], as_stored([scored]), transcriptions=transcriptions)
    assert OLDER_TRANSCRIPTION not in rendered


def test_a_score_with_no_record_of_the_right_setting_to_compare_with_is_not_marked() -> None:
    """Nothing to differ from: the bench would skip the clip, and says so when it runs."""
    transcriptions = [_transcribed("stock-small", "clip-01", "something", "sv")]
    assert OLDER_TRANSCRIPTION not in _marked_report(_scored_on("vi ses halv tre"), transcriptions)


def test_a_score_with_no_candidate_of_its_own_is_compared_by_its_variants_candidate() -> None:
    transcriptions = [_transcribed("stock-small", "clip-01", "vi ses halv tre", "auto")]
    rendered = _marked_report(_scored_on("vi ses halv tio", candidate=None), transcriptions)
    assert OLDER_TRANSCRIPTION in rendered


def test_a_report_given_no_transcriptions_marks_nothing() -> None:
    rendered = render_report([_scored_on("vi ses halv tio")], CLIPS, [BASELINE], {"clip-01": "tune"})
    assert OLDER_TRANSCRIPTION not in rendered


def test_a_failed_score_made_on_an_older_transcription_is_marked_too() -> None:
    scored = _scored_on("vi ses halv tio") | {"cleaned": None, "error": "guard fired"}
    transcriptions = [_transcribed("stock-small", "clip-01", "vi ses halv tre", "auto")]
    assert OLDER_TRANSCRIPTION in _marked_report(scored, transcriptions)
