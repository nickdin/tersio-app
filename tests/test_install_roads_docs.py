"""The two install roads, as the README and the release rulebook tell them (GitHub issue #470).

ADR-0013 put a package in the Arch User Repository beside the source folder and
its script, neither replacing the other. The README's Install section is where a
stranger learns there are two roads and what the package costs; the release
rulebook, ``docs/releasing.md``, is where Nicklas learns that a release is not
finished until the AUR carries it. These checks read the two documents as text,
because a document is all there is to read: each docstring names the edit that
turns it red.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
RELEASING = (ROOT / "docs" / "releasing.md").read_text(encoding="utf-8")


def _install_section() -> str:
    match = re.search(r"^## Install\n(.*?)^## ", README, flags=re.MULTILINE | re.DOTALL)
    assert match is not None, "the README has no ## Install section followed by another"
    return match.group(1)


def _tersio_commands(text: str) -> list[list[str]]:
    """Every command written as ``tersio …`` in a code span or a code block, split into words."""
    spans = re.findall(r"`([^`\n]+)`", re.sub(r"```.*?```", "", text, flags=re.DOTALL))
    blocks = re.findall(r"```[a-z]*\n(.*?)```", text, flags=re.DOTALL)
    lines = spans + [line for block in blocks for line in block.splitlines()]
    return [line.split() for line in (line.strip() for line in lines) if line.startswith("tersio ")]


def _the_entry_point_takes(word: str, monkeypatch: pytest.MonkeyPatch) -> bool:
    """Whether tersio/__main__.py, which run.sh hands every word but ``install`` to,
    runs ``word`` rather than refusing it. Asked by calling it, with each
    subcommand's own ``main`` replaced so that nothing is set up, cleaned or printed."""
    from tersio import __main__ as entry_point
    from tersio import cleanup_cli, prompt_cli, setup_cli

    for module in (cleanup_cli, prompt_cli, setup_cli):
        monkeypatch.setattr(module, "main", lambda argv: 0)
    return entry_point.main([word]) == 0


def _install_flags_accepted() -> set[str]:
    source = (ROOT / "install.sh").read_text(encoding="utf-8")
    return set(re.findall(r"^\s+(--[a-z-]+)\) [A-Z_]+=", source, flags=re.MULTILINE))


# --- the README ---------------------------------------------------------------


def test_every_tersio_command_the_readme_names_is_one_the_command_accepts(monkeypatch) -> None:
    """Red when the README names ``tersio instal``, the retired name ``setup`` replaced
    (which the entry point refuses), or ``tersio install --forse``."""
    commands = _tersio_commands(README)
    assert commands, "the README names no `tersio …` command, so this check reads nothing"
    for words in commands:
        if words[1] != "install":  # packaging/tersio hands install to install.sh
            assert _the_entry_point_takes(words[1], monkeypatch), f"`{' '.join(words)}` names no subcommand tersio has"
        else:
            assert set(words[2:]) <= _install_flags_accepted(), f"`{' '.join(words)}` names a flag install.sh lacks"


def test_the_install_section_names_both_roads() -> None:
    """Red when either road leaves the section: the package's two commands, or the script."""
    section = _install_section()
    for command in ("yay -S tersio", "tersio install", "./install.sh"):
        assert command in section, f"the Install section no longer names {command}"


def test_the_install_section_says_what_the_package_costs() -> None:
    """Red when one of ADR-0013's three costs is dropped: the rebuild after Arch's
    Python moves, the restart after an update, and the one road that starts Tersio
    at login (``tersio install --force``)."""
    section = _install_section()
    package = section[section.index("yay -S tersio") : section.index("### The source folder")]
    assert "Python" in package, "the package's part no longer says an Arch Python change needs a rebuild"
    assert "restart" in package.lower(), "the package's part no longer says an update needs a restart"
    assert "tersio install --force" in package, "the package's part no longer names --force for the login entry"


# --- the release rulebook -----------------------------------------------------


def test_the_release_rulebook_carries_the_aur_step() -> None:
    """Red when a piece of the AUR step leaves ``docs/releasing.md``: the checksum, the
    metadata file the AUR reads, the AUR repository, the page that must show the new
    version, or the first release's removal of the recipe's ``_unreleased`` marker."""
    for piece in (
        "updpkgsums",
        "makepkg --printsrcinfo > .SRCINFO",
        "ssh://aur@aur.archlinux.org/tersio.git",
        "https://aur.archlinux.org/packages/tersio",
        "_unreleased",
    ):
        assert piece in RELEASING, f"docs/releasing.md no longer names {piece}"


def test_the_release_rulebook_says_what_to_do_when_arch_moves_python() -> None:
    """Red when the section on Arch's Python change, and its ``pkgrel`` bump, is dropped."""
    match = re.search(r"^## When Arch moves to a new Python version\n(.*?)(?=^## |\Z)", RELEASING, re.M | re.S)
    assert match is not None, "docs/releasing.md has no section on Arch's Python change"
    assert "pkgrel" in match.group(1)


def test_every_commit_the_release_rulebook_makes_is_under_the_release_identity() -> None:
    """Red when a commit in ``docs/releasing.md`` names another address or name than the
    release identity, the AUR's included (#466: GitHub's no-reply address, never a
    personal one), or when the AUR step stops passing the identity explicitly."""
    if not (ROOT / "tools" / "release_export").is_dir() and not (ROOT / "docs" / "agents").is_dir():
        pytest.skip("the public copy ships no export tool to read the release identity from")
    from tools.release_export import shipped

    addresses = re.findall(r"user\.email='([^']*)'", RELEASING)
    names = re.findall(r"user\.name='([^']*)'", RELEASING)
    assert len(addresses) >= 2, "the release copy's commit and the AUR's should each pass the address"
    assert set(addresses) == {shipped.RELEASE_ADDRESS}
    assert set(names) == {shipped.RELEASE_NAME}
