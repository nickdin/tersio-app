"""Every dictation's audio, kept beside the log line it belongs to.

:mod:`tersio.emplog` writes what was *said*; this module keeps what was
*heard*.  A dictation that came back wrong can then be listened to instead of
remembered, which is the whole reason it exists: the review window and the eval
loop (later milestones) show a dictation, play it back, and ask what was meant.
Without the audio they can only show text that was already wrong, to a user who
cannot remember what he said three days ago.  GitHub issue #32.

**This reverses the trade** :mod:`tersio.emplog` made on 2026-08-19, and that
module's docstring used to state the cost of it out loud: "a dictation whose
transcription is wrong cannot be replayed against a different model later."
That cost was paid for by a pilot that only needed counts.  Correction needs the
sound.

Where the files live
--------------------
``~/.local/state/tersio/audio/`` — a directory **beside**
``empirics.jsonl``, not something written into it.  Two reasons, and the second
is the one that decided it: a WAV inside a JSON line would have to be base64,
which is a third larger and unplayable without a program to take it out again;
and every line of that file is read by eye and by ``wc -l``, which a megabyte of
base64 per line ends.  A directory of ordinary WAV files opens in any audio
player and in Dolphin.

The directory is mode 700 and every file mode 600, for the same reason the log
is: **this is Nicklas's voice**, one step less abstract than the text beside it.
It is nowhere near the repository and there is no path by which it could be.

**A directory that already exists is tightened rather than trusted.**
``mkdir(mode=0o700)`` sets the mode of a directory that call creates and says
nothing at all about one that is already there.  Restore ``~/.local/state/``
from a backup, or copy it between machines, and the directory can arrive at 0755
and stay that way for ever, after which these recordings are readable by
anything running as any user with a path into them.  So group and other are
taken off before anything is written; if they cannot be, that is announced and
the recording is kept anyway, because refusing would cost this dictation and
protect none of the ones already in the directory (GitHub issue #64).  A
``.part`` left behind by a crash has the same shape of hole — the mode passed to
:func:`os.open` applies only to a file that call creates — so the mode is set
again on the open handle.  Found by review 2026-08-23, GitHub issue #48.

How a file is joined to its log line
------------------------------------
By the log line's ``timestamp``, which is already the log's unique key —
:func:`tersio.emplog.write_verdict` joins a verdict to its dictation on exactly
that value, and its docstring holds the argument for why it can be trusted: the
log is append-only and written by one process, so no two lines share one.

So the *filename is the timestamp*, in ISO 8601 basic format::

    log line  2026-08-23T19:03:41.994+02:00
    audio     20260823T190341.994+0200.wav

**Derivable in both directions**, which is what the ticket asked for:
:func:`file_name` goes one way and :func:`stamp_from_name` comes back, and a
test pins the round trip.  Basic format rather than the timestamp verbatim
because the extended one carries colons; they are legal in a Linux filename and
awkward in every shell, on every FAT-formatted stick and on the far end of any
copy to Windows.  Nothing else is stored — no field is added to the log line,
because a second copy of a key is a copy that can disagree with the first.

**A missing file is normal.**  It means the audio was pruned, or was never
written — never that the dictation belongs to some other file.

What bounds the disk
--------------------
Audio at 16 kHz mono 16-bit is 32 000 bytes per second of speech, so a day of
heavy use is real disk::

    100 dictations/day × 11 s each  =  1 100 s  =  35 MB/day
    :data:`MAX_TOTAL_BYTES` (1 GiB) =  33 554 s  ≈  9.3 h of speech
                                    ≈  3 050 dictations at 11 s
                                    ≈  30 days at 100 dictations/day

Eleven seconds is measured rather than guessed: the 107 dictations in the log on
2026-08-23 mean 10.3 s, and the busiest day of them held 61.  A dictation is
capped at :data:`tersio.audio.MAX_RECORDING_S` (10 minutes), so no single file
can exceed 19.2 MB and the cap always holds at least 55 of the worst case.

**Two bounds, because they answer different questions**, and whichever bites
first wins:

* :data:`MAX_TOTAL_BYTES` bounds the *disk*.  An age limit alone does not — a
  week of unusually heavy use would blow past any size you had in mind.
* :data:`MAX_AGE_DAYS` bounds *how long Nicklas's voice is kept*.  A size cap
  alone does not: dictate rarely enough and a recording from a year ago is still
  sitting there.  Under light use this is the one that fires.

Both are constants rather than settings.  A dial here would be a question asked
of the user that the user has no way to answer better than this file does, and
:mod:`tersio.config` is already the largest module in the program.

Pruning bounds **the directory**, not the files in it that match a pattern.
Everything in it is Tersio's — nothing else writes there — and a bound that
skips what it does not recognise is not a bound.

**That reaches inside a subdirectory too**, at any depth.  A megabyte buried one
level down was invisible to the size cap until 2026-08-23, which is this same
sentence being broken by the thing it was written about (GitHub issue #47).  The
subdirectories themselves stay: removing a directory is not this module's job
and an empty one costs nothing.  **One exception, and it is deliberate** — a
symbolic link to a directory is not followed.  Deleting through one would delete
files that are not Tersio's, somewhere else on the disk entirely, which is a far
worse failure than a bound that misses them.

**A file that disappears while the sweep is reading the directory is skipped.**
Pruning after every dictation is exactly what makes two things touching this
directory at once ordinary, and until 2026-08-23 one vanished file cancelled the
whole sweep: four recordings past the age limit stayed on disk while the error
blamed the directory for being unreadable when it was not.  GitHub issue #46.

**When it runs: at every start, and after every dictation.**  A prune that only
follows a write bounds a directory that is still being written to, so the
promise ``docs/record.md`` makes — nothing older than 90 days — would hold for an
active user and for nobody else.  Stop dictating in March and March's recordings
are still there in September, because nothing came along to sweep them.  So
:func:`tersio.daemon.run` prunes this directory before it claims the hotkeys,
which is before the user can dictate anything into it.  A prune that fails there
says so **on screen** — the daemon builds its notifier above the prune for that
one reason (GitHub issue #54) — and Tersio starts anyway: a dictation is worth
more than a tidy directory, which is the same trade :func:`keep` makes at the
other end.  Decided by Nicklas on 2026-08-23, after a review found the age limit
was only ever a side effect of the next dictation.

Raw mode is kept too
--------------------
The raw hotkey's promise is that **nothing leaves the machine**, and a file on
this machine does not break it: no network call is made here, and the same
transcription of the same speech is already in ``empirics.jsonl``.  A raw
dictation that came back wrong is exactly as worth replaying as a cleaned one —
more so, in fact, because nothing rewrote it afterwards, so what the file holds
is what Whisper alone got wrong.  Confirmed by Nicklas on 2026-08-23 in GitHub
issue #32.

Failure semantics
-----------------
:func:`keep` **never raises**, and it is always called *after* the text has
reached the user.  Audio that cannot be written is not a reason to lose a
dictation.  The first failure in a run is announced through the caller's notify
callback and the rest are logged only — the same once-per-run budget, and the
same argument for it, that :mod:`tersio.emplog` uses: a full disk must cost one
card, not one per sentence.  The counter is this module's own, because "the log
line was not written" and "the sound was not kept" are different news.

**A tightening that fails is neither a failed write nor a failed prune.**  It
has an announcement and a once-per-run budget of its own, and the recording is
kept regardless: refusing would have lost real dictations to a hole that is
latent on this machine, and would have protected nothing, because what is
already in the directory is readable by whoever the mode says either way.
Decided by Nicklas on 2026-08-24; GitHub issue #64, which answers the same
question for :mod:`tersio.emplog` in the same breath.

**A failed write still runs the cleanup, and takes its own leftover with it.**
The one moment this directory most needs shrinking is a write that failed
because the disk is full, and returning early there was precisely the wrong
reflex.  It also left the half-written ``.part`` behind to hold the space that
had just run out, for up to :data:`MAX_AGE_DAYS`.  GitHub issue #44.

**A cleanup that cannot succeed announces itself too**, on a budget of its own.
A read-only directory stops *both* disk bounds at once, and until 2026-08-23 the
only trace of it was a log line nobody reads — a fallback that does not announce
itself, and a fallback is allowed only when it announces itself.  The
counter is separate from the write's for the same reason the write's is separate
from :mod:`tersio.emplog`'s: "the sound was not kept" and "the old sound could
not be cleared" are different news, and hearing one must not silence the other.
Announcing still never costs a dictation — the cleanup says so and returns.
GitHub issue #45.

Why not :mod:`scripts.clipstore`
--------------------------------
That module also writes 16 kHz mono WAVs, and the conversion arithmetic here is
the same eleven lines.  They are kept apart on purpose: ``clipstore`` is the
bench corpus's format — numbered stems, a ``.txt`` of what was meant and a
``.lang`` sidecar, all of it read back by :mod:`scripts.bench_models` — and it
lives under ``scripts/`` where the daemon must not reach.  The two change for
different reasons, which is the test for whether they should share a home:
two copies share one only when they must change for the same reason, and a
copy is cheaper than the wrong abstraction.
"""
from __future__ import annotations

