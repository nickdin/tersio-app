"""Whether a model worked out which language it was hearing, and how that is said.

The twin of :mod:`scripts.wordscore`, which scores the other half of a
measurement.  *Hearing* is "did it get the words right"; this module is "did it
know what language they were in".  Both are asked of the same transcription and
both are answered against something written down before anyone spoke — the
script beside the clip there, the ``.lang`` label beside the clip here.

**A detection is only scorable where both halves exist.**  A run given a fixed
``--language`` makes Whisper skip detection and repeat the setting back, and a
clip with no ``.lang`` sidecar has no yardstick to be scored against.  Either
one means *the question cannot be asked*, which is not the same as a miss —
:func:`hit` answers ``None`` for both, and every caller has to say something
other than a number.

**Its own module** so the line printed while a run is going and the line in the
report afterwards come from the same place.  They drifted apart once on the rule
that matters most: a confidence is a measurement only where ``detected`` is
true, so a locked line shows a language and no number, never a bare 1.0.

The records it reads are the ones :mod:`scripts.bench_models` writes to
``bench/results.jsonl``, plain dicts, which is why every field is fetched with
``.get`` — a file written before a field existed still renders.
"""

from __future__ import annotations

from dataclasses import dataclass

from scripts.clipstore import Clip

#: What a record from before the language report existed says.  Its own wording
#: rather than "no language reported", because the two are different facts: this
#: one is a run that never asked, and reading it as the model's answer would
#: blame the model for a field the run never requested.
NOT_MEASURED = "language not measured"


@dataclass(frozen=True)
class DetectionScore:
    """How often detection agreed with the label, and how often it was asked.

    ``scored`` of zero means the question could not be asked at all, and is why
    this is a pair rather than a rate: a ``0/0`` rendered as 0% reads as a
    detection that failed everywhere, and a ``12/12`` on a locked run reads as a
    perfect detection that never happened.
    """

    hits: int
    scored: int


def hit(record: dict, clip: Clip | None) -> bool | None:
    """Did this measurement's detected language match the clip's own label?

    ``None`` means the question cannot be asked — the run did not detect, or the
    clip carries no ``.lang`` label.  Answering it anyway would invent the
    yardstick the answer was measured against, so the ``✗`` on a line and the
    score in the table both come through here rather than each deciding for
    itself what counts.
    """
    if clip is None or not clip.language or not record.get("detected"):
        return None
    return record.get("language") == clip.language


def score(pairs: list[tuple[Clip, dict]]) -> DetectionScore:
    """Add up the detections in *pairs*, counting only the scorable ones.

    *pairs* is each measurement beside the clip it measured.  The denominator
    counts only the clips the question could be asked of, so a group of twelve
    clips of which two were scorable scores out of two and says so.
    """
    verdicts = [
        answer for clip, record in pairs if (answer := hit(record, clip)) is not None
    ]
    return DetectionScore(hits=sum(verdicts), scored=len(verdicts))


def note(record: dict, clip: Clip | None, emphasis: str = "**") -> str:
    """What one measurement says about the language, as a phrase for its line.

    The rule this exists to hold: **both fields or neither, never the confidence
    alone.**  A confidence is a measurement only where ``detected`` is true — a
    fixed language makes Whisper skip detection and answer 1.0 whatever was said
    — so a locked line shows the language and no number.

    ``✗`` marks a detection that disagrees with the language the clip was
    actually read in, and only where that label exists: marking an unlabelled
    clip would invent the answer it was marked against.

    *emphasis* wraps the language code.  The report is markdown and wants
    ``**sv**``; the terminal line wants ``sv`` and passes ``""``.
    """
    if "language" not in record:
        return NOT_MEASURED
    language = record["language"]
    if language is None:
        return "no language reported"
    shown = f"{emphasis}{language}{emphasis}"
    if not record.get("detected"):
        return f"language locked to {shown}"
    confidence = record.get("confidence")
    # `bool` subclasses `int`, so a stray `true` in the results file would
    # otherwise print as a confidence of 1.00.
    is_number = isinstance(confidence, (int, float)) and not isinstance(confidence, bool)
    sureness = (
        f", confidence {confidence:.2f}" if is_number else ", no confidence reported"
    )
    miss = " ✗" if hit(record, clip) is False else ""
    return f"heard {shown}{sureness}{miss}"


__all__ = ["DetectionScore", "NOT_MEASURED", "hit", "note", "score"]
