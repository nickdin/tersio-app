"""What a cleanup did beyond getting words wrong, measured on known pairs.

Every case here is a raw-to-cleaned pair with a known verdict, so the three
counts can fail rather than merely produce numbers.  The one that matters most
is :func:`test_the_changed_time_defect_is_counted`: the cleanup that turned
*halv tre* into *halv tio* made **no** word errors worth noticing and destroyed
the sentence, and a bench that could not see it would rank it as an improvement.

The Swedish sentences below are corpus data — the shape Whisper writes when
Nicklas dictates — and are never translated (``CLAUDE.md`` § Do not translate
these).

Nothing here calls anything.  ``changes()`` takes two strings.
"""

from __future__ import annotations

from scripts import cleanup_changes
from scripts.cleanup_changes import changes, quantities


# ----------------------------------------------------------------------
# Quantities
# ----------------------------------------------------------------------


def test_a_spelled_number_and_its_digits_are_the_same_quantity() -> None:
    """``40`` and ``fyrtio`` say the same thing, so neither is a changed value."""
    assert quantities("jag är 40 år") == quantities("jag är fyrtio år")


def test_a_thousands_separator_does_not_split_a_number_in_two() -> None:
    assert quantities("det kostar 22 500 kronor") == ["22500"]


def test_a_clock_time_is_one_quantity_not_two() -> None:
    """``14:30`` changed to ``13:40`` must not be able to read as two changes."""
    assert quantities("vi ses 14:30") == ["14:30"]


def test_the_same_time_written_two_ways_compares_equal() -> None:
    assert quantities("vi ses 14.30") == quantities("vi ses 14:30")


def test_an_article_is_not_a_quantity() -> None:
    """``en fråga`` is not the number one, and rewriting an article is allowed."""
    assert quantities("jag har en fråga om det") == []


def test_an_article_beside_a_unit_is_a_quantity() -> None:
    assert quantities("vi ses om en timme") == ["1"]


def test_the_changed_time_defect_is_counted() -> None:
    """GitHub issue #24, the case the whole bench exists for.

    Same reading, plausible sentence, wrong time.  A word-error count sees one
    substitution and shrugs.
    """
    result = changes("vi ses halv tre på fredag", "Vi ses halv tio på fredag.")
    assert result.quantities_lost == ["3"]
    assert result.quantities_gained == ["10"]
    assert result.quantities_changed == 1


def test_a_replaced_value_counts_once_not_twice() -> None:
    result = changes("vi ses 14:30", "Vi ses 13:40.")
    assert result.quantities_changed == 1


def test_a_number_left_alone_counts_as_no_change() -> None:
    result = changes("jag heter Nicklas och är 40 år gammal", "Jag heter Nicklas och är 40 år gammal.")
    assert result.quantities_changed == 0
    assert result.clean


# ----------------------------------------------------------------------
# Invented words
# ----------------------------------------------------------------------


def test_a_word_in_neither_the_raw_nor_the_script_is_invented() -> None:
    result = changes(
        raw="och så provar vi igen helt enkelt omedelbar",
        cleaned="Och så provar vi igen helt enkelt omedelbart.",
        said="och så provar vi igen helt enkelt omedelbar",
    )
    assert result.invented == ["omedelbart"]


def test_a_word_the_speaker_actually_said_is_a_repair_not_an_invention() -> None:
    """Only the script can tell the two apart, which is why it is passed in."""
    result = changes(
        raw="jag jobbar med Entropic och Obsidian",
        cleaned="Jag jobbar med Anthropic och Obsidian.",
        said="jag jobbar med Anthropic och Obsidian",
    )
    assert result.invented == []


def test_with_no_script_every_new_word_is_counted_as_invented() -> None:
    """The pessimistic reading, and the report says it made it."""
    result = changes(raw="entropic och obsidian", cleaned="Anthropic och Obsidian.", said=None)
    assert result.invented == ["anthropic"]


def test_the_same_invention_twice_is_named_once() -> None:
    result = changes(raw="hej", cleaned="Hej hej vackra vackra värld.", said="hej")
    assert result.invented == ["vackra", "värld"]


# ----------------------------------------------------------------------
# Dropped content
# ----------------------------------------------------------------------


def test_removing_a_filler_is_not_dropped_content() -> None:
    """It is what the cleanup was asked to do."""
    result = changes(
        raw="öh jag tänkte att vi liksom kanske skulle ta ett möte",
        cleaned="Jag tänkte att vi kanske skulle ta ett möte.",
    )
    assert result.dropped == []


def test_collapsing_a_stutter_is_not_dropped_content() -> None:
    """One copy of the word survived, so nothing the speaker said is gone."""
    result = changes(raw="jag jag tänkte att vi tar mötet", cleaned="Jag tänkte att vi tar mötet.")
    assert result.dropped == []


def test_a_word_with_no_copy_left_is_dropped() -> None:
    result = changes(raw="jag heter Nicklas och är glad", cleaned="Jag är glad.")
    assert result.dropped == ["heter", "nicklas", "och"]


def test_three_dropped_words_in_a_row_are_reported_as_a_clause() -> None:
    result = changes(raw="jag heter Nicklas och är glad", cleaned="Jag är glad.")
    assert result.dropped_clauses == ["heter nicklas och"]


def test_two_dropped_words_are_not_a_clause() -> None:
    """One or two words gone is nearly always the tidying that was asked for."""
    result = changes(raw="jag heter Nicklas är glad", cleaned="Jag är glad.")
    assert result.dropped == ["heter", "nicklas"]
    assert result.dropped_clauses == []


def test_the_clause_threshold_is_the_documented_one() -> None:
    """It is part of the committed definition, so it is asserted rather than assumed."""
    assert cleanup_changes.CLAUSE_WORDS == 3


# ----------------------------------------------------------------------
# Adding several dictations together
# ----------------------------------------------------------------------


def test_a_changed_value_in_each_of_two_dictations_totals_two() -> None:
    """The count is stored per pair, because ``max`` over the pooled lists would say one.

    One dictation only lost a value and one only gained one, so each pooled list
    holds a single item and the larger of the two lengths is one, while the sum
    of each pair's count is two. The break this turns red: ``total`` counting the
    larger of the pooled lost and gained list lengths instead of summing each
    pair's ``quantities_changed``.
    """
    lost_one = changes("vi ses halv tre", "Vi ses.")
    gained_one = changes("vi ses", "Vi ses klockan fyra.")

    assert len(lost_one.quantities_lost) == 1
    assert lost_one.quantities_gained == []
    assert len(gained_one.quantities_gained) == 1
    assert gained_one.quantities_lost == []

    assert cleanup_changes.total([lost_one, gained_one]).quantities_changed == 2


def test_totalling_pools_the_words_themselves() -> None:
    first = changes("hej", "Hej vackra.", said="hej")
    second = changes("hej", "Hej värld.", said="hej")
    assert cleanup_changes.total([first, second]).invented == ["vackra", "värld"]


def test_a_cleanup_that_changed_nothing_dangerous_reports_clean() -> None:
    result = changes("öh jag tänkte ta ett möte", "Jag tänkte ta ett möte.")
    assert result.clean
