"""The ``tersio`` command and ``tersio install``, for the package road.

GitHub issue #468, ADR-0013, ``docs/package.md``.  The Arch package carries a
sealed copy of Tersio's libraries and one command, ``tersio``.  The command runs
Tersio from the sealed copy after checking that the copy still runs (the
detection ``./run.sh`` made in #330, reused and not copied), and ``tersio
install`` is the once-per-user step: ``./install.sh`` from the login entry
onward.

**Nothing here is a real install.**  A test builds a pretend package folder in
the layout ``docs/package.md`` decides (``<lib>/PACKAGE``, ``<lib>/app/``,
``<lib>/venv/``) from this checkout's real ``run.sh``, ``install.sh``,
``autostart/`` and ``packaging/tersio``, with the fake environment interpreter
``tests/installsandbox.py`` already uses, and drives the real command against it
in a throwaway home.  Every desktop tool the scripts could reach (``busctl``,
``systemctl``, a package manager, the network tools) is a recording fake or is
left off ``PATH``, so nothing reaches a real notification service, a real
environment, the real state folder or the real session.

**What none of this shows**: a real ``pacman``/``yay`` install, a real sealed
environment, a real model download, a real login on a desktop.  That is the
hand-drive on the laptop (ADR-0013, last paragraph of *The decision*).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tersio import road
from tersio.identity import APP_ID, app_id_of_unit
from tests import installsandbox
from tests.installsandbox import REPO, snapshot
from tests.test_stale_environment import DESKTOP_TOOLS, FAKE_BUSCTL

LAUNCHER = REPO / "packaging" / "tersio"

#: The entry a clone's ``./install.sh`` writes, for a checkout at /somewhere/clone:
#: the same template, whose ``Exec`` names that clone's ``run.sh``.
CLONE_RUN_SH = "/somewhere/clone/run.sh"


@pytest.fixture(scope="module")
def tools(tmp_path_factory) -> Path:
    """The ordinary commands, without anything that reaches a desktop or a package manager."""
    directory = installsandbox.system_tools(tmp_path_factory.mktemp("system-bin"))
    for name in DESKTOP_TOOLS:
        (directory / name).unlink(missing_ok=True)
    return directory


class Package:
    """A pretend package folder, a pretend ``/usr/bin``, a home, and the way to run in them."""

    def __init__(self, tmp_path: Path, tools: Path) -> None:
        self.root = tmp_path
        self.lib = tmp_path / "usr-lib-tersio"
        self.app = self.lib / "app"
        self.venv = self.lib / "venv"
        self.bin = tmp_path / "usr-bin"
        self.home = tmp_path / "home"
        self.fake_bin = tmp_path / "fake-bin"
        self.log = tmp_path / "calls.log"
        self.busctl_log = tmp_path / "busctl.log"
        self.busctl_args = tmp_path / "busctl-args.log"
        self.tools = tools
        self.home.mkdir()

        # <lib>/app: exactly what docs/package.md lists, copied from this checkout.
        (self.app / "autostart").mkdir(parents=True)
        for script in ("run.sh", "install.sh"):
            shutil.copy(REPO / script, self.app / script)
        shutil.copytree(REPO / "autostart" / "earlier", self.app / "autostart" / "earlier")
        shutil.copy(REPO / "autostart" / f"{APP_ID}.desktop", self.app / "autostart")
        icon = Path("docs/design/assets/logos/tersio-app-icon.svg")
        (self.app / icon.parent).mkdir(parents=True)
        shutil.copy(REPO / icon, self.app / icon)
        (self.app / "requirements.txt").write_text("sounddevice\n")
        (self.lib / road.MARKER).write_text("0.0.0-test\n")

        # <lib>/venv: the sealed copy, built with Python 3.14.
        installsandbox.executable(self.venv / "bin" / "python", installsandbox.FAKE_VENV_PYTHON)
        (self.venv / "pyvenv.cfg").write_text(
            "home = /usr/bin\ninclude-system-site-packages = false\nversion = 3.14.2\n"
        )

        # <bin>/tersio: the command, a copy of the file the recipe installs.
        self.command = self.bin / "tersio"
        self.bin.mkdir()
        shutil.copy(LAUNCHER, self.command)
        self.command.chmod(0o755)

        installsandbox.executable(self.fake_bin / "busctl", FAKE_BUSCTL)
        installsandbox.executable(self.fake_bin / "systemctl", installsandbox.FAKE_SYSTEMCTL)
        # The package road needs no package manager and no network: the package
        # manager already supplied everything.  A call to any of these is logged,
        # and the tests assert there were none.
        installsandbox.executable(self.fake_bin / "dpkg-query", installsandbox.FAKE_DPKG_QUERY)
        installsandbox.executable(self.fake_bin / "pacman", installsandbox.FAKE_PACMAN)
        for name in ("git", "curl", "wget", "sudo"):
            installsandbox.executable(self.fake_bin / name, installsandbox.FAKE_FORBIDDEN)

    # Where things land -----------------------------------------------------

    @property
    def autostart_entry(self) -> Path:
        return self.home / ".config" / "autostart" / f"{APP_ID}.desktop"

    @property
    def applications_entry(self) -> Path:
        return self.home / ".local" / "share" / "applications" / f"{APP_ID}.desktop"

    @property
    def icon(self) -> Path:
        return self.home / ".local" / "share" / "icons" / "hicolor" / "scalable" / "apps" / f"{APP_ID}.svg"

    @property
    def record(self) -> Path:
        return self.home / ".local" / "state" / "tersio"

    @property
    def settings(self) -> Path:
        return self.home / ".config" / "tersio"

    # Running ---------------------------------------------------------------

    def run(self, *args: str, **overrides: str) -> "Result":
        env = {
            "PATH": f"{self.fake_bin}{os.pathsep}{self.tools}",
            "HOME": str(self.home),
            "TERSIO_LIB_DIR": str(self.lib),
            "FAKE_LOG": str(self.log),
            "FAKE_BUSCTL_LOG": str(self.busctl_log),
            "FAKE_BUSCTL_ARGS": str(self.busctl_args),
            "FAKE_VENV_VERSION": "3.14",
            "FAKE_CAIRO_EXIT": "0",
            "FAKE_LAYERSHELL_EXIT": "0",
            # Short, so a run does not sit for three seconds watching a fake, and
            # a test of the card does not wait half a minute for a service.
            "TERSIO_INSTALL_START_WATCH": "0.3",
            "TERSIO_CARD_WAIT": "2",
        }
        env.update(overrides)
        before = len(self.log.read_text().splitlines()) if self.log.exists() else 0
        completed = subprocess.run(  # noqa: S603
            ["bash", str(self.command), *args],
            env=env, cwd=str(self.root), capture_output=True, text=True, check=False,
        )
        return Result(completed, self, before)

    def entry_text(self, exec_value: str) -> str:
        """The login entry a road writes, with *exec_value* where ``@RUN_SH@`` stands."""
        template = (REPO / "autostart" / f"{APP_ID}.desktop").read_text().rstrip("\n")
        return template.replace("@RUN_SH@", exec_value) + "\n"

    def snapshot(self) -> dict[str, str]:
        return snapshot(self.home, self.lib)


class Result:
    def __init__(self, completed: subprocess.CompletedProcess[str], package: Package, before: int) -> None:
        self.exit_code = completed.returncode
        self.stdout = completed.stdout
        self.stderr = completed.stderr
        self.output = completed.stdout + completed.stderr
        calls = package.log.read_text().splitlines() if package.log.exists() else []
        #: Only this run's calls; the log keeps growing across runs.
        self.calls = calls[before:]
        self.card_calls = (
            package.busctl_log.read_text().splitlines() if package.busctl_log.exists() else []
        )

    @property
    def started_tersio(self) -> bool:
        return "run.sh daemon" in self.calls


@pytest.fixture
def package(tmp_path: Path, tools: Path) -> Package:
    return Package(tmp_path, tools)


# ---------------------------------------------------------------------------
# `tersio` checks the sealed copy before anything else
# ---------------------------------------------------------------------------


def test_a_sealed_copy_whose_python_moved_raises_the_card_and_names_yay(package: Package) -> None:
    """The system's Python moved from 3.14 to 3.15 under the sealed copy."""
    result = package.run(FAKE_VENV_VERSION="3.15")

    assert result.exit_code != 0
    assert not result.started_tersio, result.output
    assert "yay -S tersio" in result.stderr
    assert "./install.sh" not in result.output, "the card of the package road never names the script road's command"
    assert "3.14" in result.stderr and "3.15" in result.stderr
    assert len(result.card_calls) == 1, "one card, raised through the notification service"
    card = result.card_calls[0]
    assert "org.freedesktop.Notifications" in card and "Notify" in card
    assert "yay -S tersio" in card and "3.14" in card and "3.15" in card, "the card says what the line says"
    assert card.rstrip().endswith(" 0"), "the card stays: its expiry is 0"


