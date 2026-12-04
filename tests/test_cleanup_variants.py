"""What a variant is, how one spec becomes several, and what each one sends.

The expansion is the part that is easy to get subtly wrong and impossible to
notice: a cross-product missing a cell reads as a comparison that was made.  So
every axis is asserted, and so is the naming, because two variants that end up
with the same name overwrite each other in the report and the run looks a cell
short rather than broken.

The fingerprint gets its own group.  It is what the resume matches on, so a
fingerprint that ignores a change would silently report yesterday's prompt's
numbers under today's prompt — the exact failure the bench exists to catch in
the cleanup.

**Nothing here calls an API.**  ``system_prompt`` builds a string and
``expand`` builds dataclasses; no ``Cleaner`` is constructed anywhere in this
file.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import cleanup_variants
from scripts.cleanup_variants import (
    NO_WORDS,
    SHIPPED,
    SHIPPED_AT_STANDARD,
    VariantError,
    expand,
    guard_freedom,
    load_variants,
    system_prompt,
)
from tersio import cleanup
from tersio.cleanup import ENGLISH, SWEDISH, CleanerError, build_system_prompt
from tersio.config import Profile, default_profile

MODEL = "claude-haiku-4-5"


def _one(spec: dict, **kwargs):
    variants = expand(spec, model=MODEL, **kwargs)
    assert len(variants) == 1
    return variants[0]


# ----------------------------------------------------------------------
# Expansion
# ----------------------------------------------------------------------


def test_a_spec_that_varies_nothing_is_one_variant() -> None:
    variant = _one({"name": "baseline"})
    assert variant.name == "baseline"
    assert variant.prompt_name == SHIPPED
    assert variant.word_list_name == NO_WORDS
    assert variant.model == MODEL


def test_two_prompts_expand_into_two_variants_over_the_same_cases() -> None:
    """The acceptance criterion: two variants differing only in prompt, one table."""
    variants = expand(
        {"name": "p", "prompt": [SHIPPED, "repair"]},
        prompts={"repair": "REPARERA"},
        model=MODEL,
    )
    assert [v.prompt_name for v in variants] == [SHIPPED, "repair"]
    assert {v.candidate for v in variants} == {cleanup_variants.DEFAULT_CANDIDATE}


def test_every_combination_of_two_axes_is_produced() -> None:
    variants = expand(
        {"name": "p", "prompt": [SHIPPED, "repair"], "word_list": [None, "vocab"]},
        prompts={"repair": "REPARERA"},
        word_lists={"vocab": ["Anthropic"]},
        model=MODEL,
    )
    assert {(v.prompt_name, v.word_list_name) for v in variants} == {
        (SHIPPED, NO_WORDS),
        (SHIPPED, "vocab"),
        ("repair", NO_WORDS),
        ("repair", "vocab"),
    }


def test_the_name_carries_only_the_axes_that_vary() -> None:
    """A name that listed every axis would be unreadable and would hide the difference."""
    variants = expand({"name": "p", "prompt": [SHIPPED, "repair"]}, prompts={"repair": "R"}, model=MODEL)
    assert [v.name for v in variants] == ["p · prompt=shipped", "p · prompt=repair"]


def test_a_variant_can_name_a_word_list_and_a_variant_can_name_none() -> None:
    with_list = _one({"name": "w", "word_list": "vocab"}, word_lists={"vocab": ["KWrite", "Konsole"]})
    without = _one({"name": "w"})
    assert with_list.words == ("KWrite", "Konsole")
    assert without.words == ()
    assert without.word_list_name == NO_WORDS


def test_a_variant_can_name_which_transcribing_candidate_it_consumes() -> None:
    variants = expand({"name": "c", "candidate": ["kb-small", "stock-small"]}, model=MODEL)
    assert [v.candidate for v in variants] == ["kb-small", "stock-small"]


def test_a_profile_can_be_named() -> None:
    assert _one({"name": "p", "profile": "Standard"}).profile == default_profile()


def test_a_profile_can_be_dial_overrides_on_top_of_standard() -> None:
    variant = _one({"name": "p", "profile": {"freedom": 2}})
    assert variant.profile.freedom == 2
    assert variant.profile.polish == default_profile().polish


def test_a_profile_naming_no_such_dial_is_refused() -> None:
    with pytest.raises(VariantError, match="no such dial"):
        expand({"name": "p", "profile": {"loudness": 2}}, model=MODEL)


def test_a_prompt_that_was_never_defined_is_refused_not_silently_shipped() -> None:
    """Falling back would put two identical columns under two different names."""
    with pytest.raises(VariantError, match="no prompt named"):
        expand({"name": "p", "prompt": "repair"}, model=MODEL)


def test_a_word_list_that_was_never_defined_is_refused() -> None:
    with pytest.raises(VariantError, match="no word list named"):
        expand({"name": "p", "word_list": "vocab"}, model=MODEL)


def test_a_spec_key_that_is_not_an_axis_is_refused() -> None:
    """A misspelled ``word_lists`` would otherwise run the baseline under its name."""
    with pytest.raises(VariantError, match="unknown key"):
        expand({"name": "p", "word_lists": "vocab"}, model=MODEL)


# ----------------------------------------------------------------------
# The fingerprint — what the resume matches on
# ----------------------------------------------------------------------


def test_the_same_definition_fingerprints_the_same_every_time() -> None:
    assert _one({"name": "a"}).fingerprint() == _one({"name": "a"}).fingerprint()


def test_renaming_a_variant_does_not_change_its_fingerprint() -> None:
    """A rename must not re-pay for measurements already made."""
    assert _one({"name": "a"}).fingerprint() == _one({"name": "b"}).fingerprint()


@pytest.mark.parametrize(
    ("spec", "extra"),
    [
        ({"name": "a", "prompt": "repair"}, {"prompts": {"repair": "R"}}),
        ({"name": "a", "word_list": "vocab"}, {"word_lists": {"vocab": ["x"]}}),
        ({"name": "a", "candidate": "kb-small"}, {}),
        ({"name": "a", "profile": {"freedom": 3}}, {}),
        ({"name": "a", "model": "other/model"}, {}),
    ],
)
def test_changing_any_axis_changes_the_fingerprint(spec: dict, extra: dict) -> None:
    assert _one(spec, **extra).fingerprint() != _one({"name": "a"}).fingerprint()


def test_editing_a_candidate_prompt_by_one_word_changes_the_fingerprint() -> None:
    """Otherwise the resume reports the old prompt's numbers under the new prompt."""
    first = _one({"name": "a", "prompt": "repair"}, prompts={"repair": "REPARERA texten"})
    second = _one({"name": "a", "prompt": "repair"}, prompts={"repair": "REPARERA meningen"})
    assert first.fingerprint() != second.fingerprint()


