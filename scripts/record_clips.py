"""Record the test clips the model comparison is decided on, in either language.

Run it with::

    .venv/bin/python -m scripts.record_clips                  # Swedish
    .venv/bin/python -m scripts.record_clips --language en    # English

It puts a short script on screen, Nicklas reads it aloud, and the recording is
saved to ``clips/`` (gitignored) with the script beside it as the text he was
supposed to have said, and the language beside that.
:mod:`scripts.bench_models` then transcribes the same clips with every candidate
model, so the models are compared on identical audio instead of on a fresh
sentence each.

**Both languages go in one directory**, numbered on from each other, because
that is what puts them in one bench run and one report — and reading both
languages in one table is exactly what the choice of a single model for both
turns on (GitHub issue #14).  What keeps them apart is the ``.lang`` sidecar
:mod:`scripts.clipstore` writes, not a directory each.

The scripts themselves live in :mod:`scripts.clip_corpus`, one list per
language.  Read that module's warning before touching one.

**Why the clips carry the language they were read in.**  Added 2026-08-22 with
English dictation.  Whisper reports which language it thinks it heard, and that
report is worth nothing on its own: a report saying "this model heard Swedish"
is only a measurement next to a clip that was read in Swedish.  The label is the
yardstick for detection, exactly as the script is the yardstick for hearing.

**Why he reads a script instead of improvising** — his call, 2026-08-19.  Two
things follow from it, and only one of them was the point.  The one he asked
for: nothing has to be invented at the microphone or remembered afterwards.
The one that matters more: every clip now has an **exact** yardstick, so
"misheard word" stops being a judgement call and becomes a comparison against a
line of text that was written before anyone spoke.

**What it costs, stated because it is a real cost.** Read speech is not
spontaneous speech — it is more evenly paced, better articulated, and lighter on
false starts and self-interruptions than the dictation Tersio will really carry.
So these clips make every model look slightly better than it will be in use.
They still rank the models against each other, which is what Phase 3 is for, and
Phase 6's pilot is where real dictation gets its say.

**Why his voice and not a public corpus.** The plan's acceptance criterion asks
which model hears *him* correctly.  A benchmark on someone else's clean studio
recordings would answer a different question, and answer it in a way that looks
authoritative.

**Why the clips are kept rather than transcribed on the spot.** Comparing five
models means transcribing the same audio five times.  If each model heard a
different sentence, every difference between them could be the sentence rather
than the model.

Nothing here reaches the network, and the clips never leave this machine.
"""

from __future__ import annotations

import argparse
import logging
import sys
import textwrap
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from scripts.clip_corpus import SCRIPTS_BY_LANGUAGE
from scripts.clipstore import (
    DEFAULT_CLIPS_DIR,
    Clip,
    ClipError,
    load_clips,
    next_clip_number,
    write_clip,
)
from tersio.audio import Recorder, RecorderError, list_input_device_names
from tersio.pipeline import QUIET_PEAK

logger = logging.getLogger("tersio")

EXIT_OK = 0
EXIT_FAILURE = 1

#: The language a session records unless told otherwise.  Swedish, because it is
#: what the model choice was made on.
DEFAULT_LANGUAGE = "sv"

#: What a clip with no ``.lang`` sidecar was read in.  Its own constant rather
#: than :data:`DEFAULT_LANGUAGE`, which it happens to equal today: this one is a
#: closed fact about clips recorded before 2026-08-22 and can never change,
#: while the default is a preference that can.  Tying them together would make
#: a future ``DEFAULT_LANGUAGE = "en"`` silently reread every old Swedish clip
#: as English.
_UNLABELLED_LANGUAGE = "sv"

#: Under this, there is not enough speech in the clip for a transcription to say
#: anything about a model, so the session offers a redo rather than saving it.
MIN_USEFUL_SECONDS = 1.5

#: A script of this many words or fewer is a deliberate one-or-two-word command,
#: and :data:`MIN_USEFUL_SECONDS` applies to it as :data:`MIN_SHORT_SECONDS`
#: instead.  Those commands are the suspected weak spot for language detection
#: (spec #15) and so have to be measurable: a two-word reading is under a second
#: of speech, the 1.5 s floor would reject every honest one, and the redo loop
#: has no way out but quitting the session.
SHORT_SCRIPT_WORDS = 4

#: The floor for a short-command script.  Still a floor rather than none at all,
#: because a key pressed and released by accident produces a fraction of that
#: and must not be saved as a measurement.
MIN_SHORT_SECONDS = 0.4

