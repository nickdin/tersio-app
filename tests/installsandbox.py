"""A throwaway checkout and a fake toolchain to run ``install.sh`` against.

Shared by ``tests/test_install.py`` and ``tests/test_autostart.py`` (GitHub
issue #141).  **Nothing here installs anything or reaches a desktop.**  A run
copies ``install.sh``, ``run.sh``, the autostart entry and a ``requirements.txt``
into a temporary folder and puts a directory of fakes first on ``PATH``:

``python3``
    answers the three questions the script asks the system's interpreter — its
    version, where ``gi`` lives — from environment variables, and its
    ``-m venv`` writes a fake interpreter and a fake ``pip`` into the folder.
``.venv/bin/python``
    the fake interpreter.  Besides the questions about the environment it
    answers ``-m tersio.install_cli <step>``, ``-m tersio.desktop.hyprland``
    and ``-m tersio`` (which is what ``run.sh`` execs), each from an environment
    variable, and **logs every call**.
``dpkg-query`` / ``pacman``
    the package query, reporting every name in ``FAKE_MISSING`` as absent.
``systemctl``, ``git``, ``curl``, ``wget``, ``sudo``
    recording stand-ins.  The script has no use for the last four, so the tests
    assert they were never called: that is the whole of "no version check, no
    network the script did not announce, no administrator password".

The log is ``calls.log`` beside the sandbox, outside every folder a test
checksums, one line per call, so a test reads off exactly what the script did.

**What this cannot show** is a real ``python3 -m venv``, a real ``pip install``,
a real model download, a real session — those are the hand-drive on the laptop.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from pathlib import Path

from tersio.identity import APP_ID

REPO = Path(__file__).resolve().parent.parent

#: Commands the fakes stand in for, or that must not be reachable at all.  The
#: real ones are left out of the mirrored ``PATH`` so a test can never reach
#: this machine's package manager, user manager or network tools.
HIDDEN = {
    "python3", "python", "pip", "pip3", "uv", "systemctl", "dpkg-query", "pacman",
    "git", "curl", "wget", "sudo", "doas", "su", "pkexec",
}

SYSTEM_BIN_DIRS = ("/usr/bin", "/bin")

FAKE_VENV_PYTHON = r"""#!/usr/bin/env bash
set -u
venv="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# A call this fake does not know is a Python step the tests never planned for:
# it is logged, said on stderr where the script's own output carries it into the
# test's failure message, and fails, so it can never pass as a quiet success.
unexpected() {
    echo "UNEXPECTED fake venv python call: $1" >> "$FAKE_LOG"
    echo "UNEXPECTED: the fake environment's python was called with: $1" >&2
    exit 99
}
if [ "${1-}" = "-c" ]; then
    case "$2" in
        *purelib*) echo "$venv/lib/site-packages" ;;
        *version_info*) echo "$FAKE_VENV_VERSION" ;;
        *Gtk4LayerShell*) echo "Could not load libgtk4-layer-shell" >&2; exit "$FAKE_LAYERSHELL_EXIT" ;;
        *require_foreign*) echo "Couldn't find foreign struct converter for 'cairo.Context'" >&2; exit "$FAKE_CAIRO_EXIT" ;;
        *) unexpected "-c $2" ;;
    esac
    exit 0
fi
if [ "${1-}" = "-m" ] && [ "${2-}" = "tersio.install_cli" ]; then
    echo "install_cli $3" >> "$FAKE_LOG"
    case "$3" in
        models) echo "fake models step"; exit "${FAKE_MODELS_EXIT:-0}" ;;
        setup-state) [ "${FAKE_SETUP_DONE:-0}" = "1" ] && exit 0; echo "Cleaned dictation is not set up yet"; exit 1 ;;
        running) exit "${FAKE_RUNNING:-1}" ;;
        forget-secrets) echo "fake forget-secrets step"; exit "${FAKE_FORGET_EXIT:-0}" ;;
    esac
    unexpected "-m tersio.install_cli $3"
fi
if [ "${1-}" = "-m" ] && [ "${2-}" = "tersio.desktop.hyprland" ]; then
    echo "hyprland lines" >> "$FAKE_LOG"
    cat <<'LINES'