def test_a_sealed_copy_with_no_interpreter_names_yay_too(package: Package) -> None:
    (package.venv / "bin" / "python").unlink()

    result = package.run()

    assert result.exit_code != 0
    assert not result.started_tersio
    assert "yay -S tersio" in result.stderr
    assert "./install.sh" not in result.output


def test_a_missing_sealed_copy_is_not_a_start_and_names_yay(package: Package) -> None:
    shutil.rmtree(package.venv)

    result = package.run()

    assert result.exit_code == 1
    assert not result.started_tersio
    assert "yay -S tersio" in result.stderr
    assert "./install.sh" not in result.output


def test_a_missing_program_folder_says_so_and_names_yay(package: Package) -> None:
    shutil.rmtree(package.app)

    result = package.run()

    assert result.exit_code == 1
    assert "yay -S tersio" in result.stderr
    assert result.calls == []


def test_install_checks_the_sealed_copy_first_and_writes_nothing_when_it_moved(package: Package) -> None:
    """Not half-installed over a broken copy: no entry, no model, no setup, no start."""
    before = package.snapshot()

    result = package.run("install", FAKE_VENV_VERSION="3.15")

    assert result.exit_code != 0
    assert "yay -S tersio" in result.stderr
    assert package.snapshot() == before
    assert not [c for c in result.calls if c.startswith(("install_cli", "run.sh", "systemctl"))], result.calls
    assert len(result.card_calls) == 1


