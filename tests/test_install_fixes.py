"""Findings against ``./install.sh`` from the review of wave 1 (GitHub issue #141).

Each test here guards one finding and is shown red by breaking the code it
guards.  They sit beside ``tests/test_install.py`` rather than in it: the
earlier file is the acceptance evidence for #141 and is left as it was.  The
throwaway checkout and fake toolchain are the same ones
(``tests/installsandbox.py``); what none of it can show is listed there.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tersio import emplog, install_cli, secretstore
from tests import installsandbox
from tests.installsandbox import Sandbox


@pytest.fixture(scope="module")
def tools(tmp_path_factory) -> Path:
    return installsandbox.system_tools(tmp_path_factory.mktemp("system-bin"))


@pytest.fixture
def sandbox(tmp_path: Path, tools: Path) -> Sandbox:
    return Sandbox(tmp_path, tools)


# ---------------------------------------------------------------------------
# #214 — an entry the previous template wrote is Tersio's own
# ---------------------------------------------------------------------------

#: The one comment line #141 changed in the entry's template: before it, the
#: entry named the installer that was retired.  Reproduced here by editing the
#: rendered entry, so the test needs no history from git.
_NEW_COMMENT = "# ../install.sh, which is the only thing"
_OLD_COMMENT = "# ../install-autostart.sh, which is the only thing"


def _as_the_previous_template_rendered_it(entry: str) -> str:
    assert _NEW_COMMENT in entry, "the template no longer carries the line this test rewrites"
    return entry.replace(_NEW_COMMENT, _OLD_COMMENT)


def _install_the_previous_entries(sandbox: Sandbox) -> str:
    old = _as_the_previous_template_rendered_it(sandbox.printed_entry())
    for path in (sandbox.autostart_entry, sandbox.applications_entry):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(old + "\n")
    return old


def test_an_entry_the_previous_template_wrote_is_brought_up_to_date_not_refused(
    sandbox: Sandbox,
) -> None:
    """Wrong: the run stopped with "edited by hand" on the laptop, where nobody had."""
    _install_the_previous_entries(sandbox)

    result = sandbox.run()

    assert result.exit_code == 0, result.output
    assert "edited by hand" not in result.output
    current = sandbox.printed_entry()
    assert sandbox.autostart_entry.read_text() == current
    assert sandbox.applications_entry.read_text() == current


def test_an_entry_that_differs_in_what_it_does_is_still_refused_before_any_write(
    sandbox: Sandbox,
) -> None:
    """Guards the other side of #214's fix: only comments are forgiven."""
    old = _install_the_previous_entries(sandbox)
    sandbox.autostart_entry.write_text(old.replace("Exec=", "Exec=/somewhere/else/", 1) + "\n")
    before = sandbox.snapshot()

    result = sandbox.run()

    assert result.exit_code == 1
    assert "--force" in result.stderr
    assert sandbox.snapshot() == before, "the refusal came after something was written"


# ---------------------------------------------------------------------------
# #217 — "nothing was changed" only when nothing was done
# ---------------------------------------------------------------------------

NOTHING_CHANGED = "nothing was changed"


def _a_finished_install(sandbox: Sandbox) -> None:
    sandbox.run()


def test_starting_tersio_is_a_change(sandbox: Sandbox) -> None:
    """Wrong: a run that started Tersio still ended "nothing was changed"."""
    _a_finished_install(sandbox)

    again = sandbox.run(FAKE_SETUP_DONE="1", FAKE_RUNNING="1")

    assert "run.sh daemon" in again.calls
    assert NOTHING_CHANGED not in again.stdout


def test_running_setup_is_a_change(sandbox: Sandbox) -> None:
    _a_finished_install(sandbox)

    again = sandbox.run(FAKE_SETUP_DONE="0", FAKE_RUNNING="0")

    assert "run.sh setup" in again.calls
    assert NOTHING_CHANGED not in again.stdout


def test_downloading_a_model_is_a_change(sandbox: Sandbox) -> None:
    """The models step says it fetched something with its own exit status, 5."""
    _a_finished_install(sandbox)

    again = sandbox.run(FAKE_SETUP_DONE="1", FAKE_RUNNING="0", FAKE_MODELS_EXIT="5")

    assert again.exit_code == 0, again.output
    assert NOTHING_CHANGED not in again.stdout


