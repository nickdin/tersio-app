"""``./run.sh setup`` — the one command that writes the engine, the model and the secrets.

GitHub issue #132 (spec #129, ADR-0007 and ADR-0009).  It replaced ``set-key``:
it asks which engine, then the key or the address, the model and an optional
password, writes the engine and model into the configuration file and the
secret into the secret store, and, since #257, asks which languages the user
speaks and writes them too (``tests/test_setup_languages.py`` covers that
question).  It asks nothing else.

**Nothing here waits for a person and nothing here writes a real keyring or a
real configuration.**  :func:`tersio.setup_cli._read_line` and ``_read_secret``
are named functions so these tests can replace them; the secret store is behind
``tersio.secretstore._import_secret_service``, which ``conftest.py`` points at
an empty store for the whole suite and which the ``store`` fixture below
replaces with a recording one; and ``XDG_CONFIG_HOME`` points every test's
configuration file at its own temporary directory.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

import pytest

from tersio import __main__ as entry_point
from tersio import cleanup, config, secretstore, setup_cli
from tersio.cleanup import (
    MEASURED_MODEL,
    MEASURED_MODEL_OPENROUTER,
    OWN_SERVER_PASSWORD_VARIABLE,
    CredentialError,
    check_credential_shape,
)
from tersio.setup_cli import (
    EXIT_BAD_ANSWER,
    EXIT_BAD_KEY,
    EXIT_NO_CONFIG,
    EXIT_NO_STORE,
    EXIT_OK,
)

FAKE_KEY = "fake-credential-for-tests-0123456789"
FAKE_PASSWORD = "fake-own-server-password"
ADDRESS = "http://my-server:8080/v1"
OWN_MODEL = "my-own-model"
REPO = Path(__file__).resolve().parent.parent


class _Store:
    def __init__(self) -> None:
        self.items: dict[str, str] = {}
        self.writes: list[tuple[str, str, str]] = []
        self.reads: list[str] = []

    def read(self, attributes: dict[str, str]) -> str | None:
        variable = attributes[secretstore.VARIABLE_ATTRIBUTE]
        self.reads.append(variable)
        return self.items.get(variable)

    def store(self, attributes: dict[str, str], secret: str, label: str) -> str:
        variable = attributes[secretstore.VARIABLE_ATTRIBUTE]
        self.writes.append((variable, secret, label))
        self.items[variable] = secret
        return "Login keyring"


class _Locked:
    def read(self, attributes: dict[str, str]) -> str | None:
        raise secretstore.SecretStoreError("the desktop keyring is locked")

    def store(self, attributes: dict[str, str], secret: str, label: str) -> str:
        raise secretstore.SecretStoreError("the desktop keyring is locked")


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> _Store:
    made = _Store()
    monkeypatch.setattr(secretstore, "_import_secret_service", lambda: made)
    secretstore.forget_cached_secrets()
    return made


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """This test's own configuration file, which does not exist yet."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    return config.config_path()


class _Terminal:
    """A fake person: answers in order, and remembers every question asked."""

    def __init__(self, lines: list[str], secrets: list[str]) -> None:
        self._lines = list(lines)
        self._secrets = list(secrets)
        self.prompts: list[str] = []

    def line(self, prompt: str) -> str:
        self.prompts.append(prompt)
        # Issue #257's third question: a test written for the two earlier
        # questions gives no answer to it, which is what a pipe that ends early
        # does -- the empty answer, keep what is there.
        if prompt.startswith(setup_cli.LANGUAGES_QUESTION) and not self._lines:
            return ""
        return self._lines.pop(0)

    def secret(self, prompt: str) -> str:
        self.prompts.append(prompt)
        return self._secrets.pop(0)


def _type(
    monkeypatch: pytest.MonkeyPatch, *, lines: list[str], secrets: list[str] | None = None
) -> _Terminal:
    terminal = _Terminal(lines, secrets or [])
    monkeypatch.setattr(setup_cli, "_read_line", terminal.line)
    monkeypatch.setattr(setup_cli, "_read_secret", terminal.secret)
    return terminal