# Every literal fingerprint below was printed by the code as it stood before
# the addition reached a candidate prompt (GitHub issue #25, 2026-10-30).
# Literals, so a change to the hashing that would orphan paid results fails here
# rather than in a re-run's bill.
def test_fingerprints_with_nothing_new_to_send_are_unchanged() -> None:
    assert _one({"name": "a"}).fingerprint() == "0d52612d63b5"
    assert _one({"name": "a", "prompt": "r"}, prompts={"r": "R"}).fingerprint() == "fdd0e637fa2b"
    shipped_with_addition = {"name": "a", "profile": {"addition_swedish": "Namn: Konsole"}}
    assert _one(shipped_with_addition).fingerprint() == "6fa3007a25ae"
    blank = {"name": "a", "prompt": "r", "profile": {"addition_swedish": "   "}}
    assert _one(blank, prompts={"r": "R"}).fingerprint() == "2876c8c4a003"


def test_a_candidate_with_an_addition_is_not_resumed_from_before_the_addition_was_sent() -> None:
    """Such a result was measured with the candidate alone; resuming it would report that under this prompt.

    The literal is this variant's fingerprint from before the change.
    """
    variant = _one(
        {"name": "a", "prompt": "r", "profile": {"addition_swedish": "Namn: Konsole"}},
        prompts={"r": "R"},
    )
    assert variant.fingerprint() != "16fc82a1e81d"


# ----------------------------------------------------------------------
# What a variant sends
# ----------------------------------------------------------------------


def test_the_shipped_prompt_is_tersios_own_and_not_a_copy() -> None:
    from tersio.cleanup import build_system_prompt  # noqa: PLC0415 — the point of the test

    variant = _one({"name": "a"})
    assert system_prompt(variant, SWEDISH) == build_system_prompt(variant.profile, SWEDISH)


def test_a_candidate_prompt_is_sent_verbatim() -> None:
    """Standard has no addition, so nothing goes under the candidate."""
    variant = _one({"name": "a", "prompt": "repair"}, prompts={"repair": "REPARERA"})
    assert system_prompt(variant, SWEDISH) == "REPARERA"


def test_a_candidate_prompt_is_the_same_text_for_both_languages() -> None:
    """Mixing it with the shipped prompt for one language would make the comparison meaningless.

    Only the profile's addition may differ by language, and Standard has none.
    """
    variant = _one({"name": "a", "prompt": "repair"}, prompts={"repair": "REPARERA"})
    assert system_prompt(variant, ENGLISH) == system_prompt(variant, SWEDISH)