def test_a_run_that_did_nothing_still_says_so(sandbox: Sandbox) -> None:
    _a_finished_install(sandbox)

    again = sandbox.run(FAKE_SETUP_DONE="1", FAKE_RUNNING="0")

    assert NOTHING_CHANGED in again.stdout



# ---------------------------------------------------------------------------
# #218 — no user-facing text names the scripts #141 retired
# ---------------------------------------------------------------------------

REPO = installsandbox.REPO
RETIRED_SCRIPTS = ("setup-venv.sh", "install-autostart.sh")


def _user_facing_files() -> list[Path]:
    return [
        *sorted((REPO / "tersio").rglob("*.py")),
        REPO / "run.sh",
        REPO / "install.sh",
        REPO / "README.md",
        REPO / "CLAUDE.md",
        REPO / "GLOSSARY.md",
    ]


def test_neither_retired_script_comes_back() -> None:
    for name in RETIRED_SCRIPTS:
        assert not (REPO / name).exists(), f"{name} is back; #141 folded it into install.sh"


def test_no_user_facing_text_names_a_retired_script() -> None:
    """Criterion 6 of #141: every doc line that named them names ``install.sh``.

    ``install.sh``'s own comment lines are history ("both gone") and are the
    one allowance; its printed messages and every other file are checked whole.
    """
    hits: list[str] = []
    for path in _user_facing_files():
        if not path.exists():
            continue
        for number, line in enumerate(path.read_text().splitlines(), start=1):
            if path.name == "install.sh" and line.lstrip().startswith("#"):
                continue
            if any(name in line for name in RETIRED_SCRIPTS):
                hits.append(f"{path.relative_to(REPO)}:{number}: {line.strip()}")
    assert hits == [], "a retired script is named again:\n" + "\n".join(hits)



# ---------------------------------------------------------------------------
# #224 — the sandbox is loud about a call nobody expected, and exit codes are read
# ---------------------------------------------------------------------------


