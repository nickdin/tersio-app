"""The kept audio: how a file is joined to its log line, and what bounds it.

Everything here writes into a temporary directory.  The real one holds
recordings of Nicklas's voice — the same material as ``empirics.jsonl``, one
step less abstract — and a test suite has no business near it.  Every call in
this file passes its own ``directory=``.

Nothing here opens a microphone.  The "recordings" are arrays of numbers, which
is all this module ever sees.
"""

from __future__ import annotations

import os
import stat
import sys
import time
import wave
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from tersio import audiostore, emplog

#: A timestamp in exactly the shape :func:`tersio.emplog.write_entry` returns:
#: local time, to the millisecond, with the UTC offset.
STAMP = "2026-08-23T19:03:41.994+02:00"


@pytest.fixture(autouse=True)
def _fresh_first_error_flag() -> None:
    """The once-per-run notice is module state; each test gets its own run."""
    audiostore.reset_first_error_flag()


def _tone(seconds: float = 0.5, rate: int = 16_000) -> np.ndarray:
    """Half a second of something that is not silence, as float32.

    Not zeros: a file of silence and a file that failed to record look the same
    when the assertion is "there is audio in it".
    """
    t = np.linspace(0.0, seconds, int(seconds * rate), endpoint=False)
    return (0.3 * np.sin(2 * np.pi * 220.0 * t)).astype(np.float32)


# ----------------------------------------------------------------------
# The join between a file and its log line
# ----------------------------------------------------------------------


def test_the_file_is_named_after_the_log_line() -> None:
    """The timestamp is the key, so the timestamp is the name."""
    assert audiostore.file_name(STAMP) == "20260823T190341.994+0200.wav"


def test_the_log_line_is_derivable_from_the_file_name() -> None:
    """The other direction: given a WAV, which dictation is this?"""
    assert audiostore.stamp_from_name("20260823T190341.994+0200.wav") == STAMP


def test_the_name_survives_a_round_trip_in_both_directions() -> None:
    """The join is only worth having if neither direction loses anything.

    Checked across a UTC offset change as well, because Sweden has two of them
    a year and a name that dropped the offset would collide once every autumn.
    """
    for stamp in (
        "2026-08-23T19:03:41.994+02:00",  # summer time
        "2026-01-05T08:00:00.000+01:00",  # winter time
        "2026-12-31T23:59:59.999+00:00",  # UTC, and the end of a year
    ):
        assert audiostore.stamp_from_name(audiostore.file_name(stamp)) == stamp


def test_a_file_that_is_not_ours_has_no_log_line() -> None:
    """Asked about whatever is in the directory, so "not one of ours" is normal."""
    assert audiostore.stamp_from_name("notes.txt") is None
    assert audiostore.stamp_from_name("20260823T190341.994+0200.wav.part") is None
    assert audiostore.stamp_from_name("clip-01.wav") is None


def test_a_timestamp_with_no_offset_is_refused() -> None:
    """A name that did not come from the log points at nothing.

    Raising rather than inventing a name: a file named after something that is
    not a log line is a recording with nothing to say what it was.
    """
    with pytest.raises(ValueError, match="UTC offset"):
        audiostore.file_name("2026-08-23T19:03:41.994")


def test_a_timestamp_that_is_not_text_is_a_type_error() -> None:
    """The docstring says ``TypeError`` for this one, so the code must too.

    Harmless while :func:`tersio.audiostore.keep` is the only caller, because it
    catches everything.  The review window in the next milestone is the caller
    that would notice: it reads log lines back and turns them into paths, so a
    damaged line is its ordinary input, and it would have been told to expect a
    ``ValueError``.  GitHub issue #50.
    """
    with pytest.raises(TypeError):
        audiostore.file_name(1_800_000_000)

    with pytest.raises(TypeError):
        audiostore.file_name(None)  # type: ignore[arg-type]


def test_the_path_a_dictation_would_be_at_is_derivable(tmp_path: Path) -> None:
    """What a reader of the log asks: where is the audio for this line?"""
    assert audiostore.path_for(STAMP, tmp_path) == tmp_path / audiostore.file_name(STAMP)


def test_the_audio_lives_beside_the_log_rather_than_inside_it() -> None:
    """A directory next to ``empirics.jsonl``, in the same state directory."""
    from tersio import emplog

    assert audiostore.audio_dir().parent == emplog.log_path().parent
    assert audiostore.audio_dir().name == audiostore.AUDIO_DIRNAME


# ----------------------------------------------------------------------
# Writing one
# ----------------------------------------------------------------------


def test_a_dictation_leaves_a_file_that_plays(tmp_path: Path) -> None:
    """16 kHz mono 16-bit, which every audio player on this machine opens."""
    audio = _tone(0.5)
    written = audiostore.keep(audio, STAMP, directory=tmp_path)

    assert written == tmp_path / audiostore.file_name(STAMP)
    with wave.open(str(written), "rb") as played:
        assert played.getnchannels() == 1
        assert played.getsampwidth() == 2
        assert played.getframerate() == 16_000
        assert played.getnframes() == len(audio)


