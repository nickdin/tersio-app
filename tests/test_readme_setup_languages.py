"""Evidence for ticket #257's README line: setup's third question is named.

`./run.sh setup` asks which languages the user speaks since #257, and the
README's paragraph on what leaves the machine is where a reader learns what
setup asks.  The line was applied by the wave at merge, because #262 owned
README that wave; this check fails when the sentence is reverted to its old wording.
"""

from __future__ import annotations

from pathlib import Path

README = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")


def _setup_sentence() -> str:
    """The README sentence that says what `./run.sh setup` asks."""
    for sentence in README.split(". "):
        if "`./run.sh setup` asks" in sentence:
            return sentence
    raise AssertionError("README no longer says what `./run.sh setup` asks")


def test_readme_says_setup_asks_which_languages_you_speak() -> None:
    assert "asks which languages you speak" in _setup_sentence()


def test_readme_says_changing_the_languages_needs_a_restart() -> None:
    assert "The same goes for the languages." in README
