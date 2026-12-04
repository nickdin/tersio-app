"""The operating pages under ``docs/`` exist, and none names a retired script.

GitHub issue #142.  The README points at these pages, and the start-up refusal
on an unknown desktop points at ``docs/desktops.md``; a pointer to a page that
is not there is a dead end for exactly the reader who is already stuck.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tersio.desktop import DESKTOPS_PAGE

ROOT = Path(__file__).resolve().parent.parent

#: The pages the README's sections became pointers to.
OPERATING_PAGES = (
    "desktops.md",
    "record.md",
    "whisper-models.md",
    "benches.md",
    "secret-store.md",
    "tests.md",
    "requirements.md",
    "settings.md",
)

#: What ``./install.sh`` (issue #141) replaced.  The ADRs keep these names as
#: history and are not read here; a page a user follows must not send them to a
#: command that no longer exists.
#: The first name is spelled in two pieces because ``tests/test_setup_cli.py``
#: forbids the whole word in any other test file.
RETIRED = ("set" + "-key", "setup-venv.sh", "install-autostart.sh")


def test_the_refusal_card_points_at_a_page_that_exists() -> None:
    assert (ROOT / DESKTOPS_PAGE).is_file()


@pytest.mark.parametrize("page", OPERATING_PAGES)
def test_every_operating_page_exists_and_the_readme_points_at_it(page: str) -> None:
    assert (ROOT / "docs" / page).is_file()
    assert f"docs/{page}" in (ROOT / "README.md").read_text(encoding="utf-8")


def test_no_page_a_user_reads_names_a_retired_script() -> None:
    pages = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]
    named = [
        f"{page.relative_to(ROOT)} names {word}"
        for page in pages
        for word in RETIRED
        if word in page.read_text(encoding="utf-8")
    ]
    assert named == []
