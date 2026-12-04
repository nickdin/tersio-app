"""The five dials reach the English prompt (GitHub issue #297, ADR-0011).

One English sentence per dial level, written fresh rather than translated, and
nothing at all for a dial at its Standard level — so a user who never moved a
dial gets the English prompt as it stood before the dials reached it, byte for
byte.  That earlier text is pinned here by its SHA-256, taken from the code on
2026-11-01 before anything changed, so a later edit to the constant cannot
carry the test along with it.
"""

from __future__ import annotations

import hashlib
import itertools
from dataclasses import replace

import pytest

from tersio import cleanup
from tersio.cleanup import (
    ADDITION_HEADINGS,
    ENGLISH,
    SWEDISH,
    Cleaner,
    CleanerError,
    build_system_prompt,
)
from tersio.config import Profile, default_profile

from test_cleanup import FAKE_KEY, _FakeAnthropicModule

#: SHA-256 of ``build_system_prompt(default_profile(), "en")``: the text before
#: issue #297's dials, with issue #331's first rule at normal volume.  Taken from
#: the candidate the cleanup bench measured for #331, which was built from the
#: code before that edit, so the edit could not carry the pin along with it.
PRE_DIALS_ENGLISH_SHA256 = "534eae98ca586ccd007bc24b0f9bd57f5a63bacc95544fa7a29911d0a1b6b540"

#: Every level each dial accepts.
LEVELS = {
    "polish": range(4),
    "written_language": range(4),
    "freedom": range(4),
    "structure": range(4),
    "emoji": range(3),
}


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _moved(dial: str, level: int) -> Profile:
    return replace(default_profile(), **{dial: level})


def _every_profile() -> list[Profile]:
    dials = list(LEVELS)
    return [
        replace(default_profile(), **dict(zip(dials, levels, strict=True)))
        for levels in itertools.product(*(LEVELS[d] for d in dials))
    ]


def test_the_standard_english_prompt_is_the_one_before_the_dials_byte_for_byte() -> None:
    assert _sha(build_system_prompt(default_profile(), ENGLISH)) == PRE_DIALS_ENGLISH_SHA256


def test_the_standard_english_prompt_with_an_addition_is_the_old_text_with_the_addition_under_it() -> None:
    profile = replace(default_profile(), addition_english="Spell Tersio with a capital T.")
    prompt = build_system_prompt(profile, ENGLISH)

    tail = f"\n\n{ADDITION_HEADINGS[ENGLISH]}\n\nSpell Tersio with a capital T."
    assert prompt.endswith(tail)
    assert _sha(prompt[: -len(tail)]) == PRE_DIALS_ENGLISH_SHA256


@pytest.mark.parametrize(
    ("dial", "level"),
    [
        (dial, level)
        for dial, levels in LEVELS.items()
        for level in levels
        if level != getattr(default_profile(), dial)
    ],
)
def test_every_dial_moved_from_standard_changes_the_english_prompt(dial: str, level: int) -> None:
    standard = build_system_prompt(default_profile(), ENGLISH)
    assert build_system_prompt(_moved(dial, level), ENGLISH) != standard


@pytest.mark.parametrize("dial", list(LEVELS))
def test_each_level_of_a_dial_gives_its_own_english_prompt(dial: str) -> None:
    prompts = {build_system_prompt(_moved(dial, level), ENGLISH) for level in LEVELS[dial]}
    assert len(prompts) == len(LEVELS[dial])


def test_the_english_sentences_are_the_ones_the_prompt_carries() -> None:
    profile = replace(default_profile(), polish=3, structure=2, emoji=1)
    sentences = cleanup.english_dial_sentences(profile)

    assert len(sentences) == 3
    prompt = build_system_prompt(profile, ENGLISH)
    assert all(sentence in prompt for sentence in sentences)
    assert cleanup.english_dial_sentences(default_profile()) == []


def test_no_english_dial_sentence_reaches_a_swedish_prompt_and_no_swedish_one_an_english_prompt() -> None:
    english_sentences = {
        sentence for levels in cleanup.ENGLISH_DIAL_SENTENCES.values() for sentence in levels.values()
    }
    swedish_fragments = {
        fragment.strip()
        for table in (
            cleanup._FRAGMENT_POLISH,
            cleanup._FRAGMENT_WRITTEN,
            cleanup._FRAGMENT_FREEDOM,
            cleanup._FRAGMENT_STRUCTURE,
            cleanup._FRAGMENT_EMOJI,
        )
        for fragment in table.values()
    }
    assert english_sentences and swedish_fragments
    for profile in _every_profile():
        swedish = build_system_prompt(profile, SWEDISH)
        english = build_system_prompt(profile, ENGLISH)
        assert not [s for s in english_sentences if s in swedish], profile
        assert not [f for f in swedish_fragments if f in english], profile


def test_the_swedish_prompt_is_untouched_by_the_english_dials() -> None:
    for profile in _every_profile():
        assert build_system_prompt(profile, SWEDISH) == cleanup._build_swedish_system_prompt(profile)


@pytest.mark.parametrize("freedom", range(4))
def test_the_guards_judge_an_english_cleanup_by_the_freedom_dial_as_they_do_a_swedish_one(
    freedom: int,
) -> None:
    assert cleanup.guard_freedom(_moved("freedom", freedom)) == freedom


#: A free rewrite: it keeps the meaning and under a third of the words, which the
#: strict guards refuse (token overlap 0.29 < 0.40) and the freedom-3 ones accept.
_RAMBLE = (
    "honestly the thing is that we should probably start the whole project over "
    "from the very beginning since nothing went the way we had planned"
)
_REWRITE = "Nothing went as planned, so we should probably restart the project."


def test_an_english_rewrite_under_freedom_3_reaches_the_user(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeAnthropicModule(_REWRITE)
    monkeypatch.setattr(cleanup, "_import_anthropic", lambda: fake)

    cleaned = Cleaner(FAKE_KEY, "a-model").clean(_RAMBLE, _moved("freedom", 3), language=ENGLISH)

    assert cleaned == _REWRITE


def test_the_same_rewrite_under_the_standard_profile_is_refused_by_the_guards(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeAnthropicModule(_REWRITE)
    monkeypatch.setattr(cleanup, "_import_anthropic", lambda: fake)

    with pytest.raises(CleanerError, match="token"):
        Cleaner(FAKE_KEY, "a-model").clean(_RAMBLE, default_profile(), language=ENGLISH)


def test_a_dial_beyond_its_range_is_clamped_as_the_swedish_dials_are() -> None:
    assert build_system_prompt(_moved("freedom", 9), ENGLISH) == build_system_prompt(
        _moved("freedom", 3), ENGLISH
    )
    assert build_system_prompt(_moved("emoji", -2), ENGLISH) == build_system_prompt(
        default_profile(), ENGLISH
    )
