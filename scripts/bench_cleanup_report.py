"""The markdown a person reads to choose a cleanup variant.

:mod:`scripts.bench_cleanup` makes the measurements and writes them to
``bench/cleanup-results.jsonl``; this module turns that file into
``bench/cleanup-report.md``.  The two changed for different reasons — which
variants run and how a call is paid for on one side, what a table says and how a
verdict is worded on the other — so they are two modules, the shape GitHub issue
#22 left behind for the model bench.  Both import what a variant *is* from
:mod:`scripts.cleanup_variants`.

**It refuses to rank on word errors.**  A lower error count next to a higher
count of changed numbers, invented words or dropped clauses is a variant that
made the text more dangerous, not better, and the report says so in the row
rather than leaving it for a reader to spot.  ``docs/cleanup-bench.md`` is the
committed definition this implements; it is not edited while chasing a number.

**Tuning and held-out are two columns, never one.**  A variant that improves on
the tuning clips and not on the held-out ones is reported as **not confirmed**,
in those words.  Improving on cases you developed against is what memorising
looks like from the inside, and a single blended figure hides it completely.

**And a verdict says how many cases it rests on when the two sides differ.**
Three of the four measures are absolute counts, so a variant whose cleanups
failed on half its clips has half the opportunity to do damage and can read as
the winner on strictly less evidence.  The verdict qualifies; the confirmation
refuses.  GitHub issue #88, and ``docs/cleanup-bench.md`` § Ranking.

**A clip is scored by its ``.split`` sidecar as it is today**, handed in by
:mod:`scripts.bench_cleanup`, never by the ``"split"`` its record stored when
it was measured.  The stored one is history, and the report names every clip
whose split changed since — GitHub issue #292.

**A score made on a transcription the bench would not pick today is marked,
never re-measured** (GitHub issue #303).  Which transcription a case is taken
from is :mod:`scripts.bench_cases`' rule; a record whose ``raw`` differs from it
carries :data:`OLDER_TRANSCRIPTION` in the texts and is counted above the table.

**Nothing here calls anything, and nothing here writes a split.**  It reads
records and :class:`scripts.clipstore.Clip` objects and returns a string.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from scripts import cleanup_changes, cleanup_splits, wordscore
from scripts.bench_cases import UnknownCandidate, picked_records
from scripts.cleanup_splits import HOLDOUT, TUNE, UNASSIGNED
from scripts.cleanup_variants import NO_WORDS, SHIPPED, Variant
from scripts.clipstore import Clip

#: The order the split columns appear in, and the only ones that get a verdict.
#: Unassigned cases are counted and named but never scored into either, because
#: a case nobody put on a side must not be able to decide one.
_COLUMNS = (TUNE, HOLDOUT)

#: The words the report uses when the tuning column moved and the held-out one
#: did not.  Fixed here rather than written at each call site, because it is the
#: one sentence the whole split arrangement exists to be able to print.
NOT_CONFIRMED = "not confirmed"


#: The draw a record is when it says nothing about draws.  Every record written
#: before repeats existed (GitHub issue #295) is the first measurement of its
#: cell, so #25's results are draw 1 and are never paid for again.
FIRST_DRAW = 1


def draw_of(record: dict) -> int:
    """Which measurement of its variant and clip *record* is, counted from 1.

    One home, because the bench's resume and this report's counting must agree
    on it: a bench that read a draw-less record as draw 1 beside a report that
    read it as something else would pay for a draw the report never shows.
    """
    return int(record.get("draw", FIRST_DRAW))


@dataclass
class Tally:
    """Everything one variant did on one split, added up."""

    cases: int = 0
    failures: int = 0
    word_errors: int = 0
    reference_words: int = 0
    quantities_changed: int = 0
    invented: list[str] = field(default_factory=list)
    dropped_clauses: list[str] = field(default_factory=list)

    @property
    def error_rate(self) -> float | None:
        """Word errors per script word, or ``None`` where no clip had a script.

        ``None`` rather than 0.0, the rule :mod:`scripts.wordscore` sets: an
        invented denominator reads as a measurement.
        """
        if self.reference_words == 0:
            return None
        return self.word_errors / self.reference_words

    @property
    def damage(self) -> int:
        """The three things a word count cannot see, added into one number.

        Added together only for the *comparison* — every one of them is printed
        separately in the table, because they are three different failures and a
        reader deciding between variants needs to see which one moved.  The sum
        exists so the sentence "lower word errors, more damage" can be reached
        at all.
        """
        return self.quantities_changed + len(self.invented) + len(self.dropped_clauses)

    @property
    def scored(self) -> int:
        """How many of the cases produced numbers — the population behind the row.

        Every case that did not fail.  A failure was paid for and is counted in
        ``cases`` and in ``failures``, but it contributed no word error, no
        changed number and no invented word, so it is not part of the evidence
        any comparison against this tally rests on.
        """
        return self.cases - self.failures


def _fmt_rate(tally: Tally) -> str:
    if tally.error_rate is None:
        return "—"
    return f"{tally.word_errors} of {tally.reference_words} ({tally.error_rate:.1%})"


def _score(record: dict, said: str | None) -> tuple[wordscore.Score, cleanup_changes.Changes]:
    """One record's four numbers, from the record or re-derived from its text.

    A record written by :func:`scripts.bench_cleanup.score_record` already
    carries them.  One written before a scorer existed does not, and is scored
    here from the text it stored — which is why the raw and the cleaned text are
    both kept in the file rather than only their scores.
    """
    cleaned = record.get("cleaned") or ""
    if "word_errors" in record and "quantities_changed" in record:
        return (
            wordscore.Score(
                errors=int(record["word_errors"]),
                reference_words=int(record.get("reference_words", 0)),
            ),
            cleanup_changes.Changes(
                quantities_lost=list(record.get("quantities_lost", [])),
                quantities_gained=list(record.get("quantities_gained", [])),
                invented=list(record.get("invented", [])),
                dropped=list(record.get("dropped", [])),
                dropped_clauses=list(record.get("dropped_clauses", [])),
                quantities_changed=int(record["quantities_changed"]),
            ),
        )
    return (
        wordscore.score(said, cleaned),
        cleanup_changes.changes(record.get("raw", ""), cleaned, said),
    )


def _named(records: list[dict]) -> list[dict]:
    """Every cleanup record, filed under the name its fingerprint's newest record carries.

    The bench resumes by fingerprint, so a variant renamed in the variants file
    between draws keeps its old records and files its new ones under the new
    name: draw 1 as ``baseline``, draws 2–5 as ``issue25``.  Grouped by the name
    on each record, the table saw only draw 1 under the old name, the spread saw
    the rest under the new one, and the baseline lookup fell through to another
    variant without a word (GitHub issue #296).  So each fingerprint gets one
    name, before anything groups by name — the newest, because the file is only
    ever appended to.  Copies are returned; the records handed in are not
    touched.
    """
    cleanups = [record for record in records if record.get("kind") == "cleanup"]
    newest_name = {record.get("fingerprint", ""): record.get("variant", "") for record in cleanups}
    return [record | {"variant": newest_name[record.get("fingerprint", "")]} for record in cleanups]


def _counted(records: list[dict]) -> list[dict]:
    """The records the report counts: one per variant, clip and draw, from the name's newest prompt.

    Keyed by ``(fingerprint, clip, draw)`` on the way in, so a case measured
    twice — an interrupted run resumed, a failure retried — is counted once, as
    the newest of the two.  The file is only ever appended to, so later wins.
    A record with no draw is draw 1 (:func:`draw_of`).  Every draw is returned;
    the table takes draw 1 of them and the spread takes them all.

    **And one fingerprint per name on the way out.**  Editing a prompt changes
    the fingerprint — that is the resume design doing its job — but the edited
    variant keeps its *name*, and a table grouped by name alone would add the
    old prompt's records to the new prompt's row: every clip counted twice,
    yesterday's numbers mixed into today's line, while the texts underneath
    (keyed by name and clip, newest wins) show today's only.  So each name is
    tallied from the fingerprint of its newest record and nothing older.
    Found by the wave review of ``42e7f45..HEAD``, 2026-08-27.  The names are
    :func:`_named`'s, so a renamed fingerprint is one name here already.
    """
    newest: dict[tuple[str, str, int], dict] = {}
    current_fingerprint: dict[str, str] = {}
    for record in _named(records):
        newest[(record.get("fingerprint", ""), record.get("clip", ""), draw_of(record))] = record
        current_fingerprint[record.get("variant", "")] = record.get("fingerprint", "")
    return [
        record
        for record in newest.values()
        if record.get("fingerprint", "") == current_fingerprint.get(record.get("variant", ""))
    ]


def tallies(
    records: list[dict], by_id: dict[str, Clip], splits: dict[str, str | None]
) -> dict[str, dict[str, Tally]]:
    """Every variant's totals, keyed by variant name and then by split.

    The records counted are :func:`_counted`'s, **draw 1 alone** (GitHub issue
    #295): a report over single-draw results is what it was before repeats
    existed, and one with repeats stays comparable with earlier ones.  The other
    draws are :func:`spreads`'.  **The split is today's**, from
    *splits* — the clip's ``.split`` sidecar as it is now — and never the
    ``"split"`` stored on the record when it was measured.  Reading the stored
    one scored two variants on different sets the moment a clip was assigned
    between their runs, and a clip measured before its sidecar was written
    stayed unassigned for ever (GitHub issue #292).
    """
    return _tally(
        [record for record in _counted(records) if draw_of(record) == FIRST_DRAW], by_id, splits
    )


def _tally(
    counted: list[dict], by_id: dict[str, Clip], splits: dict[str, str | None]
) -> dict[str, dict[str, Tally]]:
    """*counted* added up per variant name and today's split."""
    result: dict[str, dict[str, Tally]] = {}
    for record in counted:
        name = record.get("variant", "")
        split = splits.get(record.get("clip", "")) or UNASSIGNED
        per_split = result.setdefault(name, {})
        tally = per_split.setdefault(split, Tally())
        tally.cases += 1
        if record.get("error"):
            tally.failures += 1
            continue
        clip = by_id.get(record.get("clip", ""))
        hearing, changed = _score(record, clip.said if clip else None)
        tally.word_errors += hearing.errors
        tally.reference_words += hearing.reference_words
        tally.quantities_changed += changed.quantities_changed
        tally.invented += changed.invented
        tally.dropped_clauses += changed.dropped_clauses
    return result


def baseline_name(variants: list[Variant], names: list[str], filed_as: dict[str, str]) -> str | None:
    """Which variant everything else is compared against.

    The shipped prompt with no word list, if one was run — that is the
    instrument Tersio has today, and "better" means better than it.  Failing
    that, the first variant, so a run of two candidate prompts still gets a
    comparison rather than none.

    **A profile with no addition is preferred.**  A names list carried in the
    profile's addition (GitHub issue #25) also has the shipped prompt and no
    word list, but it is the user's text under the instrument rather than the
    instrument.  It is the baseline only when no plain one was run.

    **A variant is found by fingerprint.**  *filed_as* maps a fingerprint to the
    name its records carry, which is the name the table's row has.  A variant
    renamed in the variants file is not measured again, so its records keep the
    old name, and looking it up by its new one would let the next shipped
    variant take the baseline's place without a word.
    """
    shipped = [
        filed_as.get(variant.fingerprint(), variant.name)
        for variant in sorted(variants, key=_carries_an_addition)
        if _is_shipped(variant)
    ]
    for name in shipped:
        if name in names:
            return name
    return names[0] if names else None


def missing_plain_shipped(variants: list[Variant], filed_as: dict[str, str]) -> str | None:
    """The plain shipped variant that was asked for when no row holds a plain one, or ``None``.

    Plain is the shipped prompt, no word list and no profile addition — the
    instrument :func:`baseline_name` looks for first.  When one was asked for and
    no row holds its fingerprint, the baseline :func:`baseline_name` picks is a
    stand-in, and every verdict in the table measures against it rather than
    against what Tersio ships; the report says so in one line (GitHub issue
    #296).  ``None`` when one was found, and when none was asked for at all — a
    run of two candidate prompts has no instrument to miss, and its fallback to
    the first row stays silent.

    **Found by fingerprint alone**, never by name, unlike :func:`baseline_name`'s
    fallback: a row still carrying the plain variant's name may hold another
    prompt — a model or profile change gives the plain variant a new
    fingerprint while its old records keep the name — and that row is a
    stand-in too.
    """
    plain = [variant for variant in variants if _is_shipped(variant) and not _carries_an_addition(variant)]
    if not plain or any(variant.fingerprint() in filed_as for variant in plain):
        return None
    return plain[0].name


def _is_shipped(variant: Variant) -> bool:
    """Whether *variant* runs the shipped prompt with no word list, with or without an addition."""
    return variant.prompt_name == SHIPPED and variant.word_list_name == NO_WORDS


def _carries_an_addition(variant: Variant) -> bool:
    """Whether *variant*'s profile puts the user's own text under the prompt."""
    profile = variant.profile
    return bool(profile.addition_swedish.strip() or profile.addition_english.strip())


#: What a comparison says when it was made, and the ``—`` it says when it was
#: not.  Named because :func:`confirmation` has to tell one from the other and
#: a bare string comparison against a literal is what let the caveat below slip
#: past a reader in the first place.
UNMADE = "—"


@dataclass(frozen=True)
class Comparison:
    """How one variant did against the baseline on one split, and on what evidence.

    Two parts, and they are separate because they answer to different readers.
    *outcome* is the word — ``better``, ``worse``, ``same``, ``more damage``,
    or :data:`UNMADE` — and it is what :func:`confirmation` branches on.
    *caveat* is what the reader has to know before acting on that word, and it
    is empty whenever there is nothing to know.
    """

    outcome: str
    caveat: str = ""

    def __str__(self) -> str:
        return f"{self.outcome} ({self.caveat})" if self.caveat else self.outcome


def _population_caveat(base: Tally, other: Tally) -> str:
    """What to say when the two sides did not score the same number of cases.

    Empty when they did, which is the ordinary run.

    **Why this exists** (GitHub issue #88).  Two of the four measures are
    *absolute counts*: :attr:`Tally.damage` adds up changed numbers, invented
    words and dropped clauses, and none of them is divided by anything.  A
    variant that failed on half its clips therefore has half the opportunity to
    do damage, and the ``more damage`` guard — the one sentence this bench was
    built to be able to say — goes quiet for it.  The error *rate* is divided,
    but by the reference words of the cases that came back, so it too describes
    a different population.  The failures are printed in their own column, and
    a reader acts on the verdict.

    **Said in both directions, not only for the smaller side.**  A variant that
    scored *more* cases than the baseline has more opportunity for damage, so
    ``more damage`` can fire on a variant that is equal case for case.  That is
    a false alarm rather than a missed one, but it is still a sentence that is
    not true, and one rule is easier to keep right than two.
    """
    if other.scored == base.scored:
        return ""
    return f"{other.scored} scored here, {base.scored} for the baseline"


def compare(base: Tally | None, other: Tally | None) -> Comparison:
    """How *other* compares with *base* on one split, and on what evidence.

    Four things the outcome can say, and each of them is a different decision:

    * :data:`UNMADE` — the comparison could not be made, because one side has
      no scored case on this split.  Never a "no change": an unmade comparison
      and a comparison that found nothing look identical in a table and mean
      opposite things.
    * ``more damage`` — this variant changed more numbers, invented more words
      or dropped more clauses.  It is said **whatever the word errors did**,
      because a variant that trades obvious damage for plausible damage is the
      finding this bench was built for.
    * ``better`` / ``worse`` / ``same`` — the word errors moved and the damage
      did not go up.

    Any of the three that were made carries :func:`_population_caveat` when the
    two sides scored different numbers of cases.
    """
    if base is None or other is None or base.error_rate is None or other.error_rate is None:
        return Comparison(UNMADE)
    caveat = _population_caveat(base, other)
    if other.damage > base.damage:
        return Comparison(f"more damage (+{other.damage - base.damage})", caveat)
    if other.error_rate < base.error_rate:
        return Comparison("better", caveat)
    if other.error_rate > base.error_rate:
        return Comparison("worse", caveat)
    return Comparison("same", caveat)


def verdict(base: Tally | None, other: Tally | None) -> str:
    """:func:`compare` as the one sentence the table prints — outcome and caveat.

    The caveat is inside the verdict cell rather than in a footnote because the
    verdict is the sentence a reader acts on, and a qualification a reader has
    to go and look for is a qualification that arrives after the decision.
    """
    return str(compare(base, other))


def confirmation(base: dict[str, Tally], other: dict[str, Tally]) -> str:
    """Whether an improvement on the tuning clips survived the held-out ones.

    :data:`NOT_CONFIRMED`, in those words, when the tuning column improved and
    the held-out one did not.  That is the whole point of holding cases back,
    and reporting it as a smaller win rather than as an unconfirmed one is how
    a memorised improvement gets shipped.

    **A win on a different population is not confirmed either** (GitHub issue
    #88).  The verdict cell *qualifies* — it prints the outcome with the two
    case counts beside it, because refusing there would throw away the only
    evidence a half-failed run produced.  This function *refuses*, because
    "confirmed" is a promise and the promise is precisely that the improvement
    held up on cases the variant was not developed against.  A variant that
    scored fewer of them has not shown that; it has shown a smaller experiment.
    """
    tune = compare(base.get(TUNE), other.get(TUNE))
    holdout = compare(base.get(HOLDOUT), other.get(HOLDOUT))
    if tune.outcome != "better":
        return ""
    if holdout.outcome == UNMADE:
        return f"**{NOT_CONFIRMED}** — nothing held out was scored"
    if holdout.outcome != "better":
        return f"**{NOT_CONFIRMED}** — held out says *{holdout}*"
    if holdout.caveat or tune.caveat:
        differing = holdout.caveat or tune.caveat
        return f"**{NOT_CONFIRMED}** — better on both, but the populations differ ({differing})"
    return "confirmed on the held-out clips"


#: The three things a spread verdict can say, decided by Nicklas at triage of
#: GitHub issue #295, 2026-10-30.  Fixed here because each is a sentence a
#: reader acts on, and :func:`spread_verdict` and the tests must say it alike.
MORE_BEYOND_THE_SPREAD = "more damage, beyond the spread"
LESS_BEYOND_THE_SPREAD = "less damage, beyond the spread"
WITHIN_THE_SPREAD = "within the spread"


@dataclass(frozen=True)
class Spread:
    """One variant's draws on one split: a :class:`Tally` per draw, in draw order.

    A draw whose every case failed is kept, so the table can show it, but it
    is **not a draw of no damage**: it scored nothing, so :attr:`scored_draws`
    leaves it out and nothing below counts it.
    """

    draws: dict[int, Tally]

    @property
    def scored_draws(self) -> list[Tally]:
        """The draws that produced numbers — what every range and verdict rests on."""
        return [tally for _draw, tally in sorted(self.draws.items()) if tally.scored]

    @property
    def lowest_damage(self) -> int:
        """The least damage any scored draw did.  Asked only where :attr:`scored_draws` is not empty."""
        return min(t.damage for t in self.scored_draws)

    @property
    def highest_damage(self) -> int:
        """The most damage any scored draw did.  Asked only where :attr:`scored_draws` is not empty."""
        return max(t.damage for t in self.scored_draws)

    @property
    def error_rates(self) -> list[float]:
        """Each scored draw's word-error rate, where it had a script to be scored against."""
        return [t.error_rate for t in self.scored_draws if t.error_rate is not None]


def spreads(
    records: list[dict], by_id: dict[str, Clip], splits: dict[str, str | None]
) -> dict[str, dict[str, Spread]]:
    """Every variant's draws, keyed by variant name and then by today's split.

    The same records :func:`tallies` reads, the same one-fingerprint-per-name
    rule, and every draw rather than the first — so draw 1 here is exactly the
    table's row.
    """
    by_draw: dict[int, list[dict]] = {}
    for record in _counted(records):
        by_draw.setdefault(draw_of(record), []).append(record)
    collected: dict[str, dict[str, dict[int, Tally]]] = {}
    for draw, counted in sorted(by_draw.items()):
        for name, per_split in _tally(counted, by_id, splits).items():
            for split, tally in per_split.items():
                collected.setdefault(name, {}).setdefault(split, {})[draw] = tally
    return {
        name: {split: Spread(draws) for split, draws in per_split.items()}
        for name, per_split in collected.items()
    }


def _count_range(values: list[int]) -> str:
    """Case counts as the caveat says them: ``12``, or ``10 to 12`` when they differ."""
    low, high = min(values), max(values)
    return str(low) if low == high else f"{low} to {high}"


def spread_verdict(base: Spread | None, other: Spread | None) -> Comparison:
    """Whether *other*'s damage differs from *base*'s by more than the draws vary.

    Three things it can say, on the damage alone (changed numbers, invented
    words and dropped clauses, :attr:`Tally.damage`):

    * :data:`MORE_BEYOND_THE_SPREAD` — *other*'s lowest draw did more damage
      than the baseline's highest;
    * :data:`LESS_BEYOND_THE_SPREAD` — *other*'s highest draw did less damage
      than the baseline's lowest;
    * :data:`WITHIN_THE_SPREAD` — the two ranges overlap, so the difference
      between the two variants is no larger than one variant's own variation.

    :data:`UNMADE` when either side has no scored draw on the split.  The
    caveat always says how many draws each side rests on, and adds the case
    counts when a draw scored fewer cases than another — the same reason
    :func:`_population_caveat` exists: a draw with failures had fewer chances
    to do damage.  It sits beside :func:`compare`, never in place of it
    (``docs/cleanup-bench.md`` § Repeats and the spread).
    """
    if base is None or other is None or not base.scored_draws or not other.scored_draws:
        return Comparison(UNMADE)
    if other.lowest_damage > base.highest_damage:
        outcome = MORE_BEYOND_THE_SPREAD
    elif other.highest_damage < base.lowest_damage:
        outcome = LESS_BEYOND_THE_SPREAD
    else:
        outcome = WITHIN_THE_SPREAD
    here, there = len(other.scored_draws), len(base.scored_draws)
    caveat = f"{here} draw{'' if here == 1 else 's'} here, {there} for the baseline"
    other_cases = [t.scored for t in other.scored_draws]
    base_cases = [t.scored for t in base.scored_draws]
    if len(set(other_cases + base_cases)) > 1:
        caveat += (
            f"; draws scored {_count_range(other_cases)} cases here, "
            f"{_count_range(base_cases)} for the baseline"
        )
    return Comparison(outcome, caveat)


def _no_comparison(name: str, base: str | None) -> str:
    """The verdict cell of a row compared with nothing: the baseline's own, or one with no baseline."""
    return "*baseline*" if name == base else UNMADE


def _fmt_rate_range(spread: Spread) -> str:
    rates = spread.error_rates
    if not rates:
        return "—"
    return f"{min(rates):.1%}–{max(rates):.1%}"


def _spread_section(
    per_variant: dict[str, dict[str, Spread]], order: list[str], base: str | None
) -> list[str]:
    """The spread across draws, or nothing when no variant was drawn more than once.

    Rendered only once there is a spread, so a report over single-draw results
    is byte for byte what it was before repeats existed (GitHub issue #295).
    """
    if not any(
        draw > FIRST_DRAW
        for per_split in per_variant.values()
        for spread in per_split.values()
        for draw in spread.draws
    ):
        return []
    lines = [
        "## The spread across draws",
        "",
        "Each variant was cleaned more than once on the same clips. The table above "
        "and the texts below are draw 1; this is every draw. Damage is changed "
        "numbers, invented words and dropped clauses added together; `—` is a draw "
        "whose every case failed, and it is counted in no range.",
        "",
        "| variant | split | damage, draw by draw | damage, lowest–highest "
        "| word errors, lowest–highest | spread verdict |",
        "|---|---|---|---|---|---|",
    ]
    base_spreads = per_variant.get(base, {}) if base is not None else {}
    for name in order:
        for column in _COLUMNS:
            spread = per_variant.get(name, {}).get(column)
            if spread is None:
                continue
            per_draw = " · ".join(
                str(tally.damage) if tally.scored else "—"
                for _draw, tally in sorted(spread.draws.items())
            )
            if spread.scored_draws:
                damage_range = f"{spread.lowest_damage}–{spread.highest_damage}"
            else:
                damage_range = "—"
            if base is None or name == base:
                said = _no_comparison(name, base)
            else:
                said = str(spread_verdict(base_spreads.get(column), spread))
            lines.append(
                f"| `{name}` | {column} | {per_draw} | {damage_range} "
                f"| {_fmt_rate_range(spread)} | {said} |"
            )
    lines += [
        "",
        f"**{MORE_BEYOND_THE_SPREAD.capitalize()}** means even this variant's best draw "
        "did more damage than the baseline's worst. "
        f"**{LESS_BEYOND_THE_SPREAD.capitalize()}** means even its worst draw did less "
        f"than the baseline's best. **{WITHIN_THE_SPREAD.capitalize()}** means the two "
        "ranges overlap: the difference is no larger than what one variant does from "
        "one run to the next. The spread verdict sits beside the comparison above and "
        "never replaces it.",
        "",
    ]
    return lines


def _split_summary(
    records: list[dict], splits: dict[str, str | None], corpus: list[dict] | None
) -> list[str]:
    """How the cases are divided, said before any number that depends on it.

    The clips are those the records name rather than the directory's, because a
    clip nothing was measured on cannot be in either column of the table and
    counting it here would make the two disagree — but each is counted under
    today's split, the one the table scores it by.

    The corpus is counted too, even though this bench does not clean it: its
    entries carry the same ``split`` marker, put there for the corpus harness
    and for the word-list work in GitHub issue #25, and an entry that lost its
    marker has to be visible somewhere.  ``docs/cleanup-bench.md`` § The splits
    says which file holds which.
    """
    measured = {record.get("clip", "") for record in records if record.get("kind") == "cleanup"}
    clip_counts = cleanup_splits.counts([splits.get(clip_id) for clip_id in sorted(measured)])
    lines = [
        "## The splits",
        "",
        f"`clips/`: {clip_counts[TUNE]} tuning, {clip_counts[HOLDOUT]} held out, "
        f"{clip_counts[UNASSIGNED]} with no split recorded.",
    ]
    if corpus is not None:
        counts = cleanup_splits.counts([cleanup_splits.corpus_split(e) for e in corpus])
        lines.append(
            f"`tests/cleanup_corpus.py`: {counts[TUNE]} tuning, {counts[HOLDOUT]} held out, "
            f"{counts[UNASSIGNED]} with no split recorded."
        )
    lines += [
        "",
        "A variant is developed against the tuning cases and **confirmed** on the "
        "held-out ones. A case with no split is scored in neither column — it is "
        "listed so somebody assigns it, not absorbed into the set that flatters "
        "the variant. Nothing in the bench can move a case between splits; that "
        "is a commit of its own, with its own reason.",
        "",
    ]
    lines += _changed_since_measuring(records, splits)
    return lines


def _changed_since_measuring(records: list[dict], splits: dict[str, str | None]) -> list[str]:
    """Every clip the table scores under a split other than the one it was measured under.

    The table scores by today's ``.split`` sidecar, so moving a clip after
    seeing results moves its past verdicts with it.  That is decided (GitHub
    issue #292) and it is never silent: each such clip is named once, with
    every split its counted records stored and the one it is scored under now.
    Only the records the report counts are compared — every draw, because the
    spread scores later draws by today's split as the table scores draw 1 — and
    a superseded prompt's record is history the report no longer shows.
    """
    stored_splits: dict[str, set[str | None]] = {}
    for record in _counted(records):
        clip_id = record.get("clip", "")
        if record.get("split") != splits.get(clip_id):
            stored_splits.setdefault(clip_id, set()).add(record.get("split"))
    if not stored_splits:
        return []
    order = (None, *cleanup_splits.SPLITS)
    lines = [
        "These clips have a different split today from the one they were measured "
        "under. The table scores them by today's:",
        "",
    ]
    for clip_id in sorted(stored_splits):
        then = " and ".join(
            "with no split" if split is None else f"as `{split}`"
            for split in sorted(stored_splits[clip_id], key=order.index)
        )
        now = splits.get(clip_id)
        scored = f"scored as `{now}` now" if now else "scored in neither column now"
        lines.append(f"- `{clip_id}`: measured {then}, {scored}.")
    return [*lines, ""]


#: What a score made on a transcription the bench would not pick today is
#: marked with (GitHub issue #303).
OLDER_TRANSCRIPTION = "fed an older transcription"


def older_transcriptions(
    records: list[dict], variants: list[Variant], transcriptions: list[dict]
) -> set[tuple[str, str, int]]:
    """The ``(fingerprint, clip, draw)`` of every counted score whose ``raw`` is not today's case.

    Today's case is what :func:`scripts.bench_cases.picked_records` picks for the
    record's candidate — the record's own, or failing that the candidate of the
    variant it was filed under.  A score with no candidate to compare by, a
    candidate the line-up does not know, or no record of the setting it needs to
    differ from is not marked: the mark says *this was cleaned from other text
    than the bench would use now*, and there is nothing to say it of.  Marked,
    never re-measured and never dropped (``docs/cleanup-bench.md``).
    """
    candidate_of = {variant.name: variant.candidate for variant in variants}
    todays: dict[str, dict[str, dict]] = {}
    older: set[tuple[str, str, int]] = set()
    for record in _counted(records):
        candidate = record.get("candidate") or candidate_of.get(record.get("variant", ""))
        if candidate is None:
            continue
        if candidate not in todays:
            try:
                todays[candidate] = picked_records(transcriptions, candidate)
            except UnknownCandidate:
                todays[candidate] = {}
        picked = todays[candidate].get(record.get("clip", ""))
        if picked is not None and picked.get("text") != record.get("raw"):
            older.add((record.get("fingerprint", ""), record.get("clip", ""), draw_of(record)))
    return older


def render_report(
    records: list[dict],
    clips: list[Clip],
    variants: list[Variant],
    splits: dict[str, str | None],
    corpus: list[dict] | None = None,
    transcriptions: list[dict] | None = None,
) -> str:
    """The markdown a person reads to choose a cleanup variant.

    Three parts, and the second is the one that decides it.  The table is the
    four counts, which are facts.  The verdict column is the comparison those
    counts allow, with an improvement that only happened on the tuning clips
    named :data:`NOT_CONFIRMED`.  The texts underneath are the judgement a
    number cannot make — his — and need the raw and the script beside them to
    be makeable at all.

    *transcriptions*, the model bench's records, lets the report mark the scores
    made on a transcription the bench would not pick today
    (:func:`older_transcriptions`); without them nothing is marked.
    """
    by_id = {clip.clip_id: clip for clip in clips}
    older = older_transcriptions(records, variants, transcriptions or [])
    first_draws = {
        (record.get("variant", ""), record.get("clip", "")): record
        for record in _counted(records)
        if draw_of(record) == FIRST_DRAW
    }
    # A stale draw is marked on its variant's line for its clip, which exists only
    # when the clip is in the corpus and the variant's first draw of it is on file.
    # The warning counts what a reader can find and says how many it cannot
    # point at (GitHub issue #345).
    findable_lines = {
        (record.get("fingerprint", ""), clip_id) for (_, clip_id), record in first_draws.items() if clip_id in by_id
    }
    unmarkable = {key for key in older if (key[0], key[1]) not in findable_lines}
    older = older - unmarkable
    per_variant = tallies(records, by_id, splits)

    lines: list[str] = ["# Cleanup variants, measured on his own clips", ""]
    if not per_variant:
        lines += ["Nothing has been measured yet.", ""]
        return "\n".join(lines)

    # Report order follows the variants that were asked for, then anything else
    # the file holds — so a variant measured under an earlier file still
    # appears instead of vanishing when the file is edited.
    order = [v.name for v in variants if v.name in per_variant]
    order += sorted(name for name in per_variant if name not in order)
    # Only the records a row is tallied from, so a name since given to another
    # prompt does not carry the baseline's fingerprint with it.
    filed_as = {r.get("fingerprint", ""): r.get("variant", "") for r in _counted(records)}
    base = baseline_name(variants, order, filed_as)

    lines += _split_summary(records, splits, corpus)
    lines += [
        "## The comparison",
        "",
        "`word errors` is what the model got wrong against the script Nicklas "
        "read — an **upper bound**, because a number heard right and written as "
        "digits is counted wrong (`scripts/wordscore.py`). The other three are "
        "**lower bounds**: they count what this bench can see, and a quantity or "
        "an invention it cannot read is missing rather than absent "
        "(`docs/cleanup-bench.md`).",
        "",
    ]
    missing = missing_plain_shipped(variants, filed_as)
    if missing is not None:
        lines += [
            f"⚠ The plain shipped prompt was asked for as `{missing}` and no row holds "
            f"that prompt, so `{base}` stands in as the baseline every verdict below is "
            "measured against.",
            "",
        ]
    if older:
        lines += [
            f"⚠ {len(older)} score(s) were cleaned from a transcription the bench would not pick "
            f"now, marked *{OLDER_TRANSCRIPTION}* under *What each variant returned*. They are "
            "counted in the table as they were measured, not measured again "
            "(`docs/cleanup-bench.md`).",
            "",
        ]
    if unmarkable:
        lines += [
            f"⚠ {len(unmarkable)} more score(s) were cleaned from an older transcription too, but "
            "no line under *What each variant returned* can carry the mark — the clip is not in "
            "the corpus, or the variant's first draw of it is missing — so they are not in the "
            "count above.",
            "",
        ]
    header = ["variant", "prompt", "words"]
    for column in _COLUMNS:
        header += [
            f"{column}: word errors",
            f"{column}: numbers changed",
            f"{column}: invented",
            f"{column}: dropped clauses",
        ]
    header += ["failed", "verdict"]
    lines += ["| " + " | ".join(header) + " |", "|---" * len(header) + "|"]

    by_name = {v.name: v for v in variants}
    for name in order:
        totals = per_variant[name]
        variant = by_name.get(name)
        cells = [
            f"`{name}`",
            f"`{variant.prompt_name}`" if variant else "—",
            f"`{variant.word_list_name}`" if variant else "—",
        ]
        for column in _COLUMNS:
            tally = totals.get(column)
            if tally is None:
                cells += ["—", "—", "—", "—"]
                continue
            cells += [
                _fmt_rate(tally),
                str(tally.quantities_changed),
                str(len(tally.invented)),
                str(len(tally.dropped_clauses)),
            ]
        cells.append(str(sum(t.failures for t in totals.values())))
        if base is None or name == base:
            cells.append(_no_comparison(name, base))
        else:
            base_totals = per_variant.get(base, {})
            said = " · ".join(
                f"{column}: {verdict(base_totals.get(column), totals.get(column))}"
                for column in _COLUMNS
            )
            note = confirmation(base_totals, totals)
            cells.append(f"{said}{' — ' + note if note else ''}")
        lines.append("| " + " | ".join(cells) + " |")

    unassigned = {name: totals[UNASSIGNED] for name, totals in per_variant.items() if UNASSIGNED in totals}
    if unassigned:
        counts = ", ".join(f"`{name}` on {t.cases}" for name, t in sorted(unassigned.items()))
        lines += [
            "",
            f"⚠ Some clips carry no split and were scored in neither column: {counts}. "
            "Write `tune` or `holdout` into the clip's `.split` file beside its audio.",
        ]

    lines += [
        "",
        "**More damage beats fewer errors.** A variant whose verdict says *more "
        "damage* changed more numbers, invented more words or dropped more "
        "clauses than the baseline. That is worse even when its word errors "
        "fell: obvious damage a reader catches has become plausible damage a "
        "reader does not.",
        "",
        f"**{NOT_CONFIRMED.capitalize()}** means the tuning clips improved and the "
        "held-out ones did not. Do not ship it on the tuning number.",
        "",
        "**A verdict naming two case counts was measured on two different sets.** "
        "A variant whose cleanups failed on some clips has fewer chances to change "
        "a number, invent a word or drop a clause — so its damage counts are lower "
        "for a reason that is not an improvement, and the `more damage` sentence "
        "goes quiet for it. The `failed` column says how many; the verdict says on "
        "how few the comparison rests. An improvement measured on a smaller "
        f"held-out set is **{NOT_CONFIRMED}**.",
        "",
    ]
    lines += _spread_section(spreads(records, by_id, splits), order, base)
    lines += ["## What each variant returned", ""]

    # Draw 1's texts, like the table above them (GitHub issue #295), from the
    # records the table counts, so a renamed variant's first draw is listed under
    # the row's name (GitHub issue #296).
    for clip in clips:
        appearing = [
            first_draws[(name, clip.clip_id)] for name in order if (name, clip.clip_id) in first_draws
        ]
        if not appearing:
            continue
        lines += [f"### {clip.clip_id} — {splits.get(clip.clip_id) or UNASSIGNED}", ""]
        lines.append(
            f"**Script he read:** {clip.said}"
            if clip.said
            else "**Script he read:** *(no script stored with this clip)*"
        )
        lines += [f"**Raw:** {appearing[0].get('raw', '')}", ""]
        for name in order:
            record = first_draws.get((name, clip.clip_id))
            if record is None:
                lines.append(f"- **`{name}`** — *(not measured)*")
                continue
            fingerprint = record.get("fingerprint", "")
            first_stale = (fingerprint, clip.clip_id, FIRST_DRAW) in older
            stale = f" — ⚠ *{OLDER_TRANSCRIPTION}*" if first_stale else ""
            # Later draws are not listed here, so say how many of them were
            # fed an older transcription: the warning counts every draw
            # (GitHub issue #326).
            later = sum(
                1 for (f, c, d) in older if f == fingerprint and c == clip.clip_id and d != FIRST_DRAW
            )
            if later and first_stale:
                stale = f" — ⚠ *{OLDER_TRANSCRIPTION}* on the first draw and {later} later draw(s)"
            elif later:
                stale = f" — ⚠ *{OLDER_TRANSCRIPTION}* on {later} later draw(s)"
            if record.get("error"):
                lines.append(f"- **`{name}`** — *failed:* {record['error']}{stale}")
                continue
            hearing, changed = _score(record, clip.said)
            notes = [f"{hearing.errors} word error(s)"]
            if changed.quantities_changed:
                notes.append(
                    f"**{changed.quantities_changed} number(s) changed** "
                    f"({', '.join(changed.quantities_lost) or '—'} → "
                    f"{', '.join(changed.quantities_gained) or '—'})"
                )
            if changed.invented:
                notes.append(f"invented: {', '.join(changed.invented)}")
            if changed.dropped_clauses:
                notes.append(f"dropped: {'; '.join(changed.dropped_clauses)}")
            lines.append(f"- **`{name}`** — {' — '.join(notes)}{stale} — {record.get('cleaned', '')}")
        lines.append("")
    return "\n".join(lines)


__all__ = [
    "FIRST_DRAW",
    "LESS_BEYOND_THE_SPREAD",
    "MORE_BEYOND_THE_SPREAD",
    "NOT_CONFIRMED",
    "OLDER_TRANSCRIPTION",
    "UNMADE",
    "WITHIN_THE_SPREAD",
    "Comparison",
    "Spread",
    "Tally",
    "baseline_name",
    "compare",
    "confirmation",
    "draw_of",
    "missing_plain_shipped",
    "older_transcriptions",
    "render_report",
    "spread_verdict",
    "spreads",
    "tallies",
    "verdict",
]