-- Tersio's hotkeys for a Lua config (Hyprland 0.55 and newer). Paste this set
-- into ~/.config/hypr/hyprland.lua, or a file it loads (on Omarchy:
-- ~/.config/hypr/bindings.lua). The keys are from config.json: change one
-- there or here, and keep the rest.
hl.bind("SUPER + D", hl.dsp.global("io.github.nickdin.Tersio:tersio-dictate"), { description = "Tersio: Dictate with Tersio [io.github.nickdin.Tersio:tersio-dictate]" })
hl.bind("CTRL + SPACE", hl.dsp.global("io.github.nickdin.Tersio:tersio-dictate-raw"), { description = "Tersio: Dictate with Tersio, no cleanup [io.github.nickdin.Tersio:tersio-dictate-raw]" })
hl.bind("CTRL + ALT + B", hl.dsp.global("io.github.nickdin.Tersio:tersio-mark-wrong"), { description = "Tersio: Mark the last Tersio dictation as wrong [io.github.nickdin.Tersio:tersio-mark-wrong]" })
hl.bind("CTRL + ALT + D", hl.dsp.global("io.github.nickdin.Tersio:tersio-translate"), { description = "Tersio: Dictate with Tersio, translated to English [io.github.nickdin.Tersio:tersio-translate]" })

# The same hotkeys for a classic config (Hyprland 0.56 and older). Paste this
# set into ~/.config/hypr/hyprland.conf. Use one set only: where hyprland.lua
# exists, Hyprland 0.55 and newer read it and not hyprland.conf. The keys
# are from config.json: change one there or here, and keep the rest.
bindd = SUPER, D, Tersio: Dictate with Tersio [io.github.nickdin.Tersio:tersio-dictate], global, io.github.nickdin.Tersio:tersio-dictate
bindd = CTRL, SPACE, Tersio: Dictate with Tersio - no cleanup [io.github.nickdin.Tersio:tersio-dictate-raw], global, io.github.nickdin.Tersio:tersio-dictate-raw
bindd = CTRL ALT, B, Tersio: Mark the last Tersio dictation as wrong [io.github.nickdin.Tersio:tersio-mark-wrong], global, io.github.nickdin.Tersio:tersio-mark-wrong
bindd = CTRL ALT, D, Tersio: Dictate with Tersio - translated to English [io.github.nickdin.Tersio:tersio-translate], global, io.github.nickdin.Tersio:tersio-translate
LINES
    exit 0
fi
if [ "${1-}" = "-m" ] && [ "${2-}" = "tersio" ]; then
    shift 2
    if [ "${1-}" = "setup" ]; then
        echo "run.sh setup" >> "$FAKE_LOG"
        exit "${FAKE_SETUP_EXIT:-0}"
    fi
    echo "run.sh daemon" >> "$FAKE_LOG"
    if [ -n "${FAKE_DAEMON_EXIT:-}" ]; then
        echo "the daemon said something before it stopped" >&2
        exit "$FAKE_DAEMON_EXIT"
    fi
    if [ -n "${FAKE_DAEMON_LATER_LINE_AFTER:-}" ]; then
        # A running Tersio that logs once at start-up and again after the install
        # script has stopped watching, the way a hotkey consent that timed out does.
        echo "fake daemon: first line" >&2
        sleep "$FAKE_DAEMON_LATER_LINE_AFTER"
        echo "fake daemon: later line" >&2
    fi
    exec sleep 4
fi
unexpected "$*"
"""

FAKE_PIP = """#!/usr/bin/env bash
echo "pip $*" >> "$FAKE_LOG"
exit "${FAKE_PIP_EXIT:-0}"
"""

FAKE_SYSTEM_PYTHON = """#!/usr/bin/env bash
set -u
if [ "${1-}" = "-m" ] && [ "${2-}" = "venv" ]; then
    echo "venv $3" >> "$FAKE_LOG"
    mkdir -p "$3/bin" "$3/lib/site-packages"
    cp "$FAKE_TEMPLATES/python" "$3/bin/python"
    cp "$FAKE_TEMPLATES/pip" "$3/bin/pip"
    chmod +x "$3/bin/python" "$3/bin/pip"
    # What a real venv records: the version of the Python that built it (#330).
    printf 'home = /usr/bin\\ninclude-system-site-packages = false\\nversion = %s.0\\n' "$FAKE_SYSTEM_VERSION" > "$3/pyvenv.cfg"
    exit 0
fi
if [ "${1-}" = "-c" ]; then
    case "$2" in
        *version_info*) echo "$FAKE_SYSTEM_VERSION" ;;
        *"import gi"*)
            if [ -z "$FAKE_SYSTEM_GI" ]; then
                echo "ModuleNotFoundError: No module named 'gi'" >&2
                exit 1
            fi
            echo "$FAKE_SYSTEM_GI" ;;
        *"import cairo"*)
            if [ -z "$FAKE_SYSTEM_CAIRO" ]; then
                echo "ModuleNotFoundError: No module named 'cairo'" >&2
                exit 1
            fi
            echo "$FAKE_SYSTEM_CAIRO" ;;
        *) echo "fake python3 was asked something new: $2" >&2; exit 99 ;;
    esac
    exit 0
