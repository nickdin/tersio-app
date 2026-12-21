"""A system Python upgrade under Tersio's environment (GitHub issue #330).

Arch replaces the system Python in place, so a ``.venv`` built with
``python3 -m venv`` can end up pointing at a Python of another version than the
one that installed its packages.  Tersio then dies at import, before it can
show a card or a tray icon, and ``./install.sh`` used to stop with a bare
"No such file or directory".  Nicklas decided the outcome on 2026-11-15: a
notice on screen at login, and an installer that rebuilds the environment.

*Stale* means the environment's interpreter does not run, or the major.minor it
runs differs from the ``version`` in ``.venv/pyvenv.cfg``.

Both scripts are driven in throwaway copies of the checkout.  **Nothing here
reaches a real notification service, a real environment or the real state
folder:** ``busctl`` and ``notify-send`` are left out of the borrowed ``PATH``
and a fake ``busctl`` stands in for the desktop.  **What this cannot show** is a
real login on a real desktop whose notification service starts late: that is the
hand-drive on the ticket.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from tests import installsandbox
from tests.installsandbox import REPO, Sandbox, snapshot

GOLDEN_NO_VENV = Path(__file__).parent / "goldens" / "330-no-venv.txt"

#: Left out of the borrowed system commands: the desktop's own ways of showing
#: a card, which a test must never reach.
DESKTOP_TOOLS = {"busctl", "notify-send", "gdbus", "dbus-send"}

#: A fake interpreter for ``.venv/bin/python``.  It answers the version question
#: from ``FAKE_RUNNING_VERSION`` (failing when ``FAKE_PROBE_EXIT`` is set) and
#: records ``-m tersio``, which is where Tersio would have started.
FAKE_PYTHON = r"""#!/usr/bin/env bash
set -u
if [ "${1-}" = "-c" ]; then
    echo "probe" >> "$FAKE_PYTHON_LOG"
    [ -z "${FAKE_PROBE_EXIT:-}" ] || exit "$FAKE_PROBE_EXIT"
    echo "$FAKE_RUNNING_VERSION"
    exit 0
fi
printf '%s\n' "$*" >> "$FAKE_PYTHON_LOG"
exit 0
"""

#: The desktop's notification service, as ``busctl`` reaches it.  Fails the first
#: ``FAKE_BUSCTL_FAIL_FIRST`` calls (a service that has not claimed its name
#: yet), or every call when that is ``always``.
FAKE_BUSCTL = r"""#!/usr/bin/env bash
set -u
printf '%s\n' "$*" >> "$FAKE_BUSCTL_LOG"
# The arguments again, one call a line, each argument ended by a unit separator,
# so a test can take them apart exactly as the shell passed them (issue #344).
for argument in "$@"; do printf '%s\x1f' "$argument" >> "$FAKE_BUSCTL_ARGS"; done
printf '\n' >> "$FAKE_BUSCTL_ARGS"
count="$(wc -l < "$FAKE_BUSCTL_LOG")"
# A service that is there and says no, or no bus at all (issue #341): the error
# text it prints is whatever FAKE_BUSCTL_ERROR says.
if [ -n "${FAKE_BUSCTL_ERROR:-}" ]; then echo "$FAKE_BUSCTL_ERROR" >&2; exit 1; fi
case "${FAKE_BUSCTL_FAIL_FIRST:-0}" in
    always) echo "Failed to call method: ServiceUnknown" >&2; exit 1 ;;
    *) [ "$count" -gt "${FAKE_BUSCTL_FAIL_FIRST:-0}" ] || { echo "Failed to call method: ServiceUnknown" >&2; exit 1; } ;;
