"""``./run.sh prompt --translated``: the translation prompt, as it is sent.

GitHub issue #298.  Offline, on a throwaway configuration, like
``tests/test_prompt_cli.py``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tersio import prompt_cli
from tersio.cleanup import ENGLISH, MEASURED_MODEL, SWEDISH, build_system_prompt
from tersio.config import Config, Profile, default_profile


@pytest.fixture(autouse=True)
def _own_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))


def _save(profile: Profile, *, model: str = MEASURED_MODEL) -> None:
    cfg = Config._defaults()
    cfg.cleanup_model = model
    cfg.profiles = [profile]
    cfg.active_profile = profile.name
    cfg.save()


def _profile() -> Profile:
    profile = default_profile()
    profile.polish = 3
    profile.addition_english = "Write dates the American way."
    profile.addition_swedish = "Skriv alltid Nicklas med stort N."
    return profile


def test_swedish_translated_prints_the_translation_prompt_as_sent(
    capsys: pytest.CaptureFixture[str],
) -> None:
    profile = _profile()
    _save(profile)

    assert prompt_cli.main(["--language", SWEDISH, "--translated"]) == prompt_cli.EXIT_OK

    printed = capsys.readouterr().out
    assert printed == build_system_prompt(profile, SWEDISH, translate=True)
    assert printed != build_system_prompt(profile, SWEDISH)
    assert "Write dates the American way." in printed
    assert "Skriv alltid" not in printed


def test_without_the_flag_the_cleanup_prompt_is_printed_as_before(
    capsys: pytest.CaptureFixture[str],
) -> None:
    profile = _profile()
    _save(profile)

    assert prompt_cli.main(["--language", SWEDISH]) == prompt_cli.EXIT_OK

    assert capsys.readouterr().out == build_system_prompt(profile, SWEDISH)


def test_english_translated_prints_the_ordinary_english_prompt(
    capsys: pytest.CaptureFixture[str],
) -> None:
    profile = _profile()
    _save(profile)

    assert prompt_cli.main(["--language", ENGLISH, "--translated"]) == prompt_cli.EXIT_OK

    assert capsys.readouterr().out == build_system_prompt(profile, ENGLISH)


def test_a_language_with_no_prompt_is_refused_with_the_flag_as_without_it(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _save(_profile())

    assert prompt_cli.main(["--language", "de", "--translated"]) != prompt_cli.EXIT_OK

    assert "no prompt for language 'de'" in capsys.readouterr().err


def test_another_model_gets_a_line_that_says_the_translation_prompt_is_unmeasured(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _save(_profile(), model="openai/gpt-4o-mini")

    assert prompt_cli.main(["--language", SWEDISH, "--translated"]) == prompt_cli.EXIT_OK

    out = capsys.readouterr().out
    tail = out[len(build_system_prompt(_profile(), SWEDISH, translate=True)) :]
    assert tail == "\n" + prompt_cli.model_line(
        "openai/gpt-4o-mini", SWEDISH, translated=True
    ) + "\n"
    assert "translation prompt has not been measured" in tail
    assert "tuned and measured" not in tail


def test_the_measured_model_gets_no_line_even_for_the_translation_prompt(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The English and translation prompts are unmeasured on every model; the
    line is printed only when the configured model is another one, as for English."""
    _save(_profile())

    prompt_cli.main(["--language", SWEDISH, "--translated"])

    assert "Note:" not in capsys.readouterr().out
