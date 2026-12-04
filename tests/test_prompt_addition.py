"""The user's own addition to the cleanup prompt (GitHub issue #133, ADR-0010).

One addition per profile and per language, appended under Tersio's prompt and
never replacing it.  Empty means the shipped prompt byte for byte, which is
what the bench measures.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from tersio import cleanup, emplog, pipeline
from tersio.cleanup import ADDITION_HEADINGS, SWEDISH, Cleaner, build_system_prompt
from tersio.config import Config, Profile, default_profile

from test_pipeline import _run


def _with(**fields: str) -> Profile:
    return replace(default_profile(), **fields)


# ---------------------------------------------------------------------------
# The prompt
# ---------------------------------------------------------------------------

def test_a_swedish_addition_ends_the_swedish_prompt_and_english_carries_only_its_own() -> None:
    profile = _with(addition_swedish="Stava Nicklas med ck.", addition_english="Spell Tersio in capitals.")

    swedish = build_system_prompt(profile, "sv")
    english = build_system_prompt(profile, "en")

    assert swedish.startswith(build_system_prompt(default_profile(), "sv"))
    assert swedish.endswith("Stava Nicklas med ck.")
    assert "Spell Tersio" not in swedish
    assert english.startswith(build_system_prompt(default_profile(), "en"))
    assert english.endswith("Spell Tersio in capitals.")
    assert "Stava Nicklas" not in english


def test_the_addition_is_separated_from_tersios_prompt_by_the_heading() -> None:
    prompt = build_system_prompt(_with(addition_swedish="Hej."), "sv")
    shipped = build_system_prompt(default_profile(), "sv")

    assert prompt == f"{shipped}\n\n{ADDITION_HEADINGS[SWEDISH]}\n\nHej."


def test_empty_additions_give_the_shipped_prompts_byte_for_byte() -> None:
    assert build_system_prompt(default_profile(), "en") == cleanup._PROMPT_ENGLISH
    assert build_system_prompt(default_profile(), "sv") == cleanup._build_swedish_system_prompt(
        default_profile()
    )
    blank = _with(addition_swedish="  \n", addition_english="")
    assert build_system_prompt(blank, "sv") == build_system_prompt(default_profile(), "sv")
    assert build_system_prompt(blank, "en") == cleanup._PROMPT_ENGLISH


def test_an_addition_does_not_move_the_guards() -> None:
    profile = _with(addition_swedish="Var fri.", addition_english="Be free.", freedom=1)
    assert cleanup.guard_freedom(profile) == 1
    assert cleanup.guard_freedom(_with(addition_english="Be very free.")) == cleanup.guard_freedom(
        default_profile()
    )


# ---------------------------------------------------------------------------
# The configuration file
# ---------------------------------------------------------------------------

def test_a_config_written_before_the_addition_loads_with_empty_additions(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"profiles": [{"name": "Chatt", "emoji": 2}], "active_profile": "Chatt"}))

    profile = Config.load(path).get_active_profile()

    assert (profile.addition_swedish, profile.addition_english) == ("", "")


def test_saving_writes_the_additions_and_loading_reads_them_back(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    cfg = Config.load(path)
    cfg.profiles = [_with(addition_swedish="Stava Nicklas med ck.", addition_english="Keep it dry.")]
    cfg.save(path)

    on_disk = json.loads(path.read_text())["profiles"][0]
    assert on_disk["addition_swedish"] == "Stava Nicklas med ck."
    assert on_disk["addition_english"] == "Keep it dry."
    reloaded = Config.load(path).get_active_profile()
    assert reloaded.addition_swedish == "Stava Nicklas med ck."
    assert reloaded.addition_english == "Keep it dry."


# ---------------------------------------------------------------------------
# The record
# ---------------------------------------------------------------------------

def test_the_record_carries_both_additions_for_a_cleaned_dictation(tmp_path: Path) -> None:
    path = tmp_path / "empirics.jsonl"
    emplog.write_entry(
        mode="cleaned", outcome="pasted_cleaned", raw_text="hej", cleaned_text="Hej.",
        profile=_with(addition_swedish="sv-text", addition_english="en-text"),
        whisper_model="m", path=path,
    )
    profile = json.loads(path.read_text().splitlines()[0])["profile"]
    assert profile["addition_swedish"] == "sv-text"
    assert profile["addition_english"] == "en-text"


def test_raw_mode_records_no_additions(tmp_path: Path) -> None:
    path = tmp_path / "empirics.jsonl"
    emplog.write_entry(mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m", path=path)
    assert json.loads(path.read_text().splitlines()[0])["profile"] is None


# ---------------------------------------------------------------------------
# The guards, through the pipeline
# ---------------------------------------------------------------------------

class _ExplodingProvider(Cleaner):
    """The real Cleaner with the provider stubbed: it obeys the addition badly."""

    def __init__(self) -> None:
        super().__init__("key", "model")
        self.system_prompts: list[str] = []

    def _call_anthropic(self, system_prompt: str, user_prompt: str) -> str:
        self.system_prompts.append(system_prompt)
        return "ÖH DET HÄR ÄR EN MENING SOM BLEV SKRIKEN."


def test_an_addition_that_makes_the_output_trip_a_guard_delivers_raw_text_with_the_note() -> None:
    cleaner = _ExplodingProvider()
    profile = _with(addition_swedish="Skriv allt med versaler.")

    outcome, parts, written = _run(cleaner=cleaner, profile=profile)

    assert cleaner.system_prompts[0].endswith("Skriv allt med versaler.")
    assert outcome == "fallback_raw"
    assert parts["delivery"].pasted == ["öh det här är en mening"]
    assert parts["notifier"].said == [pipeline.OUTCOME_NOTICE["fallback_raw"]]
    assert "output_guard:all_caps" in written[0]["fallback_reason"]
    assert written[0]["profile"].addition_swedish == "Skriv allt med versaler."
