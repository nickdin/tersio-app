"""The entry that starts Tersio at login, and how ``install.sh`` renders it.

GitHub issue #39; the installing moved from ``install-autostart.sh`` into
``install.sh`` with issue #141.  Two things are checked here and they are not
the same kind of thing.

**The entry's name is load-bearing and it is checked arithmetically.**  A
desktop entry in ``~/.config/autostart`` is turned into a systemd user unit by
``systemd-xdg-autostart-generator``, and the desktop reads a program's identity
back out of that unit name (``tersio/identity.py``).  So the entry's *file
name* decides which component the desktop files Tersio's three global shortcuts
under, and getting it wrong is GitHub issue #5 all over again: the shortcuts
register successfully under a new name, the old component keeps the keys, and
every hotkey is silently dead.  The tests below take the shipped file name,
derive the unit name the generator would build from it, and hand that to
:func:`tersio.identity.app_id_of_unit` — so the claim is computed rather than
asserted by hand.

**The script is driven through its ``--print`` mode only.**  ``--print`` renders
the finished entry and writes nothing, so no fake toolchain is needed and
nothing here can reach the real ``~/.config/autostart``.  Everything that
*installs* the entry — where it lands, that it is not overwritten, the reload —
is in ``tests/test_install.py``, which runs the whole script against a fake
toolchain.  The one identity check that needs the whole script, the installed
file's own name, lives there too.

**What these tests cannot show**, and what is therefore a hand-drive on the
issue: whether the desktop session actually runs the entry at login, and what
``~/.config/kglobalshortcutsrc`` holds afterwards.
"""

from __future__ import annotations

import configparser
import shutil
import subprocess
from pathlib import Path

import pytest

from tersio.identity import APP_ID, KEEP, app_id_of_unit, decide

REPO = Path(__file__).resolve().parent.parent
ENTRY = REPO / "autostart" / f"{APP_ID}.desktop"
INSTALLER = REPO / "install.sh"

#: What ``systemd-xdg-autostart-generator`` calls the unit it builds from a
#: desktop entry.  Measured on this machine 2026-08-26: ``/etc/xdg/autostart/
#: org.kde.discover.notifier.desktop`` became
#: ``app-org.kde.discover.notifier@autostart.service`` in
#: ``/run/user/1000/systemd/generator.late/``.  A dot needs no escaping, which
#: is why a reverse-DNS name comes through unchanged.
def generated_unit(entry: Path) -> str:
    """The systemd unit name the generator derives from *entry*."""
    return f"app-{entry.stem}@autostart.service"


def entry_text() -> str:
    return ENTRY.read_text(encoding="utf-8")


def parsed(text: str) -> configparser.SectionProxy:
    """The ``[Desktop Entry]`` section of a desktop file."""
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str  # desktop-file keys are case-sensitive
    parser.read_string(text)
    return parser["Desktop Entry"]


# ---------------------------------------------------------------------------
# The name, which is the whole reason this file exists
# ---------------------------------------------------------------------------


def test_the_entry_is_named_after_tersios_own_identity() -> None:
    """Not a name that resembles it, and not a second one.

    ``tersio/identity.py`` states it as a rule: a second identity re-runs
    GitHub issue #5's whole problem, because the old component keeps the keys
    and the portal reports a success it did not deliver.
    """
    assert ENTRY.is_file(), f"no autostart entry is shipped at {ENTRY}"
    assert ENTRY.name == f"{APP_ID}.desktop"


def test_the_unit_the_generator_derives_carries_tersios_app_id() -> None:
    """The arithmetic, done rather than assumed.

    File name -> unit name -> app id, through the same expression the installed
    ``xdg-desktop-portal`` uses.  If the name in the repository ever drifts,
    this goes red before anybody logs in.
    """
    assert app_id_of_unit(generated_unit(ENTRY)) == APP_ID


