"""Run ``kwin_activate.js`` itself, in node, against a stubbed KWin (GitHub issue #718).

``tests/test_bring_forward.py``'s KWin fake replays the script's logic in Python,
so a wrong script would pass every test there.  Here the real script runs in a
JavaScript engine with a stubbed ``workspace`` (``windowList()``, an
``activeWindow`` setter that records) and a stubbed ``callDBus`` that answers the
``Target`` call with the id :class:`tersio.desktop.kde.focus._Callback` would give.

Needs ``node``.  On a machine without it (a headless build server, say) the tests skip
and say what is not checked: a skip, never a silent pass.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tersio.desktop import Window
from tersio.desktop.kde import focus as kde_focus

NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(
    NODE is None,
    reason="node is not installed: kwin_activate.js is not run, so KDE's activation is unchecked here",
)

#: The stub KWin: loads the script in a fresh context with its two globals and
#: prints what the script did.  ``callDBus`` hands the script's callback the wanted
#: id for ``Target`` and records every other call's arguments.
RUNNER = """
const fs = require('fs'), vm = require('vm');
const [, , scriptPath, wanted, windowIds] = process.argv;
const windows = JSON.parse(windowIds).map(id => ({ internalId: id }));
const out = { active: null, assigned: 0, calls: [] };
const workspace = {
  windowList: () => windows,
  set activeWindow(w) { out.assigned += 1; out.active = w.internalId; },
};
function callDBus(...args) {
  const last = args[args.length - 1];
  if (typeof last === 'function') { last(wanted); return; }
  out.calls.push(args);
}
vm.runInNewContext(fs.readFileSync(scriptPath, 'utf8'), { workspace, callDBus });
console.log(JSON.stringify(out));
"""


def _run(tmp_path: Path, wanted: str, open_windows: list[str]) -> dict:
    runner = tmp_path / "runner.js"
    runner.write_text(RUNNER)
    callback = kde_focus._Callback()  # noqa: SLF001
    callback.target = str(Window(wanted))
    done = subprocess.run(
        [NODE, str(runner), str(kde_focus.ACTIVATE_SCRIPT_PATH), callback.wanted(), json.dumps(open_windows)],
        capture_output=True, text=True, timeout=20, check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_script_activates_the_window_whose_internal_id_matches(tmp_path: Path) -> None:
    """Breaks if the script compares another property, activates the first window
    or another one, or never reaches the assignment on a match."""
    out = _run(tmp_path, "uuid-b", ["uuid-a", "uuid-b", "uuid-c"])

    assert out["active"] == "uuid-b"
    assert out["assigned"] == 1
    assert out["calls"][-1][3:] == ["Activated", "activated"]


def test_the_script_says_gone_and_activates_nothing_for_a_missing_window(tmp_path: Path) -> None:
    """Breaks if a missing window still activates another one, or the answer is
    not ``gone``."""
    out = _run(tmp_path, "uuid-x", ["uuid-a", "uuid-b"])

    assert out["assigned"] == 0
    assert out["active"] is None
    assert out["calls"][-1][3:] == ["Activated", "gone"]