esac
echo "u 1"
"""


class RunShResult:
    def __init__(self, completed: subprocess.CompletedProcess[str], sandbox: "RunSh", seconds: float) -> None:
        self.exit_code = completed.returncode
        self.stderr = completed.stderr
        self.seconds = seconds
        self.python_calls = _lines(sandbox.python_log)
        self.card_calls = _lines(sandbox.busctl_log)
        self.card_arguments = [
            line.split("\x1f")[:-1] for line in _lines(sandbox.busctl_args)
        ]

    @property
    def started_tersio(self) -> bool:
        return any(call.startswith("-m tersio") for call in self.python_calls)


def _lines(path: Path) -> list[str]:
    return path.read_text().splitlines() if path.exists() else []


class RunSh:
    """A throwaway checkout holding ``run.sh``, and the way to drive it."""

    def __init__(self, tmp_path: Path, tools: Path) -> None:
        self.root = tmp_path
        self.repo = tmp_path / "repo"
        self.tools = tools
        self.fake_bin = tmp_path / "fake-bin"
        self.python_log = tmp_path / "python.log"
        self.busctl_log = tmp_path / "busctl.log"
        self.busctl_args = tmp_path / "busctl-args.log"
        self.repo.mkdir()
        shutil.copy(REPO / "run.sh", self.repo / "run.sh")
        (self.repo / "run.sh").chmod(0o755)
        installsandbox.executable(self.fake_bin / "busctl", FAKE_BUSCTL)

    @property
    def python(self) -> Path:
        return self.repo / ".venv" / "bin" / "python"

    def build_environment(self, recorded: str = "3.14.2") -> None:
        """An environment whose ``pyvenv.cfg`` says it was built with *recorded*."""
        installsandbox.executable(self.python, FAKE_PYTHON)
        (self.repo / ".venv" / "pyvenv.cfg").write_text(
            f"home = /usr/bin\ninclude-system-site-packages = false\nversion = {recorded}\n"
        )

    def run(self, *args: str, **overrides: str) -> RunShResult:
        env = {
            "PATH": f"{self.fake_bin}{os.pathsep}{self.tools}",
            "HOME": str(self.root / "home"),
            "FAKE_PYTHON_LOG": str(self.python_log),
            "FAKE_BUSCTL_LOG": str(self.busctl_log),
            "FAKE_BUSCTL_ARGS": str(self.busctl_args),
            "FAKE_RUNNING_VERSION": "3.14",
            # Short, so a test of the wait does not sit for half a minute.
            "TERSIO_CARD_WAIT": "2",
        }
        env.update(overrides)
        started = time.monotonic()
        completed = subprocess.run(  # noqa: S603
            ["bash", str(self.repo / "run.sh"), *args],
            env=env, cwd=str(self.root), capture_output=True, text=True, check=False,
        )
        return RunShResult(completed, self, time.monotonic() - started)


@pytest.fixture(scope="module")
def tools(tmp_path_factory) -> Path:
    """The ordinary commands, without anything that reaches a desktop."""
    mirror = tmp_path_factory.mktemp("system-bin")
    for directory in installsandbox.SYSTEM_BIN_DIRS:
        source = Path(directory)
        if not source.is_dir():
            continue
        for entry in source.iterdir():
            if entry.name in DESKTOP_TOOLS:
                continue
            try:
                (mirror / entry.name).symlink_to(entry)
            except FileExistsError:
                pass
    return mirror


@pytest.fixture
def run_sh(tmp_path: Path, tools: Path) -> RunSh:
    return RunSh(tmp_path, tools)


def golden_text(result: RunShResult, repo: Path) -> str:
    """What a run printed and exited with, the sandbox's own path made constant."""
    return f"exit: {result.exit_code}\n{result.stderr.replace(str(repo), '<repo>')}"


# ---------------------------------------------------------------------------
# run.sh: a missing environment is still a missing environment
# ---------------------------------------------------------------------------


def test_no_environment_prints_todays_message_unchanged(run_sh: RunSh) -> None:
    """Guard: ``tests/goldens/330-no-venv.txt`` was saved from ``run.sh`` before
    the stale check existed, and the run after it must match it whole."""
    result = run_sh.run()

    assert golden_text(result, run_sh.repo) == GOLDEN_NO_VENV.read_text()


# ---------------------------------------------------------------------------
# run.sh: a stale environment is not started, and says so on screen
# ---------------------------------------------------------------------------


def test_a_python_of_another_version_is_not_started_and_says_so(run_sh: RunSh) -> None:
    """The shape measured on the server: the link is the unversioned
    ``python3``, which now runs the new Python without the old one's packages."""
    run_sh.build_environment(recorded="3.14.2")

    result = run_sh.run(FAKE_RUNNING_VERSION="3.15")

    assert result.exit_code != 0
    assert not result.started_tersio
    assert "3.14" in result.stderr and "3.15" in result.stderr
    assert "./install.sh" in result.stderr
    assert len(result.stderr.splitlines()) == 1, "one line, not a lecture"