def test_a_tersio_started_from_that_unit_keeps_the_identity_it_already_has(
) -> None:
    """And therefore starts no scoped child, so it is **one** process.

    :func:`tersio.identity.ensure_own_identity` re-launches Tersio into a
    systemd scope of its own only when the identity it already has is wrong.
    Started from this entry the identity is already right, so the re-launch
    never happens — which is what makes the autostart unit's main PID the whole
    of Tersio rather than the parent half of it (GitHub issue #58).
    """
    app_id = app_id_of_unit(generated_unit(ENTRY))

    assert decide(app_id, already_relaunched=False, systemd_run="/usr/bin/systemd-run") == KEEP


# ---------------------------------------------------------------------------
# What the entry says
# ---------------------------------------------------------------------------


def test_the_shipped_entry_carries_a_placeholder_rather_than_a_path() -> None:
    """``Exec`` has to be absolute, and the repository has no absolute path.

    Where Tersio is checked out is not known until it is checked out, so the
    committed file cannot name it.  The installer fills the placeholder in, and
    :func:`test_the_printed_entry_names_this_repositorys_own_run_sh` is what
    checks that it lands on ``run.sh``.
    """
    assert parsed(entry_text())["Exec"] == "@RUN_SH@"


def test_the_entry_has_the_keys_a_desktop_entry_needs() -> None:
    """Enough for the generator and for KDE's own Autostart page to read it."""
    entry = parsed(entry_text())

    assert entry["Type"] == "Application"
    assert entry["Name"] == "Tersio"
    assert entry["Terminal"] == "false"


def test_the_entry_says_which_process_the_desktop_tracks() -> None:
    """A reader has to be able to answer that without reading two other files.

    Since GitHub issue #58 a Tersio started from a terminal is two processes,
    and killing the parent does not kill the child.  Started from here it is
    one — but nobody can be expected to derive that, so the file says it.
    """
    text = entry_text().lower()

    assert "one process" in text
    assert "#58" in entry_text() or "58" in text


# ---------------------------------------------------------------------------
# The installer
# ---------------------------------------------------------------------------


@pytest.fixture()
def sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    """Run the installer with a ``HOME`` that is not Nicklas's.

    Both variables, because the script reads ``XDG_CONFIG_HOME`` and falls back
    to ``HOME`` — leaving either one pointed at the real account would write a
    real autostart entry from a test run.
    """
    home = tmp_path / "home"
    home.mkdir()
    # A fake ``systemctl`` first on PATH, so installing never reloads the
    # real user manager of whoever runs the tests.  It records its arguments
    # and exits with ``FAKE_SYSTEMCTL_EXIT``.
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    calls = tmp_path / "systemctl.log"
    systemctl = fake_bin / "systemctl"
    systemctl.write_text(
        '#!/bin/sh\necho "$*" >> "$FAKE_SYSTEMCTL_LOG"\nexit "${FAKE_SYSTEMCTL_EXIT:-0}"\n',
        encoding="utf-8",
    )
    systemctl.chmod(0o755)

    def run(*args: str, systemctl_exit: int = 0) -> subprocess.CompletedProcess:
        return subprocess.run(  # noqa: S603
            [str(INSTALLER), *args],
            capture_output=True,
            text=True,
            check=False,
            env={
                "HOME": str(home),
                "XDG_CONFIG_HOME": str(home / ".config"),
                "PATH": f"{fake_bin}:/usr/bin:/bin",
                "FAKE_SYSTEMCTL_LOG": str(calls),
                "FAKE_SYSTEMCTL_EXIT": str(systemctl_exit),
            },
        )

    run.autostart = home / ".config" / "autostart"  # type: ignore[attr-defined]
    run.installed = run.autostart / ENTRY.name  # type: ignore[attr-defined]
    run.systemctl_calls = lambda: (  # type: ignore[attr-defined]
        calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []
    )
    return run


