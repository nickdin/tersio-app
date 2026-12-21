"""Which road a running Tersio came by: the package's, or a clone's.

Tersio reaches a machine by two roads (ADR-0013): a source folder with
``./install.sh``, or the Arch package with ``tersio install``.  A message that
names the command for setup has to say ``./run.sh setup`` on the one and
``tersio setup`` on the other, and the decision is made from a fact about
**where the code sits**, never from configuration, an environment variable the
user can set, or the name the program was started by.

The fact (``docs/package.md`` has the whole layout): the package puts the
program in ``<root>/app/`` -- so this file is ``<root>/app/tersio/road.py`` --
and a file named :data:`MARKER` in ``<root>/``.  A clone has no such folder
above it.

**Unknown is not package.**  Anything short of finding both the ``app`` folder
and the marker answers "not the package": a clone that happens to sit in a
folder called ``app`` is a clone, and a reading that fails is a clone too.  The
script road's words are the ones that always work from a source folder; a
package user told ``./run.sh setup`` has a wrong word, a clone user told
``tersio setup`` has a command that does not exist.
"""

from __future__ import annotations

import logging
import os
import shlex
from pathlib import Path

from tersio.exception_text import exception_text

log = logging.getLogger(__name__)

#: The file the package writes at the top of its own folder.  It is the fact
#: that the folder is a package's and not a clone that happens to be called
#: ``app``; its content is the package's version (:func:`package_version`).
MARKER = "PACKAGE"

#: The folder under the package's root that holds the program.
PROGRAM_FOLDER = "app"


def package_root(source: Path | None = None) -> Path | None:
    """The package's folder if *source* sits in a package's program, else ``None``.

    *source* is a file inside the ``tersio`` package, and defaults to this
    module's own; tests pass one in a folder they built.  Never raises: a path
    that cannot be resolved is the script road.
    """
    try:
        here = (source if source is not None else Path(__file__)).resolve()
        program = here.parent.parent  # <root>/app, where ``tersio/`` sits
        root = program.parent
        if program.name == PROGRAM_FOLDER and (root / MARKER).is_file():
            return root
    except (OSError, RuntimeError) as error:
        # The answer stays the script road (unknown is not package), but a package
        # that cannot read its own folder must say why its messages changed.
        log.warning(
            "Could not resolve where Tersio's code sits (%r): %s -- taking the script road.",
            source if source is not None else __file__, exception_text(error),
        )
        return None
    return None


def package_version(source: Path | None = None) -> str | None:
    """The version the package's marker holds, or ``None`` off the package road.

    On the package road the answer is the marker's text with the line end
    stripped (``0.1.0``), which is ``""`` when the marker is empty or cannot be
    read; the unreadable case is logged here with its reason.  Never raises.
    """
    root = package_root(source)
    if root is None:
        return None
    try:
        return (root / MARKER).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError) as error:
        log.warning("Could not read the package marker in %s: %s", root, exception_text(error))
        return ""


def started_from_package(source: Path | None = None) -> bool:
    """Whether this Tersio's code sits in a package's program folder."""
    return package_root(source) is not None


#: The words a message uses for the two commands it sends a person to run, by
#: road.  The script road's are what a source folder has; the package's are the
#: ``tersio`` command's subcommands (ADR-0013).
SCRIPT_SETUP_COMMAND = "./run.sh setup"
SCRIPT_INSTALL_COMMAND = "./install.sh"
PACKAGE_SETUP_COMMAND = "tersio setup"
PACKAGE_INSTALL_COMMAND = "tersio install"

#: The package road's one repair for a broken or out-of-date sealed copy.  The
#: Python side's one home: every sentence in ``tersio/`` that names the rebuild
#: reads it from here.  The shell launcher, ``packaging/tersio``, keeps its own
#: copy (``REBUILD_COMMAND``) because it cannot import Python.
PACKAGE_REBUILD_COMMAND = "yay -S tersio"

#: The script road's repair for a library a clone's environment lacks.  Not
#: ``./install.sh``, which skips reinstalling while ``requirements.txt`` and the
#: Python version are unchanged.
SCRIPT_MISSING_LIBRARY_REMEDY = "Run: .venv/bin/pip install -r requirements.txt"

#: The same repair for a clone whose environment ``uv`` built, which has no ``pip``
#: of its own: the command ``install.sh`` itself runs on such a clone.
SCRIPT_UV_MISSING_LIBRARY_REMEDY = (
    "Run: uv pip install --python .venv/bin/python -r requirements.txt"
)


def _clone_has_no_pip(source: Path | None) -> bool:
    """Whether the clone's ``.venv/bin/pip`` is known not to exist.

    Only "no such file" answers yes.  Any other failure (permission, an
    unreadable folder) is unknown, and unknown is not absent: it answers no and
    says why in the log.
    """
    try:
        here = (source if source is not None else Path(__file__)).resolve()
        pip = here.parent.parent / ".venv" / "bin" / "pip"
        os.stat(pip)
    except FileNotFoundError:
        return True
    except (OSError, RuntimeError) as error:
        log.warning(
            "Could not tell whether the clone's .venv/bin/pip exists (%r): %s -- "
            "naming the pip command.",
            source if source is not None else __file__, exception_text(error),
        )
    return False