def test_the_stale_environment_raises_a_card_that_stays(run_sh: RunSh) -> None:
    run_sh.build_environment(recorded="3.14.2")

    result = run_sh.run(FAKE_RUNNING_VERSION="3.15")

    assert len(result.card_calls) == 1
    call = result.card_calls[0]
    assert "org.freedesktop.Notifications" in call and "Notify" in call
    # The last argument of Notify is the expiry in milliseconds; 0 never expires.
    assert call.rstrip().endswith(" 0"), call
    assert "3.14" in call and "3.15" in call and "./install.sh" in call, "the card says what the line says"


def test_the_card_is_a_well_formed_notify_call_that_stays(run_sh: RunSh) -> None:
    """Issue #344: the fake used to accept any arguments, so the call's shape was
    an argument and not a measurement.  This one takes the call apart against its
    signature: eight values for ``susssasa{sv}i``, no actions, two hints (the
    urgency, issue #330's hand-drive, and the ``desktop-entry`` that issue #687
    added), Tersio's own icon name, and an expiry of 0."""
    run_sh.build_environment(recorded="3.14.2")

    result = run_sh.run(FAKE_RUNNING_VERSION="3.15")

    assert len(result.card_arguments) == 1
    arguments = result.card_arguments[0]
    call = arguments.index("Notify")
    assert arguments[call - 3:call] == [
        "org.freedesktop.Notifications", "/org/freedesktop/Notifications", "org.freedesktop.Notifications",
    ], "destination, path and interface"
    signature, values = arguments[call + 1], arguments[call + 2:]
    assert signature == "susssasa{sv}i"
    # s u s s s | as: its own count, then that many strings | a{sv}: its own count | i
    app, replaces, icon, summary, body, *rest = values
    assert (app, replaces, icon) == ("Tersio", "0", "io.github.nickdin.Tersio")
    assert "did not start" in summary and "Tersio" in summary
    assert "./install.sh" in body
    actions_count, *rest = rest
    assert actions_count == "0" and not int(actions_count)
    hints_count, *rest = rest
    assert hints_count == "2"
    assert rest == [
        "urgency", "y", "2", "desktop-entry", "s", "io.github.nickdin.Tersio", "0",
    ], "Critical urgency, the desktop-entry hint, then the expiry, 0"


def test_the_card_is_raised_at_critical_urgency(run_sh: RunSh) -> None:
    """Issue #330's hand-drive on the laptop, 2026-11-16: Omarchy's shell floors a
    Normal card's expiry to eight seconds whatever the card asks for, and the card
    was gone after 8.2 s.  Only a Critical card stays there, which is why
    ``tersio/notify.py``'s ``Notifier.stay`` sends ``CRITICAL_URGENCY`` (issue
    #100).  The hints dictionary's first entry is that one: the key ``urgency``,
    a byte, value 2 (issue #687 added a second, ``desktop-entry``, after it)."""
    run_sh.build_environment(recorded="3.14.2")

    result = run_sh.run(FAKE_RUNNING_VERSION="3.15")

    assert len(result.card_arguments) == 1
    arguments = result.card_arguments[0]
    values = arguments[arguments.index("Notify") + 2:]
    actions_count, hints_count, key, variant_type, value, *_, expiry = values[5:]
    assert actions_count == "0"
    assert (hints_count, key, variant_type, value) == ("2", "urgency", "y", "2")
    assert expiry == "0"


def test_a_dangling_link_is_stale_not_a_missing_environment(run_sh: RunSh) -> None:
    run_sh.build_environment()
    run_sh.python.unlink()
    run_sh.python.symlink_to("/usr/bin/python3.99")

    result = run_sh.run()

    assert result.exit_code != 0
    assert "no virtual environment" not in result.stderr
    assert "./install.sh" in result.stderr
    assert "3.14" in result.stderr, "the version it was built with"
    assert "gone" in result.stderr
    assert len(result.card_calls) == 1
    assert not result.started_tersio


def test_an_interpreter_that_does_not_run_is_stale(run_sh: RunSh) -> None:
    run_sh.build_environment()

    result = run_sh.run(FAKE_PROBE_EXIT="127")

    assert result.exit_code != 0
    assert not result.started_tersio
    assert "does not run" in result.stderr
    assert "./install.sh" in result.stderr
    assert len(result.card_calls) == 1