def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="scripts.record_clips",
        description="Record short clips, in Swedish or English, for the model comparison.",
    )
    parser.add_argument(
        "--language",
        default=DEFAULT_LANGUAGE,
        help=f"which language's scripts to read out (default: {DEFAULT_LANGUAGE}; "
        f"available: {', '.join(SCRIPTS_BY_LANGUAGE)})",
    )
    parser.add_argument(
        "--count",
        type=int,
        default=None,
        help="how many clips to record this session (default: every script in "
        "the chosen language, once)",
    )
    parser.add_argument(
        "--dir",
        type=Path,
        default=DEFAULT_CLIPS_DIR,
        help=f"where to save them (default: {DEFAULT_CLIPS_DIR})",
    )
    parser.add_argument(
        "--device",
        default="",
        help="microphone name to record from (default: whatever the system uses)",
    )
    parser.add_argument(
        "--list-devices",
        action="store_true",
        help="print the microphone names this machine offers, then exit",
    )
    return parser.parse_args(argv)


def _ask(message: str) -> str | None:
    """Show *message* and read a line.  ``None`` means the user wants out."""
    try:
        answer = input(message)
    except EOFError:
        # stdin closed — a pipe, or Ctrl+D. That is a quit, not a crash.
        print()
        return None
    if answer.strip().lower() in ("q", "quit", "exit"):
        return None
    return answer


def minimum_seconds(script: str) -> float:
    """How much speech a reading of *script* must hold to be worth keeping.

    The floor exists to catch a reading that never happened — a key pressed by
    accident, or a microphone that captured the room.  How long an honest
    reading is depends entirely on the script, so a single number cannot serve
    both a five-line paragraph and the word "Stop".
    """
    return (
        MIN_SHORT_SECONDS
        if len(script.split()) <= SHORT_SCRIPT_WORDS
        else MIN_USEFUL_SECONDS
    )


def scripts_already_read(clips: list[Clip], language: str) -> int:
    """How many of *language*'s scripts the clips in a directory have used up.

    Counted per language rather than per directory, so the first English clip
    reads the first English script however many Swedish ones came before it.

    An **unlabelled** clip counts as :data:`_UNLABELLED_LANGUAGE`.  That is a
    fact about this module rather than a guess about the audio: it offered the
    Swedish list and nothing else until 2026-08-22, and it has written a
    ``.lang`` sidecar beside every clip since.  :mod:`scripts.clipstore`
    deliberately does not make this assumption — the bench reports an unlabelled
    clip as unlabelled, because there the label is a yardstick and inventing one
    would invent a result.
    """
    return sum(
        1
        for clip in clips
        if clip.language == language
        or (clip.language is None and language == _UNLABELLED_LANGUAGE)
    )


@dataclass(frozen=True)
class Recorded:
    """One finished clip, and whether the session should carry on after it."""

    audio: np.ndarray
    keep_going: bool


def _show_script(position: int, total: int, script: str) -> None:
    """Put the script on screen, wrapped and set off from the prompts.

    *position* counts within this session rather than across the directory, so
    a second session adding clips still says "1 of 6" and not "7 of 6".

    Wrapped narrow on purpose: a line he has to track across a wide terminal is
    a line he stumbles over, and a stumble costs a re-recording.
    """
    print(f"\nClip {position} of {total} — read this out loud:\n")
    for line in textwrap.wrap(script, width=64):
        print(f"    │ {line}")
    print()