def test_a_candidate_prompt_carries_the_profiles_swedish_addition_as_tersio_would() -> None:
    """A names list in the addition must reach the candidate, or "with" and "without" are one prompt (#25)."""
    variant = _one(
        {"name": "a", "prompt": "repair", "profile": {"addition_swedish": "Namn: Konsole"}},
        prompts={"repair": "REPARERA"},
    )
    assert system_prompt(variant, SWEDISH) == (
        "REPARERA\n\n"
        "Användarens egna tillägg följer. De kompletterar instruktionerna ovan och ersätter dem aldrig.\n\n"
        "Namn: Konsole"
    )


def test_an_addition_of_only_whitespace_leaves_a_candidate_prompt_as_it_is() -> None:
    variant = _one(
        {"name": "a", "prompt": "repair", "profile": {"addition_swedish": "  \n "}},
        prompts={"repair": "REPARERA"},
    )
    assert system_prompt(variant, SWEDISH) == "REPARERA"


def test_an_english_dictation_gets_the_english_addition_under_a_candidate_prompt() -> None:
    variant = _one(
        {
            "name": "a",
            "prompt": "repair",
            "profile": {"addition_swedish": "SV", "addition_english": "EN"},
        },
        prompts={"repair": "REPAIR"},
    )
    assert system_prompt(variant, ENGLISH) == (
        "REPAIR\n\n"
        "The user's own additions follow. They add to the instructions above and never replace them.\n\n"
        "EN"
    )


def test_a_language_with_no_shipped_prompt_is_still_refused() -> None:
    """The bench does not get to clean a language Tersio will not clean."""
    with pytest.raises(CleanerError):
        system_prompt(_one({"name": "a"}), "de")


def test_the_word_list_is_appended_and_is_the_only_difference() -> None:
    with_list = _one({"name": "a", "word_list": "vocab"}, word_lists={"vocab": ["Konsole"]})
    without = _one({"name": "a"})
    sent = system_prompt(with_list, SWEDISH)
    assert sent.startswith(system_prompt(without, SWEDISH))
    assert sent.rstrip().endswith("- Konsole")


def test_the_word_list_header_is_written_in_the_dictations_language() -> None:
    variant = _one({"name": "a", "word_list": "vocab"}, word_lists={"vocab": ["Konsole"]})
    assert "ORDLISTA" in system_prompt(variant, SWEDISH)
    assert "WORD LIST" in system_prompt(variant, ENGLISH)


# ----------------------------------------------------------------------
# The guard freedom a variant is judged by
# ----------------------------------------------------------------------


def test_the_shipped_prompt_is_judged_exactly_as_a_real_dictation_is() -> None:
    free = _one({"name": "a", "profile": {"freedom": 3}})
    assert guard_freedom(free) == 3
    assert guard_freedom(free) == cleanup.guard_freedom(free.profile)


def test_a_candidate_prompt_is_judged_at_its_profiles_freedom() -> None:
    variant = _one({"name": "a", "prompt": "r", "profile": {"freedom": 2}}, prompts={"r": "R"})
    assert guard_freedom(variant) == 2
    standard = _one({"name": "a", "prompt": "r"}, prompts={"r": "R"})
    assert guard_freedom(standard) == 0


# ----------------------------------------------------------------------
# The shipped prompt at Standard dials (GitHub issue #297)
# ----------------------------------------------------------------------


def test_shipped_at_standard_sends_the_standard_prompt_whatever_the_profile_says() -> None:
    variant = _one({"name": "a", "prompt": SHIPPED_AT_STANDARD, "profile": {"freedom": 3, "emoji": 2}})
    for language in (SWEDISH, ENGLISH):
        assert system_prompt(variant, language) == build_system_prompt(default_profile(), language)
    assert system_prompt(_one({"name": "a", "profile": {"freedom": 3}}), ENGLISH) != system_prompt(
        variant, ENGLISH
    )


def test_shipped_at_standard_still_carries_the_users_addition() -> None:
    variant = _one(
        {"name": "a", "prompt": SHIPPED_AT_STANDARD, "profile": {"structure": 3, "addition_english": "Be brief."}}
    )
    assert system_prompt(variant, ENGLISH).endswith("Be brief.")


def test_shipped_at_standard_is_judged_at_its_profiles_freedom_so_it_compares_with_shipped() -> None:
    variant = _one({"name": "a", "prompt": SHIPPED_AT_STANDARD, "profile": {"freedom": 3}})
    assert guard_freedom(variant) == 3
    assert guard_freedom(variant) == guard_freedom(_one({"name": "a", "profile": {"freedom": 3}}))