def test_a_healthy_sealed_copy_starts_tersio_with_the_words_it_was_given(package: Package) -> None:
    result = package.run("setup")

    assert result.exit_code == 0, result.output
    assert result.calls == ["run.sh setup"], "one `-m tersio setup`, nothing else"
    assert result.card_calls == []

    started = package.run(FAKE_DAEMON_EXIT="0")
    assert started.started_tersio, started.output


# ---------------------------------------------------------------------------
# `tersio install`: the login entry, the registration, and nothing already right
# ---------------------------------------------------------------------------


def test_install_writes_the_login_entry_and_the_applications_copy_named_for_tersio(package: Package) -> None:
    result = package.run("install", FAKE_SETUP_DONE="0")

    assert result.exit_code == 0, result.output
    expected = package.entry_text("tersio")
    assert package.autostart_entry.read_text() == expected
    assert package.applications_entry.read_text() == expected
    assert "\nExec=tersio\n" in expected
    assert package.autostart_entry.name == f"{APP_ID}.desktop"
    assert package.applications_entry.name == f"{APP_ID}.desktop"
    # Issue #5's arithmetic, on the file the package road actually wrote: the file
    # name becomes the unit the autostart generator derives, and the desktop reads
    # the identity back out of it.
    assert app_id_of_unit(f"app-{package.autostart_entry.name[:-len('.desktop')]}@autostart.service") == APP_ID
    assert package.icon.is_file(), "the entry's Icon= names a file the install put where the desktop looks"


def test_install_runs_the_steps_from_the_login_entry_onward_in_order(package: Package) -> None:
    result = package.run("install", HYPRLAND_INSTANCE_SIGNATURE="0123abcd")

    assert result.exit_code == 0, result.output
    assert result.calls == [
        "systemctl --user daemon-reload",
        "install_cli models",
        "install_cli setup-state",
        "run.sh setup",
        "hyprland lines",
        "install_cli running",
        "run.sh daemon",
    ]
    assert "tersio setup" in result.stdout or "Running setup" in result.stdout
    assert "Tersio: started" in result.stdout


def test_install_leaves_to_the_package_what_the_package_did(package: Package) -> None:
    """No environment built, no pip, no GTK link, no package-manager query, no
    network tool, no administrator password: ADR-0009's lines, held on this road."""
    result = package.run("install")

    assert result.exit_code == 0, result.output
    assert not [c for c in result.calls if c.startswith(("venv", "pip", "dpkg-query", "pacman", "FORBIDDEN"))], result.calls
    assert "System packages and environment: the package supplies them" in result.stdout
    assert not (package.venv / "lib").exists(), "no GTK link was written into the sealed copy"