def test_a_service_that_claims_its_name_late_still_gets_the_card(run_sh: RunSh) -> None:
    """At an Omarchy login Tersio starts before the notification service has
    claimed its bus name (issue #212)."""
    run_sh.build_environment()

    result = run_sh.run(FAKE_RUNNING_VERSION="3.15", FAKE_BUSCTL_FAIL_FIRST="2")

    assert len(result.card_calls) == 3, "two refusals, then the card"
    assert result.exit_code != 0


def test_no_notification_service_gives_up_after_a_bounded_wait(run_sh: RunSh) -> None:
    run_sh.build_environment()

    result = run_sh.run(
        FAKE_RUNNING_VERSION="3.15", FAKE_BUSCTL_FAIL_FIRST="always", TERSIO_CARD_WAIT="1",
    )

    assert result.exit_code != 0
    assert not result.started_tersio
    assert "./install.sh" in result.stderr
    assert "3.14" in result.stderr and "3.15" in result.stderr
    assert len(result.card_calls) > 1, "it waited and asked again"
    assert result.seconds < 10, "the wait is bounded"
    assert "no card" in result.stderr.lower() or "not shown" in result.stderr.lower()


@pytest.mark.parametrize(
    "error",
    [
        "Failed to connect to bus: No such file or directory",
        "Call failed: Access denied: the notification service does not take calls from this user",
        "Call failed: The service refused the call.",
    ],
)
def test_a_refusal_that_is_not_a_missing_owner_does_not_wait(run_sh: RunSh, error: str) -> None:
    """Issue #341, and ``CLAUDE.md`` § Traps: only a no-owner refusal waits.  A
    service that is there and says no, or a session with no user bus at all (an
    SSH shell), is a refusal, and waiting for it is thirty seconds for nothing."""
    run_sh.build_environment()

    result = run_sh.run(FAKE_RUNNING_VERSION="3.15", FAKE_BUSCTL_ERROR=error, TERSIO_CARD_WAIT="6")

    assert result.exit_code != 0
    assert not result.started_tersio
    assert len(result.card_calls) == 1, "asked once and gave up"
    assert result.seconds < 3, "no wait"
    assert "./install.sh" in result.stderr, "the line still says what to do"
    assert "no card was shown" in result.stderr.lower()
    assert error.split(": ", 1)[-1][:20] in result.stderr, "and what the refusal said"


@pytest.mark.parametrize(
    "error",
    [
        "Call failed: The name org.freedesktop.Notifications was not provided by any .service files",
        "Call failed: Could not get owner of name 'org.freedesktop.Notifications': no such name",
    ],
)
def test_the_messages_busctl_prints_for_no_owner_still_wait(run_sh: RunSh, error: str) -> None:
    """The two wordings real ``busctl`` uses for ``ServiceUnknown`` and
    ``NameHasNoOwner``; it does not print the error's own name."""
    run_sh.build_environment()

    result = run_sh.run(
        FAKE_RUNNING_VERSION="3.15", FAKE_BUSCTL_ERROR=error, TERSIO_CARD_WAIT="1",
    )

    assert len(result.card_calls) > 1, "it waited and asked again"
    assert "no card was shown" in result.stderr.lower()


def test_the_wait_defaults_to_about_thirty_seconds() -> None:
    """Read off the script: the bound the ticket names is the default, and a
    healthy start never reaches it."""
    text = (REPO / "run.sh").read_text()

    assert "TERSIO_CARD_WAIT:-30" in text


def test_a_healthy_environment_starts_with_no_card_and_no_wait(run_sh: RunSh) -> None:
    run_sh.build_environment(recorded="3.14.2")

    result = run_sh.run(FAKE_RUNNING_VERSION="3.14", TERSIO_CARD_WAIT="30")

    assert result.exit_code == 0
    assert result.started_tersio
    assert result.card_calls == []
    assert result.seconds < 5


def test_only_major_and_minor_are_compared(run_sh: RunSh) -> None:
    """A patch release is not an upgrade the packages notice."""
    run_sh.build_environment(recorded="3.14.2")

    result = run_sh.run(FAKE_RUNNING_VERSION="3.14")

    assert result.started_tersio


