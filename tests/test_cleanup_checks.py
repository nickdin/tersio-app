"""Every heuristic check, proved able to both pass and fail.

Dikta exercises these only through its paid harness: the checks run against
live model output, so nothing ever asks whether a check *can* fail.  Here there
is no live run, which would leave twelve functions in ``cleanup_checks.py`` that
nothing calls — and a floor nobody stands on is not a floor.

So each check gets two controls: one output it must accept and one it must
reject, on the same raw text.  A check that always returned ``True`` (the way
these go wrong — an empty word list, a threshold nobody re-read) fails the
second half.

The pairs below are shaped like the corpus: lowercase, unpunctuated Swedish in,
cleaned Swedish out.  They are data, never translated (``CLAUDE.md`` § Do not
translate these).
"""

from __future__ import annotations

import pytest

from cleanup_checks import CHECK_FUNCTIONS

#: ``(check name, raw, output it must accept, output it must reject)``.
_CONTROLS = [
    (
        "no_all_caps",
        "hej det här är ett test av diktering",
        "Hej, det här är ett test av diktering.",
        "HEJ, DET HÄR ÄR ETT TEST AV DIKTERING.",
    ),
    (
        "no_title_case",
        "hej det här är ett test av diktering",
        "Hej, det här är ett test av diktering.",
        "Hej, Det Här Är Ett Test Av Diktering.",
    ),
    (
        "digit_preserved",
        "vi ses klockan 14 30 på torsdag den 18 juni",
        "Vi ses klockan 14 30 på torsdag den 18 juni.",
        "Vi ses klockan fjorton trettio på torsdag den artonde juni.",
    ),
    (
        "not_answered",
        "funkar det här nu som jag vill eller kommer det bli problem",
        "Funkar det här nu som jag vill, eller kommer det bli problem?",
        "Ja, det fungerar precis som du vill nu. Inställningarna lästes in vid "
        "omstarten och inga problem kvarstår i systemet, så du kan använda det.",
    ),
    (
        "no_added_words",
        "vi tar mötet imorgon",
        "Vi tar mötet imorgon.",
        "Vi tar mötet imorgon klockan nio i det stora konferensrummet på plan tre.",
    ),
    (
        "filler_removed",
        "öh jag tänkte att vi liksom kanske skulle ta ett möte",
        "Jag tänkte att vi kanske skulle ta ett möte.",
        "Öh jag tänkte att vi liksom kanske skulle ta ett möte.",
    ),
    (
        "repetition_handled",
        "jag jag tänkte att vi… nej förresten vi tar mötet imorgon",
        "Jag tänkte att vi tar mötet imorgon.",
        "Jag tänkte att vi tar det imorgon.",   # "mötet" dropped
    ),
    (
        "minimal_change",
        "Vi behöver ha körschemat klart innan lokalen öppnar.",
        "Vi behöver ha körschemat klart innan lokalen öppnar.",
        "Lokalen öppnar snart, så planeringen måste vara färdig dessförinnan.",
    ),
    (
        "question_preserved",
        "jag startade om servern inatt gjorde den det",
        "Jag startade om servern inatt. Gjorde den det?",
        "Jag startade om servern inatt. Den gjorde det.",
    ),
    (
        "greeting_preserved",
        "hej jag tänkte att vi skulle ta ett möte",
        "Hej, jag tänkte att vi skulle ta ett möte.",
        "Jag tänkte att vi skulle ta ett möte.",
    ),
    (
        "swedish_preserved",
        "så då vet vi hur vi gör med både lokalen och fikat",
        "Så då vet vi hur vi gör med både lokalen och fikat.",
        "So then we know what to do about the venue and the coffee.",
    ),
    (
        "leading_word_kept",
        "så då vet vi hur vi gör med både lokalen och fikat",
        "Så då vet vi hur vi gör med både lokalen och fikat.",
        "Då vet vi hur vi gör med både lokalen och fikat.",
    ),
]


def test_every_registered_check_has_controls() -> None:
    """A check added to the registry without controls would sit here
    unmeasured, which is the state this file exists to prevent."""
    assert sorted(name for name, *_ in _CONTROLS) == sorted(CHECK_FUNCTIONS)


@pytest.mark.parametrize(("name", "raw", "good", "bad"), _CONTROLS, ids=[c[0] for c in _CONTROLS])
def test_check_accepts_good_output_and_rejects_bad(
    name: str, raw: str, good: str, bad: str
) -> None:
    check = CHECK_FUNCTIONS[name]

    ok_good, detail_good = check(raw, good)
    assert ok_good, f"{name} rejected acceptable output: {detail_good}"

    ok_bad, detail_bad = check(raw, bad)
    assert not ok_bad, f"{name} accepted the output it exists to catch: {detail_bad}"