def setup_command(source: Path | None = None) -> str:
    """The command that stores an engine's secret, as this road spells it.

    Read when a message is built, never held from import time, so a message and
    the road cannot disagree.  An unreadable road is the script road.
    """
    return PACKAGE_SETUP_COMMAND if started_from_package(source) else SCRIPT_SETUP_COMMAND


def setup_folder(source: Path | None = None) -> Path | None:
    """The folder the setup command is run from: a clone's, and none on the package road.

    ``./run.sh setup`` means the ``run.sh`` of the clone this code sits in; the
    package's ``tersio setup`` is on ``PATH`` and needs no folder.  An unreadable
    path is no folder, and the command is then given as it is.
    """
    if started_from_package(source):
        return None
    try:
        here = (source if source is not None else Path(__file__)).resolve()
    except (OSError, RuntimeError):
        return None
    return here.parent.parent


def setup_command_to_copy(source: Path | None = None) -> str:
    """The setup command written so that pasting it into any terminal works.

    On the script road that is ``cd <clone> && ./run.sh setup``, because a
    terminal opened by hand starts somewhere else; on the package road it is
    :func:`setup_command` unchanged.
    """
    folder = setup_folder(source)
    command = setup_command(source)
    return command if folder is None else f"cd {shlex.quote(str(folder))} && {command}"


def install_command(source: Path | None = None) -> str:
    """The command that links the system's GTK packages in, as this road spells it."""
    return PACKAGE_INSTALL_COMMAND if started_from_package(source) else SCRIPT_INSTALL_COMMAND


#: The system packages the box and the sign draw with, named for the script road
#: (a clone links the system's into its own environment, ``./install.sh``).
_SCRIPT_GTK_REMEDY = (
    "Install them — Debian: sudo apt install python3-gi python3-gi-cairo "
    "gir1.2-gtk-4.0 gir1.2-gtk4layershell-1.0 libgtk4-layer-shell0; Arch: sudo "
    "pacman -S python-gobject python-cairo gtk4-layer-shell — then run "
    "{install}, which links them into the environment and says what is still missing"
)

#: The package road's sentence (``docs/package.md``): the package already carries
#: the links, so ``tersio install`` only checks and names the rebuild.
_PACKAGE_GTK_REMEDY = (
    "The package carries them, so the sealed copy is broken or out of date: run "
    "`{rebuild}` to rebuild it ({install} only checks that the sign and the "
    "box can draw, and names that command)"
)


def cannot_draw_remedy(source: Path | None = None) -> str:
    """What a "cannot be drawn" message says to do, as this road spells it.

    The one home of the sentence the box, the sign and the profile window end
    on.  An unreadable road is the script road.
    """
    if started_from_package(source):
        template, install = _PACKAGE_GTK_REMEDY, PACKAGE_INSTALL_COMMAND
    else:
        template, install = _SCRIPT_GTK_REMEDY, SCRIPT_INSTALL_COMMAND
    return template.format(install=install, rebuild=PACKAGE_REBUILD_COMMAND)


def missing_library_remedy(source: Path | None = None) -> str:
    """What a "library not installed" message ends on, as this road spells it.

    A clone fixes it from its own environment.  The package carries every
    library, so a missing one means the sealed copy is broken or out of date and
    the remedy is the rebuild (``docs/package.md``).  A whole sentence, read when
    the message is built.  An unreadable road is the script road.
    """
    if not started_from_package(source):
        if _clone_has_no_pip(source):
            return SCRIPT_UV_MISSING_LIBRARY_REMEDY
        return SCRIPT_MISSING_LIBRARY_REMEDY
    return (
        "The package carries it, so the sealed copy is broken or out of date: "
        f"run `{PACKAGE_REBUILD_COMMAND}` to rebuild it"
    )


#: The script road's PortAudio sentence: the system library ``sounddevice`` loads,
#: named for both distributions in the shape of the GTK sentence (the package names
#: match ``install.sh``'s ``DEBIAN_PACKAGES`` and ``ARCH_PACKAGES``).
_SCRIPT_PORTAUDIO_REMEDY = (
    "Install it — Debian: sudo apt install libportaudio2; Arch: sudo pacman -S portaudio"
)


def portaudio_remedy(source: Path | None = None) -> str:
    """What the "microphone cannot be reached" message ends on, as this road spells it.

    PortAudio is a system library, not a Python requirement.  A clone installs it
    with its distribution's package manager; the package already depends on it, so
    a missing one means the sealed copy is broken or out of date and the remedy is
    the rebuild.  Read when the message is built.  An unreadable road is the
    script road.
    """
    if not started_from_package(source):
        return _SCRIPT_PORTAUDIO_REMEDY
    return (
        "The package carries it, so the sealed copy is broken or out of date: "
        f"run `{PACKAGE_REBUILD_COMMAND}` to rebuild it"
    )


def script_module_command(module: str) -> str:
    """Run *module* from a clone: the clone's own environment, from its folder."""
    return f".venv/bin/python -m {module}"


def module_command(module: str, source: Path | None = None) -> str:
    """The command that runs a Tersio *module* (``-m``), as this road spells it.

    A clone has ``.venv/`` beside the user; the package's interpreter is the
    sealed copy's, and ``-m tersio...`` resolves only from the program folder
    (``docs/package.md``), so the command goes there first -- the same form
    ``install.sh`` prints.  An unreadable road is the script road.
    """
    root = package_root(source)
    if root is None:
        return script_module_command(module)
    return f"cd {root}/app && {root}/venv/bin/python -m {module}"
