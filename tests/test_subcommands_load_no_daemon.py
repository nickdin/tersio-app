"""A subcommand, and a terminal start's waiting parent, load no daemon (#586).

Every test here starts a fresh Python process, because the suite's own process
has the daemon and numpy loaded already and could not tell.  The walls in
``conftest.py`` do not reach a subprocess, so the child gets an environment of
its own: home, config and state under ``tmp_path``, a session bus address that
nothing listens on, and a ``PATH`` with no program on it.  Neither ``setup``
nor a real start is ever run.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _run_fresh(code: str, tmp_path: Path) -> tuple[dict, str]:
    """Run *code* in a new interpreter; return what it reported and its stdout.

    The code reports by writing JSON to the path in ``sys.argv[1]``, which keeps
    the report apart from whatever the command under test prints.
    """
    report = tmp_path / "report.json"
    env = {
        "HOME": str(tmp_path / "home"),
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "XDG_STATE_HOME": str(tmp_path / "state"),
        "DBUS_SESSION_BUS_ADDRESS": f"unix:path={tmp_path / 'no-bus'}",
        "PATH": str(tmp_path / "no-programs"),
        "PYTHONUTF8": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    done = subprocess.run(
        [sys.executable, "-c", code, str(report)],
        cwd=REPO,
        env=env,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(report.read_text(encoding="utf-8")), done.stdout


PROMPT = """
import json, sys
import tersio.__main__

status = tersio.__main__.main(["prompt", "--language", "en"])
with open(sys.argv[1], "w") as report:
    json.dump({
        "status": status,
        "loaded": sorted(
            name for name in ("tersio.daemon", "tersio.transcribe", "numpy")
            if name in sys.modules
        ),
    }, report)
"""


def test_prompt_loads_neither_the_daemon_nor_numpy(tmp_path: Path) -> None:
    """Breaks it: a module-level daemon import in ``tersio.__main__``, or a
    module-level numpy import in ``tersio.transcribe``.

    ``tersio.transcribe`` is expected in the list: the config reads two model
    names from it, so this run does show that importing it leaves numpy out.
    """
    report, printed = _run_fresh(PROMPT, tmp_path)

    assert report["status"] == 0
    assert printed.strip()
    assert report["loaded"] == ["tersio.transcribe"]


START = """
import json, sys
import tersio.__main__
import tersio.identity

def identity_step():
    with open(sys.argv[1], "w") as report:
        json.dump({
            "loaded": sorted(
                name for name in ("tersio.daemon", "asyncio", "numpy")
                if name in sys.modules
            ),
        }, report)
    raise SystemExit(0)

tersio.__main__.ensure_own_identity = identity_step
# The same stand-in under its home name, so that no road reaches the real one.
tersio.identity.ensure_own_identity = identity_step
tersio.__main__.main([])
raise SystemExit("main([]) got past the identity step")
"""


def test_the_daemon_is_not_loaded_before_the_identity_step(tmp_path: Path) -> None:
    """Breaks it: importing the daemon or ``asyncio`` before
    ``ensure_own_identity()``, at module level or inside ``main``.

    A terminal start's first process never returns from that call, so what is
    loaded by then is what it holds for the whole run.
    """
    report, _ = _run_fresh(START, tmp_path)

    assert report["loaded"] == []


EXIT_STATUSES = """
import json, sys
import tersio.__main__
import tersio.daemon

with open(sys.argv[1], "w") as report:
    json.dump({
        "front_door": [tersio.__main__.EXIT_OK, tersio.__main__.EXIT_FAILURE],
        "daemon": [tersio.daemon.EXIT_OK, tersio.daemon.EXIT_FAILURE],
    }, report)
"""


def test_the_front_doors_exit_statuses_are_the_daemons(tmp_path: Path) -> None:
    """Breaks it: changing one copy of ``EXIT_OK`` or ``EXIT_FAILURE`` and not
    the other."""
    report, _ = _run_fresh(EXIT_STATUSES, tmp_path)

    assert report["front_door"] == report["daemon"]