def test_printing_the_entry_writes_nothing_anywhere(sandbox) -> None:  # noqa: ANN001
    """The mode that answers "what would you install?" and installs nothing.

    It is what makes the finished entry readable — with its ``Exec`` line
    filled in — without anybody having to install it to find out.
    """
    result = sandbox("--print")

    assert result.returncode == 0
    assert "[Desktop Entry]" in result.stdout
    assert not sandbox.autostart.exists()


def test_the_printed_entry_names_this_repositorys_own_run_sh(sandbox) -> None:  # noqa: ANN001
    """``run.sh`` and never ``python -m tersio`` — and quoted.

    The wrapper is what puts the cleanup API key in the environment, and it is
    also what says so on screen when it cannot (``CLAUDE.md`` § The API key).
    Starting the module directly would turn cleaned mode off with nothing said.

    The quotes are load-bearing, not decoration: the Desktop Entry spec
    word-splits ``Exec``, so an unquoted path with a space in it names a
    program that does not exist — and nothing starts at login, with no
    terminal to say why.  This assertion was rewritten from the unquoted form
    when the wave review found that (2026-08-27, finding 4).
    """
    result = sandbox("--print")

    assert parsed(result.stdout)["Exec"] == f'"{REPO / "run.sh"}"'


def test_a_repo_path_with_a_space_or_percent_survives_into_exec(
    sandbox, tmp_path: Path  # noqa: ANN001
) -> None:
    """The two characters the Desktop Entry spec mangles, driven for real.

    A copy of the installer and the entry is run from ``My Repo 100%``:
    the space would split ``Exec`` into program-plus-argument, and the ``%``
    would be read as a field code.  The spec's own answers are quoting and
    doubling, and this drives the installed result, not the substitution.
    """
    hostile = tmp_path / "My Repo 100%"
    (hostile / "autostart").mkdir(parents=True)
    shutil.copy(INSTALLER, hostile / INSTALLER.name)
    shutil.copy(ENTRY, hostile / "autostart" / ENTRY.name)
    run_sh = hostile / "run.sh"
    run_sh.write_text("#!/bin/sh\n")
    run_sh.chmod(0o755)

    home = tmp_path / "hostile-home"
    home.mkdir()
    result = subprocess.run(  # noqa: S603
        [str(hostile / INSTALLER.name), "--print"],
        capture_output=True,
        text=True,
        check=False,
        env={
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "PATH": "/usr/bin:/bin",
        },
    )

    assert result.returncode == 0, result.stderr
    exec_value = parsed(result.stdout)["Exec"]
    assert exec_value == f'"{hostile}/run.sh"'.replace("%", "%%"), (
        "the path was not quoted and %-escaped, so a login start would "
        "word-split it and read % as a field code"
    )


# The tests that *install* the entry — its name on disk, not overwriting an
# entry somebody edited, ``--force``, the login-units reload (issue #100) and the
# copy where portals look the program up (issue #97) — moved into
# ``tests/test_install.py`` with issue #141, because installing is now one step
# of ``install.sh`` and runs against its fake toolchain.


def test_printing_reloads_nothing(sandbox) -> None:  # noqa: ANN001
    sandbox("--print")

    assert sandbox.systemctl_calls() == []


def test_the_finished_entry_is_a_desktop_file_the_desktop_accepts(sandbox) -> None:  # noqa: ANN001
    """Checked by the desktop's own validator rather than by this file's taste.

    ``desktop-file-validate`` ships in ``desktop-file-utils``, which is not a
    dependency of anything here — so a machine without it skips this rather
    than failing.  It passed on this machine on 2026-08-27.
    """
    validator = shutil.which("desktop-file-validate")
    if validator is None:
        pytest.skip("desktop-file-validate is not installed on this machine")

    written = sandbox.autostart.parent / "checked.desktop"
    written.parent.mkdir(parents=True, exist_ok=True)
    written.write_text(sandbox("--print").stdout, encoding="utf-8")

    checked = subprocess.run(  # noqa: S603
        [validator, str(written)], capture_output=True, text=True, check=False
    )

    assert checked.returncode == 0, checked.stdout + checked.stderr
