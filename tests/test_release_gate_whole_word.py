"""The release gate matches an address's whole local part as a whole word (#396).

A short local part such as ``bot`` must not refuse "both" or "robot", yet must
still refuse the text where it stands as a word.  The full address and the
split parts of a long local part match as they always did, as plain substrings.
"""
from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if not (ROOT / "tools" / "release_export").is_dir() and not (ROOT / "docs" / "agents").is_dir():
    pytest.skip("the public copy ships no export tool to test", allow_module_level=True)

from tools.release_export import gate  # noqa: E402

REFUSAL = "a personal address or a part of its name"


def _hits(tmp_path: Path, address: str, text: str) -> list[str]:
    """The gate's refusals for one file holding ``text``, given a history of ``address``."""
    (tmp_path / "note.md").write_text(text, encoding="utf-8")
    needles = gate.personal_needles(gate.History(((address, "Some Person"),)))
    return gate.gate(tmp_path, ["note.md"], needles, None)


@pytest.mark.parametrize(
    "text",
    [
        "Pressing both keys starts a robot.",
        "The bottle, a bots' club and a botany lesson.",
        "abot and bota and 2bot and bot2.",
    ],
)
def test_a_short_local_part_inside_a_longer_word_passes(tmp_path, text) -> None:
    assert _hits(tmp_path, "bot@example.org", text) == []


@pytest.mark.parametrize(
    "text",
    [
        "ask bot about it",
        "Bot",
        "BOT.",
        "(bot)",
        "a_bot_b",
        "bot, bot",
    ],
)
def test_a_short_local_part_standing_as_a_word_is_refused(tmp_path, text) -> None:
    assert _hits(tmp_path, "bot@example.org", text) == [f"note.md:1: {REFUSAL}"]


def test_the_full_address_is_still_refused(tmp_path) -> None:
    assert _hits(tmp_path, "bot@example.org", "write to bot@example.org today") == [
        f"note.md:1: {REFUSAL}"
    ]


def test_the_full_address_is_refused_where_the_local_part_alone_would_not_be(tmp_path) -> None:
    # "xbot@example.org" holds "bot" inside a word, so only the plain address needle refuses it.
    assert _hits(tmp_path, "bot@example.org", "write to xbot@example.org") == [
        f"note.md:1: {REFUSAL}"
    ]


@pytest.mark.parametrize("text", ["räbot och botår", "ébot botä", "٣bot bot٣"])
def test_a_letter_or_digit_of_any_script_next_to_the_local_part_makes_it_part_of_a_word(
    tmp_path, text
) -> None:
    assert _hits(tmp_path, "bot@example.org", text) == []


@pytest.mark.parametrize("text", ["bot_x", "x.bot"])
def test_an_underscore_or_a_dot_next_to_the_local_part_still_breaks_the_word(tmp_path, text) -> None:
    assert _hits(tmp_path, "bot@example.org", text) == [f"note.md:1: {REFUSAL}"]


def test_a_long_local_part_is_refused_where_it_stands_as_a_word(tmp_path) -> None:
    text = "see firstname.lastname for it"
    assert _hits(tmp_path, "firstname.lastname@example.org", text) == [f"note.md:1: {REFUSAL}"]


def test_a_dotted_local_part_of_short_pieces_is_refused_only_by_the_whole_word_needle(tmp_path) -> None:
    # Every piece of "ab.cd.ef" is under 4 characters, so no split part exists to refuse it.
    assert _hits(tmp_path, "ab.cd.ef@example.org", "see ab.cd.ef for it") == [f"note.md:1: {REFUSAL}"]
    assert _hits(tmp_path, "ab.cd.ef@example.org", "see xab.cd.efx for it") == []


def test_the_split_parts_of_a_long_local_part_still_match_inside_words(tmp_path) -> None:
    # "lastnamey" holds the split part "lastname"; no whole-word rule applies to a split part.
    assert _hits(tmp_path, "firstname.lastname@example.org", "a lastnamey thing") == [
        f"note.md:1: {REFUSAL}"
    ]


def test_a_short_local_part_is_never_dropped_for_its_length(tmp_path) -> None:
    # A one-letter local part is still refused as a word: no minimum length.
    assert _hits(tmp_path, "x@example.org", "the letter x here") == [f"note.md:1: {REFUSAL}"]
    assert _hits(tmp_path, "x@example.org", "a text about an extra box") == []