def test_install_never_writes_into_the_package_folder(package: Package) -> None:
    """/usr/lib/tersio belongs to the package manager and to root: a user's
    install writes into the user's home only."""
    before = snapshot(package.lib)

    result = package.run("install")

    assert result.exit_code == 0, result.output
    assert package.autostart_entry.exists(), "the install ran to the end, so the folder stayed untouched by a whole install"
    assert snapshot(package.lib) == before


def test_a_second_install_changes_no_file(package: Package) -> None:
    first = package.run("install")
    assert first.exit_code == 0, first.output
    before = package.snapshot()

    second = package.run("install", FAKE_SETUP_DONE="1", FAKE_RUNNING="0")

    assert second.exit_code == 0, second.output
    assert package.snapshot() == before, "not a file added, removed, changed or repointed"
    assert "Everything was already in place; nothing was changed." in second.stdout
    assert "systemctl --user daemon-reload" not in second.calls, "an entry already right is not rewritten, so nothing reloads"
    assert not second.started_tersio, "a running Tersio is not started a second time"


def test_install_never_edits_the_hyprland_configuration(package: Package) -> None:
    hypr = package.home / ".config" / "hypr"
    hypr.mkdir(parents=True)
    (hypr / "bindings.lua").write_text("-- the user's own bindings\n")

    result = package.run("install", HYPRLAND_INSTANCE_SIGNATURE="0123abcd")

    assert result.exit_code == 0, result.output
    assert (hypr / "bindings.lua").read_text() == "-- the user's own bindings\n"
    assert "hl.bind" in result.stdout, "the lines are printed for the user to paste"


# ---------------------------------------------------------------------------
# `tersio install` does not take over from a clone
# ---------------------------------------------------------------------------


def _write_clones_entry(package: Package) -> str:
    text = package.entry_text(f'"{CLONE_RUN_SH}"')
    package.autostart_entry.parent.mkdir(parents=True)
    package.autostart_entry.write_text(text)
    return text


def test_install_refuses_a_login_entry_that_points_at_a_clones_run_sh(package: Package) -> None:
    clones = _write_clones_entry(package)

    result = package.run("install")

    assert result.exit_code == 1
    assert "--force" in result.stderr
    assert str(package.autostart_entry) in result.stderr, "it names the entry it would not replace"
    assert package.autostart_entry.read_text() == clones, "the clone's entry is left as it was"
    assert not package.applications_entry.exists(), "nothing was written"
    assert not [c for c in result.calls if c.startswith(("install_cli", "run.sh", "systemctl"))], result.calls


def test_force_replaces_the_clones_login_entry(package: Package) -> None:
    _write_clones_entry(package)

    result = package.run("install", "--force")

    assert result.exit_code == 0, result.output
    assert package.autostart_entry.read_text() == package.entry_text("tersio")
    assert package.applications_entry.read_text() == package.entry_text("tersio")


# ---------------------------------------------------------------------------
# `tersio install --remove`
# ---------------------------------------------------------------------------


def _put_down_the_users_own_files(package: Package) -> dict[str, str]:
    package.record.mkdir(parents=True)
    (package.record / "dictations.jsonl").write_text('{"text": "what I said"}\n')
    package.settings.mkdir(parents=True)
    (package.settings / "config.json").write_text('{"allowed_languages": ["sv", "en"]}\n')
    return snapshot(package.record, package.settings)


def test_remove_takes_out_the_entry_the_registration_and_the_secrets(package: Package) -> None:
    assert package.run("install").exit_code == 0
    assert package.autostart_entry.exists() and package.applications_entry.exists() and package.icon.exists()

    result = package.run("install", "--remove")

    assert result.exit_code == 0, result.output
    assert not package.autostart_entry.exists()
    assert not package.applications_entry.exists()
    assert not package.icon.exists()
    assert "install_cli forget-secrets" in result.calls, "the stored secrets are asked to be forgotten"
    assert "systemctl --user daemon-reload" in result.calls, "the login units are rebuilt without the entry"


