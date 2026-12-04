"""Which transcription the cleanup bench feeds a variant — the one rule, and its one home.

**A case is the transcription Tersio would really produce for that candidate**
(GitHub issue #303, decided by Nicklas 2026-11-01).  A language-detecting
candidate (``Candidate.detects_language``) is fed its ``auto`` run; a Swedish
fine-tune is fed its ``sv`` run, because Tersio loads its Swedish model locked
to Swedish.  Among the records of that setting the newest wins — the results
file is only ever appended to.  A record with no ``language_setting`` counts as
``sv``, which is :func:`scripts.bench_models.language_setting`'s rule and is
read through it, never repeated here.

The run (:func:`scripts.bench_cleanup.cases_for`) and the report
(:func:`scripts.bench_cleanup_report.render_report`) both ask this module, so the
cases a run pays for and the cases the report compares old scores against cannot
disagree.  Before #303 the newest record won whatever its setting, and a later
Swedish-locked re-run of ``stock-small`` hid the English clips' detecting run.
"""

from __future__ import annotations

from scripts.bench_candidates import BY_KEY
from scripts.bench_models import language_setting

#: The setting of a run that lets Whisper detect the language — the value
#: ``scripts.bench_models`` writes for ``--language auto``.
DETECTING_SETTING = "auto"

#: The setting of a run that locks Whisper to Swedish.
LOCKED_SETTING = "sv"


class UnknownCandidate(ValueError):
    """A variant names a transcribing candidate that is not in the line-up."""


def setting_for(candidate: str) -> str:
    """The ``language_setting`` a cleanup case for *candidate* is taken from.

    Raises
    ------
    UnknownCandidate
        If *candidate* is not in the line-up.  Which setting it runs under is
        unknowable then, and guessing one would feed the cleanup a transcription
        Tersio never produced and say nothing about it.
    """
    known = BY_KEY.get(candidate)
    if known is None:
        raise UnknownCandidate(
            f"unknown transcribing candidate {candidate!r} — known: {', '.join(BY_KEY)}"
        )
    return DETECTING_SETTING if known.detects_language else LOCKED_SETTING


def picked_records(records: list[dict], candidate: str) -> dict[str, dict]:
    """Each clip's case record for *candidate*: the newest of the setting it needs.

    Keyed by clip id.  A clip with no record of that setting is absent, and the
    caller says so (:func:`scripts.bench_cleanup.skipped_clips`) instead of
    quietly using a record of the other setting.
    """
    wanted = setting_for(candidate)
    picked: dict[str, dict] = {}
    for record in records:
        if (
            record.get("kind") == "clip"
            and record.get("candidate") == candidate
            and language_setting(record) == wanted
        ):
            picked[record.get("clip", "")] = record
    return picked


__all__ = [
    "DETECTING_SETTING",
    "LOCKED_SETTING",
    "UnknownCandidate",
    "picked_records",
    "setting_for",
]