import logging
import os
import stat
import threading
import time
import wave
from datetime import datetime
from pathlib import Path
from typing import Callable

import numpy as np

from tersio import emplog
from tersio.audio import SAMPLE_RATE
from tersio.exception_text import exception_text

logger = logging.getLogger(__name__)

#: The directory the audio lives in, beside ``empirics.jsonl`` rather than
#: inside it.
AUDIO_DIRNAME = "audio"

#: What every kept file is called after its timestamp.
SUFFIX = ".wav"

#: What a half-written file is called until it is complete.  A dictation is
#: written under this name and then renamed, so a file with the real suffix is
#: always a playable one — a crash or a full disk mid-write leaves a leftover
#: rather than a truncated WAV that an audio player opens and then chokes on.
PART_SUFFIX = ".part"

#: int16 spans -32768..32767, and Whisper works in float32 over -1.0..1.0.
_INT16_FULL_SCALE = 32768.0

#: 16 kHz, one channel, two bytes a sample.  Named rather than left as a
#: calculation because it is the number every disk-bound sum in this module's
#: docstring starts from.
BYTES_PER_SECOND = SAMPLE_RATE * 2

#: The disk bound: 1 GiB, which is 33 554 seconds of speech — see the module
#: docstring for the arithmetic and for why there are two bounds rather than one.
MAX_TOTAL_BYTES = 1024 * 1024 * 1024