fi
echo "fake python3: $*" >&2
exit 99
"""

#: ``dpkg-query -W -f='${Status}' <package>``: the status line, or nothing and
#: a failure for a package the test says is missing.
FAKE_DPKG_QUERY = """#!/usr/bin/env bash
echo "dpkg-query $*" >> "$FAKE_LOG"
package="${!#}"
case " ${FAKE_MISSING:-} " in *" $package "*) exit 1 ;; esac
printf 'install ok installed'
"""

FAKE_PACMAN = """#!/usr/bin/env bash
echo "pacman $*" >> "$FAKE_LOG"
package="${!#}"
case " ${FAKE_MISSING:-} " in *" $package "*) echo "error: package '$package' was not found" >&2; exit 1 ;; esac
echo "$package 1.0-1"
"""

FAKE_SYSTEMCTL = """#!/usr/bin/env bash
echo "systemctl $*" >> "$FAKE_LOG"
exit "${FAKE_SYSTEMCTL_EXIT:-0}"
"""

#: Tools the script has no business calling.  Each logs and fails loudly.
FAKE_FORBIDDEN = """#!/usr/bin/env bash
echo "FORBIDDEN $(basename "$0") $*" >> "$FAKE_LOG"
exit 97
"""


def executable(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    path.chmod(0o755)


def system_tools(directory: Path) -> Path:
    """The ordinary commands, without the ones a fake stands in for."""
    directory.mkdir(parents=True, exist_ok=True)
    for source_dir in SYSTEM_BIN_DIRS:
        source = Path(source_dir)
        if not source.is_dir():
            continue
        for entry in source.iterdir():
            if entry.name in HIDDEN or entry.name.startswith("python"):
                continue
            try:
                (directory / entry.name).symlink_to(entry)
            except FileExistsError:
                # On Debian /bin is a symlink to /usr/bin, so the second pass
                # sees every name again.
                pass
    return directory


def snapshot(*roots: Path) -> dict[str, str]:
    """Every file and link under *roots*, with its checksum or its target.

    Two snapshots that compare equal are a run that wrote nothing: not a file
    added, removed, changed or repointed.  Directories count too, so an empty
    one created for nothing shows.  A file's modification time is part of what
    is compared, because a file rewritten with the bytes it already held has
    the same checksum and is still a write.
    """
    seen: dict[str, str] = {}
    for root in roots:
        if not root.exists():
            continue
        for path in sorted([root, *root.rglob("*")]):
            stamp = os.lstat(path).st_mtime_ns
            if path.is_symlink():
                seen[str(path)] = f"-> {os.readlink(path)} @{stamp}"
            elif path.is_dir():
                seen[str(path)] = f"dir @{stamp}"
            else:
                seen[str(path)] = f"{hashlib.sha256(path.read_bytes()).hexdigest()} @{stamp}"
    return seen


class Run:
    """One run of ``install.sh``: what it printed, called and left behind."""

    def __init__(self, completed: subprocess.CompletedProcess[str], log: Path, before: int) -> None:
        self.exit_code = completed.returncode
        self.stdout = completed.stdout
        self.stderr = completed.stderr
        self.output = completed.stdout + completed.stderr
        every = log.read_text().splitlines() if log.exists() else []
        #: Only this run's calls; the log keeps growing across runs.
        self.calls = every[before:]


class Sandbox:
    """The checkout, the home and the fake toolchain, and the way to run in them."""

    def __init__(self, tmp_path: Path, tools: Path) -> None:
        self.root = tmp_path
        self.repo = tmp_path / "repo"
        self.home = tmp_path / "home"
        self.system_gi = tmp_path / "system" / "gi"
        self.system_cairo = tmp_path / "system" / "cairo"
        self.log = tmp_path / "calls.log"
        self.templates = tmp_path / "templates"
        self.fake_bin = tmp_path / "fake-bin"
        self.tools = tools

        (self.repo / "autostart").mkdir(parents=True)
        self.home.mkdir()
        self.system_gi.mkdir(parents=True)
        self.system_cairo.mkdir(parents=True)
        shutil.copy(REPO / "install.sh", self.repo / "install.sh")
        shutil.copy(REPO / "run.sh", self.repo / "run.sh")
        shutil.copy(
            REPO / "autostart" / f"{APP_ID}.desktop",
            self.repo / "autostart" / f"{APP_ID}.desktop",
        )
        app_icon = Path("docs/design/assets/logos/tersio-app-icon.svg")
        (self.repo / app_icon.parent).mkdir(parents=True)
        shutil.copy(REPO / app_icon, self.repo / app_icon)
        (self.repo / "requirements.txt").write_text("sounddevice\n")

        executable(self.templates / "python", FAKE_VENV_PYTHON)
        executable(self.templates / "pip", FAKE_PIP)
        executable(self.fake_bin / "python3", FAKE_SYSTEM_PYTHON)
        executable(self.fake_bin / "dpkg-query", FAKE_DPKG_QUERY)
        executable(self.fake_bin / "systemctl", FAKE_SYSTEMCTL)
        for name in ("git", "curl", "wget", "sudo"):
            executable(self.fake_bin / name, FAKE_FORBIDDEN)

    def use_arch(self) -> None:
        """Make this an Arch machine: ``pacman`` answers, ``dpkg-query`` is gone."""
        (self.fake_bin / "dpkg-query").unlink()
        executable(self.fake_bin / "pacman", FAKE_PACMAN)

    def use_neither(self) -> None:
        """A machine with no package manager Tersio knows."""
        (self.fake_bin / "dpkg-query").unlink()

    def package_road(self) -> dict[str, str]:
        """The environment the package's ``tersio install`` gives the script (#559).

        Pass it to :meth:`run` as overrides.  It makes a sealed environment whose
        ``python`` is the fake one, and a ``tersio`` command the script can find
        executable, so the run reaches the entry step on the package road the
        way it does after ``tersio install``.
        """
        sealed = self.root / "sealed"
        (sealed / "bin").mkdir(parents=True)
        for name in ("python", "pip"):
            shutil.copy(self.templates / name, sealed / "bin" / name)
            (sealed / "bin" / name).chmod(0o755)
        command = self.root / "package" / "bin" / "tersio"
        executable(command, '#!/usr/bin/env bash\necho "tersio $*" >> "$FAKE_LOG"\nexit 0\n')
        return {
            "TERSIO_SEALED_ENVIRONMENT": str(sealed),
            "TERSIO_COMMAND": str(command),
            "TERSIO_REBUILD_COMMAND": "reinstall tersio",
        }

    # Where things land -----------------------------------------------------

    @property
    def venv(self) -> Path:
        return self.repo / ".venv"

    @property
    def link(self) -> Path:
        return self.venv / "lib" / "site-packages" / "gi"

    @property
    def cairo_link(self) -> Path:
        return self.venv / "lib" / "site-packages" / "cairo"

    @property
    def autostart_entry(self) -> Path:
        return self.home / ".config" / "autostart" / f"{APP_ID}.desktop"

    @property
    def applications_entry(self) -> Path:
        return self.home / ".local" / "share" / "applications" / f"{APP_ID}.desktop"

    # Running ---------------------------------------------------------------

    def run(self, *args: str, **overrides: str) -> Run:
        env = {
            "PATH": f"{self.fake_bin}{os.pathsep}{self.tools}",
            "HOME": str(self.home),
            "FAKE_LOG": str(self.log),
            "FAKE_TEMPLATES": str(self.templates),
            "FAKE_SYSTEM_VERSION": "3.14",
            "FAKE_VENV_VERSION": "3.14",
            "FAKE_SYSTEM_GI": str(self.system_gi),
            "FAKE_SYSTEM_CAIRO": str(self.system_cairo),
            "FAKE_CAIRO_EXIT": "0",
            "FAKE_LAYERSHELL_EXIT": "0",
            # Short, so a run does not sit for three seconds watching a fake.
            "TERSIO_INSTALL_START_WATCH": "0.3",
        }
        env.update(overrides)
        before = len(self.log.read_text().splitlines()) if self.log.exists() else 0
        completed = subprocess.run(  # noqa: S603
            ["bash", str(self.repo / "install.sh"), *args],
            env=env,
            cwd=str(self.root),
            capture_output=True,
            text=True,
            check=False,
        )
        return Run(completed, self.log, before)

    def printed_entry(self) -> str:
        """The finished entry, as ``--print`` renders it."""
        return self.run("--print").stdout

    def snapshot(self) -> dict[str, str]:
        return snapshot(self.repo, self.home)
