"""What ``run.sh`` still does, now that it no longer fetches a key.

``run.sh`` is the only part of Tersio written in shell, and it is the part that
decides whether Tersio starts at all.  Nothing else in ``tests/`` reaches it.

**It shrank on 2026-08-27** (GitHub issue #95).  It used to fetch the cleanup
API key from Proton Pass and hand it to one process as an environment variable,
with four separate branches for the four ways that could fail — no ``pass-cli``
on ``PATH``, no env file, no session, and a ``pass://`` reference that no longer
resolved.  All four have stopped having a subject: the key lives in the desktop
secret store and Tersio reads it there when a cleaned dictation needs one.  So
the tests for those four branches went with them, and what is pinned here is
what is left, plus the two facts that must not quietly stop being true.

**Nothing here starts Tersio.**  Each test builds a throwaway copy of the
repository in a temporary directory: ``run.sh`` itself and a fake
``.venv/bin/python`` that records its arguments and exits.  ``-m tersio`` in
that record means "this is where Tersio would have started".

**What these tests cannot show.**  That the desktop's autostart entry still
reaches this file, and that Tersio's shortcuts still file under
``io.github.nickdin.Tersio`` afterwards.  Both are hand-drives.
``tests/test_autostart.py`` does the file-name arithmetic in between.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest


REPO = Path(__file__).resolve().parent.parent

# The system directories the sandbox borrows its ordinary commands from.
SYSTEM_BIN_DIRS = ("/usr/bin", "/bin")

# A fake interpreter standing in for `.venv/bin/python`.  It records the
# arguments it was given and exits 0, so nothing is actually started.  The stale
# check's version question (`-c`) is answered and recorded as `probe`; it comes
# before the `cd`, so its working directory is not recorded.
#
# Each start is also written to a second log, one argument per line after a line
# holding the argument count: the first log joins the arguments with spaces, so
# one argument with spaces in it and several words look the same there.
FAKE_PYTHON = """#!/usr/bin/env bash
set -u
if [ "${1-}" = "-c" ]; then
    echo probe >> "$FAKE_PYTHON_LOG"
    echo 3.14
    exit 0
fi
printf '%s\\n' "$*" >> "$FAKE_PYTHON_LOG"
printf '%s\\n' "$#" "$@" >> "$FAKE_ARGS_LOG"
printf '%s\\n' "$PWD" >> "$FAKE_CWD_LOG"
exit 0
"""


class Run:
    """One drive of ``run.sh``, with everything it touched written down."""

    def __init__(
        self,
        completed: subprocess.CompletedProcess[str],
        python_calls: list[str],
        working_directories: list[str],
        python_arguments: list[list[str]],
    ) -> None:
        self.exit_code = completed.returncode
        self.stderr = completed.stderr
        self.python_calls = python_calls
        self.working_directories = working_directories
        # Each start's arguments, one list element per argument, so an argument
        # with spaces in it stays one element (``python_calls`` joins them).
        self.python_arguments = python_arguments

    @property
    def started_tersio(self) -> bool:
        return any(call.startswith("-m tersio") for call in self.python_calls)


def _read_argument_log(path: Path) -> list[list[str]]:
    """Read the fake interpreter's second log: a count line, then that many lines."""
    if not path.exists():
        return []
    lines = path.read_text().splitlines()
    calls: list[list[str]] = []
    position = 0
    while position < len(lines):
        count = int(lines[position])
        calls.append(lines[position + 1 : position + 1 + count])
        position += 1 + count
    return calls