def test_what_is_played_back_is_what_was_recorded(tmp_path: Path) -> None:
    """A file of the right shape holding the wrong samples is worse than none.

    Compared with a tolerance because 16-bit integers cannot hold a float32
    exactly; the point is that it is the same sound, not that it is the same
    bits.
    """
    audio = _tone(0.25)
    written = audiostore.keep(audio, STAMP, directory=tmp_path)

    with wave.open(str(written), "rb") as played:
        frames = played.readframes(played.getnframes())
    back = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    assert np.allclose(back, audio, atol=1e-4)


def test_the_rate_the_caller_names_is_the_rate_in_the_header(tmp_path: Path) -> None:
    """Wrong here and the dictation plays back at the wrong pitch."""
    written = audiostore.keep(_tone(0.1, rate=8_000), STAMP, directory=tmp_path, sample_rate=8_000)

    with wave.open(str(written), "rb") as played:
        assert played.getframerate() == 8_000


def test_the_directory_and_the_file_are_private(tmp_path: Path) -> None:
    """This is his voice: 700 on the directory, 600 on every file in it."""
    directory = tmp_path / "audio"
    written = audiostore.keep(_tone(0.1), STAMP, directory=directory)

    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert stat.S_IMODE(written.stat().st_mode) == 0o600


def test_a_directory_that_was_already_there_is_tightened(tmp_path: Path) -> None:
    """0755 is what a restored ``~/.local/state/`` arrives as, and it must not stay.

    ``mkdir(mode=0o700)`` says nothing about a directory that already exists, so
    before 2026-08-23 a mode that came in wide open stayed wide open while every
    dictation wrote his voice into it.  GitHub issue #48.
    """
    directory = tmp_path / "audio"
    directory.mkdir()
    directory.chmod(0o755)

    written = audiostore.keep(_tone(0.1), STAMP, directory=directory)

    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert stat.S_IMODE(written.stat().st_mode) == 0o600


def test_tightening_leaves_a_deliberately_unwritable_directory_alone(
    tmp_path: Path,
) -> None:
    """Only group and other are taken off.  0500 is the owner's own decision.

    Clearing to 0700 unconditionally would quietly undo it, and the write that
    is meant to fail there would start succeeding instead.
    """
    blocked = tmp_path / "blocked"
    blocked.mkdir(mode=0o500)
    try:
        assert audiostore.keep(_tone(0.1), STAMP, directory=blocked) is None
        assert stat.S_IMODE(blocked.stat().st_mode) == 0o500
    finally:
        blocked.chmod(0o700)


def test_tightening_keeps_setgid_and_sticky(tmp_path: Path) -> None:
    """Group and other go; setuid, setgid and sticky stay.  GitHub issue #63.

    The mask was ``mode & 0o700``, which kept the owner's three bits and threw
    the other three away with group and other, while the helper's own docstring
    said only group and other were cleared.  Neither of the two bits set
    here lets anyone read anything — sticky *restricts* who may delete what is
    in the directory — so taking them off made the directory less safe while
    claiming to make it more.  The log's test of the same name is the other
    half of this.
    """
    directory = tmp_path / "audio"
    directory.mkdir()
    directory.chmod(0o3755)
    was = stat.S_IMODE(directory.stat().st_mode)
    if was != 0o3755:
        pytest.skip(f"this filesystem would not hold setgid and sticky: got {was:o}")

    written = audiostore.keep(_tone(0.1), STAMP, directory=directory)

    assert stat.S_IMODE(directory.stat().st_mode) == 0o3700
    assert written is not None


#: Every starting mode the two tighteners are driven over below.  0o700 is the
#: one that must be left alone, 0o500 the one a refusal to widen is measured on,
#: and the last three carry setuid, setgid and sticky respectively.
_STARTING_MODES = (0o755, 0o750, 0o777, 0o700, 0o500, 0o4755, 0o2750, 0o1755)


@pytest.mark.parametrize("requested", _STARTING_MODES)
def test_the_log_and_the_audio_store_tighten_a_directory_identically(
    tmp_path: Path, requested: int
) -> None:
    """The two copies of ``_tighten`` are one answer, and this is what says so.

    :func:`tersio.emplog._tighten` and :func:`tersio.audiostore._tighten` are
    deliberately two copies of the same eight lines — GitHub issue #64 has the
    argument, and #63 re-affirmed it on condition that a test stops them
    drifting.  This is that test: the same starting mode into both, and the mode
    each leaves behind has to match.  It drives the public writers rather than
    the private helpers, so a copy that stopped being called at all would fail
    here too.

    What the modes *are* is the other tests' business; this one only asks
    whether the two agree.
    """
    for_log = tmp_path / "log"
    for_audio = tmp_path / "audio"
    for_log.mkdir()
    for_audio.mkdir()
    for_log.chmod(requested)
    for_audio.chmod(requested)
    started = stat.S_IMODE(for_log.stat().st_mode)
    assert started == stat.S_IMODE(for_audio.stat().st_mode), "same starting point"

    try:
        emplog.write_entry(
            mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m",
            path=for_log / "empirics.jsonl",
        )
        audiostore.keep(_tone(0.1), STAMP, directory=for_audio)

        assert stat.S_IMODE(for_log.stat().st_mode) == stat.S_IMODE(
            for_audio.stat().st_mode
        ), f"the two tighteners disagreed about mode {started:o}"
    finally:
        for_log.chmod(0o700)
        for_audio.chmod(0o700)


