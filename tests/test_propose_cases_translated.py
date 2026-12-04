"""``scripts/propose_cases.py`` never offers a translated dictation as a cleanup case (finding #313).

A translation has a Swedish raw text and an English cleaned text.  Proposed for
``tests/cleanup_corpus.py`` — the Swedish cleanup's committed bench standard —
it would be reviewed in good faith and committed as a Swedish cleanup case.
GitHub issue #298 and ADR-0011 keep Swedish-cleaned numbers apart from
translations; this script is the road from the record into that corpus.
"""
from __future__ import annotations

import json
from pathlib import Path

from scripts import propose_cases
from tersio import mirror
from tersio.emplog import VERDICT_EDITED


def _line(stamp: str, raw: str, cleaned: str, edited: str, **extra) -> str:
    dictation = {
        "timestamp": stamp, "mode": "cleaned", "outcome": "boxed_cleaned",
        "raw_text": raw, "cleaned_text": cleaned, "language": "sv",
        "cleanup_model": "m", "audio_peak": 0.4,
    } | extra
    verdict = {
        "timestamp": stamp, "kind": "verdict", "dictation": stamp,
        "verdict": VERDICT_EDITED, "reason": None, "edited_text": edited,
        "took_part": False,
    }
    return json.dumps(dictation, ensure_ascii=False) + "\n" + json.dumps(verdict, ensure_ascii=False) + "\n"


def _candidates(path: Path):
    entries, _ = propose_cases.candidates(mirror.read_record(path))
    return entries


def test_an_edited_translation_yields_no_candidate_and_an_edited_swedish_cleanup_beside_it_does(tmp_path):
    path = tmp_path / "r.jsonl"
    path.write_text(
        _line(
            "2026-11-01T10:00:00+00:00", "vi ses halv tre", "We meet at half past two.",
            "We meet at half past two.", mode="translated", target_language="en",
        )
        + _line(
            "2026-11-01T10:01:00+00:00", "vi ses halv tre", "Vi ses halv tio.",
            "Vi ses halv tre.",
        ),
        encoding="utf-8",
    )
    entries = _candidates(path)
    assert [e["raw"] for e in entries] == ["vi ses halv tre"]
    assert [e["cleaned"] for e in entries] == ["Vi ses halv tio."]
