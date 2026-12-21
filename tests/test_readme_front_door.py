"""Evidence for ticket #143 that could fail (findings #234, #235, #236, #237).

#143 rewrote ``README.md`` as the public front door and added ``LICENSE``.
#357 added the own-server check to its account of what leaves the machine.  Its
closing comment checked the result by substring, by a count and by reading
code, none of which fails when the thing it guards is broken.  Every check here
reads a file as text and fails when its input is changed.  No network, no
process, no desktop.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
README = (REPO / "README.md").read_text(encoding="utf-8")

#: The four first-screen paragraphs, copied verbatim from GitHub issue #125's
#: resolution comment (2026-09-28), in #125's order.  Copied here, not fetched:
#: nothing in the suite touches the network.  The third gained one clause when
#: the revision was released, worded by Nicklas on 2026-12-14 (GitHub issue
#: #640): "; so does a text you mark and ask Tersio to revise, whoever wrote it".
ISSUE_125_PARAGRAPHS = (
    "**Tersio is dictation for Linux that cleans what you said to a profile of "
    "your own and shows you how often it gets it right.**",
    "Press a key, talk, finish. The text appears in a small box in the corner of "
    "the screen, with a button that copies it.",
    "Your voice never leaves the machine. The words do, only when you press the "
    "cleaned key or the translate key, and only to the cleanup service you set "
    "up; so does a text you mark and ask Tersio to revise, whoever wrote it. "
    "Raw mode never "
    "touches the network. Tersio keeps a record of every dictation on your disk, "
    "and nowhere else.",
    "Tersio is at 0.x. Its author dictates with it every day on Hyprland; it is "
    "published so it can work for you too, with no promise of support. Issues and "
    "pull requests are open. Raw dictation hears any language Whisper knows, "
    "among those you allow; cleaning is Swedish and English for now, built so a "
    "third language is possible, and a translate key takes Swedish in and gives "
    "English out.",
)

SECTIONS = (
    "Install",
    "Using it",
    "Cleaning",
    "The mirror and how to help",
    "Desktops",
    "The name",
    "Licence",
)

#: The standard MIT text as the SPDX licence list gives it, with the one line
#: that names the holder left as a slot: it is the only line a project may change.
MIT_WITH_HOLDER_SLOT = """MIT License

{holder}

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""


def _paragraphs(text: str) -> list[str]:
    """The blocks of ``text`` between blank lines, without the title line."""
    blocks = [block.strip() for block in text.split("\n\n")]
    return [block for block in blocks if block and not block.startswith("# ")]


def _outside_code_fences(text: str) -> str:
    return re.sub(r"```.*?```", "", text, flags=re.DOTALL)


# --- #235: the opening, by position ------------------------------------------


def test_the_readme_opens_with_issue_125s_four_paragraphs_in_order() -> None:
    assert tuple(_paragraphs(README)[:4]) == ISSUE_125_PARAGRAPHS


def test_the_readme_headings_are_the_seven_sections_in_order() -> None:
    headings = re.findall(r"^## (.+)$", _outside_code_fences(README), flags=re.MULTILINE)
    assert tuple(headings) == SECTIONS


# --- #236: what left the README, what stayed in the code ----------------------


def test_the_readme_says_neither_not_a_product_nor_the_old_programs_name() -> None:
    lowered = README.lower()
    assert "not a product" not in lowered
    assert "dikta" not in lowered


def test_the_one_way_rule_is_still_in_the_agent_instructions() -> None:
    claude = (REPO / "CLAUDE.md").read_text(encoding="utf-8")
    assert "The reuse goes one way and only one way" in claude


def test_the_copied_files_name_the_old_program_at_their_top() -> None:
    for name in ("tersio/cleanup.py", "tersio/config.py"):
        top = "\n".join((REPO / name).read_text(encoding="utf-8").splitlines()[:10])
        assert "Dikta" in top, name


# --- #237: the licence body, not only its holder line -------------------------


def test_the_licence_is_the_standard_mit_text_with_nicklas_as_holder() -> None:
    holder = "Copyright (c) 2026 Nicklas"
    licence = (REPO / "LICENSE").read_text(encoding="utf-8")
    assert licence == MIT_WITH_HOLDER_SLOT.format(holder=holder)