def _ask_the_fake_environment(sandbox: Sandbox, *args: str) -> subprocess.CompletedProcess[str]:
    sandbox.run()  # builds the fake environment
    return subprocess.run(  # noqa: S603
        [str(sandbox.venv / "bin" / "python"), *args],
        env={"FAKE_LOG": str(sandbox.log), "PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    "args",
    [
        ("-m", "tersio.something_new"),
        ("-m", "tersio.install_cli", "a-step-nobody-wrote"),
        ("-c", "import socket"),
    ],
)
def test_an_unexpected_call_to_the_fake_python_fails_loudly(
    sandbox: Sandbox, args: tuple[str, ...]
) -> None:
    """Wrong: a Python step the sandbox did not know ran, exited 0 or 99, and said nothing."""
    result = _ask_the_fake_environment(sandbox, *args)

    assert result.returncode == 99
    assert "UNEXPECTED" in result.stderr
    assert any(line.startswith("UNEXPECTED") for line in sandbox.log.read_text().splitlines())


def test_a_fresh_install_exits_0(sandbox: Sandbox) -> None:
    assert sandbox.run().exit_code == 0


def test_a_missing_package_exits_3(sandbox: Sandbox) -> None:
    assert sandbox.run(FAKE_MISSING="wl-clipboard").exit_code == 3


def test_a_sign_that_cannot_draw_exits_3(sandbox: Sandbox) -> None:
    assert sandbox.run(FAKE_LAYERSHELL_EXIT="1").exit_code == 3


def test_an_argument_it_does_not_know_exits_64(sandbox: Sandbox) -> None:
    assert sandbox.run("--nonsense").exit_code == 64


@pytest.mark.parametrize(
    "overrides",
    [
        {"FAKE_MODELS_EXIT": "4"},
        {"FAKE_SETUP_EXIT": "1"},
        {"FAKE_SYSTEMCTL_EXIT": "1"},
        {"FAKE_DAEMON_EXIT": "1", "TERSIO_INSTALL_START_WATCH": "3"},
    ],
)
def test_a_step_that_failed_and_was_reported_exits_1(
    sandbox: Sandbox, overrides: dict[str, str]
) -> None:
    assert sandbox.run(**overrides).exit_code == 1


def test_a_command_that_fails_outright_ends_the_script_with_its_own_status(
    sandbox: Sandbox,
) -> None:
    """``set -e``: pip's 7 is the script's 7, which is why the header cannot say "1 a step failed"."""
    assert sandbox.run(FAKE_PIP_EXIT="7").exit_code == 7


def test_remove_without_an_environment_prints_the_paths_the_xdg_variables_name(
    sandbox: Sandbox, tmp_path: Path
) -> None:
    """Wrong: it printed ``~/.local/state/tersio`` whatever ``$XDG_STATE_HOME`` said."""
    state, settings = tmp_path / "elsewhere-state", tmp_path / "elsewhere-config"

    result = sandbox.run("--remove", XDG_STATE_HOME=str(state), XDG_CONFIG_HOME=str(settings))

    assert f"your record of dictations, in {state / 'tersio'}" in result.stdout
    assert f"your settings, in {settings / 'tersio'}" in result.stdout
    assert "~/.local/state/tersio" not in result.stdout


def test_a_relative_xdg_variable_is_ignored_the_way_the_program_ignores_it(
    sandbox: Sandbox,
) -> None:
    result = sandbox.run("--remove", XDG_STATE_HOME="relative/state", XDG_CONFIG_HOME="rel/config")

    assert "in ~/.local/state/tersio" in result.stdout
    assert "in ~/.config/tersio" in result.stdout


# ---------------------------------------------------------------------------
# #225 and #226 — the secret store, with a fake that really holds and really deletes
# ---------------------------------------------------------------------------


class _HoldingKeyring:
    """A secret store that keeps what is stored and really removes what is deleted."""

    def __init__(self) -> None:
        self.items: dict[str, str] = {}

    def read(self, attributes: dict[str, str]) -> str | None:
        return self.items.get(attributes[secretstore.VARIABLE_ATTRIBUTE])

    def store(self, attributes: dict[str, str], secret: str, label: str) -> str:
        self.items[attributes[secretstore.VARIABLE_ATTRIBUTE]] = secret
        return "fake-collection"

    def delete(self, attributes: dict[str, str]) -> bool:
        return self.items.pop(attributes[secretstore.VARIABLE_ATTRIBUTE], None) is not None


@pytest.fixture
def keyring(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> _HoldingKeyring:
    held = _HoldingKeyring()
    monkeypatch.setattr(secretstore, "_import_secret_service", lambda: held)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    return held


def test_setup_state_reads_the_secret_store_not_only_the_environment(
    keyring: _HoldingKeyring, capsys: pytest.CaptureFixture[str]
) -> None:
    """Wrong: a check that never read the store would ask the setup questions on every run."""
    assert install_cli.main(["setup-state"]) == install_cli.EXIT_NO
    assert "not set up yet" in capsys.readouterr().out

    secretstore.store("ANTHROPIC_API_KEY", "fake-credential-for-tests-0123456789", service=keyring)
    secretstore.forget_cached_secrets()

    assert install_cli.main(["setup-state"]) == install_cli.EXIT_OK
    assert "is set up" in capsys.readouterr().out


def test_forgetting_really_empties_the_store_and_leaves_the_record_alone(
    keyring: _HoldingKeyring, capsys: pytest.CaptureFixture[str]
) -> None:
    """Wrong: the earlier test read only the printed "Removed" line."""
    for variable in install_cli.SECRET_VARIABLES:
        secretstore.store(variable, "fake-credential-for-tests-0123456789", service=keyring)
    record = emplog.log_path().parent
    record.mkdir(parents=True, exist_ok=True)
    emplog.log_path().write_text('{"text": "something I said"}\n')
    before = installsandbox.snapshot(record)

    assert install_cli.forget_secrets(service=keyring) == install_cli.EXIT_OK

    assert keyring.items == {}, "the items are still in the store"
    assert installsandbox.snapshot(record) == before
    capsys.readouterr()
    assert install_cli.forget_secrets(service=keyring) == install_cli.EXIT_OK
    assert "Removed" not in capsys.readouterr().out, "a second run claims to remove what is gone"


# ---------------------------------------------------------------------------
# #223 — the install shows the model download's progress
# ---------------------------------------------------------------------------


def test_the_install_download_draws_the_progress_bar_faster_whisper_switches_off(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Wrong: ``faster_whisper`` hands ``snapshot_download`` a disabled bar, so ~2 GB showed nothing.

    No network: ``snapshot_download`` is replaced by a fake that does what the
    real one does with the bar class it is given — makes one, advances it, closes it.
    """
    import huggingface_hub

    def fake_snapshot_download(repo_id: str, **kwargs: object) -> str:
        bar = kwargs["tqdm_class"](total=100, unit="B", desc="model.bin")  # type: ignore[operator]
        bar.update(50)
        bar.close()
        return f"/cache/{repo_id}"

    monkeypatch.setattr(huggingface_hub, "snapshot_download", fake_snapshot_download)
    monkeypatch.delenv("HF_HUB_DISABLE_PROGRESS_BARS", raising=False)

    path = install_cli._import_download_model()("someone/some-model")

    assert path == "/cache/someone/some-model"
    assert "model.bin" in capsys.readouterr().err, "the download drew no progress"


def test_the_bar_is_put_back_after_the_install_download(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tersio's own start-up download keeps ``faster_whisper``'s quiet bar."""
    import faster_whisper.utils
    import huggingface_hub

    monkeypatch.setattr(huggingface_hub, "snapshot_download", lambda repo_id, **kw: "/cache")
    quiet = faster_whisper.utils.disabled_tqdm

    install_cli._import_download_model()("someone/some-model")

    assert faster_whisper.utils.disabled_tqdm is quiet


class _EmptyKeyring:
    """A secret store holding nothing, with the three calls a store answers."""

    def read(self, attributes: dict[str, str]) -> str | None:
        return None

    def store(self, attributes: dict[str, str], secret: str, label: str) -> str:
        raise AssertionError("an install must never store a secret")

    def delete(self, attributes: dict[str, str]) -> bool:
        return False


def test_the_install_steps_reach_for_no_network_even_by_a_python_step(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The setup check must never connect, on the anthropic road, socket refusing.

    The own-server road is ``test_the_setup_check_never_contacts_an_own_server``,
    just below.

    ``running`` and ``forget-secrets`` are not driven here: the first catches
    every exception by design, and the suite's secret-store wall has no delete.
    """
    from tersio import install_cli

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("an install step opened a network socket")

    # By name, not by import: no test file imports a network module
    # (tests/test_bench_cleanup.py reads them all as text and fails on one).
    monkeypatch.setattr("socket.socket", refuse)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    assert install_cli.main(["setup-state"]) == install_cli.EXIT_NO
    assert install_cli.forget_secrets(service=_EmptyKeyring()) == install_cli.EXIT_OK


def test_the_setup_check_never_contacts_an_own_server(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """With an own server selected, the setup check answers without opening a socket.

    Break it guards: ``_setup_state`` asking ``CleanupSource(cfg).current()`` (or
    anything else that reaches ``check_own_server``) instead of only building the
    Cleaner.  That road makes one request to the own server's address, so the
    recorded list below is no longer empty.  The stand-in records each call as well
    as raising: raising alone would be swallowed by an ``except Exception`` around
    a future request, and the test would go green again.
    """
    import json

    from tersio import config, install_cli

    attempts: list[tuple[tuple[object, ...], dict[str, object]]] = []

    def refuse(*args: object, **kwargs: object) -> None:
        attempts.append((args, kwargs))
        raise AssertionError("the setup check opened a network socket")

    monkeypatch.setattr("socket.socket", refuse)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    path = config.config_path()
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {"cleanup_provider": "own-server", "cleanup_address": "http://192.0.2.1:8080/v1"}
        ),
        encoding="utf-8",
    )

    assert install_cli.main(["setup-state"]) == install_cli.EXIT_OK
    assert attempts == []


def test_the_models_step_exits_5_only_when_it_fetched_something(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from huggingface_hub.errors import LocalEntryNotFoundError

    from tersio import install_cli

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    cached: set[str] = set()

    def hub(name: str, *, local_files_only: bool = False) -> str:
        if name in cached:
            return name
        if local_files_only:
            raise LocalEntryNotFoundError("not in the cache")
        cached.add(name)
        return name

    monkeypatch.setattr(install_cli, "_import_download_model", lambda: hub)

    assert install_cli.main(["models", "--report-fetched"]) == install_cli.EXIT_FETCHED
    assert install_cli.main(["models", "--report-fetched"]) == install_cli.EXIT_OK
