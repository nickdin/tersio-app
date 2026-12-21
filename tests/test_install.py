"""What ``./install.sh`` does to a machine, and what it says it did.

GitHub issue #141, ADR-0009.  One script takes a fresh clone to a running
Tersio: it checks the system packages, builds the environment, links the
system's GTK bindings into it, registers the login entry and the portal's copy
of it, downloads the speech models, runs setup, prints the hotkey lines and
starts Tersio.  Run again it reports what it found and changes nothing that is
already right, so the script is also the check.  ``--remove`` undoes the entry,
the registration and the stored secrets, and leaves the record alone.

Two halves, and they are tested differently.

**The script** is driven in a throwaway copy of the checkout with a fake
``python3``, a fake package query and a fake ``git`` first on ``PATH``
(``tests/installsandbox.py`` says how, and what it cannot show).  The tests read
what it printed, what it called and what it left on disk.

**The Python half**, ``tersio/install_cli.py``, is driven in process with the
same seams the rest of the suite uses: a fake downloader, a fake secret store
and a fake bus.  Nothing here reaches the network, a model, the real secret
store or a session bus.

**What none of this shows:** a real ``python3 -m venv`` and ``pip install``, a
real model download, the real secret store's delete, and Tersio starting on a
desktop.  Those are the hand-drive on the laptop, on the ticket.
"""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
from pathlib import Path

import pytest
from huggingface_hub.errors import LocalEntryNotFoundError

from tersio import config, emplog, install_cli, secretstore
from tersio.identity import APP_ID, app_id_of_unit
from tests import installsandbox
from tests.installsandbox import REPO, Sandbox, snapshot
from tests.test_busname import FakeBus

INSTALL_SH = REPO / "install.sh"

DEBIAN_PACKAGES = (
    "python3-venv python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-gtk4layershell-1.0 "
    "libgtk4-layer-shell0 wl-clipboard libportaudio2"
)
ARCH_PACKAGES = "python-gobject python-cairo gtk4-layer-shell wl-clipboard portaudio"

HYPRLAND = {"HYPRLAND_INSTANCE_SIGNATURE": "0123abcd"}


@pytest.fixture(scope="module")
def tools(tmp_path_factory) -> Path:
    return installsandbox.system_tools(tmp_path_factory.mktemp("system-bin"))


@pytest.fixture
def sandbox(tmp_path: Path, tools: Path) -> Sandbox:
    return Sandbox(tmp_path, tools)


def steps(calls: list[str]) -> list[str]:
    """The calls that are steps, without the package query's one line per package."""
    return [c for c in calls if not c.startswith(("dpkg-query", "pacman"))]


# ---------------------------------------------------------------------------
# A fresh checkout: every step, in order
# ---------------------------------------------------------------------------


def test_a_fresh_install_runs_every_step_in_order(sandbox: Sandbox) -> None:
    result = sandbox.run(**HYPRLAND)

    assert result.exit_code == 0, result.output
    assert steps(result.calls) == [
        f"venv {sandbox.venv}",
        f"pip install -r {sandbox.repo / 'requirements.txt'}",
        "systemctl --user daemon-reload",
        "install_cli models",
        "install_cli setup-state",
        "run.sh setup",
        "hyprland lines",
        "install_cli running",
        "run.sh daemon",
    ]


def test_the_system_packages_are_asked_about_one_by_one(sandbox: Sandbox) -> None:
    result = sandbox.run()

    asked = [c.rsplit(" ", 1)[1] for c in result.calls if c.startswith("dpkg-query")]
    assert asked == DEBIAN_PACKAGES.split()


def test_the_systems_gi_is_linked_into_the_environment(sandbox: Sandbox) -> None:
    result = sandbox.run()

    assert sandbox.link.is_symlink()
    assert Path(os.readlink(sandbox.link)) == sandbox.system_gi
    assert f"linked {sandbox.link} -> {sandbox.system_gi}" in result.stdout
    assert "sign and the box can draw" in result.stdout


def test_it_says_what_it_did_at_each_step(sandbox: Sandbox) -> None:
    result = sandbox.run()

    for line in (
        "System packages: all found.",
        f"Environment: created {sandbox.venv}",
        "Requirements: installed",
        "Login entry: wrote",
        "Registration with the desktop portal: wrote",
        "Tersio: started",
        "Done.",
    ):
        assert line in result.stdout, line


def test_the_login_entry_and_the_portal_copy_are_the_printed_entry(sandbox: Sandbox) -> None:
    printed = sandbox.printed_entry()
    sandbox.run()

    assert sandbox.autostart_entry.read_text() == printed
    assert sandbox.applications_entry.read_text() == printed
    assert f'Exec="{sandbox.repo / "run.sh"}"' in printed


def test_the_installed_entry_is_named_so_the_desktop_reads_tersios_identity(
    sandbox: Sandbox,
) -> None:
    """Issue #5's arithmetic, on the file the script actually wrote.

    File name -> the unit the autostart generator derives -> app id, through
    ``tersio.identity``.  If the script ever wrote the entry under another name,
    every hotkey would go silently dead.
    """
    sandbox.run()

    # Found by looking, not by the name the sandbox expects: a test that built
    # the unit name from its own constant would pass whatever the script wrote.
    written = sorted(p.name for p in (sandbox.home / ".config" / "autostart").iterdir())
    assert len(written) == 1, written
    unit = f"app-{Path(written[0]).stem}@autostart.service"
    assert app_id_of_unit(unit) == APP_ID
    assert [p.name for p in (sandbox.home / ".local" / "share" / "applications").iterdir()] == written