#: The age bound: nothing recorded more than 90 days ago is kept.
MAX_AGE_DAYS = 90

#: What the user is told when neither disk bound could be enforced.  A constant
#: rather than a literal because it has a second caller: a start-up prune that
#: raises never reaches :func:`_handle_prune_error`, so :func:`tersio.daemon.run`
#: says this itself, and the same news said in two sets of words would read as
#: two different failures (GitHub issue #54).
PRUNE_FAILED_NOTICE = (
    "Old dictation audio not cleared — its age and size limits are not holding"
)

#: Announce a failed write once per run rather than once per dictation.
#: Module-level and process-local, so "once per run" means what it says.
_first_error_lock = threading.Lock()
_first_error_notified = False

#: The same budget for a cleanup that cannot run, and a **separate** counter to
#: hold it: a run can lose the sound and lose the tidying independently, and
#: being told about one must not use up the announcement for the other.
_first_prune_error_lock = threading.Lock()
_first_prune_error_notified = False

#: And a third, for a permission that could not be tightened.  Same argument
#: again: a recording that was kept in a directory the rest of the machine can
#: read is different news from one that was not kept at all, and the two must
#: not silence each other.  :mod:`tersio.emplog` splits its budgets the same way.
_first_loose_lock = threading.Lock()
_first_loose_notified = False

#: The filename form of a log timestamp: ISO 8601 basic, to the millisecond,
#: with the UTC offset.  ``strptime`` reads it back, which is what makes the
#: join derivable in both directions.
_NAME_FORMAT = "%Y%m%dT%H%M%S.%f%z"


def audio_dir() -> Path:
    """Where the audio lives: ``~/.local/state/tersio/audio/``.

    Derived from :func:`tersio.emplog.log_path` rather than worked out again,
    so ``$XDG_STATE_HOME`` is honoured on exactly the terms that function
    states and the two can never end up in different trees.

    Looked up through the module on every call rather than imported by name
    once, so a test that redirects the log redirects the audio with it.  The
    suite must never write into the real ``~/.local/state/tersio/``, and
    :func:`tersio.daemon.run` now prunes this directory at startup — a test
    that starts the daemon would otherwise reach Nicklas's own recordings
    however carefully it passed its own paths everywhere else.
    """
    return emplog.log_path().parent / AUDIO_DIRNAME


def reset_first_error_flag() -> None:
    """Forget that a write or a cleanup has already failed (test support only).

    Both counters, because a test that resets one and not the other would carry
    the other run's announcement into its own and pass or fail on it.
    """
    global _first_error_notified, _first_prune_error_notified, _first_loose_notified
    with _first_loose_lock:
        _first_loose_notified = False
    with _first_error_lock:
        _first_error_notified = False
    with _first_prune_error_lock:
        _first_prune_error_notified = False


def file_name(stamp: str) -> str:
    """The filename holding the dictation logged at *stamp*.

    *stamp* is what :func:`tersio.emplog.write_entry` returned for that
    dictation's line.  :func:`stamp_from_name` is the inverse.

    Raises
    ------
    ValueError
        If *stamp* is text but not a timestamp this program wrote.  Raising
        rather than inventing a name is deliberate: a file named after something
        that is not a log line is a recording of Nicklas's voice that nothing
        points at.
    TypeError
        If *stamp* is not text at all — a number, or ``None`` reaching here past
        the guard in :func:`keep`.  Named separately rather than folded into the
        one above because that is what actually comes out of
        :func:`datetime.fromisoformat`, and the docstring promising only
        ``ValueError`` was a promise the code did not keep (GitHub issue #50).
        The caller that will notice is the review window: it reads log lines
        back and turns them into paths, so a damaged line is its ordinary input.

    :func:`keep` is the only caller in the program today and it catches both
    along with everything else.
    """
    moment = datetime.fromisoformat(stamp)
    if moment.tzinfo is None:
        raise ValueError(
            f"the log timestamp {stamp!r} carries no UTC offset; every line "
            f"emplog writes does, so this did not come from the log"
        )
    # ``%f`` is microseconds and the log keeps milliseconds, so the last three
    # digits are always zero and are dropped rather than stored as noise.
    return moment.strftime("%Y%m%dT%H%M%S.%f")[:-3] + moment.strftime("%z") + SUFFIX