def test_an_interpreter_that_does_not_run_is_stale_without_a_pyvenv_cfg(run_sh: RunSh) -> None:
    """Issue #342: nothing recorded is nothing to compare against, but an
    interpreter that does not run is stale all the same, as ``install.sh`` holds."""
    run_sh.build_environment()
    (run_sh.repo / ".venv" / "pyvenv.cfg").unlink()

    result = run_sh.run(FAKE_PROBE_EXIT="127")

    assert result.exit_code != 0
    assert not result.started_tersio
    assert "(unknown version)" in result.stderr
    assert "does not run" in result.stderr
    assert "./install.sh" in result.stderr
    assert len(result.card_calls) == 1


def test_a_checkout_without_a_pyvenv_cfg_is_started_as_before(run_sh: RunSh) -> None:
    """Guard: the environment's record is what the version is compared against; a
    folder with none is started whatever version it runs."""
    run_sh.build_environment()
    (run_sh.repo / ".venv" / "pyvenv.cfg").unlink()

    result = run_sh.run(FAKE_RUNNING_VERSION="3.99")

    assert result.started_tersio
    assert result.card_calls == []


# ---------------------------------------------------------------------------
# install.sh: a stale environment is moved aside and rebuilt
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def install_tools(tmp_path_factory) -> Path:
    return installsandbox.system_tools(tmp_path_factory.mktemp("install-system-bin"))


@pytest.fixture
def sandbox(tmp_path: Path, install_tools: Path) -> Sandbox:
    return Sandbox(tmp_path, install_tools)


#: What a run says when the machine's Python has moved on to 3.15.
UPGRADED = {"FAKE_SYSTEM_VERSION": "3.15", "FAKE_VENV_VERSION": "3.15"}
SETTLED = {"FAKE_SETUP_DONE": "1", "FAKE_RUNNING": "0"}


def installed_under_3_14(sandbox: Sandbox) -> None:
    result = sandbox.run(**SETTLED)
    assert result.exit_code == 0, result.output


def test_a_stale_environment_is_moved_aside_and_rebuilt(sandbox: Sandbox) -> None:
    installed_under_3_14(sandbox)
    old_stamp = (sandbox.venv / ".tersio-requirements").read_text()

    result = sandbox.run(**UPGRADED, **SETTLED)

    aside = sandbox.repo / ".venv.python3.14"
    assert result.exit_code == 0, result.output
    assert aside.is_dir(), "the old environment was not kept"
    assert (aside / ".tersio-requirements").read_text() == old_stamp, "the old folder is untouched"
    assert (sandbox.venv / "bin" / "python").is_file(), "no new environment"
    assert f"venv {sandbox.venv}" in result.calls, "the new one was built with python3 -m venv"
    assert f"pip install -r {sandbox.repo / 'requirements.txt'}" in result.calls, "stamp taken as found"
    assert sandbox.link.is_symlink(), "gi was not linked into the new environment"
    assert "3.14" in result.stdout and "3.15" in result.stdout, "both versions are named"
    assert ".venv.python3.14" in result.stdout
    assert "can be deleted" in result.stdout


def test_the_old_folder_is_named_with_its_size(sandbox: Sandbox) -> None:
    installed_under_3_14(sandbox)
    (sandbox.venv / "ballast").write_bytes(b"x" * 30_000_000)

    result = sandbox.run(**UPGRADED, **SETTLED)

    final = [line for line in result.stdout.splitlines() if "can be deleted" in line]
    assert len(final) == 1, result.stdout
    assert ".venv.python3.14" in final[0]
    assert re.search(r"\b(29|30)M\b", final[0]), final[0]


def test_a_dangling_link_is_rebuilt_too(sandbox: Sandbox) -> None:
    installed_under_3_14(sandbox)
    python = sandbox.venv / "bin" / "python"
    python.unlink()
    python.symlink_to("/usr/bin/python3.99")

    result = sandbox.run(**UPGRADED, **SETTLED)

    assert result.exit_code == 0, result.output
    assert (sandbox.repo / ".venv.python3.14").is_dir()
    assert (sandbox.venv / "bin" / "python").is_file()
    assert not (sandbox.venv / "bin" / "python").is_symlink()
    assert "gone" in result.stdout or "does not run" in result.stdout
    assert sandbox.link.is_symlink()