def test_the_hotkey_lines_are_printed_and_never_written(sandbox: Sandbox) -> None:
    result = sandbox.run(**HYPRLAND)

    assert 'hl.bind("SUPER + D"' in result.stdout
    assert "never edits that file" in result.stdout
    assert not (sandbox.home / ".config" / "hypr").exists()


def test_a_desktop_that_needs_no_lines_is_told_its_dialog_comes_instead(
    sandbox: Sandbox,
) -> None:
    result = sandbox.run()

    assert "hl.bind" not in result.stdout
    assert "hyprland lines" not in result.calls
    assert "asks for permission" in result.stdout


def test_tersio_is_started_detached_and_the_script_says_so(sandbox: Sandbox) -> None:
    result = sandbox.run()

    assert result.calls[-1] == "run.sh daemon"
    assert re.search(r"Tersio: started \(process \d+\)", result.stdout)
    assert "next login" in result.stdout, "a reader has to learn the entry works at login, not now"


def test_the_portal_copy_goes_where_portals_look_and_the_login_entry_where_the_session_does(
    sandbox: Sandbox,
) -> None:
    """xdg-desktop-portal 1.22 accepts an app id only with a matching entry in an applications directory.

    Measured on Omarchy 2026-09-17: without it the GlobalShortcuts portal
    refused with "An app id is required", although Tersio's scope carried the
    right name.  An autostart entry is not in an applications directory, so it
    does not count — and an applications entry starts nothing at login.
    """
    result = sandbox.run()

    assert sandbox.autostart_entry.parent == sandbox.home / ".config" / "autostart"
    assert sandbox.applications_entry.parent == sandbox.home / ".local" / "share" / "applications"
    assert sandbox.autostart_entry.is_file() and sandbox.applications_entry.is_file()
    assert "Registration with the desktop portal: wrote" in result.stdout


# ---------------------------------------------------------------------------
# A missing system package stops everything before any write
# ---------------------------------------------------------------------------


def test_one_missing_package_stops_before_any_write_and_names_both_commands(
    sandbox: Sandbox,
) -> None:
    before = sandbox.snapshot()

    result = sandbox.run(FAKE_MISSING="libgtk4-layer-shell0")

    assert result.exit_code == 3
    assert f"Debian:  apt install {DEBIAN_PACKAGES}" in result.stderr
    assert f"Arch:    pacman -S --needed {ARCH_PACKAGES}" in result.stderr
    assert "libgtk4-layer-shell0" in result.stderr.splitlines()[0], "the missing one is named"
    assert sandbox.snapshot() == before, "something was written"
    assert steps(result.calls) == [], "a step ran after the stop"


def test_the_same_stop_on_arch(sandbox: Sandbox) -> None:
    sandbox.use_arch()
    before = sandbox.snapshot()

    result = sandbox.run(FAKE_MISSING="gtk4-layer-shell")

    assert result.exit_code == 3
    assert "gtk4-layer-shell" in result.stderr.splitlines()[0]
    assert f"Arch:    pacman -S --needed {ARCH_PACKAGES}" in result.stderr
    assert f"Debian:  apt install {DEBIAN_PACKAGES}" in result.stderr
    assert sandbox.snapshot() == before
    assert any(c.startswith("pacman -Q") for c in result.calls)


def test_a_machine_with_no_known_package_manager_says_it_could_not_check(
    sandbox: Sandbox,
) -> None:
    """Unknown is not missing: the checks after the environment still run."""
    sandbox.use_neither()

    result = sandbox.run()

    assert result.exit_code == 0, result.output
    assert "could not check them here" in result.stdout


# ---------------------------------------------------------------------------
# Run again: it is the check
# ---------------------------------------------------------------------------


def test_a_second_run_finds_everything_and_writes_nothing(sandbox: Sandbox) -> None:
    sandbox.run()
    after_first = sandbox.snapshot()

    again = sandbox.run(FAKE_SETUP_DONE="1", FAKE_RUNNING="0")

    assert again.exit_code == 0, again.output
    assert sandbox.snapshot() == after_first, "the second run changed a file"
    assert "Everything was already in place; nothing was changed." in again.stdout
    for found in (
        "Environment: found",
        "Requirements: found installed.",
        "GTK bindings: found linked",
        "Login entry: found",
        "Registration with the desktop portal: found",
        "Tersio: found running.",
    ):
        assert found in again.stdout, found


def test_a_second_run_calls_nothing_that_changes_anything(sandbox: Sandbox) -> None:
    sandbox.run()

    again = sandbox.run(FAKE_SETUP_DONE="1", FAKE_RUNNING="0")

    assert steps(again.calls) == [
        "install_cli models",
        "install_cli setup-state",
        "install_cli running",
    ], "pip, the reload, setup or the daemon ran again"


def test_a_changed_requirements_file_is_installed_again(sandbox: Sandbox) -> None:
    sandbox.run()
    (sandbox.repo / "requirements.txt").write_text("sounddevice\nnumpy\n")

    again = sandbox.run(FAKE_SETUP_DONE="1", FAKE_RUNNING="0")

    assert f"pip install -r {sandbox.repo / 'requirements.txt'}" in again.calls
    assert "Done." in again.stdout


def test_a_link_pointing_elsewhere_is_repointed_and_said(sandbox: Sandbox) -> None:
    sandbox.run()
    sandbox.link.unlink()
    sandbox.link.symlink_to("/nowhere/gi")

    result = sandbox.run(FAKE_SETUP_DONE="1", FAKE_RUNNING="0")

    assert result.exit_code == 0, result.output
    assert Path(os.readlink(sandbox.link)) == sandbox.system_gi
    assert "/nowhere/gi" in result.stdout