def stamp_from_name(name: str | Path) -> str | None:
    """The log timestamp a kept file belongs to, or ``None`` if it is not one.

    The other direction of :func:`file_name`, and the one a reader of the
    directory needs: given a WAV, which line of ``empirics.jsonl`` is this?

    ``None`` rather than an exception, because this one is asked about whatever
    happens to be in the directory — a leftover ``.part``, something a person
    dropped in — and "not one of ours" is an ordinary answer rather than a
    failure.
    """
    stem = Path(name).name
    if not stem.endswith(SUFFIX):
        return None
    try:
        moment = datetime.strptime(stem[: -len(SUFFIX)], _NAME_FORMAT)
    except ValueError:
        return None
    return moment.isoformat(timespec="milliseconds")


def path_for(stamp: str, directory: Path | None = None) -> Path:
    """Where the dictation logged at *stamp* would be, if it is still kept.

    The file may not exist: it may have been pruned, or the write may have
    failed.  Callers check, and take absence to mean "no audio for this one".

    Parameters
    ----------
    directory:
        Override for tests; defaults to :func:`audio_dir`.
    """
    base = directory if directory is not None else audio_dir()
    return base / file_name(stamp)


def keep(
    audio: np.ndarray | None,
    stamp: str | None,
    *,
    sample_rate: int = SAMPLE_RATE,
    directory: Path | None = None,
    notify: Callable[[str], None] | None = None,
) -> Path | None:
    """Write this dictation's audio, and prune the directory.  Never raises.

    Called after the user already has their text and after the log line is
    written, because the line's timestamp is the name this file takes.

    **"Never raises" covers the cleanup too, and it is guarded to say so.**
    :mod:`tersio.pipeline` leans on this promise instead of wrapping the call,
    the way it leans on :func:`tersio.emplog.write_entry`'s — so a promise that
    held for the write and not for the tidy-up afterwards would break a
    dictation the user had already been given the text of.  Both cleanup calls
    below go through :func:`_prune_within_the_promise`, which also explains why
    that is a guard of its own rather than the write's.  GitHub issue #52; the
    escape that was open until then was a subdirectory tree deeper than the
    interpreter can walk.

    Parameters
    ----------
    audio:
        Float32 samples in -1.0..1.0 — what :class:`tersio.audio.Recorder`
        hands back and what :func:`tersio.pipeline.process` was given.  ``None``
        or empty means there was nothing to record, which is not a failure: no
        file is written and no one is told.
    stamp:
        The log line's timestamp, or ``None`` when the line could not be
        written.  ``None`` **keeps nothing**, deliberately: the timestamp is the
        only join between a recording and what was made of it, so audio saved
        without one is Nicklas's voice on disk with nothing pointing at it and
        no way to ever say what it was. That the log write failed has already
        been announced by :mod:`tersio.emplog`, so this is quiet.
    sample_rate:
        The rate the samples were captured at, written into the WAV header.
        Wrong here and the file plays back at the wrong pitch and transcribes as
        gibberish, which is why it is passed in rather than assumed.
    directory:
        Override for tests; defaults to :func:`audio_dir`.  **Every test passes
        its own** — the standing rule for the log, which now covers the audio
        too.
    notify:
        Called with one short sentence on the first failure of the run.
        Optional; must be safe to call from this thread.  It is handed on to
        :func:`prune`, which keeps a budget of its own, and to :func:`_tighten`,
        which keeps a third — so one run can produce at most three cards through
        it, and each says a different thing: the sound was not kept, the old
        sound was not cleared, the directory could not be locked down.

    Returns
    -------
    Path | None
        The file written, or ``None`` if nothing was.
    """
    if audio is None or len(audio) == 0:
        logger.debug("audio store: nothing was recorded, so nothing is kept")
        return None
    if stamp is None:
        logger.warning(
            "audio store: this dictation has no log line, so its audio is not "
            "kept — there would be nothing to join it to"
        )
        return None

    # Named before the ``try`` so the failure path below knows which directory
    # to clean up and which leftover to take with it, and set inside it because
    # ``audio_dir`` reads the environment and this function never raises.
    base: Path | None = None
    part: Path | None = None

    try:
        base = directory if directory is not None else audio_dir()

        if np.issubdtype(np.asarray(audio).dtype, np.integer):
            # The same refusal :mod:`scripts.clipstore` makes, for the same
            # reason: the conversion below would succeed, the scale would be
            # 32768x out, and nothing would report an error until somebody
            # played the file and heard noise.
            raise ValueError(
                f"the audio arrived as {np.asarray(audio).dtype}; this writer "
                f"expects float32 in -1.0..1.0"
            )

        base.mkdir(parents=True, exist_ok=True, mode=0o700)
        _tighten(base, notify)
        target = base / file_name(stamp)
        part = target.with_name(target.name + PART_SUFFIX)

        # Clipping rather than wrapping: a sample slightly over 1.0 — a loud
        # plosive into a hot microphone — would otherwise wrap to full-scale
        # negative and play back as a click.
        clipped = np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0)
        samples = (clipped * (_INT16_FULL_SCALE - 1)).astype(np.int16)

        # Created 0600 from the first byte rather than written and then
        # tightened, exactly as the log is: what is in it is something Nicklas
        # said out loud.
        fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        _tighten_open_file(fd, part, notify)
        with os.fdopen(fd, "wb") as raw, wave.open(raw, "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(sample_rate)
            out.writeframes(samples.tobytes())
        # Atomic: from here the file either does not exist or plays.
        os.replace(part, target)
        part = None
        logger.debug(
            "audio store: kept %.1f s as %s", len(samples) / sample_rate, target.name
        )
    except Exception as exc:  # noqa: BLE001 — keeping audio never breaks dictation
        _handle_write_error(exc, notify)
        # The failure that most needs the cleanup is a full disk, so this is the
        # last place to skip it — and the half-written file goes now rather than
        # holding the space it ran out of for ninety days.  GitHub issue #44.
        _discard(part)
        if base is not None:
            # Through the guard, not straight to ``prune``: this call is inside
            # an ``except`` block, where a second exception propagates rather
            # than being handled by the block it was raised in.  GitHub issue
            # #52.
            _prune_within_the_promise(base, notify)
        return None

    # After the write and outside its ``try``, because a prune that fails has
    # not cost this dictation anything: the audio is on disk.  It is guarded
    # separately for the same reason — see :func:`_prune_within_the_promise`.
    _prune_within_the_promise(base, notify)
    return target


def prune(
    directory: Path,
    *,
    max_total_bytes: int = MAX_TOTAL_BYTES,
    max_age_days: int = MAX_AGE_DAYS,
    now: float | None = None,
    notify: Callable[[str], None] | None = None,
) -> list[Path]:
    """Enforce both disk bounds on *directory*, oldest first.  Never raises.

    Age first, then size, and the order is not arbitrary: deleting what is too
    old may already bring the total under the cap, and every file deleted for
    age is one that would have been deleted for size later anyway.

    Called from two places: :func:`keep`, after each dictation's audio is
    written, and :func:`tersio.daemon.run` at startup — so the bounds hold for a
    Tersio that is running and not dictating as well as for one that is.

    Ordering is by modification time rather than by the timestamp in the name.
    A file's mtime is when Tersio wrote it, which is when the sentence was
    spoken; and sorting by name would put an hour of dictations in the wrong
    order twice a year, when the UTC offset in the name changes and the strings
    stop sorting the way the moments do.

    **The bound is on the directory, not on files matching a pattern.**
    Everything in it is Tersio's, including a ``.part`` left behind by a crash
    and anything sitting in a subdirectory, and a bound that skipped what it did
    not recognise would not be a bound.  The module docstring's "What bounds the
    disk" has the two limits of that: a symbolic link to a directory is not
    followed, and an emptied subdirectory is left where it is.

    **A cleanup that cannot run says so out loud**, once per run, through
    *notify* — the same budget :func:`keep` uses for a failed write and a
    counter of its own.  It still never raises: tidying must not cost a
    dictation, and a caller with nothing listening spends nothing.

    **Never raises means every failure, not only the ones with an errno.**  The
    sweep walks subdirectories by calling itself, so a tree deeper than the
    interpreter's recursion limit raises ``RecursionError``, which is not an
    ``OSError``; until GitHub issue #52 that came straight out of here and out
    of :func:`keep` behind it.  Both callers in this module still guard the call
    as well — :func:`_prune_within_the_promise` and
    :func:`tersio.daemon.run` — because the cost of this promise breaking is a
    dictation, and one function's word is not the place to stake that.

    **What it costs where it is called from.**  The sweep is one ``stat`` per
    file over the whole directory, so it grows with the number of files rather
    than with their size, and the cap is on bytes: short dictations mean more
    files for the same gigabyte.  Measured 2026-08-27 for GitHub issue #51, on
    this machine's NVMe with the directory warm, on a synthetic directory at the
    full 1 GiB cap — 3 000 files (11 s each) 5.3 ms, 6 700 files (5 s each)
    13 ms, 16 800 files (2 s each) 35 ms.  That is why it still runs where it
    does: it is under a tenth of the time a person can notice, and it is paid
    after the user already has their text.

    Parameters
    ----------
    now:
        Seconds since the epoch, for tests that need an age without waiting for
        one.  Defaults to the real clock.
    notify:
        Called with one short sentence the first time in this run that neither
        bound could be enforced at all.  Optional; must be safe to call from
        this thread.

    Returns
    -------
    list[Path]
        What was deleted, oldest first.  For the caller's logging and for tests;
        nothing in the program acts on it.
    """
    moment = time.time() if now is None else now
    cutoff = moment - max_age_days * 86_400
    removed: list[Path] = []

    try:
        files = _files_under(directory)
    except FileNotFoundError:
        # A directory that does not exist yet is an empty one, not a failure.
        # Every start prunes before the first dictation of the run, so on a
        # fresh install this is the ordinary case and an error line here would
        # be a false alarm at every first start.  ``keep`` creates it.
        logger.debug(
            "audio store: %s does not exist yet, so nothing to prune", directory
        )
        return removed
    except OSError as exc:
        # Only the top directory reaches here now.  Anything that went wrong
        # with one entry inside it was skipped by name, so this message means
        # what it says.
        _handle_prune_error(f"could not read {directory} to prune it: {exc}", notify)
        return removed
    except Exception as exc:  # noqa: BLE001 — this function promises never to raise
        # The measured one is ``RecursionError``: :func:`_files_under` walks
        # subdirectories by calling itself, so a tree deeper than the
        # interpreter's limit raises something that is not an ``OSError`` and
        # went straight past the branch above.  Measured 2026-08-27 for GitHub
        # issue #52, where the filing review had recorded it as inferred.
        _handle_prune_error(
            f"sweeping {directory} raised {exception_text(exc)}", notify
        )
        return removed

    files.sort(key=lambda item: item[0])
    total = sum(size for _, size, _ in files)

    over_the_line = 0
    for mtime, size, path in files:
        too_old = mtime < cutoff
        too_many = total > max_total_bytes
        if not too_old and not too_many:
            break
        over_the_line += 1
        try:
            path.unlink()
        except OSError as exc:
            # One unreadable file must not stop the rest being cleared, or a
            # single stuck entry would hold the whole bound open.
            logger.error(
                "audio store: could not delete %s: %s", path, exception_text(exc)
            )
            continue
        total -= size
        removed.append(path)

    if over_the_line and not removed:
        # Not one file past either bound could go, which is what a read-only
        # directory looks like from in here: both bounds have stopped and
        # nothing outside this function would ever know.  A cleanup that partly
        # worked is not this — it moved the total, and the next dictation
        # sweeps again in a second.
        _handle_prune_error(
            f"{over_the_line} file(s) in {directory} are past a bound and none "
            f"of them could be deleted, so neither bound is holding",
            notify,
        )

    if removed:
        logger.info(
            "audio store: deleted %d file(s) to stay under %d days and %d bytes",
            len(removed),
            max_age_days,
            max_total_bytes,
        )
    return removed


def _files_under(directory: Path) -> list[tuple[float, int, Path]]:
    """Every file under *directory*, at any depth, as (mtime, size, path).

    Raises for *directory* itself and for nothing inside it.  That split is the
    whole point: an entry that vanishes or refuses to be read is one entry, and
    cancelling the sweep over it leaves everything past both bounds on disk
    while the error blames the directory (GitHub issue #46).  Pruning runs after
    every dictation, so two things touching this directory at once is the
    ordinary case rather than the strange one.

    Subdirectories are walked, because the bound is on the directory rather than
    on what this module recognises (GitHub issue #47).  A symbolic link to a
    directory is not, because deleting through one would delete files somewhere
    else on the disk that were never Tersio's.
    """
    found: list[tuple[float, int, Path]] = []
    with os.scandir(directory) as entries:
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    found.extend(_files_under(Path(entry.path)))
                    continue
                # One ``stat`` per entry, not two: this runs after every
                # dictation over a directory holding thousands of them.
                info = entry.stat()
            except FileNotFoundError:
                logger.debug(
                    "audio store: %s went away while the directory was being "
                    "swept, so it is not counted", entry.path,
                )
                continue
            except OSError as exc:
                logger.warning(
                    "audio store: %s could not be read while the directory was "
                    "being swept, so it is not counted: %s",
                    entry.path,
                    exception_text(exc),
                )
                continue
            # A symlink to a directory lands here, having followed the link;
            # anything that is not a plain file is left alone.
            if stat.S_ISREG(info.st_mode):
                found.append((info.st_mtime, info.st_size, Path(entry.path)))
    return found


def _tighten(directory: Path, notify: Callable[[str], None] | None) -> None:
    """Take group and other off a directory that was already there.

    ``mkdir(mode=0o700)`` sets the mode of a directory that call creates and
    leaves an existing one exactly as it found it, so a state directory restored
    from a backup can sit at 0755 for ever with every dictation writing into it
    (GitHub issue #48).  Only the group and other bits are cleared: a directory
    the owner has deliberately made unwritable stays unwritable, and the write
    below then fails and announces itself the way any other failure does.

    **The mask subtracts rather than selects**, so setuid, setgid and sticky
    survive it: ``mode & ~0o077`` takes away the nine bits this function is
    about and touches nothing else.  ``mode & 0o700`` stood here until GitHub
    issue #63 and took those three as well, which is not what the paragraph
    above promises; :func:`tersio.emplog._tighten` has the argument in full and
    made the same change on the same day.  Since GitHub issue #72 the rule is
    repo-wide for directories — recorded in
    ``docs/adr/0001-a-tightening-never-clears-setuid-setgid-or-sticky.md``, and
    followed by the desktop layer's restore-token tightener as well.

    **Never raises, and never costs the recording.**  A ``chmod`` that cannot
    run is announced through *notify* and the WAV is written anyway.  Refusing
    protected nothing: the recordings already in the directory are readable by
    whoever the mode says, whether or not this one joins them, so refusing cost
    the dictation just spoken and bought no privacy for the ones before it.
    :mod:`tersio.emplog` answers this the same way and on the same day, so the
    log and the recordings beside it cannot disagree — which is what GitHub
    issue #53 was for.  Decided by Nicklas on 2026-08-24; GitHub issue #64.

    **Still two copies after #63, and the guard below is what keeps them one
    answer.**  ``test_the_log_and_the_audio_store_tighten_a_directory_identically``
    in ``tests/test_audiostore.py`` drives both modules over the same set of
    starting modes and fails if the two disagree about which bits go.
    """
    try:
        mode = stat.S_IMODE(directory.stat().st_mode)
    except OSError as exc:
        _announce_loose(directory, None, exc, notify)
        return
    if not mode & 0o077:
        return
    try:
        directory.chmod(mode & ~0o077)
    except OSError as exc:
        _announce_loose(directory, mode, exc, notify)
        return
    logger.warning(
        "audio store: %s was mode %o and holds recordings of the user's voice; "
        "tightened to %o", directory, mode, mode & ~0o077,
    )


def _tighten_open_file(
    fd: int, part: Path, notify: Callable[[str], None] | None
) -> None:
    """Set 0600 on the recording through the handle it is already open on.

    The 0600 handed to :func:`os.open` applies only to a file that call creates.
    A ``.part`` a crash left behind keeps whatever mode it had, and
    :func:`os.replace` carries that mode across with the name, so it is set
    again here.

    Through the descriptor rather than the path, so the file whose mode is
    changed is provably the file about to be written to.  A failure is announced
    and the write goes on, exactly as :func:`_tighten`'s is; the descriptor
    stays open and the caller closes it.  The same six lines as
    :func:`tersio.emplog._tighten_open_file`, deliberately — GitHub issue #64.
    """
    try:
        found = stat.S_IMODE(os.fstat(fd).st_mode)
    except OSError as exc:
        _announce_loose(part, None, exc, notify)
        return
    if not found & 0o077:
        return
    try:
        os.fchmod(fd, 0o600)
    except OSError as exc:
        _announce_loose(part, found, exc, notify)
        return
    logger.warning(
        "audio store: %s was mode %o and holds a recording of the user's voice; "
        "tightened to 600", part, found,
    )


def _who_can_reach(mode: int | None) -> str:
    """Who, besides this user, the mode lets at the file — in words, not bits.

    A card saying "mode 0755" tells Nicklas nothing he can act on.  Read as
    *reach* rather than *read*: an execute bit on a directory is permission to
    walk into it, and what is inside is the point.  An unreadable mode is
    reported as the wider of the two, because a permission this code could not
    even look at is not one to be reassuring about.

    **Asked only when there is something to report**, which is why there is no
    third answer: both callers have already found a group or other bit set
    before they get here, so "nobody but you" cannot be the truth at this point.

    A second copy of :func:`tersio.emplog._who_can_reach`, for the reason
    :func:`_tighten` is one.
    """
    if mode is None or mode & 0o007:
        return "anyone with an account on this machine"
    return "anyone in its group"


def _announce_loose(
    path: Path,
    mode: int | None,
    exc: Exception,
    notify: Callable[[str], None] | None,
) -> None:
    """Say that a permission could not be tightened: in the log always, on screen once.

    The only fallback allowed is the one that announces itself (no silent
    fallback), and this is the announcement that makes keeping the
    recording anyway allowed rather than a silent degradation.  GitHub issue
    #64.

    The log line every time, and the card once per run on a budget of this
    module's own: the condition lasts the whole run and does not change between
    dictations, so a card per sentence would say the same thing forty times.
    """
    global _first_loose_notified
    first = False
    if notify is not None:
        with _first_loose_lock:
            first = not _first_loose_notified
            _first_loose_notified = True

    logger.error(
        "audio store: %s could not be made private (%s); it is mode %s and holds "
        "recordings of the user's voice, so %s can reach it",
        path,
        exception_text(exc),
        "unreadable" if mode is None else format(mode, "o"),
        _who_can_reach(mode),
    )
    if first and notify is not None:
        try:
            notify(
                "Dictation recordings not locked down — "
                f"{_who_can_reach(mode)} may be able to listen to them"
            )
        except Exception as notify_exc:  # noqa: BLE001
            logger.error(
                "audio store: the notify callback raised: %s",
                exception_text(notify_exc),
            )


def _discard(part: Path | None) -> None:
    """Remove a half-written file, if a write got as far as starting one.

    Never raises, and never lets a failure here become the news: the caller is
    already announcing the write that failed.
    """
    if part is None:
        return
    try:
        part.unlink(missing_ok=True)
    except OSError as exc:
        logger.error(
            "audio store: the half-written %s could not be removed: %s",
            part,
            exception_text(exc),
        )


def _prune_within_the_promise(
    directory: Path, notify: Callable[[str], None] | None
) -> None:
    """Call :func:`prune` in a way that cannot cost a dictation.  Never raises.

    :func:`keep` promises never to raise and :func:`tersio.pipeline` relies on
    that instead of wrapping the call, so every line of :func:`keep` has to keep
    the promise — including the two cleanup calls, which used to sit outside the
    guard that makes it true (GitHub issue #52).  :func:`tersio.daemon.run`
    already treats its own cleanup call this way, and for the same reason.

    **This is a second guard rather than the write's.**  Putting the cleanup
    inside :func:`keep`'s ``try`` would have been one line shorter and would
    have told the user "the audio could not be kept" about a dictation whose
    audio is on disk, and handed the caller ``None`` instead of the file it
    wrote.  A failed tidy-up is different news from a lost recording, which is
    why it goes out through :func:`_handle_prune_error` and that function's own
    once-per-run budget.

    A guard here does not excuse :func:`prune` from its own promise — it is the
    belt behind the braces, in the place where the cost of the promise breaking
    is a dictation rather than a log line.
    """
    try:
        prune(directory, notify=notify)
    except Exception as exc:  # noqa: BLE001 — tidying never breaks a dictation
        _handle_prune_error(
            f"the cleanup of {directory} raised {exception_text(exc)}", notify
        )


def _handle_prune_error(detail: str, notify: Callable[[str], None] | None) -> None:
    """Log the failed cleanup, and say it once per run.

    The budget and its argument are :func:`_handle_write_error`'s; the counter
    is separate, because a run can lose the sound and lose the tidying
    independently and the second must not be silenced by the first.  A caller
    with no notifier spends nothing, which is the defect
    :mod:`tersio.emplog`'s equivalent was found to have on 2026-08-23.
    """
    global _first_prune_error_notified
    first = False
    if notify is not None:
        with _first_prune_error_lock:
            first = not _first_prune_error_notified
            _first_prune_error_notified = True

    logger.error("audio store: the old audio could not be cleared: %s", detail)
    if first and notify is not None:
        try:
            notify(PRUNE_FAILED_NOTICE)
        except Exception as notify_exc:  # noqa: BLE001
            logger.error(
                "audio store: the notify callback raised: %s",
                exception_text(notify_exc),
            )


def _handle_write_error(exc: Exception, notify: Callable[[str], None] | None) -> None:
    """Log the failure, and say it once per run.

    The budget counts cards shown rather than errors seen — a caller with no
    notifier consumes nothing — which is the defect :mod:`tersio.emplog`'s
    equivalent was found to have on 2026-08-23 and the reason this one is
    written the same way.
    """
    global _first_error_notified
    first = False
    if notify is not None:
        with _first_error_lock:
            first = not _first_error_notified
            _first_error_notified = True

    logger.error("audio store: the audio could not be kept: %s", exception_text(exc))
    if first and notify is not None:
        try:
            notify("Dictation audio not kept — the dictation was fine")
        except Exception as notify_exc:  # noqa: BLE001
            logger.error(
                "audio store: the notify callback raised: %s",
                exception_text(notify_exc),
            )


__all__ = [
    "AUDIO_DIRNAME",
    "BYTES_PER_SECOND",
    "MAX_AGE_DAYS",
    "MAX_TOTAL_BYTES",
    "PART_SUFFIX",
    "PRUNE_FAILED_NOTICE",
    "SUFFIX",
    "audio_dir",
    "file_name",
    "keep",
    "path_for",
    "prune",
    "reset_first_error_flag",
    "stamp_from_name",
]
