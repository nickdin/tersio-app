"""A local part with no separator is matched only as a whole word (#433).

#396 made the whole local part a whole-word needle.  A local part of four or
more letters with no ``.``, ``_``, ``+`` or ``-`` also became its own one
"split part", and that plain copy matched inside longer words, so
``admin@example.org`` still refused "an administrator".  Where the one split
part equals the whole local part, only the whole-word needle stays.
"""
from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if not (ROOT / "tools" / "release_export").is_dir() and not (ROOT / "docs" / "agents").is_dir():
    pytest.skip("the public copy ships no export tool to test", allow_module_level=True)

from tools.release_export import gate  # noqa: E402

REFUSAL = "a personal address or a part of its name"
GOLDEN = ROOT / "tests" / "goldens" / "433-short-local-part-needles.txt"


def _needles(address: str) -> list[gate.Needle]:
    return gate.personal_needles(gate.History(((address, "Some Person"),)))


def _hits(tmp_path: Path, address: str, text: str) -> list[str]:
    (tmp_path / "note.md").write_text(text, encoding="utf-8")
    return gate.gate(tmp_path, ["note.md"], _needles(address), None)


@pytest.mark.parametrize(
    ("address", "word", "inside"),
    [
        ("info@example.org", "info", "information"),
        ("admin@example.org", "admin", "an administrator"),
        ("test@example.org", "test", "testing"),
        ("root@example.org", "root", "rooted"),
        ("user@example.org", "user", "username"),
    ],
)
def test_a_separatorless_local_part_passes_inside_a_longer_word(tmp_path, address, word, inside) -> None:
    assert _hits(tmp_path, address, inside) == []
    assert _hits(tmp_path, address, f"mail {word} today") == [f"note.md:1: {REFUSAL}"]


def test_admin_is_refused_as_a_word_and_passes_in_administrator(tmp_path) -> None:
    assert _hits(tmp_path, "admin@example.org", "an administrator") == []
    assert _hits(tmp_path, "admin@example.org", "ask admin") == [f"note.md:1: {REFUSAL}"]


@pytest.mark.parametrize(
    "text",
    ["write to admin@example.org", "Admin@Example.org.", "(admin@example.org)", "xadmin@example.org"],
)
def test_the_full_address_is_refused_wherever_it_appears(tmp_path, text) -> None:
    assert _hits(tmp_path, "admin@example.org", text) == [f"note.md:1: {REFUSAL}"]


def test_the_needle_list_of_a_separatorless_local_part_holds_it_only_as_a_whole_word() -> None:
    assert _needles("admin@example.org") == ["admin@example.org", gate.WholeWord("admin")]


def test_a_local_part_with_a_separator_keeps_its_split_parts_as_plain_needles() -> None:
    assert _needles("firstname.lastname@example.org") == [
        "firstname",
        "firstname.lastname@example.org",
        "lastname",
        gate.WholeWord("firstname.lastname"),
    ]


def test_the_split_parts_of_a_long_local_part_still_match_inside_words(tmp_path) -> None:
    assert _hits(tmp_path, "firstname.lastname@example.org", "a lastnamey thing") == [
        f"note.md:1: {REFUSAL}"
    ]


def test_a_trailing_separator_leaves_a_split_part_that_is_not_the_whole_local_part() -> None:
    # "admin+" splits into "admin" and "": the one long part is not the whole local part,
    # so it stays a plain needle exactly as before.
    assert _needles("admin+@example.org") == [
        "admin",
        "admin+@example.org",
        gate.WholeWord("admin+"),
    ]


def _golden_sections() -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current = ""
    for line in GOLDEN.read_text(encoding="utf-8").splitlines():
        if line.startswith("# "):
            current = line[2:]
            sections[current] = []
        else:
            sections[current].append(line)
    return sections


def test_a_short_local_part_is_unchanged_from_the_golden() -> None:
    sections = _golden_sections()
    assert list(sections) == ["bot@example.org", "ab.cd@example.org"]
    for address, expected in sections.items():
        assert [repr(needle) for needle in _needles(address)] == expected
