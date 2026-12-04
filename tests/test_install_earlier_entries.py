"""``./install.sh`` brings an entry an earlier release wrote up to date (GitHub issue #442).

#404 changed the template's ``Icon=`` line, and from then on a plain
``./install.sh`` refused every machine installed before it ("It may have been
edited by hand"), writing nothing: the app icon was never copied.  The guard now
accepts an existing entry that equals the current template **or any earlier
release's entry**, kept as data in ``autostart/earlier/``, with ``@RUN_SH@``
filled in as for the current template.  An entry matching none of them is still
refused, whole, before anything is written.

The sandbox (``tests/installsandbox.py``) copies only the files it knows, so
``planted_earlier_entries`` copies the data folder in beside them when the
checkout has one.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from tests import installsandbox
from tests.installsandbox import REPO, Sandbox

EARLIER_DIR = Path("autostart") / "earlier"

#: The entry releases up to #404 wrote (the template at ``176bb6a^``), comments
#: left out because the guard does not read them.  ``@RUN_SH@`` is filled in below.
PRE_404_ENTRY = """\
[Desktop Entry]
Type=Application
Name=Tersio
GenericName=Dictation
Comment=Dictate into any field with a global hotkey
Exec=@RUN_SH@
Icon=audio-input-microphone
Terminal=false
StartupNotify=false
X-GNOME-Autostart-enabled=true
"""


@pytest.fixture(scope="module")
def tools(tmp_path_factory) -> Path:
    return installsandbox.system_tools(tmp_path_factory.mktemp("system-bin"))


@pytest.fixture
def sandbox(tmp_path: Path, tools: Path) -> Sandbox:
    box = Sandbox(tmp_path, tools)
    shipped = REPO / EARLIER_DIR
    if shipped.is_dir():
        shutil.copytree(shipped, box.repo / EARLIER_DIR)
    return box


def exec_line(sandbox: Sandbox) -> str:
    """The ``Exec=`` line the current script fills in for this checkout."""
    (line,) = [
        l for l in sandbox.printed_entry().splitlines() if l.startswith("Exec=")
    ]
    return line


def pre_404_entry(sandbox: Sandbox, **replace: str) -> str:
    text = PRE_404_ENTRY.replace("Exec=@RUN_SH@", exec_line(sandbox))
    for old, new in replace.items():
        assert old in text
        text = text.replace(old, new)
    return "# a comment an older release wrote, which differs from today's\n" + text


def plant(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_the_entries_the_pre_404_release_wrote_are_brought_up_to_date(
    sandbox: Sandbox,
) -> None:
    old = pre_404_entry(sandbox)
    plant(sandbox.autostart_entry, old)
    plant(sandbox.applications_entry, old)

    result = sandbox.run()

    assert result.exit_code == 0, result.output
    current = sandbox.printed_entry()
    assert sandbox.autostart_entry.read_text() == current
    assert sandbox.applications_entry.read_text() == current
    icon = sandbox.home / ".local/share/icons/hicolor/scalable/apps/io.github.nickdin.Tersio.svg"
    assert icon.is_file()


def test_the_current_entry_is_still_found_as_it_was(sandbox: Sandbox) -> None:
    assert sandbox.run().exit_code == 0
    first = [sandbox.autostart_entry.read_text(), sandbox.applications_entry.read_text()]

    result = sandbox.run()

    assert result.exit_code == 0
    assert [
        sandbox.autostart_entry.read_text(),
        sandbox.applications_entry.read_text(),
    ] == first == [sandbox.printed_entry()] * 2


def test_an_old_entry_with_another_line_changed_is_a_hand_edit(sandbox: Sandbox) -> None:
    plant(
        sandbox.autostart_entry,
        pre_404_entry(sandbox, **{"Name=Tersio": "Name=Tersio, my way"}),
    )
    before = sandbox.snapshot()

    result = sandbox.run()

    assert result.exit_code == 1
    assert "--force" in result.stderr
    assert sandbox.snapshot() == before


def test_an_old_entry_that_starts_something_else_is_a_hand_edit(sandbox: Sandbox) -> None:
    plant(
        sandbox.autostart_entry,
        pre_404_entry(sandbox, **{exec_line(sandbox): "Exec=/usr/bin/true"}),
    )
    before = sandbox.snapshot()

    result = sandbox.run()

    assert result.exit_code == 1
    assert "--force" in result.stderr
    assert sandbox.snapshot() == before


def test_a_hand_edited_icon_is_not_accepted_for_being_an_icon_line(
    sandbox: Sandbox,
) -> None:
    plant(
        sandbox.autostart_entry,
        pre_404_entry(sandbox, **{"Icon=audio-input-microphone": "Icon=my-own-icon"}),
    )
    before = sandbox.snapshot()

    result = sandbox.run()

    assert result.exit_code == 1
    assert sandbox.snapshot() == before


def test_one_old_entry_and_one_hand_edit_write_nothing_at_all(sandbox: Sandbox) -> None:
    plant(sandbox.autostart_entry, pre_404_entry(sandbox))
    plant(sandbox.applications_entry, "[Desktop Entry]\nName=edited by hand\n")
    before = sandbox.snapshot()

    result = sandbox.run()

    assert result.exit_code == 1
    assert sandbox.snapshot() == before, "the old entry was rewritten before the other was judged"


def test_force_still_replaces_an_old_entry(sandbox: Sandbox) -> None:
    plant(sandbox.autostart_entry, pre_404_entry(sandbox))

    result = sandbox.run("--force")

    assert result.exit_code == 0, result.output
    assert sandbox.autostart_entry.read_text() == sandbox.printed_entry()


def test_every_earlier_entry_the_repo_keeps_differs_from_the_current_one() -> None:
    """Guard: an earlier entry equal to the current template would be dead weight."""
    template = (REPO / "autostart" / "io.github.nickdin.Tersio.desktop").read_text()
    keys = lambda text: [l for l in text.splitlines() if not l.lstrip().startswith("#")]
    earlier = sorted((REPO / EARLIER_DIR).glob("*"))
    assert earlier, "no earlier entries are kept in autostart/earlier/"
    for path in earlier:
        assert keys(path.read_text()) != keys(template), path.name
        assert "@RUN_SH@" in path.read_text(), f"{path.name} lacks the @RUN_SH@ placeholder"


def test_the_template_tells_whoever_changes_it_to_keep_the_outgoing_entry() -> None:
    template = (REPO / "autostart" / "io.github.nickdin.Tersio.desktop").read_text()
    assert "autostart/earlier/" in template