def test_the_login_units_are_rebuilt_only_when_an_entry_was_written(sandbox: Sandbox) -> None:
    first = sandbox.run()
    again = sandbox.run(FAKE_SETUP_DONE="1", FAKE_RUNNING="0")

    assert first.calls.count("systemctl --user daemon-reload") == 1
    assert "systemctl --user daemon-reload" not in again.calls


def test_a_reload_that_fails_is_said_and_the_entry_is_still_there(sandbox: Sandbox) -> None:
    """Silence here is a login that starts nothing, found out a day later."""
    result = sandbox.run(FAKE_SYSTEMCTL_EXIT="1")

    assert result.exit_code == 1
    assert sandbox.autostart_entry.is_file()
    assert "systemctl --user daemon-reload" in result.stderr
    assert "reboot" in result.stderr.lower()


# ---------------------------------------------------------------------------
# An entry somebody edited is left alone
# ---------------------------------------------------------------------------


def test_an_entry_edited_by_hand_stops_the_run_before_any_write(sandbox: Sandbox) -> None:
    sandbox.autostart_entry.parent.mkdir(parents=True)
    sandbox.autostart_entry.write_text("[Desktop Entry]\nName=edited by hand\n")
    before = sandbox.snapshot()

    result = sandbox.run()

    assert result.exit_code == 1
    assert "--force" in result.stderr
    assert sandbox.snapshot() == before, "the refusal came after something was written"


def test_the_portal_copy_is_not_overwritten_either(sandbox: Sandbox) -> None:
    sandbox.applications_entry.parent.mkdir(parents=True)
    sandbox.applications_entry.write_text("[Desktop Entry]\nName=edited by hand\n")

    result = sandbox.run()

    assert result.exit_code == 1
    assert "edited by hand" in sandbox.applications_entry.read_text()
    assert not sandbox.autostart_entry.exists()


def test_force_replaces_an_entry_that_is_already_there(sandbox: Sandbox) -> None:
    sandbox.autostart_entry.parent.mkdir(parents=True)
    sandbox.autostart_entry.write_text("[Desktop Entry]\nName=edited by hand\n")

    result = sandbox.run("--force")

    assert result.exit_code == 0, result.output
    assert sandbox.autostart_entry.read_text() == sandbox.printed_entry()


def test_printing_the_entry_writes_and_calls_nothing(sandbox: Sandbox) -> None:
    before = sandbox.snapshot()

    result = sandbox.run("--print")

    assert result.exit_code == 0
    assert "[Desktop Entry]" in result.stdout
    assert sandbox.snapshot() == before
    assert result.calls == []


# ---------------------------------------------------------------------------
# Every way the sign and the box can still be missing, said out loud
# ---------------------------------------------------------------------------


def test_no_gi_on_the_system_names_the_packages_for_both_distributions(
    sandbox: Sandbox,
) -> None:
    result = sandbox.run(FAKE_SYSTEM_GI="")

    assert result.exit_code == 3
    assert not sandbox.link.exists()
    # Measured on Debian 13, 2026-09-17: nothing pulls gir1.2-gtk-4.0 in, and
    # without it the layer-shell bindings fail with "Namespace Gtk not available".
    assert "gir1.2-gtk-4.0" in result.stderr
    assert "python-gobject" in result.stderr
    assert "without the sign and the box" in result.stderr
    assert "No module named 'gi'" in result.stderr, "the reason was swallowed"
    assert not sandbox.autostart_entry.exists(), "the run went on past the failure"


def test_an_environment_built_by_another_python_is_not_linked(sandbox: Sandbox) -> None:
    """``gi`` carries a compiled module for one Python version only."""
    result = sandbox.run(FAKE_VENV_VERSION="3.13")

    assert result.exit_code == 3
    assert not sandbox.link.exists()
    assert "3.13" in result.stderr and "3.14" in result.stderr


def test_a_gi_that_is_not_our_link_is_left_alone(sandbox: Sandbox) -> None:
    """A real ``gi`` directory is somebody's own install; replacing it loses it."""
    sandbox.run()
    sandbox.link.unlink()
    sandbox.link.mkdir()

    result = sandbox.run(FAKE_SETUP_DONE="1", FAKE_RUNNING="0")

    assert result.exit_code == 3
    assert sandbox.link.is_dir() and not sandbox.link.is_symlink()
    assert "left it alone" in result.stderr


def test_the_systems_cairo_is_linked_beside_gi(sandbox: Sandbox) -> None:
    """#420: the sign's draw function is handed a pycairo context, which needs ``cairo``."""
    result = sandbox.run()

    assert result.exit_code == 0, result.output
    assert sandbox.cairo_link.is_symlink()
    assert Path(os.readlink(sandbox.cairo_link)) == sandbox.system_cairo
    assert f"linked {sandbox.cairo_link} -> {sandbox.system_cairo}" in result.stdout


def test_a_second_run_finds_the_cairo_link_and_leaves_it(sandbox: Sandbox) -> None:
    sandbox.run()

    again = sandbox.run(FAKE_SETUP_DONE="1", FAKE_RUNNING="0")

    assert again.exit_code == 0, again.output
    assert f"found linked, {sandbox.cairo_link} -> {sandbox.system_cairo}" in again.stdout


def test_no_cairo_on_the_system_names_the_packages_for_both_distributions(
    sandbox: Sandbox,
) -> None:
    result = sandbox.run(FAKE_SYSTEM_CAIRO="")

    assert result.exit_code == 3
    assert not sandbox.cairo_link.exists()
    assert "python3-gi-cairo" in result.stderr
    assert "python-cairo" in result.stderr
    assert "No module named 'cairo'" in result.stderr, "the reason was swallowed"
    assert not sandbox.autostart_entry.exists(), "the run went on past the failure"


