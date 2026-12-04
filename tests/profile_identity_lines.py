"""Hand-built record lines for the profile-identity tests (GitHub issue #385).

Lines are written the way :mod:`tersio.emplog` writes them, with the profile's
``"id"`` under the test's control: present, ``null`` or **absent**, which is how
every line written before #385 reads.
"""
from __future__ import annotations

import json
from pathlib import Path

#: Passed as ``profile_id`` to leave the ``"id"`` key out of the line altogether.
class _Absent:
    def __repr__(self) -> str:
        return "ABSENT"


ABSENT = _Absent()

DIALS = {"polish": 1, "written_language": 1, "freedom": 0, "structure": 0, "emoji": 0}


def line(
    day: str,
    name: str,
    profile_id: object = ABSENT,
    *,
    seq: int = 0,
    dials: dict | None = None,
    additions: tuple[str, str] = ("", ""),
) -> str:
    """One dictation line for *name* on *day* (``YYYY-MM-DD``); no verdict line."""
    profile: dict = {"name": name}
    if profile_id is not ABSENT:
        profile["id"] = profile_id
    profile.update(DIALS if dials is None else dials)
    profile["addition_swedish"], profile["addition_english"] = additions
    return json.dumps(
        {
            "timestamp": f"{day}T10:00:{seq:02d}.000+00:00",
            "mode": "cleaned",
            "outcome": "boxed_cleaned",
            "raw_text": "raw",
            "cleaned_text": "cleaned",
            "profile": profile,
            "cleanup_provider": "anthropic",
            "cleanup_model": "some-model",
            "whisper_model": "w",
            "language": "sv",
            "audio_peak": 0.4,
        },
        ensure_ascii=False,
    )


def write(path: Path, lines: list[str]) -> Path:
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def without_id_lines() -> list[str]:
    """Histories whose lines have no ``"id"`` key or ``"id": null``, one history
    per name: one version, several versions with a change back, dials unknown."""
    no_polish = {k: v for k, v in DIALS.items() if k != "polish"}
    return [
        line("2026-11-01", "Plain", seq=1),
        line("2026-11-02", "Plain", None, seq=2),
        line("2026-11-03", "Plain", seq=3),
        line("2026-11-01", "Moving", seq=4),
        line("2026-11-02", "Moving", None, seq=5),
        line("2026-11-04", "Moving", None, seq=6, dials={**DIALS, "polish": 2}),
        line("2026-11-06", "Moving", seq=7),
        line("2026-11-08", "Moving", None, seq=8, additions=("mine", "")),
        line("2026-11-01", "Blind", seq=9, dials=no_polish),
        line("2026-11-02", "Blind", None, seq=10, dials=no_polish),
        line("2026-11-01", "BlindMoving", seq=11, dials=no_polish),
        line("2026-11-05", "BlindMoving", None, seq=12),
    ]
