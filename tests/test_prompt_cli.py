"""The ``prompt`` subcommand, offline: what it prints is what the builder returns.

The config is redirected to a temporary directory, so no test reads or writes the
real ``~/.config/tersio/config.json``.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tersio import __main__ as entry_point
from tersio import prompt_cli
from tersio.cleanup import (
    ENGLISH,
    ENGLISH_DIAL_SENTENCES,
    MEASURED_MODEL,
    SWEDISH,
    build_system_prompt,
)
from tersio.config import Config, Profile, default_profile

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _own_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))


def _save(*, model: str = MEASURED_MODEL, profiles: list[Profile] | None = None) -> None:
    cfg = Config._defaults()
    cfg.cleanup_model = model
    if profiles is not None:
        cfg.profiles = profiles
        cfg.active_profile = profiles[0].name
    cfg.save()


def _profile(**fields: object) -> Profile:
    base = default_profile()
    for key, value in fields.items():
        setattr(base, key, value)
    return base


def test_it_prints_byte_for_byte_what_the_builder_returns_addition_included(
    capsys: pytest.CaptureFixture[str],
) -> None:
    profile = _profile(addition_swedish="Skriv alltid Nicklas med stort N.", addition_english="Keep it terse.")
    _save(profiles=[profile])

    for language in (SWEDISH, ENGLISH):
        assert prompt_cli.main(["--language", language]) == prompt_cli.EXIT_OK
        assert capsys.readouterr().out == build_system_prompt(profile, language)

    assert "Skriv alltid Nicklas" in build_system_prompt(profile, SWEDISH)


def test_the_english_prompt_is_printed_with_the_active_profiles_dial_sentences(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """GitHub issue #297: the dials reach English, and the command shows it."""
    profile = _profile(structure=2, emoji=1)
    _save(profiles=[profile])

    assert prompt_cli.main(["--language", ENGLISH]) == prompt_cli.EXIT_OK
    out = capsys.readouterr().out

    assert out == build_system_prompt(profile, ENGLISH)
    assert ENGLISH_DIAL_SENTENCES["structure"][2] in out
    assert ENGLISH_DIAL_SENTENCES["emoji"][1] in out


def test_a_named_profile_is_the_one_printed(capsys: pytest.CaptureFixture[str]) -> None:
    other = _profile(name="Formell", freedom=3)
    _save(profiles=[default_profile(), other])

    assert prompt_cli.main(["--profile", "Formell"]) == prompt_cli.EXIT_OK
    assert capsys.readouterr().out == build_system_prompt(other, SWEDISH)


def test_the_measured_model_gets_no_model_line(capsys: pytest.CaptureFixture[str]) -> None:
    _save(model=MEASURED_MODEL)
    prompt_cli.main([])
    assert capsys.readouterr().out == build_system_prompt(default_profile(), SWEDISH)


def test_another_model_ends_the_output_with_one_line_naming_the_tuned_model(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _save(model="openai/gpt-4o-mini")
    assert prompt_cli.main([]) == prompt_cli.EXIT_OK
    out = capsys.readouterr().out

    shipped = build_system_prompt(default_profile(), SWEDISH)
    assert out.startswith(shipped)
    tail = out[len(shipped):]
    assert tail == "\n" + prompt_cli.model_line("openai/gpt-4o-mini") + "\n"
    assert MEASURED_MODEL in tail and "openai/gpt-4o-mini" in tail


def test_an_unknown_profile_exits_non_zero_naming_it(capsys: pytest.CaptureFixture[str]) -> None:
    _save()
    assert prompt_cli.main(["--profile", "Nope"]) != prompt_cli.EXIT_OK
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "'Nope'" in captured.err and "profile" in captured.err


def test_a_language_with_no_prompt_exits_non_zero_naming_it(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _save()
    assert prompt_cli.main(["--language", "de"]) != prompt_cli.EXIT_OK
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "'de'" in captured.err and "language" in captured.err


def test_the_entry_point_reaches_the_subcommand(capsys: pytest.CaptureFixture[str]) -> None:
    _save()
    assert entry_point.main(["prompt", "--language", ENGLISH]) == 0
    assert capsys.readouterr().out == build_system_prompt(default_profile(), ENGLISH)


def test_the_measured_model_has_one_home() -> None:
    """The name is spelled in ``cleanup.py`` and the CLI reads it from there."""
    cli = (ROOT / "tersio" / "prompt_cli.py").read_text()
    assert "claude-haiku" not in cli
    assert "MEASURED_MODEL" in cli


def test_no_second_assembly_of_the_prompt_exists_outside_the_builder() -> None:
    """Nothing but the builder's own files reads the prompt texts or the addition.

    Assembling a prompt anywhere else — from the prompt bodies, the addition
    fields or their headings — is the copy that drifts.
    """
    assembly = re.compile(
        r"_PROMPT_BASE|_PROMPT_ENGLISH|_build_swedish_system_prompt|_with_addition"
        r"|ADDITION_HEADINGS|\.addition_(?:swedish|english)"
    )
    # The builder; the fields' definition; the record's copy of the fields.
    allowed = {"cleanup.py", "config.py", "emplog.py"}
    offenders = [
        str(path.relative_to(ROOT))
        for path in sorted((ROOT / "tersio").rglob("*.py"))
        if path.name not in allowed and assembly.search(path.read_text())
    ]
    assert offenders == []
    assert "build_system_prompt" in (ROOT / "tersio" / "prompt_cli.py").read_text()