def test_a_cairo_that_is_not_our_link_is_left_alone(sandbox: Sandbox) -> None:
    sandbox.run()
    sandbox.cairo_link.unlink()
    sandbox.cairo_link.mkdir()

    result = sandbox.run(FAKE_SETUP_DONE="1", FAKE_RUNNING="0")

    assert result.exit_code == 3
    assert sandbox.cairo_link.is_dir() and not sandbox.cairo_link.is_symlink()
    assert "left it alone" in result.stderr


def test_a_cairo_the_bindings_cannot_hand_over_is_said_out_loud(sandbox: Sandbox) -> None:
    """Linked is not enough: ``gi`` has to find the foreign struct converter."""
    result = sandbox.run(FAKE_CAIRO_EXIT="1")

    assert result.exit_code == 3
    assert "foreign struct converter" in result.stderr, "the reason was swallowed"
    assert "python3-gi-cairo" in result.stderr
    assert not sandbox.autostart_entry.exists(), "the run went on past the failure"


def test_a_missing_layer_shell_library_names_its_packages(sandbox: Sandbox) -> None:
    """The Debian trap: the bindings can be there and the library not."""
    result = sandbox.run(FAKE_LAYERSHELL_EXIT="1")

    assert result.exit_code == 3
    assert "Could not load libgtk4-layer-shell" in result.stderr, "the reason was swallowed"
    assert "libgtk4-layer-shell0" in result.stderr
    assert "pacman -S --needed python-gobject python-cairo gtk4-layer-shell" in result.stderr


def test_a_failed_install_stops_before_anything_is_linked(sandbox: Sandbox) -> None:
    result = sandbox.run(FAKE_PIP_EXIT="1")

    assert result.exit_code != 0
    assert not sandbox.link.exists()
    assert not (sandbox.venv / ".tersio-requirements").exists(), (
        "a failed install was remembered as done, so a rerun would skip it"
    )


def test_an_environment_without_pip_is_installed_into_with_uv(sandbox: Sandbox) -> None:
    """uv builds environments with no pip in them, and this server's is one."""
    sandbox.run()
    (sandbox.venv / "bin" / "pip").unlink()
    (sandbox.venv / ".tersio-requirements").unlink()
    installsandbox.executable(
        sandbox.fake_bin / "uv", '#!/usr/bin/env bash\necho "uv $*" >> "$FAKE_LOG"\n'
    )

    result = sandbox.run(FAKE_SETUP_DONE="1", FAKE_RUNNING="0")

    assert result.exit_code == 0, result.output
    python = sandbox.venv / "bin" / "python"
    assert f"uv pip install --python {python} -r {sandbox.repo / 'requirements.txt'}" in result.calls


def test_no_pip_and_no_uv_is_fatal(sandbox: Sandbox) -> None:
    sandbox.run()
    (sandbox.venv / "bin" / "pip").unlink()
    (sandbox.venv / ".tersio-requirements").unlink()

    result = sandbox.run(FAKE_SETUP_DONE="1", FAKE_RUNNING="0")

    assert result.exit_code == 1
    assert "no pip" in result.stderr