def test_an_existing_moved_aside_name_stops_it_and_changes_nothing(sandbox: Sandbox) -> None:
    installed_under_3_14(sandbox)
    taken = sandbox.repo / ".venv.python3.14"
    taken.mkdir()
    (taken / "precious").write_text("an earlier environment")
    before = sandbox.snapshot()

    result = sandbox.run(**UPGRADED, **SETTLED)

    assert result.exit_code != 0
    assert ".venv.python3.14" in result.output
    assert sandbox.snapshot() == before, "something was written"
    assert not [c for c in result.calls if c.startswith(("pip", "venv"))]


def test_a_repaired_environment_is_found_on_the_next_run(sandbox: Sandbox) -> None:
    installed_under_3_14(sandbox)
    sandbox.run(**UPGRADED, **SETTLED)
    before = sandbox.snapshot()

    result = sandbox.run(**UPGRADED, **SETTLED)

    assert result.exit_code == 0, result.output
    assert "Environment: found" in result.stdout
    assert "Requirements: found installed." in result.stdout
    assert "Everything was already in place" in result.stdout
    assert sandbox.snapshot() == before


def test_a_stamp_written_under_another_python_does_not_count(sandbox: Sandbox) -> None:
    """An environment upgraded in place has a current ``pyvenv.cfg`` and old
    packages; the stamp is what knows the packages came from another Python."""
    installed_under_3_14(sandbox)
    (sandbox.venv / "pyvenv.cfg").write_text("home = /usr/bin\nversion = 3.15.1\n")

    result = sandbox.run(**UPGRADED, **SETTLED)

    assert result.exit_code == 0, result.output
    assert "Requirements: installed" in result.stdout
    assert f"pip install -r {sandbox.repo / 'requirements.txt'}" in result.calls
    assert not (sandbox.repo / ".venv.python3.14").exists(), "this environment was not stale"


def test_an_environment_built_on_purpose_with_another_python_is_still_refused_a_link(
    sandbox: Sandbox,
) -> None:
    """Guard: the version comparison against the system's ``python3`` stays for
    someone who built the environment with another Python deliberately."""
    sandbox.venv.mkdir()
    installsandbox.executable(sandbox.venv / "bin" / "python", installsandbox.FAKE_VENV_PYTHON)
    installsandbox.executable(sandbox.venv / "bin" / "pip", installsandbox.FAKE_PIP)
    (sandbox.venv / "pyvenv.cfg").write_text("home = /usr/bin\nversion = 3.13.4\n")
    (sandbox.venv / "lib" / "site-packages").mkdir(parents=True)

    result = sandbox.run(FAKE_VENV_VERSION="3.13", **SETTLED)

    assert result.exit_code == 3
    assert not sandbox.link.exists()
    assert not (sandbox.repo / ".venv.python3.13").exists()


# ---------------------------------------------------------------------------
# The one sentence in the docs
# ---------------------------------------------------------------------------


def test_the_requirements_page_says_what_a_python_upgrade_does() -> None:
    text = (REPO / "docs" / "requirements.md").read_text()

    assert "system Python upgrade" in text
    assert "./install.sh" in text.split("system Python upgrade", 1)[1].split("\n", 1)[0]


# ---------------------------------------------------------------------------
# .gitignore: the moved-aside environment is not an untracked folder
# ---------------------------------------------------------------------------


def test_a_moved_aside_environment_is_git_ignored(tmp_path: Path) -> None:
    """Issue #340: ``install.sh`` keeps the old environment as
    ``.venv.python<X.Y>`` for the user to delete, and on the laptop, where the
    repo folder is production, several hundred MB of untracked files would sit in
    ``git status`` for a broad ``git add`` to sweep up."""
    shutil.copy(REPO / ".gitignore", tmp_path / ".gitignore")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    aside = tmp_path / ".venv.python3.14" / "lib"
    aside.mkdir(parents=True)
    (aside / "x").write_text("a package")

    ignored = subprocess.run(
        ["git", "-C", str(tmp_path), "check-ignore", "-q", ".venv.python3.14/lib/x"], check=False,
    )
    status = subprocess.run(
        ["git", "-C", str(tmp_path), "status", "--porcelain", "-uall"],
        capture_output=True, text=True, check=True,
    ).stdout

    assert ignored.returncode == 0, "check-ignore says it is not ignored"
    assert ".venv.python" not in status
