"""Findings against ``./run.sh prompt`` (#134) from wave 2's reviews.

``tests/test_prompt_cli.py`` keeps the first guard against a second assembly of
the prompt; this file widens it (finding #182) and holds the model-line checks
that came after it (finding #185).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tersio import cleanup, prompt_cli
from tersio.cleanup import ENGLISH, MEASURED_MODEL, SWEDISH, build_system_prompt
from tersio.config import Config, default_profile

ROOT = Path(__file__).resolve().parent.parent

#: The builder, the fields' definition, the record's copy of the fields — by
#: path, so a file of the same name in another folder is not let through.
_ASSEMBLY_FILES = {"tersio/cleanup.py", "tersio/config.py", "tersio/emplog.py"}

_ASSEMBLY_NAMES = re.compile(
    r"_PROMPT_BASE|_PROMPT_ENGLISH|_build_swedish_system_prompt|_with_addition"
    r"|ADDITION_HEADINGS|\.addition_(?:swedish|english)"
    r"|_build_examples|_EXAMPLES_HEADER|_EXAMPLES_FOOTER|_EXAMPLE_"
)

#: Slices of each shipped prompt, each inside one source line of ``cleanup.py``
#: so a pasted copy carries it verbatim.  Quoted, never edited: the prompts are
#: data.
_PROMPT_SLICES = (
    "Du är ett transkriptionsstädningsverktyg.",
    "VIKTIG REGEL — BRYT ALDRIG MOT DETTA:",
    "Du är ett rent städverktyg",
    "You are a transcription cleanup tool.",
    "The rule that comes before every other:",
)


def _relative(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def test_the_prompt_texts_are_where_the_guard_looks_for_them() -> None:
    """A slice missing from ``cleanup.py`` would make the guard below vacuous."""
    builder = (ROOT / "tersio" / "cleanup.py").read_text()
    for piece in _PROMPT_SLICES:
        assert piece in builder, piece
    assert Path(cleanup.__file__).resolve() == ROOT / "tersio" / "cleanup.py"


def test_no_second_assembly_or_pasted_copy_of_the_prompt_exists_outside_the_builder_files() -> None:
    """Finding #182: by path, and by the prompt's own words as well as its names.

    A copy that pastes the prompt text leaves no private name behind, and an
    allowed file matched by basename lets ``tersio/desktop/config.py`` through.
    """
    offenders = []
    for path in sorted((ROOT / "tersio").rglob("*.py")):
        relative = _relative(path)
        text = path.read_text()
        if relative != "tersio/cleanup.py" and any(piece in text for piece in _PROMPT_SLICES):
            offenders.append(f"{relative}: pastes prompt text")
        if relative not in _ASSEMBLY_FILES and _ASSEMBLY_NAMES.search(text):
            offenders.append(f"{relative}: names the assembly")
    assert offenders == []


# --- Finding #185: the measured model has one name per engine ---------------

#: OpenRouter's own id for the measured model, read from
#: ``https://openrouter.ai/api/v1/models`` on 2026-09-30.
OPENROUTER_MEASURED = "anthropic/claude-haiku-4.5"


def _configure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: str, model: str) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    cfg = Config._defaults()
    cfg.cleanup_provider = provider
    cfg.cleanup_model = model
    cfg.save()


def _swedish(capsys: pytest.CaptureFixture[str]) -> str:
    assert prompt_cli.main([]) == prompt_cli.EXIT_OK
    return capsys.readouterr().out


def test_the_measured_model_through_openrouter_gets_no_model_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _configure(tmp_path, monkeypatch, "openrouter", OPENROUTER_MEASURED)
    assert _swedish(capsys) == build_system_prompt(default_profile(), SWEDISH)


def test_openrouter_still_flags_another_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _configure(tmp_path, monkeypatch, "openrouter", "openai/gpt-4o-mini")
    assert "openai/gpt-4o-mini" in _swedish(capsys)


def test_each_engine_compares_to_its_own_name_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    shipped = build_system_prompt(default_profile(), SWEDISH)
    # own-server keeps comparing to the constant; OpenRouter's spelling is not its name.
    _configure(tmp_path, monkeypatch, "own-server", OPENROUTER_MEASURED)
    assert _swedish(capsys) != shipped
    _configure(tmp_path, monkeypatch, "own-server", MEASURED_MODEL)
    assert _swedish(capsys) == shipped
    # and the direct engine does not accept OpenRouter's spelling.
    _configure(tmp_path, monkeypatch, "anthropic", OPENROUTER_MEASURED)
    assert _swedish(capsys) != shipped


def test_measured_model_keeps_its_value_for_the_mirror() -> None:
    assert MEASURED_MODEL == "claude-haiku-4-5"


def test_the_line_under_english_says_the_english_prompt_has_no_measurement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _configure(tmp_path, monkeypatch, "openrouter", "openai/gpt-4o-mini")
    assert prompt_cli.main(["--language", ENGLISH]) == prompt_cli.EXIT_OK
    out = capsys.readouterr().out
    english = build_system_prompt(default_profile(), ENGLISH)
    assert out.startswith(english)
    tail = out[len(english):]
    assert "English prompt has not been measured" in tail
    assert "Swedish prompt was tuned" not in tail
    assert "openai/gpt-4o-mini" in tail