# --- #234: commands and tray labels the README names exist --------------------


def _run_sh_subcommands_accepted() -> set[str]:
    source = (REPO / "tersio" / "__main__.py").read_text(encoding="utf-8")
    return set(re.findall(r'argv\[0\] == "([a-z-]+)"', source))


def _prompt_flags_accepted() -> set[str]:
    source = (REPO / "tersio" / "prompt_cli.py").read_text(encoding="utf-8")
    return set(re.findall(r'add_argument\(\s*"(--[a-z-]+)"', source))


def _install_flags_accepted() -> set[str]:
    source = (REPO / "install.sh").read_text(encoding="utf-8")
    return set(re.findall(r"^\s+(--[a-z-]+)\) [A-Z_]+=", source, flags=re.MULTILINE))


def test_every_run_sh_subcommand_the_readme_names_is_accepted() -> None:
    named = set(re.findall(r"\./run\.sh ([a-z-]+)", README))
    assert named, "the README names no ./run.sh subcommand, so this check reads nothing"
    assert named <= _run_sh_subcommands_accepted()


def test_every_prompt_flag_the_readme_names_is_accepted() -> None:
    lines = [line for line in README.splitlines() if "./run.sh prompt" in line]
    named = {flag for line in lines for flag in re.findall(r"--[a-z-]+", line)}
    assert named, "the README names no ./run.sh prompt flag, so this check reads nothing"
    assert named <= _prompt_flags_accepted()


def test_every_install_flag_the_readme_names_is_accepted() -> None:
    named = set(re.findall(r"\./install\.sh (--[a-z-]+)", README))
    assert named, "the README names no ./install.sh flag, so this check reads nothing"
    assert named <= _install_flags_accepted()


def test_every_tray_label_the_readme_quotes_is_a_label_the_tray_has() -> None:
    from tersio import tray

    labels = {
        tray.PAUSE_LABEL,
        tray.RESUME_LABEL,
        tray.QUIT_LABEL,
        tray.MIRROR_LABEL,
        tray.CLEANUP_OFF_LABEL,
        tray.CLEANUP_OFF_REVISION_LABEL,
        tray.FINISH_LABEL,
        tray.FINISH_INSTRUCTION_LABEL,
        tray.PROFILES_LABEL,
        tray.SET_UP_CLEANUP_LABEL,
    }
    paragraph = next(p for p in _paragraphs(README) if p.startswith("**The tray icon**"))
    quoted = re.findall(r"\*\*(.+?)\*\*", paragraph)[1:]
    assert quoted, "the tray paragraph quotes no label, so this check reads nothing"
    assert set(quoted) <= labels


# --- #357: the own-server check, named among what leaves the machine ---------

#: The sentence GitHub issue #357's decision (2026-11-30) asked for: the README
#: names the request the own-server engine sends to learn whether the server
#: answers.  What the request is, ``tests/test_own_server.py`` pins.
OWN_SERVER_CHECK_SENTENCE = (
    "With the own server, Tersio asks it `GET <address>/models` at start-up, "
    "each time the tray menu opens and before each cleaned dictation, to show "
    "whether it answers; the request carries the stored password, if one is set, "
    "and never any words."
)


def test_the_readme_names_the_own_server_check() -> None:
    assert OWN_SERVER_CHECK_SENTENCE in README


# --- #640: the revision, the fourth reason to connect out --------------------

#: The sentence ADR-0015 asked for when the revision was released (GitHub issue
#: #640): the README names the revision among what leaves the machine, and says
#: the marked text is sent as it is, whoever wrote it.
REVISION_SENTENCE = (
    "To revise a text you marked and asked Tersio to change, Tersio sends the "
    "text as it is, whoever wrote it, with the words of your instruction and "
    "Tersio's own revision prompt, to the same service as cleanup; your voice "
    "stays here."
)


def test_the_readme_names_the_revision_among_what_leaves() -> None:
    """Breaks if the README drops the fourth reason ADR-0005 and ADR-0015 name,
    or softens "whoever wrote it"."""
    assert REVISION_SENTENCE in README
