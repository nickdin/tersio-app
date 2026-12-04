"""Three defects the code review of wave 1 found in the prompt additions (#133).

#154 — the bench's variant identity; #157 — the language of the heading above
an addition; #159 — a bad addition in ``config.json``.  Each group names its
finding, and each test would fail on the code as it stood before the fix.
"""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from scripts.cleanup_variants import expand
from tersio import cleanup
from tersio.cleanup import build_system_prompt
from tersio.config import Config, default_profile

MODEL = "claude-haiku-4-5"


def _variant(profile: dict):
    variants = expand({"name": "a", "profile": profile}, model=MODEL)
    assert len(variants) == 1
    return variants[0]


# ----------------------------------------------------------------------
# Finding #154 — an edited addition is a different variant
# ----------------------------------------------------------------------


def test_variants_differing_only_by_the_swedish_addition_have_different_fingerprints() -> None:
    one = _variant({"addition_swedish": "Skriv Tersio"})
    other = _variant({"addition_swedish": "Något helt annat"})

    assert one.fingerprint() != other.fingerprint()


def test_variants_differing_only_by_the_english_addition_have_different_fingerprints() -> None:
    one = _variant({"addition_english": "Spell Tersio in capitals."})
    other = _variant({"addition_english": "Something else entirely."})

    assert one.fingerprint() != other.fingerprint()


def test_an_addition_in_the_other_language_is_not_mistaken_for_this_ones() -> None:
    swedish = _variant({"addition_swedish": "Samma text"})
    english = _variant({"addition_english": "Samma text"})

    assert swedish.fingerprint() != english.fingerprint()


# ----------------------------------------------------------------------
# Finding #157 — the heading is in the language of the prompt it follows
# ----------------------------------------------------------------------

_ENGLISH_HEADING_START = "The user's own additions follow"


def _profile(**fields):
    return replace(default_profile(), **fields)


def test_the_swedish_prompt_with_an_addition_carries_no_english_heading() -> None:
    prompt = build_system_prompt(_profile(addition_swedish="Stava Tersio."), "sv")

    assert _ENGLISH_HEADING_START not in prompt
    assert "Användarens egna tillägg följer." in prompt
    assert prompt.endswith("Stava Tersio.")


@pytest.mark.parametrize("bad", [None, 0, ["a list"], {"a": "dict"}])
def test_a_non_string_addition_is_reset_at_load_with_a_warning_naming_the_field(
    tmp_path, caplog, bad  # noqa: ANN001
) -> None:
    """Finding #159 — the load refuses it, so a cleaned dictation is not raw."""
    path = tmp_path / "config.json"
    path.write_text(json.dumps({
        "profiles": [{"name": "Chatt", "addition_swedish": bad, "addition_english": "Keep."}],
        "active_profile": "Chatt",
    }))

    with caplog.at_level("WARNING"):
        profile = Config.load(path).get_active_profile()

    assert profile.addition_swedish == ""
    assert profile.addition_english == "Keep."
    assert "addition_swedish" in caplog.text
    assert "Chatt" in caplog.text
    assert repr(bad) in caplog.text
    # And the prompt builds — the AttributeError was the whole failure.
    assert build_system_prompt(profile, "sv") == build_system_prompt(default_profile(), "sv")


def test_the_english_prompt_with_an_addition_keeps_the_english_heading() -> None:
    prompt = build_system_prompt(_profile(addition_english="Spell Tersio."), "en")

    assert _ENGLISH_HEADING_START in prompt
    assert "Användarens" not in prompt.split(cleanup._PROMPT_ENGLISH, 1)[1]