def test_no_python3_at_all_is_fatal(sandbox: Sandbox, tools: Path) -> None:
    before = sandbox.snapshot()
    completed = subprocess.run(  # noqa: S603
        ["bash", str(sandbox.repo / "install.sh")],
        env={"PATH": str(tools), "HOME": str(sandbox.home)},
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 1
    assert "python3" in completed.stderr
    assert sandbox.snapshot() == before


# ---------------------------------------------------------------------------
# Models, setup and the start
# ---------------------------------------------------------------------------


def test_setup_is_skipped_when_it_has_been_done(sandbox: Sandbox) -> None:
    result = sandbox.run(FAKE_SETUP_DONE="1")

    assert "run.sh setup" not in result.calls
    assert "./run.sh setup" in result.stdout, "the way to change it is named"


def test_a_setup_that_does_not_finish_is_said_and_the_rest_goes_on(sandbox: Sandbox) -> None:
    result = sandbox.run(FAKE_SETUP_EXIT="1")

    assert result.exit_code == 1
    assert "setup did not finish" in result.stderr
    assert "run.sh daemon" in result.calls


def test_a_failed_model_download_is_said_and_the_rest_goes_on(sandbox: Sandbox) -> None:
    result = sandbox.run(FAKE_MODELS_EXIT="4")

    assert result.exit_code == 1
    assert "not every speech model could be downloaded" in result.stderr
    assert "run.sh daemon" in result.calls


def test_a_tersio_already_running_is_not_started_again(sandbox: Sandbox) -> None:
    result = sandbox.run(FAKE_RUNNING="0")

    assert "run.sh daemon" not in result.calls
    assert "Tersio: found running." in result.stdout


def test_a_bus_that_will_not_say_means_start(sandbox: Sandbox) -> None:
    """Unknown is not running (``tersio/single_instance.py``)."""
    result = sandbox.run(FAKE_RUNNING="2")

    assert "run.sh daemon" in result.calls


def test_a_tersio_that_stops_at_once_is_reported_with_what_it_said(sandbox: Sandbox) -> None:
    # A longer watch than the sandbox's 0.3 s: the fake must have exited before the check.
    result = sandbox.run(FAKE_DAEMON_EXIT="1", TERSIO_INSTALL_START_WATCH="3")

    assert result.exit_code == 1
    assert "stopped straight after it started (status 1)" in result.stderr
    assert "the daemon said something before it stopped" in result.stderr


def test_a_second_tersio_refusing_itself_reads_as_found_running(sandbox: Sandbox) -> None:
    result = sandbox.run(FAKE_DAEMON_EXIT="3", TERSIO_INSTALL_START_WATCH="3")

    assert result.exit_code == 0, result.output
    assert "Tersio: found running." in result.stdout


# ---------------------------------------------------------------------------
# --remove
# ---------------------------------------------------------------------------


def _with_a_record(sandbox: Sandbox) -> Path:
    record = sandbox.home / ".local" / "state" / "tersio"
    record.mkdir(parents=True)
    (record / "empirics.jsonl").write_text('{"text": "something I said"}\n')
    (record / "audio").mkdir()
    (record / "audio" / "one.wav").write_bytes(b"RIFF")
    return record


def test_remove_undoes_the_entry_the_registration_and_the_secrets(sandbox: Sandbox) -> None:
    sandbox.run()

    result = sandbox.run("--remove")

    assert result.exit_code == 0, result.output
    assert not sandbox.autostart_entry.exists()
    assert not sandbox.applications_entry.exists()
    assert "install_cli forget-secrets" in result.calls
    assert "systemctl --user daemon-reload" in result.calls
    assert "Removed login entry" in result.stdout


def test_remove_leaves_the_record_directory_untouched(sandbox: Sandbox) -> None:
    sandbox.run()
    record = _with_a_record(sandbox)
    settings = sandbox.home / ".config" / "tersio" / "config.json"
    settings.parent.mkdir(parents=True)
    settings.write_text("{}\n")
    before = snapshot(record, settings.parent)

    sandbox.run("--remove")

    assert snapshot(record, settings.parent) == before


def test_remove_says_what_it_left_behind(sandbox: Sandbox) -> None:
    sandbox.run()

    result = sandbox.run("--remove")

    assert "Left in place: this folder and its .venv" in result.stdout
    assert sandbox.venv.is_dir(), "the environment is the user's to delete"


def test_remove_with_nothing_installed_writes_nothing_and_says_so(sandbox: Sandbox) -> None:
    before = sandbox.snapshot()

    result = sandbox.run("--remove")

    assert result.exit_code == 0, result.output
    assert "No login entry found" in result.stdout
    assert sandbox.snapshot() == before
    assert "systemctl --user daemon-reload" not in result.calls


def test_remove_without_an_environment_names_where_the_record_and_settings_are(
    sandbox: Sandbox,
) -> None:
    """Without the environment nothing can ask the secret store, and it says so."""
    sandbox.autostart_entry.parent.mkdir(parents=True)
    sandbox.autostart_entry.write_text(sandbox.printed_entry())

    result = sandbox.run("--remove")

    assert not sandbox.autostart_entry.exists()
    assert "the stored secrets were left alone" in result.stdout
    assert "~/.local/state/tersio" in result.stdout
    assert "~/.config/tersio" in result.stdout


def test_a_secret_that_could_not_be_removed_is_a_failure_not_a_silence(
    sandbox: Sandbox,
) -> None:
    sandbox.run()

    result = sandbox.run("--remove", FAKE_FORGET_EXIT="4")

    assert result.exit_code == 1
    assert "not every stored secret could be removed" in result.stderr


# ---------------------------------------------------------------------------
# The four lines the script does not cross
# ---------------------------------------------------------------------------


def test_the_script_never_mentions_the_administrators_command() -> None:
    """Criterion: the script's text contains no ``sudo``.

    The missing-package message tells the user to install *as the
    administrator*, in words, and prints the package manager's own command.
    """
    assert "sudo" not in INSTALL_SH.read_text().lower()


def test_no_forbidden_tool_is_called_on_any_road(sandbox: Sandbox) -> None:
    """No administrator command, no ``git``, no ``curl``, no ``wget``: ever.

    ``git`` is the one a version check would use, and ``sudo`` the one a package
    install would; the fakes record and fail any call to them.  ``pip`` and the
    model step are the connections the script announces, and they are the only
    ones that appear.
    """
    sandbox.run(**HYPRLAND)
    sandbox.run(FAKE_SETUP_DONE="1", FAKE_RUNNING="0")
    sandbox.run("--print")
    sandbox.run("--remove")
    sandbox.use_arch()
    sandbox.run(FAKE_MISSING="portaudio")

    calls = sandbox.log.read_text().splitlines()
    assert [c for c in calls if c.startswith("FORBIDDEN")] == []


def test_nothing_is_ever_written_under_the_hyprland_configuration(sandbox: Sandbox) -> None:
    sandbox.run(**HYPRLAND)
    sandbox.run(FAKE_SETUP_DONE="1", FAKE_RUNNING="0", **HYPRLAND)
    sandbox.run("--remove", **HYPRLAND)

    assert not (sandbox.home / ".config" / "hypr").exists()
    for line in INSTALL_SH.read_text().splitlines():
        if ".config/hypr" in line:
            assert line.lstrip().startswith(("#", "say ")), (
                f"a line that is not a comment or a printed sentence names the path: {line!r}"
            )


def test_the_script_never_removes_a_directory() -> None:
    """The record is the one thing that cannot be re-made (ADR-0009, line four)."""
    text = INSTALL_SH.read_text()

    assert not re.search(r"\brm\s+-[a-zA-Z]*[rR]", text)
    assert "rmdir" not in text


# ---------------------------------------------------------------------------
# tersio.install_cli — the models
# ---------------------------------------------------------------------------


class _Reporter:
    def __init__(self) -> None:
        self.events: list[tuple[str, ...]] = []

    def fetching(self, model_id: str) -> None:
        self.events.append(("fetching", model_id))

    def fetched(self, model_id: str) -> None:
        self.events.append(("fetched", model_id))

    def failed(self, model_id: str, reason: str) -> None:
        self.events.append(("failed", model_id, reason))


class _Hub:
    """A downloader with a cache: ``cached`` is what is on disk."""

    def __init__(self, cached: set[str], broken: dict[str, Exception] | None = None) -> None:
        self.cached = set(cached)
        self.broken = broken or {}
        self.calls: list[tuple[str, bool]] = []

    def __call__(self, name: str, *, local_files_only: bool = False) -> str:
        self.calls.append((name, local_files_only))
        if name in self.broken:
            raise self.broken[name]
        if name in self.cached:
            return f"/cache/{name}"
        if local_files_only:
            raise LocalEntryNotFoundError("not in the cache")
        self.cached.add(name)
        return f"/cache/{name}"


def test_a_model_that_is_not_cached_is_announced_before_it_is_fetched(
    capsys: pytest.CaptureFixture[str],
) -> None:
    hub, reporter = _Hub(set()), _Reporter()

    ok = install_cli.ensure_models(["small"], reporter=reporter, download_model=hub)

    assert ok
    assert reporter.events == [("fetching", "small"), ("fetched", "small")]
    assert hub.calls == [("small", True), ("small", False)], "the announcement came after the fetch"
    assert "downloaded" not in capsys.readouterr().out


def test_a_model_already_on_disk_is_reported_and_never_reaches_the_reporter(
    capsys: pytest.CaptureFixture[str],
) -> None:
    hub, reporter = _Hub({"small"}), _Reporter()

    ok = install_cli.ensure_models(["small"], reporter=reporter, download_model=hub)

    assert ok
    assert reporter.events == []
    assert hub.calls == [("small", True)], "a cached model was fetched anyway"
    assert "The speech model small is already downloaded." in capsys.readouterr().out


def test_a_model_named_twice_is_fetched_once() -> None:
    hub, reporter = _Hub(set()), _Reporter()

    install_cli.ensure_models(["a", "b", "a"], reporter=reporter, download_model=hub)

    assert [e for e in reporter.events if e[0] == "fetching"] == [("fetching", "a"), ("fetching", "b")]
    assert hub.calls == [("a", True), ("a", False), ("b", True), ("b", False)], (
        "a name given twice was looked up twice"
    )


def test_a_download_that_fails_is_reported_with_its_reason_and_the_next_one_still_tried() -> None:
    def hub(name: str, *, local_files_only: bool = False) -> str:
        if local_files_only:
            raise LocalEntryNotFoundError("not in the cache")
        if name == "a":
            raise OSError("no route to huggingface.co")
        return f"/cache/{name}"

    reporter = _Reporter()

    ok = install_cli.ensure_models(["a", "b"], reporter=reporter, download_model=hub)

    assert not ok
    assert ("failed", "a", "no route to huggingface.co") in reporter.events
    assert ("fetched", "b") in reporter.events


def test_a_model_name_faster_whisper_refuses_is_a_failure_that_names_it() -> None:
    hub = _Hub(set(), broken={"smal": ValueError("Invalid model size 'smal'")})
    reporter = _Reporter()

    ok = install_cli.ensure_models(["smal"], reporter=reporter, download_model=hub)

    assert not ok
    assert reporter.events == [("failed", "smal", "Invalid model size 'smal'")]
    assert hub.calls == [("smal", True)], "a refused name was sent to the network"


def test_the_models_step_reads_both_models_out_of_the_settings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    cfg = config.Config.load()
    hub = _Hub(set())
    monkeypatch.setattr(install_cli, "_import_download_model", lambda: hub)

    code = install_cli.main(["models"])

    assert code == 0
    fetched = [name for name, offline in hub.calls if not offline]
    assert fetched == [cfg.whisper_model_detecting, cfg.whisper_model_swedish]
    assert "Downloading the speech model" in capsys.readouterr().out, "nothing was said on the terminal"


# ---------------------------------------------------------------------------
# tersio.install_cli — setup, running, leaving
# ---------------------------------------------------------------------------


def test_setup_state_is_no_without_a_key_and_yes_with_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    assert install_cli.main(["setup-state"]) == install_cli.EXIT_NO
    assert "not set up yet" in capsys.readouterr().out

    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-credential-for-tests-0123456789")

    assert install_cli.main(["setup-state"]) == install_cli.EXIT_OK
    assert "is set up" in capsys.readouterr().out


@pytest.mark.parametrize("owned", [True, False])
def test_running_asks_the_bus_for_the_single_instance_name(owned: bool) -> None:  # noqa: FBT001
    from tersio import single_instance  # noqa: PLC0415

    bus = FakeBus(owned=owned)

    async def connect() -> FakeBus:
        return bus

    assert asyncio.run(install_cli.is_running(connect=connect)) is owned
    asked = [m for m in bus.calls if m.member == "NameHasOwner"]
    assert [m.body for m in asked] == [[single_instance.SERVICE_NAME]]


def test_running_does_not_take_the_name_it_asks_about() -> None:
    """Taking it would make the install the second Tersio's problem, not the first's."""
    bus = FakeBus(owned=False)

    async def connect() -> FakeBus:
        return bus

    asyncio.run(install_cli.is_running(connect=connect))

    assert [m.member for m in bus.calls] == ["NameHasOwner"]


def test_a_bus_that_cannot_be_reached_is_unknown_not_no() -> None:
    async def connect() -> None:
        raise OSError("no session bus")

    assert asyncio.run(install_cli.is_running(connect=connect)) is None


class _Keyring:
    def __init__(self, held: set[str], locked: set[str] | None = None) -> None:
        self.held = set(held)
        self.locked = locked or set()
        self.asked: list[str] = []

    def read(self, attributes: dict[str, str]) -> str | None:
        return None

    def store(self, attributes: dict[str, str], secret: str, label: str) -> str:
        raise AssertionError("an install must never store a secret")

    def delete(self, attributes: dict[str, str]) -> bool:
        variable = attributes[secretstore.VARIABLE_ATTRIBUTE]
        self.asked.append(variable)
        if variable in self.locked:
            raise secretstore.SecretStoreError("the desktop keyring is locked")
        return variable in self.held


def test_forgetting_removes_every_secret_setup_can_have_stored(
    capsys: pytest.CaptureFixture[str],
) -> None:
    keyring = _Keyring({"ANTHROPIC_API_KEY", "TERSIO_OWN_SERVER_PASSWORD"})

    code = install_cli.forget_secrets(service=keyring)

    out = capsys.readouterr().out
    assert code == 0
    assert keyring.asked == ["ANTHROPIC_API_KEY", "OPENROUTER_API_KEY", "TERSIO_OWN_SERVER_PASSWORD"]
    assert "Removed ANTHROPIC_API_KEY" in out
    assert "No OPENROUTER_API_KEY was stored." in out
    assert "Removed TERSIO_OWN_SERVER_PASSWORD" in out


def test_forgetting_names_where_the_record_and_settings_stay_and_touches_neither(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    record = emplog.log_path().parent
    record.mkdir(parents=True, exist_ok=True)
    emplog.log_path().write_text('{"text": "something I said"}\n')
    settings = config.config_path()
    settings.parent.mkdir(parents=True)
    settings.write_text("{}\n")
    before = snapshot(record, settings.parent)

    install_cli.forget_secrets(service=_Keyring(set()))

    out = capsys.readouterr().out
    assert f"your record of dictations, in {record}" in out
    assert f"your settings, in {settings}" in out
    assert snapshot(record, settings.parent) == before


def test_a_locked_keyring_is_a_failure_and_the_others_are_still_asked(
    capsys: pytest.CaptureFixture[str],
) -> None:
    keyring = _Keyring({"OPENROUTER_API_KEY"}, locked={"ANTHROPIC_API_KEY"})

    code = install_cli.forget_secrets(service=keyring)

    out = capsys.readouterr().out
    assert code == install_cli.EXIT_FAILED
    assert "Could not remove ANTHROPIC_API_KEY" in out and "locked" in out
    assert "Removed OPENROUTER_API_KEY" in out, "one locked answer stopped the rest"
    assert "Left in place: your record" in out, "the record's whereabouts were dropped on failure"


def test_an_unknown_step_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    assert install_cli.main(["format-the-disk"]) == 64
    assert "usage" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# secretstore.delete
# ---------------------------------------------------------------------------


def test_deleting_a_key_says_whether_there_was_one_and_forgets_it_in_this_process() -> None:
    keyring = _Keyring({"ANTHROPIC_API_KEY"})
    secretstore._remembered["ANTHROPIC_API_KEY"] = "fake-credential-for-tests-0123456789"

    assert secretstore.delete("ANTHROPIC_API_KEY", service=keyring) is True
    assert secretstore.delete("OPENROUTER_API_KEY", service=keyring) is False
    assert "ANTHROPIC_API_KEY" not in secretstore._remembered, (
        "a deleted key a running process still remembers is a key that still works"
    )


def test_a_store_that_cannot_be_asked_raises_rather_than_answering_false() -> None:
    with pytest.raises(secretstore.SecretStoreError):
        secretstore.delete("ANTHROPIC_API_KEY", service=_Keyring(set(), locked={"ANTHROPIC_API_KEY"}))


# ---------------------------------------------------------------------------
# --force says what it replaced (#559)
# ---------------------------------------------------------------------------

_LOGIN_ENTRY = "Login entry"
_REGISTRATION = "Registration with the desktop portal"


def _line_starting(output: str, label: str) -> str:
    """The one printed line that starts with ``label``, or a failure naming what was printed."""
    lines = [line for line in output.splitlines() if line.startswith(f"{label}:")]
    assert len(lines) == 1, f"expected one {label!r} line, got {lines!r} in:\n{output}"
    return lines[0]


def _entry_starting(command: str) -> str:
    """A desktop entry another road might have written: it starts ``command``."""
    return f"[Desktop Entry]\nType=Application\nName=Tersio\nExec={command}\n"


@pytest.mark.parametrize("label", [_LOGIN_ENTRY, _REGISTRATION])
def test_force_over_the_packages_entry_names_it_and_the_clones_run_sh(
    sandbox: Sandbox, label: str
) -> None:
    """Break: ``write_entry`` back to its one ``wrote`` wording, which says nothing about the old command.

    The expected line is written from the ticket (#559), not computed by the script.
    """
    entry = sandbox.autostart_entry if label == _LOGIN_ENTRY else sandbox.applications_entry
    entry.parent.mkdir(parents=True)
    entry.write_text(_entry_starting("tersio"))

    result = sandbox.run("--force")

    assert result.exit_code == 0, result.output
    assert _line_starting(result.stdout, label) == (
        f"{label}: replaced the one that started tersio; it now starts {sandbox.repo}/run.sh"
    )
    assert entry.read_text() == sandbox.printed_entry(), "what is written must not change"


def test_force_over_an_entry_with_no_exec_line_says_so(sandbox: Sandbox) -> None:
    """Break: an entry with no ``Exec`` line reported as ``wrote``, or as replacing an empty command."""
    sandbox.autostart_entry.parent.mkdir(parents=True)
    sandbox.autostart_entry.write_text("[Desktop Entry]\nName=edited by hand\n")

    result = sandbox.run("--force")

    assert result.exit_code == 0, result.output
    assert _line_starting(result.stdout, _LOGIN_ENTRY) == (
        f"{_LOGIN_ENTRY}: replaced one that started nothing (no Exec line); "
        f"it now starts {sandbox.repo}/run.sh"
    )


def test_the_package_road_over_the_clones_entry_names_run_sh_and_tersio(sandbox: Sandbox) -> None:
    """Break: the package road keeping the one ``wrote`` wording, or showing the clone's path in its quotes.

    The clone's own install writes the entry first, so the old ``Exec`` is the
    one the script really produced (``Exec="<repo>/run.sh"``).
    """
    first = sandbox.run()
    assert first.exit_code == 0, first.output
    assert f'Exec="{sandbox.repo}/run.sh"' in sandbox.autostart_entry.read_text()

    result = sandbox.run("--force", FAKE_SETUP_DONE="1", FAKE_RUNNING="0", **sandbox.package_road())

    assert result.exit_code == 0, result.output
    for label in (_LOGIN_ENTRY, _REGISTRATION):
        assert _line_starting(result.stdout, label) == (
            f"{label}: replaced the one that started {sandbox.repo}/run.sh; it now starts tersio"
        )
    assert "Exec=tersio\n" in sandbox.autostart_entry.read_text()


def test_a_rewrite_that_starts_the_same_command_keeps_the_wrote_wording(sandbox: Sandbox) -> None:
    """Guard: naming the old command on a same-``Exec`` rewrite would turn this red.

    Passes on the base too: it says what still holds, that a changed comment is
    not a changed command.
    """
    first = sandbox.run()
    assert first.exit_code == 0, first.output
    stale = sandbox.autostart_entry.read_text().replace("[Desktop Entry]", "[Desktop Entry]\n# an earlier release's comment", 1)
    sandbox.autostart_entry.write_text(stale)
    sandbox.applications_entry.write_text(stale)

    result = sandbox.run(FAKE_SETUP_DONE="1", FAKE_RUNNING="0")

    assert result.exit_code == 0, result.output
    assert _line_starting(result.stdout, _LOGIN_ENTRY) == f"{_LOGIN_ENTRY}: wrote {sandbox.autostart_entry}"
    assert _line_starting(result.stdout, _REGISTRATION) == f"{_REGISTRATION}: wrote {sandbox.applications_entry}"


def test_a_first_write_and_an_identical_file_keep_their_wording(sandbox: Sandbox) -> None:
    """Guard: ``replaced`` on a first write or an identical file would turn this red."""
    first = sandbox.run()
    again = sandbox.run(FAKE_SETUP_DONE="1", FAKE_RUNNING="0")

    assert _line_starting(first.stdout, _LOGIN_ENTRY) == f"{_LOGIN_ENTRY}: wrote {sandbox.autostart_entry}"
    assert _line_starting(again.stdout, _LOGIN_ENTRY) == f"{_LOGIN_ENTRY}: found at {sandbox.autostart_entry}"


def test_force_over_an_entry_with_an_empty_exec_line_says_so(sandbox: Sandbox) -> None:
    """Break (#569): an empty ``Exec=`` reported as ``replaced the one that started ;``, naming nothing."""
    sandbox.autostart_entry.parent.mkdir(parents=True)
    sandbox.autostart_entry.write_text("[Desktop Entry]\nExec=\n")

    result = sandbox.run("--force")

    assert result.exit_code == 0, result.output
    assert _line_starting(result.stdout, _LOGIN_ENTRY) == (
        f"{_LOGIN_ENTRY}: replaced one that started nothing (empty Exec line); "
        f"it now starts {sandbox.repo}/run.sh"
    )


def test_a_crlf_copy_of_the_same_entry_keeps_the_wrote_wording(sandbox: Sandbox) -> None:
    """Break (#570): a CRLF copy starting the same command reported as replacing another one, ``\\r`` in the line."""
    first = sandbox.run()
    assert first.exit_code == 0, first.output
    crlf = sandbox.autostart_entry.read_text().replace("\n", "\r\n")
    sandbox.autostart_entry.write_bytes(crlf.encode())
    sandbox.applications_entry.write_bytes(crlf.encode())

    result = sandbox.run("--force", FAKE_SETUP_DONE="1", FAKE_RUNNING="0")

    assert result.exit_code == 0, result.output
    assert "\r" not in result.stdout
    assert _line_starting(result.stdout, _LOGIN_ENTRY) == f"{_LOGIN_ENTRY}: wrote {sandbox.autostart_entry}"
    assert _line_starting(result.stdout, _REGISTRATION) == f"{_REGISTRATION}: wrote {sandbox.applications_entry}"


@pytest.mark.parametrize("folder", ["50%", 'say"hi"', "back\\slash"])
def test_the_replaced_line_names_paths_as_they_are_on_disk(tmp_path: Path, tools: Path, folder: str) -> None:
    """Break (#571): the Desktop Entry's escaped form (``50%%``) shown as the path, in the old or the new command."""
    box = Sandbox(tmp_path / folder, tools)
    box.autostart_entry.parent.mkdir(parents=True)
    box.autostart_entry.write_text("[Desktop Entry]\nExec=tersio\n")

    over_package = box.run("--force")
    assert over_package.exit_code == 0, over_package.output
    assert _line_starting(over_package.stdout, _LOGIN_ENTRY) == (
        f"{_LOGIN_ENTRY}: replaced the one that started tersio; it now starts {box.repo}/run.sh"
    )

    over_clone = box.run("--force", FAKE_SETUP_DONE="1", FAKE_RUNNING="0", **box.package_road())
    assert over_clone.exit_code == 0, over_clone.output
    assert _line_starting(over_clone.stdout, _LOGIN_ENTRY) == (
        f"{_LOGIN_ENTRY}: replaced the one that started {box.repo}/run.sh; it now starts tersio"
    )