def test_remove_keeps_the_record_and_the_settings(package: Package) -> None:
    assert package.run("install").exit_code == 0
    users_files = _put_down_the_users_own_files(package)

    result = package.run("install", "--remove")

    assert result.exit_code == 0, result.output
    assert snapshot(package.record, package.settings) == users_files, "not one byte of either"
    assert (package.record / "dictations.jsonl").read_text() == '{"text": "what I said"}\n'
    assert (package.settings / "config.json").is_file()
    assert "Left in place: the package itself" in result.stdout
    assert "pacman -R tersio" in result.stdout, "the package is removed by the package manager, not by Tersio"


def test_remove_works_when_the_sealed_copy_is_stale(package: Package) -> None:
    """Issue #479: the Python moved under the sealed copy, and the removal is the
    one thing that must still work: it is not an install over anything."""
    assert package.run("install").exit_code == 0
    users_files = _put_down_the_users_own_files(package)

    result = package.run("install", "--remove", FAKE_VENV_VERSION="3.15")

    assert result.exit_code == 0, result.output
    assert not package.autostart_entry.exists()
    assert not package.applications_entry.exists()
    assert not package.icon.exists()
    assert snapshot(package.record, package.settings) == users_files, "the record and the settings are kept"
    assert result.card_calls == [], "no stale card for a removal"
    assert not result.started_tersio


def test_remove_does_not_start_tersio_or_install_anything(package: Package) -> None:
    result = package.run("install", "--remove")

    assert result.exit_code == 0, result.output
    assert "Removed" in result.stdout or "No login entry found" in result.stdout, "it ran the removal"
    assert not [c for c in result.calls if c.startswith(("install_cli models", "run.sh", "hyprland"))], result.calls


class _UnreadablePath:
    """A stand-in for a path whose ``resolve()`` fails the way a broken folder does."""

    def resolve(self) -> Path:
        raise OSError("Input/output error: '/usr/lib/tersio/app/tersio/road.py'")


def test_a_folder_that_cannot_be_resolved_is_the_script_road_and_says_why(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Issue #483: unknown is not package, and a fallback announces itself."""
    with caplog.at_level("WARNING", logger=road.__name__):
        answer = road.package_root(_UnreadablePath())  # type: ignore[arg-type]

    assert answer is None
    warnings = [r for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnings) == 1
    assert "Input/output error" in warnings[0].getMessage()
    assert "road.py" in warnings[0].getMessage()


# ---------------------------------------------------------------------------
# Where a running Tersio can tell it came from the package (docs/package.md)
# ---------------------------------------------------------------------------


def _tersio_module_in(folder: Path) -> Path:
    """A ``tersio/road.py`` standing in *folder*."""
    module = folder / "tersio" / "road.py"
    module.parent.mkdir(parents=True)
    module.write_text("")
    return module


def test_code_in_the_packages_program_folder_with_its_marker_is_the_package(package: Package) -> None:
    module = _tersio_module_in(package.app)

    assert road.package_root(module) == package.lib
    assert road.started_from_package(module) is True


def test_a_clone_is_not_the_package(tmp_path: Path) -> None:
    module = _tersio_module_in(tmp_path / "clone")

    assert road.package_root(module) is None
    assert road.started_from_package(module) is False


def test_an_app_folder_without_the_marker_is_a_clone(tmp_path: Path) -> None:
    """Unknown is not package: a clone that happens to sit in a folder called
    ``app`` has no marker above it."""
    module = _tersio_module_in(tmp_path / "somewhere" / "app")

    assert road.package_root(module) is None


def test_a_marker_without_the_program_folder_is_a_clone(tmp_path: Path) -> None:
    """The marker beside a clone's folder (here, ``checkout``) does not make it
    the package: the program has to sit in ``app`` under it."""
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / road.MARKER).write_text("")
    module = _tersio_module_in(tmp_path / "lib" / "checkout")

    assert road.package_root(module) is None


def test_this_checkout_is_not_the_package() -> None:
    assert road.started_from_package() is False


# ---------------------------------------------------------------------------
# The identity traps (CLAUDE.md § Traps): one identity, no `app-` of our own
# ---------------------------------------------------------------------------


def test_the_launcher_names_no_scope_or_unit(package: Package) -> None:
    """Only ``tersio/identity.py`` may name a unit starting ``app-`` (the desktop
    reads an app id from that prefix); the command is a plain launcher."""
    text = LAUNCHER.read_text()

    assert "app-" not in text
    assert "systemd-run" not in text
    assert APP_ID not in text, "the identity is the login entry's file name, not something the command sets"