def _refuse_chmod(monkeypatch: pytest.MonkeyPatch) -> None:
    """A directory whose mode cannot be changed, as a restore can leave one.

    The two ways it happens on a real machine are a directory left owned by
    another user, and an ``$XDG_STATE_HOME`` on a filesystem with no Unix
    permissions at all.  Neither can be built inside a temporary directory, so
    the ``chmod`` is made to raise instead.
    """

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise PermissionError("not yours to chmod")

    monkeypatch.setattr(Path, "chmod", refuse)


def _loose(tmp_path: Path) -> Path:
    """An audio directory at 0755, as a restored ``~/.local/state/`` arrives."""
    directory = tmp_path / "audio"
    directory.mkdir()
    directory.chmod(0o755)
    return directory


def test_a_directory_that_cannot_be_tightened_still_keeps_the_recording(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The WAV is written anyway, and the loose directory is announced.

    Refusing protected nothing: every recording already in the directory is
    readable by whoever the mode says, whether or not this one joins them.  So
    refusing cost a real dictation and bought no privacy at all.  Decided by
    Nicklas on 2026-08-24; GitHub issue #64.
    """
    directory = _loose(tmp_path)
    said: list[str] = []
    _refuse_chmod(monkeypatch)

    written = audiostore.keep(_tone(0.1), STAMP, directory=directory, notify=said.append)

    assert written is not None and written.exists()
    assert said == [
        "Dictation recordings not locked down — anyone with an account on "
        "this machine may be able to listen to them"
    ]


def test_a_recording_whose_own_mode_will_not_change_is_still_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second of the two tightenings, answered the same way as the first.

    The directory's mode is set through :func:`pathlib.Path.chmod` and the
    file's through :func:`os.fchmod`; a filesystem that refuses one refuses the
    other, and neither may cost the recording.
    """
    part = tmp_path / (audiostore.file_name(STAMP) + audiostore.PART_SUFFIX)
    part.write_bytes(b"")
    part.chmod(0o644)
    said: list[str] = []

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise PermissionError("not yours to chmod either")

    monkeypatch.setattr(os, "fchmod", refuse)

    written = audiostore.keep(_tone(0.1), STAMP, directory=tmp_path, notify=said.append)

    assert written is not None and written.exists()
    assert said, "a recording left at 0644 is announced, not swallowed"


def test_the_line_and_the_recording_both_survive_a_chmod_that_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The whole of GitHub issue #64, driven end to end across both modules.

    The two are joined by the log line's timestamp, so a refused line used to
    take the recording with it — silently, one module away from where the
    refusal was written.  Here the ``chmod`` raises for both and both files are
    on disk afterwards, with the recording named after the line.
    """
    state = tmp_path / "state" / "tersio"
    state.mkdir(parents=True)
    state.chmod(0o755)
    audio = state / "audio"
    audio.mkdir()
    audio.chmod(0o755)
    log = state / "empirics.jsonl"
    said: list[str] = []
    _refuse_chmod(monkeypatch)

    stamp = emplog.write_entry(
        mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m",
        path=log, notify=said.append,
    )
    written = audiostore.keep(_tone(0.1), stamp, directory=audio, notify=said.append)

    assert stamp is not None
    assert "hej" in log.read_text(encoding="utf-8")
    assert written is not None and written.name == audiostore.file_name(stamp)
    assert len(said) == 2, "the log and the audio each say their own piece once"


def test_a_tightening_that_will_not_happen_is_announced_once_but_logged_always(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The condition lasts the whole run, so one card; the journal gets every line."""
    directory = _loose(tmp_path)
    said: list[str] = []
    _refuse_chmod(monkeypatch)
    stamps = [
        "2026-08-23T19:03:41.994+02:00",
        "2026-08-23T19:04:41.994+02:00",
        "2026-08-23T19:05:41.994+02:00",
    ]

    with caplog.at_level("ERROR"):
        for stamp in stamps:
            audiostore.keep(_tone(0.1), stamp, directory=directory, notify=said.append)

    assert len(said) == 1
    assert caplog.text.count("could not be made private") == 3
    assert len(list(directory.glob("*.wav"))) == 3


def test_a_failed_tightening_does_not_spend_the_failed_write_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three budgets, because they are three pieces of news.

    "The directory could not be locked down", "the sound was not kept" and "the
    old sound was not cleared" are different facts about a run, and being told
    one must not silence the others.
    """
    directory = _loose(tmp_path)
    blocker = tmp_path / "a-file-where-a-directory-should-be"
    blocker.write_text("not a directory")
    said: list[str] = []
    _refuse_chmod(monkeypatch)

    audiostore.keep(_tone(0.1), STAMP, directory=directory, notify=said.append)
    audiostore.keep(_tone(0.1), STAMP, directory=blocker / "audio", notify=said.append)

    # All three, from one run: the second call fails to write and then fails to
    # prune the same missing directory, which is the pair of budgets #44 and the
    # prune counter were for.  The tightening's is the one added here.
    assert said == [
        "Dictation recordings not locked down — anyone with an account on "
        "this machine may be able to listen to them",
        "Dictation audio not kept — the dictation was fine",
        "Old dictation audio not cleared — its age and size limits are not holding",
    ]


def test_a_leftover_part_file_does_not_lend_its_mode_to_the_new_one(
    tmp_path: Path,
) -> None:
    """The 0600 handed to :func:`os.open` only applies to a file it creates.

    A ``.part`` a crash left behind is reused by the next dictation with the
    same timestamp, and ``os.replace`` carries its mode across with its name.
    """
    part = tmp_path / (audiostore.file_name(STAMP) + audiostore.PART_SUFFIX)
    part.write_bytes(b"")
    part.chmod(0o644)

    written = audiostore.keep(_tone(0.1), STAMP, directory=tmp_path)

    assert stat.S_IMODE(written.stat().st_mode) == 0o600


def test_nothing_half_written_is_left_behind(tmp_path: Path) -> None:
    """A file with the real suffix always plays, so no ``.part`` survives."""
    audiostore.keep(_tone(0.1), STAMP, directory=tmp_path)

    assert [p.name for p in tmp_path.iterdir()] == [audiostore.file_name(STAMP)]


def test_two_dictations_leave_two_files(tmp_path: Path) -> None:
    """One line, one file — never one file overwritten by the next dictation."""
    audiostore.keep(_tone(0.1), STAMP, directory=tmp_path)
    audiostore.keep(_tone(0.1), "2026-08-23T19:04:00.000+02:00", directory=tmp_path)

    assert len(list(tmp_path.glob("*.wav"))) == 2


def test_a_dictation_with_no_audio_leaves_no_file(tmp_path: Path) -> None:
    """Nothing was recorded, so there is nothing to keep — and no failure."""
    assert audiostore.keep(None, STAMP, directory=tmp_path) is None
    assert audiostore.keep(np.array([], dtype=np.float32), STAMP, directory=tmp_path) is None
    assert list(tmp_path.iterdir()) == []


def test_a_dictation_with_no_log_line_leaves_no_file(tmp_path: Path) -> None:
    """The timestamp is the only join, so audio without one says nothing.

    A file nothing points at is a recording of his voice that can never be
    matched to what was made of it — worse than not keeping it.
    """
    assert audiostore.keep(_tone(0.1), None, directory=tmp_path) is None
    assert list(tmp_path.iterdir()) == []


def test_a_log_line_with_no_audio_is_an_ordinary_answer(tmp_path: Path) -> None:
    """Pruned, or never written.  Absence is not a broken link."""
    assert not audiostore.path_for(STAMP, tmp_path).exists()


# ----------------------------------------------------------------------
# Failing without costing a dictation
# ----------------------------------------------------------------------


def test_a_directory_that_cannot_be_written_costs_no_dictation(tmp_path: Path) -> None:
    """Never raises: the text is already with the user when this runs."""
    blocked = tmp_path / "blocked"
    blocked.mkdir(mode=0o500)
    try:
        assert audiostore.keep(_tone(0.1), STAMP, directory=blocked) is None
    finally:
        blocked.chmod(0o700)


def test_the_first_failure_of_a_run_is_announced(tmp_path: Path) -> None:
    """One card, and it says the dictation itself was fine."""
    said: list[str] = []
    blocked = tmp_path / "blocked"
    blocked.mkdir(mode=0o500)
    try:
        audiostore.keep(_tone(0.1), STAMP, directory=blocked, notify=said.append)
    finally:
        blocked.chmod(0o700)

    assert said == ["Dictation audio not kept — the dictation was fine"]


def test_only_the_first_failure_of_a_run_is_announced(tmp_path: Path) -> None:
    """A full disk costs one card, not one per sentence."""
    said: list[str] = []
    blocked = tmp_path / "blocked"
    blocked.mkdir(mode=0o500)
    try:
        for _ in range(3):
            audiostore.keep(_tone(0.1), STAMP, directory=blocked, notify=said.append)
    finally:
        blocked.chmod(0o700)

    assert len(said) == 1


def test_a_failure_nobody_is_listening_to_spends_no_card(tmp_path: Path) -> None:
    """The budget counts cards shown, not errors seen.

    :mod:`tersio.emplog` was found with the opposite of this on 2026-08-23: a
    failure with no notifier consumed the run's one announcement, so the next
    failure that *did* have somebody listening passed in silence.
    """
    said: list[str] = []
    blocked = tmp_path / "blocked"
    blocked.mkdir(mode=0o500)
    try:
        audiostore.keep(_tone(0.1), STAMP, directory=blocked)
        audiostore.keep(_tone(0.1), STAMP, directory=blocked, notify=said.append)
    finally:
        blocked.chmod(0o700)

    assert len(said) == 1


def test_a_notifier_that_raises_costs_nothing_either(tmp_path: Path) -> None:
    """The last thing in the chain must not be the one that breaks it."""
    def notify(_message: str) -> None:
        raise RuntimeError("the notification service is not running")

    blocked = tmp_path / "blocked"
    blocked.mkdir(mode=0o500)
    try:
        assert audiostore.keep(_tone(0.1), STAMP, directory=blocked, notify=notify) is None
    finally:
        blocked.chmod(0o700)


def test_integer_samples_are_refused_rather_than_written(tmp_path: Path) -> None:
    """The conversion would succeed and the scale would be 32768x out.

    :mod:`scripts.clipstore` refuses them for the same reason: nothing would
    report an error until somebody played the file and heard noise.
    """
    said: list[str] = []
    kept = audiostore.keep(
        np.zeros(100, dtype=np.int16), STAMP, directory=tmp_path, notify=said.append
    )

    assert kept is None
    assert list(tmp_path.glob("*.wav")) == []
    assert len(said) == 1


def test_a_timestamp_that_is_not_a_log_line_writes_nothing(tmp_path: Path) -> None:
    """:func:`file_name` raises, and keeping audio still never does."""
    assert audiostore.keep(_tone(0.1), "yesterday afternoon", directory=tmp_path) is None
    assert list(tmp_path.iterdir()) == []


# ----------------------------------------------------------------------
# The disk bound
# ----------------------------------------------------------------------


#: A fixed moment every prune test measures ages against, so that "90 days old"
#: is a fact about the test rather than about the day it is run on.
NOW = 1_800_000_000.0


def _fill(
    directory: Path,
    count: int,
    *,
    size: int,
    age_days: float = 0.0,
    prefix: str = "kept",
) -> list[Path]:
    """*count* files of *size* bytes, each *age_days* old, newest last."""
    directory.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for index in range(count):
        path = directory / f"{prefix}-{index}-20260801T120000.000+0200.wav"
        path.write_bytes(b"\0" * size)
        when = NOW - age_days * 86_400 + index
        os.utime(path, (when, when))
        written.append(path)
    return written


def test_the_bound_is_enforced_oldest_first(tmp_path: Path) -> None:
    """Over the cap, the oldest recordings go — the newest are the ones wanted."""
    files = _fill(tmp_path, 5, size=1000)

    removed = audiostore.prune(tmp_path, max_total_bytes=2500, now=NOW)

    assert removed == files[:3]
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(
        p.name for p in files[3:]
    )


def test_the_bound_stops_as_soon_as_it_is_met(tmp_path: Path) -> None:
    """It deletes what it must and not one file more."""
    _fill(tmp_path, 5, size=1000)

    audiostore.prune(tmp_path, max_total_bytes=4500, now=NOW)

    assert len(list(tmp_path.iterdir())) == 4


def test_nothing_is_deleted_while_the_directory_is_under_both_bounds(tmp_path: Path) -> None:
    files = _fill(tmp_path, 3, size=1000)

    assert audiostore.prune(tmp_path, max_total_bytes=10_000, now=NOW) == []
    assert len(list(tmp_path.iterdir())) == len(files)


def test_recordings_older_than_the_age_limit_go_even_under_the_cap(tmp_path: Path) -> None:
    """The second bound, and the one that fires under light use.

    A size cap alone would leave a recording of his voice from a year ago
    sitting there, because nothing ever pushed the total over the line.
    """
    old = _fill(tmp_path, 2, size=10, age_days=200, prefix="old")
    recent = _fill(tmp_path, 2, size=10, age_days=1, prefix="recent")

    removed = audiostore.prune(tmp_path, max_total_bytes=10_000, max_age_days=90, now=NOW)

    assert sorted(p.name for p in removed) == sorted(p.name for p in old)
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(p.name for p in recent)


def test_the_bound_covers_the_directory_rather_than_a_pattern(tmp_path: Path) -> None:
    """Everything in it is Tersio's, a leftover ``.part`` included.

    A bound that skipped what it did not recognise would not be a bound: a
    crash mid-write leaves a file that no glob for ``*.wav`` would ever count.
    """
    leftover = tmp_path / ("20260801T120000.000+0200.wav" + audiostore.PART_SUFFIX)
    leftover.write_bytes(b"\0" * 5000)
    os.utime(leftover, (1_700_000_000.0, 1_700_000_000.0))

    removed = audiostore.prune(tmp_path, max_total_bytes=1000, now=NOW)

    assert removed == [leftover]


def test_keeping_a_dictation_prunes_what_is_already_there(tmp_path: Path) -> None:
    """The bound is enforced as dictations arrive, not by anyone remembering to.

    Written against the real constants rather than a test-sized cap, so what is
    checked is the thing that will actually run on his machine.
    """
    stale = tmp_path / "20260101T120000.000+0200.wav"
    stale.write_bytes(b"\0" * 100)
    # Measured back from the real clock, because this is the one test that lets
    # the pruning use it — the point is that a dictation triggers the bound.
    long_ago = time.time() - (audiostore.MAX_AGE_DAYS + 1) * 86_400
    os.utime(stale, (long_ago, long_ago))

    audiostore.keep(_tone(0.1), STAMP, directory=tmp_path)

    assert not stale.exists()
    assert audiostore.path_for(STAMP, tmp_path).exists()


def test_a_directory_that_cannot_be_read_is_not_pruned(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Pruning says so and returns, rather than raising into a dictation."""
    blocked = tmp_path / "blocked"
    blocked.mkdir(mode=0o000)
    try:
        with caplog.at_level("ERROR"):
            assert audiostore.prune(blocked) == []
    finally:
        blocked.chmod(0o700)

    assert "could not read" in caplog.text


def test_a_directory_that_does_not_exist_yet_is_not_a_failure(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The ordinary case at the first start of a fresh install.

    Every start prunes before the first dictation of the run, and on a machine
    that has never dictated there is nothing to prune yet.  An error line here
    would be a false alarm at every first start, so this one is silent.
    """
    with caplog.at_level("ERROR"):
        assert audiostore.prune(tmp_path / "not-here") == []

    assert caplog.text == ""


def test_a_failed_write_still_prunes_and_takes_its_leftover_with_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A full disk is the one moment this directory most needs shrinking.

    Until 2026-08-23 a failed write returned before the cleanup, so the cleanup
    was skipped exactly when it mattered — and the half-written ``.part`` stayed
    behind holding the space that had just run out, for up to ninety days.
    GitHub issue #44.
    """
    stale = tmp_path / "20260101T120000.000+0200.wav"
    stale.write_bytes(b"\0" * 100)
    long_ago = time.time() - (audiostore.MAX_AGE_DAYS + 1) * 86_400
    os.utime(stale, (long_ago, long_ago))

    def no_space(*_args: object, **_kwargs: object) -> None:
        raise OSError(28, "No space left on device")

    # Fails after the ``.part`` has been created, which is the shape a disk that
    # fills mid-write actually has.
    monkeypatch.setattr(audiostore.wave, "open", no_space)

    assert audiostore.keep(_tone(0.1), STAMP, directory=tmp_path) is None

    assert not stale.exists()
    assert list(tmp_path.iterdir()) == []


def test_a_cleanup_that_cannot_succeed_announces_itself(tmp_path: Path) -> None:
    """A read-only directory stops both bounds, and a log line is not telling anyone.

    Fail loud: a fallback is allowed only when it announces itself.  GitHub issue #45.
    """
    said: list[str] = []
    directory = tmp_path / "audio"
    old_file = _fill(directory, 2, size=10, age_days=200)
    directory.chmod(0o500)
    try:
        removed = audiostore.prune(directory, now=NOW, notify=said.append)
    finally:
        directory.chmod(0o700)

    assert said == [
        "Old dictation audio not cleared — its age and size limits are not holding"
    ]
    # Never costs a dictation: it returns rather than raising, and says what it
    # could not do rather than what it did.
    assert removed == []
    assert all(path.exists() for path in old_file)


def test_only_the_first_failed_cleanup_of_a_run_is_announced(tmp_path: Path) -> None:
    """The same once-per-run budget the write path keeps, for the same reason."""
    said: list[str] = []
    directory = tmp_path / "audio"
    _fill(directory, 2, size=10, age_days=200)
    directory.chmod(0o500)
    try:
        for _ in range(3):
            audiostore.prune(directory, now=NOW, notify=said.append)
    finally:
        directory.chmod(0o700)

    assert len(said) == 1


def test_a_failed_cleanup_nobody_is_listening_to_spends_no_card(tmp_path: Path) -> None:
    """The budget counts cards shown, not errors seen — the write path's rule."""
    said: list[str] = []
    directory = tmp_path / "audio"
    _fill(directory, 2, size=10, age_days=200)
    directory.chmod(0o500)
    try:
        audiostore.prune(directory, now=NOW)
        audiostore.prune(directory, now=NOW, notify=said.append)
    finally:
        directory.chmod(0o700)

    assert len(said) == 1


def test_the_write_and_the_cleanup_keep_separate_budgets(tmp_path: Path) -> None:
    """Two different pieces of news, so hearing one must not silence the other.

    A run where the sound was not kept *and* the old sound was not cleared has
    two things to say, and one counter would let the first swallow the second.
    """
    said: list[str] = []
    directory = tmp_path / "audio"
    directory.mkdir()
    # Aged against the real clock, because ``keep`` prunes with it: this test is
    # about what one dictation on his machine produces, not about a fixed moment.
    stale = directory / "20260101T120000.000+0200.wav"
    stale.write_bytes(b"\0" * 10)
    long_ago = time.time() - (audiostore.MAX_AGE_DAYS + 1) * 86_400
    os.utime(stale, (long_ago, long_ago))
    directory.chmod(0o500)
    try:
        audiostore.keep(_tone(0.1), STAMP, directory=directory, notify=said.append)
    finally:
        directory.chmod(0o700)

    assert said == [
        "Dictation audio not kept — the dictation was fine",
        "Old dictation audio not cleared — its age and size limits are not holding",
    ]


def test_a_partly_successful_cleanup_says_nothing(tmp_path: Path) -> None:
    """One stuck file is not both bounds stopping, and must not read as it.

    The next dictation sweeps again a second later.  Announcing here would spend
    the run's one card on something that already fixed itself.
    """
    said: list[str] = []
    reachable = _fill(tmp_path, 2, size=1000, age_days=200)
    # Deleting a file needs write permission on its *directory*, not on the file,
    # so an unwritable subdirectory is how one entry gets stuck while the rest go.
    locked = tmp_path / "locked"
    stuck = _fill(locked, 1, size=1000, age_days=200, prefix="stuck")[0]
    locked.chmod(0o500)
    try:
        removed = audiostore.prune(tmp_path, now=NOW, notify=said.append)
    finally:
        locked.chmod(0o700)

    assert sorted(p.name for p in removed) == sorted(p.name for p in reachable)
    assert stuck.exists()
    assert said == []


def test_a_file_that_vanishes_mid_sweep_does_not_cancel_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Measured during the review: four recordings past the age limit survived.

    And the error blamed the directory for being unreadable when it was not.
    Pruning after every dictation is what makes two things touching this
    directory at once ordinary.  GitHub issue #46.
    """
    files = _fill(tmp_path, 4, size=10, age_days=200)
    vanished: list[Path] = []
    real_scandir = os.scandir

    class _VanishingScan:
        """``os.scandir`` that deletes one entry before the sweep reaches it.

        The last of them in the directory's own order, chosen from the snapshot
        rather than by name: a real race is a file that goes after the listing
        and before the ``stat``, and which file that is depends on the order the
        filesystem hands back.
        """

        def __init__(self, directory: object) -> None:
            self._entries = list(real_scandir(directory))

        def __enter__(self) -> "_VanishingScan":
            return self

        def __exit__(self, *_exc: object) -> bool:
            return False

        def __iter__(self):  # noqa: ANN202
            for index, entry in enumerate(self._entries):
                if index == 0 and len(self._entries) > 1:
                    doomed = Path(self._entries[-1].path)
                    doomed.unlink()
                    vanished.append(doomed)
                yield entry

    monkeypatch.setattr(audiostore.os, "scandir", _VanishingScan)

    with caplog.at_level("DEBUG"):
        removed = audiostore.prune(tmp_path, now=NOW)

    survivors = [path for path in files if path not in vanished]
    # The sweep completed: everything still there and past the age limit went,
    # rather than the whole run being abandoned over one entry.
    assert sorted(p.name for p in removed) == sorted(p.name for p in survivors)
    assert list(tmp_path.iterdir()) == []
    # And it named what really happened rather than blaming the directory.
    assert vanished[0].name in caplog.text
    assert "went away" in caplog.text
    assert "could not read" not in caplog.text


def test_a_subdirectory_is_counted_and_cleared_like_everything_else(
    tmp_path: Path,
) -> None:
    """Measured during the review: 1 MB one level down, cap at 1000 bytes, nothing happened.

    "A bound that skips what it does not recognise is not a bound" is this
    module's own sentence, and a subdirectory was exactly what it did not
    recognise.  GitHub issue #47.
    """
    nested = tmp_path / "restored-from-backup"
    nested.mkdir()
    buried = nested / "20260801T120000.000+0200.wav"
    buried.write_bytes(b"\0" * 1_000_000)
    os.utime(buried, (NOW - 86_400, NOW - 86_400))

    removed = audiostore.prune(tmp_path, max_total_bytes=1000, now=NOW)

    assert removed == [buried]
    # The directory itself stays: removing one is not this module's job, and an
    # empty one costs nothing.
    assert nested.is_dir()


def test_a_symlinked_directory_is_not_followed(tmp_path: Path) -> None:
    """The one thing the bound deliberately skips, and it is the safe direction.

    Deleting through a link would delete files somewhere else on the disk that
    were never Tersio's — a worse failure than a bound that misses them.
    """
    outside = tmp_path / "outside"
    outside.mkdir()
    not_ours = outside / "20260801T120000.000+0200.wav"
    not_ours.write_bytes(b"\0" * 5000)
    os.utime(not_ours, (NOW - 86_400, NOW - 86_400))

    audio = tmp_path / "audio"
    audio.mkdir()
    (audio / "elsewhere").symlink_to(outside, target_is_directory=True)

    assert audiostore.prune(audio, max_total_bytes=0, now=NOW) == []
    assert not_ours.exists()


def test_the_arithmetic_behind_the_bound_is_the_one_in_the_docstring() -> None:
    """1 GiB is 33 554 seconds of speech, and that number decided the cap.

    Pinned so that changing the rate or the sample width has to be a decision
    about the disk bound rather than a change that silently moves it.
    """
    assert audiostore.BYTES_PER_SECOND == 32_000
    assert audiostore.MAX_TOTAL_BYTES // audiostore.BYTES_PER_SECOND == 33_554


# ----------------------------------------------------------------------
# The cleanup cannot cost a dictation (GitHub issue #52)
# ----------------------------------------------------------------------


def _nest(base: Path, depth: int) -> list[Path]:
    """*depth* directories inside one another, deepest last.

    Returned so the caller can take them down from the bottom: nothing that
    walks a tree by recursing can remove this one either.
    """
    made: list[Path] = []
    here = base
    for _ in range(depth):
        here = here / "d"
        here.mkdir()
        made.append(here)
    return made


def _too_deep_to_walk(base: Path) -> list[Path]:
    """A directory nested deeper than :func:`sys.setrecursionlimit` allows a walk.

    The depth is read from the running interpreter rather than hard-coded, so a
    Python that raises its own limit does not turn this into a test that passes
    without ever reaching the case.  A path long enough to hit the filesystem's
    own limit first skips instead, which is a missing measurement rather than a
    silent pass.
    """
    try:
        return _nest(base, sys.getrecursionlimit() + 150)
    except OSError as exc:  # pragma: no cover — filesystem-dependent
        pytest.skip(f"this filesystem will not nest that deep: {exc}")


def test_a_cleanup_that_raises_still_leaves_the_dictation_its_recording(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """``keep`` promises never to raise, and the cleanup is inside that promise.

    Until GitHub issue #52 the cleanup call sat outside the guard, so anything
    :func:`audiostore.prune` failed to catch came straight out of ``keep`` and
    broke a dictation whose audio was already safely on disk.
    """
    def refuses(*_args: object, **_kwargs: object) -> None:
        raise RecursionError("maximum recursion depth exceeded")

    monkeypatch.setattr(audiostore, "prune", refuses)

    with caplog.at_level("ERROR"):
        written = audiostore.keep(_tone(0.1), STAMP, directory=tmp_path)

    assert written == audiostore.path_for(STAMP, tmp_path)
    assert written.exists()
    assert "could not be cleared" in caplog.text


def test_a_cleanup_that_raises_is_not_reported_as_a_lost_recording(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The two failures are different news and must not borrow each other's card.

    Putting the cleanup inside the write's own guard would have been the cheap
    fix and the wrong one: the user would be told the sound was not kept, on a
    dictation whose sound is on disk, and the caller would lose the path.
    """
    said: list[str] = []

    def refuses(*_args: object, **_kwargs: object) -> None:
        raise RecursionError("maximum recursion depth exceeded")

    monkeypatch.setattr(audiostore, "prune", refuses)

    audiostore.keep(_tone(0.1), STAMP, directory=tmp_path, notify=said.append)

    assert said == [audiostore.PRUNE_FAILED_NOTICE]


def test_a_cleanup_that_raises_after_a_failed_write_costs_no_dictation_either(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second cleanup call is in an ``except`` block, where a raise escapes too.

    An exception raised while handling another one propagates, so this call was
    outside the guard in the same way the last one was — and this is the path a
    full disk takes, which is the moment the cleanup matters most.
    """
    def no_space(*_args: object, **_kwargs: object) -> None:
        raise OSError(28, "No space left on device")

    def refuses(*_args: object, **_kwargs: object) -> None:
        raise RecursionError("maximum recursion depth exceeded")

    monkeypatch.setattr(audiostore.wave, "open", no_space)
    monkeypatch.setattr(audiostore, "prune", refuses)

    assert audiostore.keep(_tone(0.1), STAMP, directory=tmp_path) is None


def test_a_directory_nested_deeper_than_the_sweep_can_walk_does_not_raise(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The escape the filing review could not construct, constructed.

    :func:`audiostore._files_under` walks subdirectories by calling itself, so a
    tree deeper than the interpreter's recursion limit raises ``RecursionError``
    — which is not an ``OSError`` and so went straight past the only guard
    ``prune`` had.  Measured 2026-08-27 for GitHub issue #52; before the fix
    both ``prune`` and ``keep`` raised.
    """
    base = tmp_path / "audio"
    base.mkdir()
    made = _too_deep_to_walk(base)
    try:
        with caplog.at_level("ERROR"):
            assert audiostore.prune(base, now=NOW) == []
    finally:
        for path in reversed(made):
            path.rmdir()

    # Not a pass by accident: the sweep really did fail, and really did say so.
    assert "could not be cleared" in caplog.text


def test_a_dictation_survives_a_directory_nested_deeper_than_the_sweep_can_walk(
    tmp_path: Path
) -> None:
    """The same tree, reached the way a dictation reaches it.

    ``keep`` raised here before GitHub issue #52, on a dictation the user had
    already been given the text of.
    """
    base = tmp_path / "audio"
    base.mkdir()
    made = _too_deep_to_walk(base)
    try:
        written = audiostore.keep(_tone(0.1), STAMP, directory=base)
    finally:
        for path in reversed(made):
            path.rmdir()

    assert written == audiostore.path_for(STAMP, base)
    assert written.exists()


# ----------------------------------------------------------------------
# Ticket #582: the name from a moment already parsed
# ----------------------------------------------------------------------


def test_a_moment_without_an_offset_is_refused() -> None:
    """Breaks if the refusal stays only in ``file_name``: a caller with a naive
    moment would get a name that no line of the log points at."""
    with pytest.raises(ValueError, match="UTC offset"):
        audiostore.file_name_for_moment(datetime(2026, 8, 23, 19, 3, 41, 994000))