def _record_one(recorder: Recorder, position: int, total: int, script: str) -> Recorded | None:
    """Record one reading of *script*, redoing it until he is happy.

    Returns ``None`` if he quit before there was anything to save.  The redo
    loop lives here rather than in the caller because a redo replaces the
    recording without consuming a clip number — a clip he rejected should not
    leave a hole in the numbering.

    Quitting at the *stop* prompt still saves the clip, following
    :mod:`tersio.dictate_cli`: he has already read it out, and throwing the
    recording away because of which key ended it would be the wrong reading of
    ``q``.
    """
    while True:
        _show_script(position, total, script)
        if _ask("  Enter to start recording, q to stop here ") is None:
            return None

        recorder.start()
        stop_answer = _ask("  recording — Enter to stop ")
        audio = recorder.stop()

        if audio is None or len(audio) == 0:
            print("  nothing was captured. Is the right microphone selected?")
            if stop_answer is None:
                return None
            continue

        seconds = len(audio) / recorder.sample_rate
        # The peak is printed on every clip rather than only on a rejected one:
        # a capture gain drifts downwards, and a number that appears only on
        # failure cannot be watched doing it.
        peak = float(np.abs(audio).max())
        print(f"  {seconds:.1f} s captured, peak {peak:.2f}.")

        if stop_answer is None:
            print("  keeping it and stopping here.")
            return Recorded(audio=audio, keep_going=False)

        if peak < QUIET_PEAK:
            print(
                f"  That peaked at {peak:.3f}, under {QUIET_PEAK:.2f} — the "
                "microphone's input level is wrong, not the reading. Raise it in "
                "the system sound settings and record this one again."
            )
            continue

        floor = minimum_seconds(script)
        if seconds < floor:
            print(
                f"  That is under {floor:.1f} s — too short to tell "
                f"one model from another. Recording it again."
            )
            continue

        # A reading that strayed from the script has to be redone rather than
        # kept: the stored script is what every model's transcription is judged
        # against, so a clip that does not match it makes every model look wrong.
        keep = _ask("  Enter to keep it, r to read it again if you strayed ")
        if keep is None:
            return Recorded(audio=audio, keep_going=False)
        if keep.strip().lower() in ("r", "redo", "om"):
            continue
        return Recorded(audio=audio, keep_going=True)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stderr,
    )
    args = _parse_args(argv)

    if args.list_devices:
        names = list_input_device_names()
        if not names:
            print("no microphones found")
            return EXIT_FAILURE
        for name in names:
            print(name)
        return EXIT_OK

    language = args.language.strip().lower()
    scripts = SCRIPTS_BY_LANGUAGE.get(language)
    if scripts is None:
        print(
            f"no scripts are written for {args.language!r}. Available: "
            f"{', '.join(SCRIPTS_BY_LANGUAGE)}. Add a list to SCRIPTS_BY_LANGUAGE "
            f"in scripts/clip_corpus.py to record another language."
        )
        return EXIT_FAILURE

    count = len(scripts) if args.count is None else args.count
    if count < 1:
        print(f"--count must be at least 1, not {count}")
        return EXIT_FAILURE

    # Which script to start from, and nothing more.  An unreadable file left in
    # the directory by some earlier session must not stop him recording new
    # clips: the reading is the expensive part, and the worst this costs is
    # repeating a script he has already read.  Same reasoning as the end-of-
    # session count below, which is also allowed to fail without taking the
    # session with it.
    try:
        already_read = scripts_already_read(load_clips(args.dir), language)
    except ClipError as exc:
        logger.warning(
            "the existing clips could not be counted, so this session starts "
            "from the first %s script and may repeat one you have read: %s",
            language,
            exc,
        )
        already_read = 0

    start_number = next_clip_number(args.dir)
    print(
        f"\nRecording {count} {language} clip(s) into {args.dir}, starting at "
        f"clip-{start_number:02d}.\n"
        "Each clip is a short script to read out loud. Read it the way you would "
        "say it,\nnot the way you would perform it — an ordinary voice at an "
        "ordinary pace is what\nthese models will really get. Type q at any "
        "prompt to stop.\n"
    )

    recorder = Recorder(device_name=args.device)
    written = 0
    try:
        for offset in range(count):
            number = start_number + offset
            # Indexed by how many of this language's scripts have already been
            # read, so a second session carries on where the first stopped
            # rather than re-recording script 1 under a new clip number — which
            # would mean a script added after a round of clips could never be
            # reached.  Wrapping round is deliberate: recording past the end of
            # the list repeats it instead of failing.
            script = scripts[(already_read + offset) % len(scripts)]
            try:
                result = _record_one(recorder, offset + 1, count, script)
            except RecorderError as exc:
                logger.error("%s", exc)
                return EXIT_FAILURE
            if result is None:
                break
            try:
                clip = write_clip(args.dir, number, result.audio, script, language=language)
            except ClipError as exc:
                logger.error("%s", exc)
                return EXIT_FAILURE
            written += 1
            print(f"  saved {clip.wav_path.name} ({clip.seconds:.1f} s)")
            if not result.keep_going:
                break
    except KeyboardInterrupt:
        print()
    finally:
        recorder.close()

    # Said before anything else is attempted, because it is the one line that
    # confirms his readings reached the disk. Counting them can still fail —
    # any unreadable sidecar in the directory raises — and losing the
    # confirmation to an unrelated file's problem would be the wrong failure.
    print(f"\n{written} clip(s) recorded this session.")

    # Counted per language rather than per directory: four Swedish clips say
    # nothing about whether English has been measured, and the whole point of
    # sharing the directory is that the two sets sit side by side in it.
    try:
        total = scripts_already_read(load_clips(args.dir), language)
    except ClipError as exc:
        logger.error("the clips are saved, but they could not be counted: %s", exc)
        return EXIT_FAILURE
    print(f"{total} {language} clip(s) in {args.dir} in total.")

    if total < 4:
        print(
            f"The plan's criterion asks for at least four clips in his own voice, "
            f"per language. Run this again with --language {language} to add more."
        )
    else:
        # `--language auto` rather than the bare command: the default locks
        # Whisper to Swedish, which measures hearing but no detection at all.
        print("Next: .venv/bin/python -m scripts.bench_models --language auto")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