def _saved(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# The two key roads
# ---------------------------------------------------------------------------


def test_anthropic_stores_the_key_writes_engine_and_model_and_asks_only_the_languages_besides(
    monkeypatch: pytest.MonkeyPatch, store: _Store, settings: Path
) -> None:
    terminal = _type(monkeypatch, lines=["1"], secrets=[FAKE_KEY])

    assert setup_cli.main([]) == EXIT_OK

    assert store.writes == [
        ("ANTHROPIC_API_KEY", FAKE_KEY, secretstore.label_for("ANTHROPIC_API_KEY"))
    ]
    saved = _saved(settings)
    assert saved["cleanup_provider"] == "anthropic"
    assert saved["cleanup_model"] == MEASURED_MODEL
    assert terminal.prompts[:2] == [setup_cli.ENGINE_PROMPT, setup_cli.KEY_PROMPT]
    # Issue #257: the third and last question.
    assert len(terminal.prompts) == 3
    assert terminal.prompts[2].startswith(setup_cli.LANGUAGES_QUESTION)


def test_openrouter_stores_its_own_key_and_the_model_measured_under_its_name(
    monkeypatch: pytest.MonkeyPatch, store: _Store, settings: Path
) -> None:
    _type(monkeypatch, lines=["OpenRouter"], secrets=[FAKE_KEY])

    assert setup_cli.main([]) == EXIT_OK

    assert [w[0] for w in store.writes] == ["OPENROUTER_API_KEY"]
    saved = _saved(settings)
    assert saved["cleanup_provider"] == "openrouter"
    assert saved["cleanup_model"] == MEASURED_MODEL_OPENROUTER


def test_a_key_road_leaves_a_model_left_over_from_another_engine_repaired(
    monkeypatch: pytest.MonkeyPatch, store: _Store, settings: Path
) -> None:
    """A model id from the own server is not one Anthropic knows."""
    settings.parent.mkdir(parents=True)
    settings.write_text(
        json.dumps({"cleanup_provider": "own-server", "cleanup_model": OWN_MODEL}),
        encoding="utf-8",
    )
    _type(monkeypatch, lines=["anthropic"], secrets=[FAKE_KEY])

    assert setup_cli.main([]) == EXIT_OK
    assert _saved(settings)["cleanup_model"] == MEASURED_MODEL


def test_a_key_that_fails_the_shape_check_is_refused_in_a_dictations_own_words(
    monkeypatch: pytest.MonkeyPatch,
    store: _Store,
    settings: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _type(monkeypatch, lines=["1"], secrets=["too-short"])
    with pytest.raises(CredentialError) as dictation_would_say:
        check_credential_shape("too-short", "ANTHROPIC_API_KEY")

    assert setup_cli.main([]) == EXIT_BAD_KEY

    err = capsys.readouterr().err
    assert str(dictation_would_say.value) in err
    assert "Nothing was stored." in err
    assert "too-short" not in err
    assert store.writes == []
    assert not settings.exists()


def test_the_words_a_bad_key_is_refused_in_name_setup(
    monkeypatch: pytest.MonkeyPatch, store: _Store, settings: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _type(monkeypatch, lines=["1"], secrets=["{{ pass://A/B/C }}"])

    assert setup_cli.main([]) == EXIT_BAD_KEY
    assert cleanup.SETUP_COMMAND in capsys.readouterr().err


# ---------------------------------------------------------------------------
# The own server
# ---------------------------------------------------------------------------


def test_own_server_takes_address_model_and_password_and_stores_each_where_it_belongs(
    monkeypatch: pytest.MonkeyPatch, store: _Store, settings: Path
) -> None:
    terminal = _type(
        monkeypatch, lines=["3", ADDRESS, OWN_MODEL], secrets=[FAKE_PASSWORD]
    )

    assert setup_cli.main([]) == EXIT_OK

    saved = _saved(settings)
    assert saved["cleanup_provider"] == "own-server"
    assert saved["cleanup_address"] == ADDRESS
    assert saved["cleanup_model"] == OWN_MODEL
    assert [(w[0], w[1]) for w in store.writes] == [
        (OWN_SERVER_PASSWORD_VARIABLE, FAKE_PASSWORD)
    ]
    assert terminal.prompts[:4] == [
        setup_cli.ENGINE_PROMPT,
        setup_cli.ADDRESS_PROMPT,
        setup_cli.MODEL_PROMPT,
        setup_cli.PASSWORD_PROMPT,
    ]
    # Issue #257: the language question comes last, after everything is read.
    assert len(terminal.prompts) == 5
    assert terminal.prompts[4].startswith(setup_cli.LANGUAGES_QUESTION)


def test_the_own_servers_password_is_not_labelled_an_api_key(
    monkeypatch: pytest.MonkeyPatch, store: _Store, settings: Path
) -> None:
    _type(monkeypatch, lines=["own server", ADDRESS, OWN_MODEL], secrets=[FAKE_PASSWORD])

    assert setup_cli.main([]) == EXIT_OK
    assert "API key" not in store.writes[0][2]


def test_an_empty_password_stores_nothing(
    monkeypatch: pytest.MonkeyPatch, store: _Store, settings: Path
) -> None:
    _type(monkeypatch, lines=["3", ADDRESS, OWN_MODEL], secrets=[""])

    assert setup_cli.main([]) == EXIT_OK

    assert store.writes == []
    assert _saved(settings)["cleanup_address"] == ADDRESS


@pytest.mark.parametrize(
    "address", ["", "my-server:8080", "ftp://x", "http://a b"], ids=repr
)
def test_an_address_that_is_not_one_is_refused_before_anything_is_written(
    monkeypatch: pytest.MonkeyPatch, store: _Store, settings: Path, address: str
) -> None:
    _type(monkeypatch, lines=["3", address], secrets=[FAKE_PASSWORD])

    assert setup_cli.main([]) == EXIT_BAD_ANSWER
    assert store.writes == []
    assert not settings.exists()


def test_a_model_is_needed_because_no_default_can_exist(
    monkeypatch: pytest.MonkeyPatch, store: _Store, settings: Path
) -> None:
    _type(monkeypatch, lines=["3", ADDRESS, "  "], secrets=[FAKE_PASSWORD])

    assert setup_cli.main([]) == EXIT_BAD_ANSWER
    assert store.writes == []
    assert not settings.exists()


# ---------------------------------------------------------------------------
# Setup touches the engine, the model, the address and the secret — nothing else
# ---------------------------------------------------------------------------


def _own_layout(path: Path, **changes: object) -> str:
    """The defaults in the layout Tersio itself writes, with hand edits on top."""
    data = asdict(config.Config._defaults())
    data.update(changes)
    text = json.dumps(data, indent=2, ensure_ascii=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return text


def test_the_rest_of_the_configuration_file_is_byte_identical_after_a_run(
    monkeypatch: pytest.MonkeyPatch, store: _Store, settings: Path
) -> None:
    before = _own_layout(
        settings,
        allowed_languages=["sv", "en"],
        paste_into_focused_window=True,
        cleanup_timeout=9.5,
        a_key_this_version_does_not_know="kept",
    )
    _type(monkeypatch, lines=["3", ADDRESS, OWN_MODEL], secrets=[FAKE_PASSWORD])

    assert setup_cli.main([]) == EXIT_OK

    after = settings.read_text(encoding="utf-8")
    assert after != before
    engine_keys = ('"cleanup_provider"', '"cleanup_address"', '"cleanup_model"')
    kept_before = [ln for ln in before.split("\n") if not ln.lstrip().startswith(engine_keys)]
    kept_after = [ln for ln in after.split("\n") if not ln.lstrip().startswith(engine_keys)]
    assert kept_after == kept_before
    assert len([ln for ln in after.split("\n") if ln.lstrip().startswith(engine_keys)]) == 3


def test_a_key_road_leaves_the_address_as_it_was(
    monkeypatch: pytest.MonkeyPatch, store: _Store, settings: Path
) -> None:
    _own_layout(settings, cleanup_address=ADDRESS)
    _type(monkeypatch, lines=["1"], secrets=[FAKE_KEY])

    assert setup_cli.main([]) == EXIT_OK
    assert _saved(settings)["cleanup_address"] == ADDRESS


def test_a_file_laid_out_by_hand_keeps_every_other_value(
    monkeypatch: pytest.MonkeyPatch, store: _Store, settings: Path
) -> None:
    settings.parent.mkdir(parents=True)
    settings.write_text(
        '{"allowed_languages":["sv"],"freetext":"å ä ö","cleanup_provider":"openrouter"}',
        encoding="utf-8",
    )
    _type(monkeypatch, lines=["1"], secrets=[FAKE_KEY])

    assert setup_cli.main([]) == EXIT_OK

    saved = _saved(settings)
    assert saved["allowed_languages"] == ["sv"]
    assert saved["freetext"] == "å ä ö"
    assert "å ä ö" in settings.read_text(encoding="utf-8")


def test_setup_never_reads_the_secret_store_or_anything_but_what_it_was_told(
    monkeypatch: pytest.MonkeyPatch, store: _Store, settings: Path
) -> None:
    store.items["ANTHROPIC_API_KEY"] = "an-older-key-that-must-not-be-read-0123"
    _type(monkeypatch, lines=["2"], secrets=[FAKE_KEY])

    assert setup_cli.main([]) == EXIT_OK
    assert store.reads == []
    assert [w[0] for w in store.writes] == ["OPENROUTER_API_KEY"]


def test_a_missing_configuration_file_is_created_from_the_defaults(
    monkeypatch: pytest.MonkeyPatch, store: _Store, settings: Path
) -> None:
    assert not settings.exists()
    _type(monkeypatch, lines=["1"], secrets=[FAKE_KEY])

    assert setup_cli.main([]) == EXIT_OK

    saved = _saved(settings)
    assert saved["cleanup_timeout"] == config.Config._defaults().cleanup_timeout
    assert saved["profiles"]


def test_a_settings_file_that_does_not_parse_is_left_alone_and_nothing_is_asked(
    monkeypatch: pytest.MonkeyPatch,
    store: _Store,
    settings: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    settings.parent.mkdir(parents=True)
    settings.write_text("{ not json", encoding="utf-8")
    terminal = _type(monkeypatch, lines=[], secrets=[])

    assert setup_cli.main([]) == EXIT_NO_CONFIG

    assert settings.read_text(encoding="utf-8") == "{ not json"
    assert terminal.prompts == []
    assert store.writes == []
    assert "Nothing was changed." in capsys.readouterr().err
    assert not list(settings.parent.glob("*.corrupt"))


# ---------------------------------------------------------------------------
# A store that will not take it, and answers that are not choices
# ---------------------------------------------------------------------------


def test_a_store_that_cannot_be_written_leaves_the_configuration_as_it_was(
    monkeypatch: pytest.MonkeyPatch,
    settings: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(secretstore, "_import_secret_service", lambda: _Locked())
    # Not the defaults: a config written anyway would then be the same bytes.
    before = _own_layout(settings, cleanup_provider="own-server", cleanup_model=OWN_MODEL)
    _type(monkeypatch, lines=["1"], secrets=[FAKE_KEY])

    assert setup_cli.main([]) == EXIT_NO_STORE

    assert settings.read_text(encoding="utf-8") == before
    err = capsys.readouterr().err
    assert "Nothing was stored." in err
    assert "locked" in err


def test_an_answer_that_is_not_an_engine_is_refused_with_nothing_else_asked(
    monkeypatch: pytest.MonkeyPatch,
    store: _Store,
    settings: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    terminal = _type(monkeypatch, lines=["gemini"], secrets=[FAKE_KEY])

    assert setup_cli.main([]) == EXIT_BAD_ANSWER

    assert terminal.prompts == [setup_cli.ENGINE_PROMPT]
    assert store.writes == []
    assert not settings.exists()
    assert "gemini" in capsys.readouterr().err


def test_the_engine_question_lists_the_three_roads() -> None:
    for name in ("Anthropic", "OpenRouter", "Own server"):
        assert name in setup_cli.ENGINE_PROMPT
    assert "local" not in setup_cli.ENGINE_PROMPT.lower()


def test_a_person_who_gives_up_leaves_everything_as_it_was(
    monkeypatch: pytest.MonkeyPatch, store: _Store, settings: Path
) -> None:
    def gives_up(prompt: str) -> str:
        raise KeyboardInterrupt

    monkeypatch.setattr(setup_cli, "_read_line", gives_up)

    assert setup_cli.main([]) == setup_cli.EXIT_FAILURE
    assert store.writes == []
    assert not settings.exists()


def test_setup_takes_no_arguments(
    monkeypatch: pytest.MonkeyPatch, store: _Store, settings: Path
) -> None:
    terminal = _type(monkeypatch, lines=["1"], secrets=[FAKE_KEY])

    assert setup_cli.main(["--provider", "openrouter"]) == setup_cli.EXIT_FAILURE
    assert terminal.prompts == []


# ---------------------------------------------------------------------------
# What it says
# ---------------------------------------------------------------------------


def test_nothing_the_command_prints_ever_contains_a_key_or_a_password(
    monkeypatch: pytest.MonkeyPatch,
    store: _Store,
    settings: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _type(monkeypatch, lines=["3", ADDRESS, OWN_MODEL], secrets=[FAKE_PASSWORD])
    assert setup_cli.main([]) == EXIT_OK
    _type(monkeypatch, lines=["1"], secrets=[FAKE_KEY])
    assert setup_cli.main([]) == EXIT_OK
    _type(monkeypatch, lines=["1"], secrets=[FAKE_KEY[:12]])
    assert setup_cli.main([]) == EXIT_BAD_KEY

    seen = capsys.readouterr()
    for secret in (FAKE_KEY, FAKE_PASSWORD, FAKE_KEY[:12]):
        assert secret not in seen.out
        assert secret not in seen.err


def test_the_secret_prompts_say_they_will_not_be_shown() -> None:
    assert "will not be shown" in setup_cli.KEY_PROMPT
    assert "will not be shown" in setup_cli.PASSWORD_PROMPT


def test_it_says_what_was_written_and_that_the_engine_needs_a_restart(
    monkeypatch: pytest.MonkeyPatch,
    store: _Store,
    settings: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _type(monkeypatch, lines=["1"], secrets=[FAKE_KEY])

    assert setup_cli.main([]) == EXIT_OK

    out = capsys.readouterr().out
    assert "ANTHROPIC_API_KEY" in out
    assert "Login keyring" in out
    assert MEASURED_MODEL in out
    assert "restart Tersio" in out


# ---------------------------------------------------------------------------
# The retired name
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("arguments", [[], ["--provider", "openrouter"]], ids=repr)
def test_set_key_exits_non_zero_naming_setup_and_does_nothing(
    monkeypatch: pytest.MonkeyPatch,
    store: _Store,
    settings: Path,
    capsys: pytest.CaptureFixture[str],
    arguments: list[str],
) -> None:
    terminal = _type(monkeypatch, lines=["1"], secrets=[FAKE_KEY])

    code = entry_point.main(["set-key", *arguments])

    assert code != 0
    assert cleanup.SETUP_COMMAND in capsys.readouterr().err
    assert terminal.prompts == []
    assert store.writes == []
    assert not settings.exists()


# ---------------------------------------------------------------------------
# Every message that named the retired command names setup
# ---------------------------------------------------------------------------


_ALLOWED_TO_SPELL_THE_RETIRED_NAME = {
    # The refusal, and the notes that say what it replaced.
    "tersio/__main__.py",
    "tersio/setup_cli.py",
    "run.sh",
    "tests/test_setup_cli.py",
    "tests/test_cleanup_cli.py",
    # Overturned by #132 and removed by the wave at merge; it tests the old command.
    "tests/test_setkey_cli.py",
}


def test_the_retired_name_is_spelled_only_in_the_refusal_and_in_history_notes() -> None:
    offenders = []
    for path in [*REPO.glob("tersio/**/*.py"), *REPO.glob("tests/**/*.py"), REPO / "run.sh"]:
        relative = path.relative_to(REPO).as_posix()
        if relative in _ALLOWED_TO_SPELL_THE_RETIRED_NAME:
            continue
        if "set-key" in path.read_text(encoding="utf-8"):
            offenders.append(relative)
    assert offenders == []


def test_the_credential_remedies_name_setup() -> None:
    for remedy in (cleanup.REMEDY_SETUP, cleanup.REMEDY_OWN_SERVER_PASSWORD):
        assert cleanup.SETUP_COMMAND in remedy
    assert cleanup.SETUP_COMMAND == "./run.sh setup"


def test_a_key_nobody_stored_is_told_to_run_setup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    with pytest.raises(CredentialError) as caught:
        cleanup.resolve_credential(cleanup.PROVIDER_OPENROUTER)
    assert cleanup.SETUP_COMMAND in str(caught.value)
    assert caught.value.remedy == cleanup.REMEDY_SETUP


def test_the_run_scripts_own_help_names_setup_not_the_retired_command() -> None:
    header = (REPO / "run.sh").read_text(encoding="utf-8").split("set -euo pipefail")[0]
    usage = header.split("# This script used to")[0]
    assert "./run.sh setup" in usage
    assert "set-key" not in usage


# ---------------------------------------------------------------------------
# The refusal names the running road's setup command (GitHub issue #467)
# ---------------------------------------------------------------------------
#
# ``tersio/__main__.py``'s refusal is the one setup message built outside
# ``setup_cli``, so it reads ``setup_cli.retired_set_key()`` rather than the
# script road's constant.  Each road is built the way ``tests/test_road_commands.py`` builds it
# (``docs/package.md``'s layout), and the real entry point runs on it.


def _on_the_package_road(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tersio import road  # noqa: PLC0415

    root = tmp_path / "package"
    (root / "app" / "tersio").mkdir(parents=True)
    (root / road.MARKER).write_text("")
    here = root / "app" / "tersio" / "road.py"
    here.write_text("")
    monkeypatch.setattr(road, "__file__", str(here))


def _on_the_script_road(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tersio import road  # noqa: PLC0415

    folder = tmp_path / "clone" / "tersio"
    folder.mkdir(parents=True)
    (tmp_path / "clone" / "run.sh").write_text("")
    here = folder / "road.py"
    here.write_text("")
    monkeypatch.setattr(road, "__file__", str(here))


def test_set_key_on_the_package_road_names_tersio_setup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _on_the_package_road(tmp_path, monkeypatch)

    code = entry_point.main(["set-key"])

    err = capsys.readouterr().err
    assert code != 0
    assert "'tersio setup'" in err
    assert "./run.sh setup" not in err


def test_set_key_on_the_script_road_still_names_run_sh_setup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A guard: the script road's refusal reads as it did before #467."""
    _on_the_script_road(tmp_path, monkeypatch)

    code = entry_point.main(["set-key"])

    err = capsys.readouterr().err
    assert code != 0
    assert "'./run.sh setup'" in err
    assert "tersio setup" not in err