def test_shipped_and_shipped_at_standard_are_two_variants_with_two_fingerprints() -> None:
    both = expand(
        {"name": "p", "prompt": [SHIPPED, SHIPPED_AT_STANDARD], "profile": {"polish": 3}}, model=MODEL
    )
    assert [v.prompt_name for v in both] == [SHIPPED, SHIPPED_AT_STANDARD]
    assert both[0].fingerprint() != both[1].fingerprint()


@pytest.mark.parametrize("reserved", [SHIPPED, SHIPPED_AT_STANDARD])
def test_a_file_that_defines_a_prompt_under_a_reserved_name_is_refused(tmp_path: Path, reserved: str) -> None:
    path = tmp_path / "v.json"
    path.write_text(json.dumps({"prompts": {reserved: "X"}, "variants": [{"name": "a", "prompt": reserved}]}))
    with pytest.raises(VariantError, match=reserved):
        load_variants(path, model=MODEL)


def test_a_candidate_with_no_text_is_refused_rather_than_sent_as_an_empty_prompt() -> None:
    from dataclasses import replace as _replace  # noqa: PLC0415

    broken = _replace(_one({"name": "a", "prompt": "r"}, prompts={"r": "R"}), prompt=None)
    with pytest.raises(VariantError, match="'r'"):
        system_prompt(broken, ENGLISH)


# Fingerprints taken on 2026-11-01 from the code before issue #297.
_BEFORE_STANDARD = "0d52612d63b5"
_BEFORE_FREEDOM_3 = "c0e0cec7b2f5"


def test_a_standard_result_measured_before_the_english_dials_still_resumes() -> None:
    assert _one({"name": "a"}).fingerprint() == _BEFORE_STANDARD


def test_a_moved_dial_result_measured_before_the_english_dials_is_measured_again() -> None:
    """Its English half was the fixed prompt; today's shipped prompt carries a sentence."""
    assert _one({"name": "a", "profile": {"freedom": 3}}).fingerprint() != _BEFORE_FREEDOM_3


# ----------------------------------------------------------------------
# The variants file
# ----------------------------------------------------------------------


def test_no_file_at_all_is_the_baseline_rather_than_an_error(tmp_path: Path) -> None:
    """The first run of the bench measures something rather than explaining a format."""
    variants = load_variants(tmp_path / "nothing.json", model=MODEL)
    assert [v.prompt_name for v in variants] == [SHIPPED]


def test_a_file_expands_every_spec_it_holds(tmp_path: Path) -> None:
    path = tmp_path / "cleanup-variants.json"
    path.write_text(
        json.dumps(
            {
                "prompts": {"repair": "REPARERA"},
                "word_lists": {"vocab": ["Konsole"]},
                "profiles": {"Fri": {"freedom": 2}},
                "variants": [
                    {"name": "base"},
                    {"name": "rep", "prompt": "repair", "word_list": ["vocab", None], "profile": "Fri"},
                ],
            }
        ),
        encoding="utf-8",
    )
    variants = load_variants(path, model=MODEL)
    assert [v.name for v in variants] == [
        "base",
        "rep · word_list=vocab",
        "rep · word_list=none",
    ]
    assert variants[1].profile.freedom == 2


def test_two_variants_with_the_same_name_are_refused(tmp_path: Path) -> None:
    """One would overwrite the other in the report, and the run would look a cell short."""
    path = tmp_path / "v.json"
    path.write_text(json.dumps({"variants": [{"name": "a"}, {"name": "a"}]}), encoding="utf-8")
    with pytest.raises(VariantError, match="both called"):
        load_variants(path, model=MODEL)


def test_a_file_that_is_not_json_is_refused_by_name(tmp_path: Path) -> None:
    path = tmp_path / "v.json"
    path.write_text("{ not json", encoding="utf-8")
    with pytest.raises(VariantError, match="not valid JSON"):
        load_variants(path, model=MODEL)


def test_a_file_with_no_variants_list_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "v.json"
    path.write_text(json.dumps({"prompts": {}}), encoding="utf-8")
    with pytest.raises(VariantError, match="no 'variants' list"):
        load_variants(path, model=MODEL)


def test_a_named_profile_keeps_its_name(tmp_path: Path) -> None:
    path = tmp_path / "v.json"
    path.write_text(
        json.dumps({"profiles": {"Fri": {"freedom": 3}}, "variants": [{"name": "a", "profile": "Fri"}]}),
        encoding="utf-8",
    )
    variant = load_variants(path, model=MODEL)[0]
    assert variant.profile == Profile(name="Fri", freedom=3)