def _executable(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    path.chmod(0o755)


@pytest.fixture(scope="module")
def system_tools(tmp_path_factory) -> Path:
    """A copy of the system commands the script and bash itself need.

    ``run.sh`` needs ordinary tools — ``dirname``, ``cat`` — and Python looks
    up ``bash`` itself against the very ``PATH`` these tests hand it, so the
    sandbox cannot simply have no system directories on it.

    Built once for the whole file — it is a couple of thousand symlinks.
    """
    mirror = tmp_path_factory.mktemp("system-bin")
    for directory in SYSTEM_BIN_DIRS:
        source = Path(directory)
        if not source.is_dir():
            continue
        for entry in source.iterdir():
            try:
                (mirror / entry.name).symlink_to(entry)
            except FileExistsError:
                # On Debian /bin is a symlink to /usr/bin, so the second pass
                # sees every name again.
                pass
    return mirror


@pytest.fixture
def drive(tmp_path: Path, system_tools: Path):
    """Return a callable that drives a throwaway copy of ``run.sh``."""
    sandbox = tmp_path / "repo"
    sandbox.mkdir()

    shutil.copy(REPO / "run.sh", sandbox / "run.sh")
    (sandbox / "run.sh").chmod(0o755)
    _executable(sandbox / ".venv" / "bin" / "python", FAKE_PYTHON)

    python_log = tmp_path / "python.log"
    cwd_log = tmp_path / "cwd.log"
    args_log = tmp_path / "args.log"

    def run(*args: str, with_venv: bool = True) -> Run:
        if not with_venv:
            shutil.rmtree(sandbox / ".venv")

        env = {
            "PATH": str(system_tools),
            "HOME": str(tmp_path / "home"),
            "FAKE_PYTHON_LOG": str(python_log),
            "FAKE_CWD_LOG": str(cwd_log),
            "FAKE_ARGS_LOG": str(args_log),
        }
        completed = subprocess.run(
            ["bash", str(sandbox / "run.sh"), *args],
            env=env, cwd=str(tmp_path), capture_output=True, text=True,
        )
        return Run(
            completed,
            python_log.read_text().splitlines() if python_log.exists() else [],
            cwd_log.read_text().splitlines() if cwd_log.exists() else [],
            _read_argument_log(args_log),
        )

    run.sandbox = sandbox
    return run


# ---------------------------------------------------------------------------
# The ordinary start
# ---------------------------------------------------------------------------

def test_it_starts_tersio(drive) -> None:
    result = drive()

    assert result.exit_code == 0
    assert result.python_calls == ["probe", "-m tersio"]


def test_the_arguments_reach_tersio_unchanged(drive) -> None:
    """``um so i was`` arrives as one argument, not as four words.

    The break this turns red: ``run.sh`` passing the arguments on unquoted
    (``$*`` or ``$@`` without quotes), which splits an argument with a space in
    it into words. ``python_calls`` joins the arguments with spaces, so it reads
    the same either way; ``python_arguments`` keeps them apart.
    """
    result = drive("clean", "--language", "en", "um so i was")

    assert result.exit_code == 0
    assert result.python_arguments[-1] == [
        "-m", "tersio", "clean", "--language", "en", "um so i was",
    ]


def test_the_new_subcommand_reaches_tersio_too(drive) -> None:
    """``setup`` is how the key gets stored, and this file is how it is typed."""
    result = drive("setup")

    assert result.exit_code == 0
    assert result.python_calls[-1] == "-m tersio setup"


def test_it_runs_from_the_repository(drive) -> None:
    """The package is not installed into the venv, so ``python -m tersio`` only
    resolves from here — and it is driven from somewhere else on purpose."""
    result = drive()

    assert result.working_directories == [str(drive.sandbox)]


# ---------------------------------------------------------------------------
# A missing environment is a fatal start (a stale one is the other, and is
# tested in tests/test_stale_environment.py)
# ---------------------------------------------------------------------------

def test_no_virtual_environment_is_the_one_fatal_start(drive) -> None:
    result = drive(with_venv=False)

    assert result.exit_code == 1
    assert not result.started_tersio
    assert "no virtual environment" in result.stderr


# ---------------------------------------------------------------------------
# What must not come back — GitHub issue #95
# ---------------------------------------------------------------------------

def test_the_script_names_neither_pass_cli_nor_the_env_file() -> None:
    """An acceptance criterion of issue #95, read straight off the file.

    ``pass-cli`` left Tersio's code entirely, and ``~/.config/tersio/secrets.env``
    stopped being read.  A helpful re-addition here would put the morning
    restart back without anybody deciding to.
    """
    text = (REPO / "run.sh").read_text()

    assert "pass-cli" not in text
    assert "secrets.env" not in text


def test_the_script_still_exists_under_its_own_name() -> None:
    """It is small now, and it must not be tidied away.

    ``~/.config/autostart/io.github.nickdin.Tersio.desktop`` names it on its
    ``Exec`` line, and that entry's *file name* decides which desktop component
    Tersio's global shortcuts are filed under (``tersio/identity.py``, issue
    #5).  ``tests/test_autostart.py`` guards the arithmetic; this guards the
    file the arithmetic points at.
    """
    script = REPO / "run.sh"

    assert script.is_file()
    assert script.stat().st_mode & 0o111, "run.sh must stay executable"
