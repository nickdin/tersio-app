"""The one line per dictation, and the promise that writing it never costs one.

Everything here writes into a temporary directory.  The real file holds the
text of things Nicklas said out loud, and a test suite has no business near it.
"""

from __future__ import annotations

import json
import logging
import os
import stat
from pathlib import Path

import pytest

from tersio import emplog
from tersio.config import default_profile


@pytest.fixture(autouse=True)
def _fresh_first_error_flag() -> None:
    """The once-per-run notice is module state; each test gets its own run."""
    emplog.reset_first_error_flag()


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_one_dictation_writes_one_line(tmp_path: Path) -> None:
    path = tmp_path / "empirics.jsonl"
    emplog.write_entry(
        mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m", path=path
    )
    lines = _read(path)
    assert len(lines) == 1
    assert lines[0]["mode"] == "raw"
    assert lines[0]["outcome"] == "pasted_raw"
    assert lines[0]["raw_text"] == "hej"


def test_entries_accumulate_rather_than_replace(tmp_path: Path) -> None:
    """AC13 is answered by ``wc -l``, which only works if nothing is overwritten."""
    path = tmp_path / "empirics.jsonl"
    for i in range(3):
        emplog.write_entry(
            mode="raw", outcome="pasted_raw", raw_text=f"nummer {i}",
            whisper_model="m", path=path,
        )
    assert [line["raw_text"] for line in _read(path)] == ["nummer 0", "nummer 1", "nummer 2"]


def test_swedish_letters_are_stored_as_letters(tmp_path: Path) -> None:
    """A log of ``\\u00e5\\u00e4\\u00f6`` escapes is a log nobody reads by eye."""
    path = tmp_path / "empirics.jsonl"
    emplog.write_entry(
        mode="raw", outcome="pasted_raw", raw_text="öppna mötet på måndag",
        whisper_model="m", path=path,
    )
    assert "öppna mötet på måndag" in path.read_text(encoding="utf-8")


def test_the_file_and_its_directory_are_readable_only_by_this_user(tmp_path: Path) -> None:
    """Every line holds something the user said out loud."""
    path = tmp_path / "state" / "tersio" / "empirics.jsonl"
    emplog.write_entry(
        mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m", path=path
    )
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


def _loose(tmp_path: Path) -> Path:
    """A state directory at 0755 holding a log at 0644, as a restore leaves them.

    Both are what :func:`emplog.write_entry` would never have created and what
    it must not accept: ``mkdir(mode=...)`` and the mode handed to
    :func:`os.open` only cover a path the call itself creates.  GitHub issue
    #53.  Nothing here goes anywhere near the real state directory.
    """
    directory = tmp_path / "state" / "tersio"
    directory.mkdir(parents=True)
    directory.chmod(0o755)
    path = directory / "empirics.jsonl"
    path.write_text("", encoding="utf-8")
    path.chmod(0o644)
    return path


def test_a_directory_and_a_log_that_were_already_there_are_tightened(
    tmp_path: Path,
) -> None:
    """0755 and 0644 are what a restored ``~/.local/state/`` arrives as.

    They must not stay: every line of this file is the text of something
    Nicklas said out loud.  The audio store beside it took the same two moves on
    2026-08-23 (GitHub issue #48); this is the log catching up (#53).
    """
    path = _loose(tmp_path)

    emplog.write_entry(
        mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m", path=path
    )

    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert "hej" in path.read_text(encoding="utf-8")


def test_a_verdict_tightens_them_the_same_way(tmp_path: Path) -> None:
    """The second writer, and it must not be the one that leaves the file open."""
    path = _loose(tmp_path)

    assert (
        emplog.write_verdict(
            dictation="2026-08-23T10:00:00.000+02:00", verdict="wrong", path=path
        )
        is True
    )

    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_the_tightening_says_it_happened(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Fail loud: a permission quietly changed under the user is a surprise.

    Both messages name the path they tightened, so the line in the journal is
    enough to tell the directory's case from the file's.
    """
    path = _loose(tmp_path)

    with caplog.at_level(logging.WARNING, logger="tersio.emplog"):
        emplog.write_entry(
            mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m",
            path=path,
        )

    assert str(path.parent) in caplog.text
    assert str(path) in caplog.text
    assert caplog.text.count("tightened") == 2


def test_nothing_is_said_when_there_was_nothing_to_tighten(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Every ordinary dictation goes through this path, so it has to stay quiet."""
    path = tmp_path / "state" / "tersio" / "empirics.jsonl"

    with caplog.at_level(logging.WARNING, logger="tersio.emplog"):
        emplog.write_entry(
            mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m",
            path=path,
        )
        emplog.write_entry(
            mode="raw", outcome="pasted_raw", raw_text="då", whisper_model="m",
            path=path,
        )

    assert caplog.text == ""


def test_tightening_leaves_a_deliberately_unwritable_directory_alone(
    tmp_path: Path,
) -> None:
    """Only group and other come off.  0500 is the owner's own decision.

    Clearing to 0700 unconditionally would quietly undo it, and the write that
    is meant to fail there would start succeeding instead.  The audio store's
    test of the same name is where this rule is written down.
    """
    blocked = tmp_path / "blocked"
    blocked.mkdir(mode=0o500)
    said: list[str] = []
    try:
        assert (
            emplog.write_entry(
                mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m",
                path=blocked / "empirics.jsonl", notify=said.append,
            )
            is None
        )
        assert stat.S_IMODE(blocked.stat().st_mode) == 0o500
        assert said, "the refusal is announced rather than swallowed"
    finally:
        blocked.chmod(0o700)


def _with_setgid_and_sticky(directory: Path) -> int:
    """Put setgid and sticky on *directory* alongside loose group and other bits.

    Returns the mode the filesystem actually gave it, which is not always the
    one asked for: Linux drops setgid when the directory's group is not one the
    caller belongs to, and some filesystems keep neither bit.  The caller skips
    rather than asserting a claim about the operating system.
    """
    directory.chmod(0o3755)
    return stat.S_IMODE(directory.stat().st_mode)


def test_tightening_keeps_setgid_and_sticky(tmp_path: Path) -> None:
    """Group and other go; setuid, setgid and sticky stay.  GitHub issue #63.

    The mask was ``mode & 0o700``, which kept the owner's three bits and threw
    the other three away with group and other, while the helper's own docstring
    said only group and other were cleared.  Neither of the two bits set
    here lets anyone read anything — sticky *restricts* who may delete what is
    in the directory — so taking them off made the directory less safe while
    claiming to make it more.
    """
    directory = tmp_path / "state" / "tersio"
    directory.mkdir(parents=True)
    was = _with_setgid_and_sticky(directory)
    if was != 0o3755:
        pytest.skip(f"this filesystem would not hold setgid and sticky: got {was:o}")

    emplog.write_entry(
        mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m",
        path=directory / "empirics.jsonl",
    )

    assert stat.S_IMODE(directory.stat().st_mode) == 0o3700


def _refuse_chmod(monkeypatch: pytest.MonkeyPatch) -> None:
    """A state directory whose mode cannot be changed, as a restore can leave one.

    The two ways it happens on a real machine are a log file left owned by
    another user, and an ``$XDG_STATE_HOME`` on a filesystem with no Unix
    permissions at all.  Neither can be built inside a temporary directory, so
    the ``chmod`` is made to raise instead.
    """

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise PermissionError("not yours to chmod")

    monkeypatch.setattr(Path, "chmod", refuse)


def test_a_directory_that_cannot_be_tightened_still_writes_the_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The line is written anyway, and the loose directory is announced.

    Refusing protected nothing.  The file is already sitting there with the
    wrong permissions whether or not this sentence is added to it, so refusing
    cost the sentence just spoken and bought no privacy for the ones already in
    the file — and it cost the recording as well, because
    :mod:`tersio.audiostore` names each WAV after the timestamp returned here.
    Decided by Nicklas on 2026-08-24, reversing #53's half of it; GitHub issue
    #64.
    """
    path = _loose(tmp_path)
    said: list[str] = []
    _refuse_chmod(monkeypatch)

    stamp = emplog.write_entry(
        mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m",
        path=path, notify=said.append,
    )

    assert stamp is not None, "the timestamp is what the recording is named after"
    assert "hej" in path.read_text(encoding="utf-8")
    assert said == [
        "Dictation log not locked down — anyone with an account on this "
        "machine may be able to read what you dictate"
    ]


def test_a_log_file_whose_own_mode_will_not_change_still_takes_the_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second of the two tightenings, answered the same way as the first.

    The directory's mode is set through :func:`pathlib.Path.chmod` and the
    file's through :func:`os.fchmod`; a filesystem that refuses one refuses the
    other, and neither may cost the dictation.
    """
    path = _loose(tmp_path)
    said: list[str] = []

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise PermissionError("not yours to chmod either")

    monkeypatch.setattr(os, "fchmod", refuse)

    stamp = emplog.write_entry(
        mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m",
        path=path, notify=said.append,
    )

    assert stamp is not None
    assert "hej" in path.read_text(encoding="utf-8")
    assert said, "a log left at 0644 is announced, not swallowed"


def test_the_announcement_says_who_can_reach_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A card reading "mode 0750" is a card Nicklas cannot act on.

    Group and other are different news — one names everybody with an account on
    this machine, the other names a group he may well be the only member of —
    so the sentence says which.
    """
    directory = tmp_path / "state" / "tersio"
    directory.mkdir(parents=True)
    directory.chmod(0o750)
    said: list[str] = []
    _refuse_chmod(monkeypatch)

    emplog.write_entry(
        mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m",
        path=directory / "empirics.jsonl", notify=said.append,
    )

    assert said == [
        "Dictation log not locked down — anyone in its group may be able to "
        "read what you dictate"
    ]


def test_a_tightening_that_will_not_happen_is_announced_once_but_logged_always(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The condition lasts the whole run, so one card; the journal gets every line.

    A card per dictation would say the same sentence forty times over a working
    day.  The log line is what a later reader reconstructs the run from, so that
    one is not rationed.
    """
    path = _loose(tmp_path)
    said: list[str] = []
    _refuse_chmod(monkeypatch)

    with caplog.at_level("ERROR"):
        for _ in range(3):
            emplog.write_entry(
                mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m",
                path=path, notify=said.append,
            )

    assert len(said) == 1
    assert caplog.text.count("could not be made private") == 3
    assert len(_read(path)) == 3, "every one of the three lines was written"


def test_a_failed_tightening_does_not_spend_the_failed_write_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two budgets, because they are two pieces of news.

    "The log could not be locked down" and "the log was not written at all" are
    different facts about a run, and being told the first must not silence the
    second.  The audio store keeps its budgets apart for the same reason.
    """
    said: list[str] = []
    # Both paths are built before the ``chmod`` is taken away, because
    # :func:`_loose` needs one itself to set the mode a restore leaves behind.
    loose, unwritable = _loose(tmp_path), _unwritable(tmp_path)
    _refuse_chmod(monkeypatch)

    emplog.write_entry(
        mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m",
        path=loose, notify=said.append,
    )
    emplog.write_entry(
        mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m",
        path=unwritable, notify=said.append,
    )

    assert said == [
        "Dictation log not locked down — anyone with an account on this "
        "machine may be able to read what you dictate",
        "Empirics log not written — the dictation was fine",
    ]


def test_the_profile_is_recorded_with_all_five_dials_and_the_two_additions(tmp_path: Path) -> None:
    path = tmp_path / "empirics.jsonl"
    emplog.write_entry(
        mode="cleaned", outcome="pasted_cleaned", raw_text="hej",
        cleaned_text="Hej.", profile=default_profile(), whisper_model="m", path=path,
    )
    profile = _read(path)[0]["profile"]
    assert profile["name"] == "Standard"
    # "id" is #385's: the profile's identity, null for Standard, which has none.
    assert set(profile) == {
        "name", "id", "polish", "written_language", "freedom", "structure", "emoji",
        "addition_swedish", "addition_english",
    }


def test_raw_mode_records_no_profile_and_no_recipient(tmp_path: Path) -> None:
    path = tmp_path / "empirics.jsonl"
    emplog.write_entry(
        mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m", path=path
    )
    entry = _read(path)[0]
    assert entry["profile"] is None
    assert entry["cleanup_provider"] is None
    assert entry["cleanup_model"] is None


def test_the_entry_records_the_language_and_how_sure_the_model_was(
    tmp_path: Path,
) -> None:
    """Reading the log has to separate a hearing error from a language error."""
    path = tmp_path / "empirics.jsonl"
    emplog.write_entry(
        mode="cleaned", outcome="pasted_cleaned", raw_text="this is a sentence",
        cleaned_text="This is a sentence.",
        whisper_model="m", language="en", confidence=0.93, detected=True, path=path,
    )
    entry = _read(path)[0]
    assert entry["language"] == "en"
    assert entry["confidence"] == 0.93
    assert entry["detected"] is True


def test_a_locked_language_is_recorded_without_a_confidence(tmp_path: Path) -> None:
    """A language with no confidence is a locked run, not missing data.

    Whisper hands a locked language straight back with a probability of 1.0,
    which is agreement with the setting rather than with the speaker
    (``tersio/transcribe.py``).  Storing that 1.0 would put a measurement that
    never happened into the file the pilot is read from.
    """
    path = tmp_path / "empirics.jsonl"
    emplog.write_entry(
        mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m",
        language="sv", path=path,
    )
    entry = _read(path)[0]
    assert entry["language"] == "sv"
    assert entry["confidence"] is None
    assert entry["detected"] is False


def test_a_detected_language_says_so_even_with_no_confidence(tmp_path: Path) -> None:
    """``detected`` is the recorded fact; the empty confidence is not a synonym.

    The two normally travel together, and a reader who deduced one from the
    other would be right until the day a model reported a language without a
    probability — and then wrong in the one direction that matters, calling a
    detection a locked setting.
    """
    path = tmp_path / "empirics.jsonl"
    emplog.write_entry(
        mode="cleaned", outcome="pasted_cleaned", raw_text="hello",
        cleaned_text="Hello.", whisper_model="m",
        language="en", confidence=None, detected=True, path=path,
    )
    entry = _read(path)[0]
    assert entry["confidence"] is None
    assert entry["detected"] is True


def _unwritable(tmp_path: Path) -> Path:
    """A log path whose parent is a regular file, so ``mkdir`` cannot succeed.

    A merely absent directory is no good here: :func:`write_entry` creates the
    directory it needs, and a test that thought it was failing was quietly
    passing.
    """
    blocker = tmp_path / "a-file-where-a-directory-should-be"
    blocker.write_text("not a directory")
    return blocker / "tersio" / "empirics.jsonl"


def test_a_write_that_cannot_happen_never_raises(tmp_path: Path) -> None:
    """A log that cannot be written must not cost the dictation it describes."""
    said: list[str] = []
    emplog.write_entry(
        mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m",
        path=_unwritable(tmp_path),
        notify=said.append,
    )
    # No exception is the assertion; the notice is the visible part of it.
    assert said == ["Empirics log not written — the dictation was fine"]


def test_a_failing_write_is_announced_once_per_run(tmp_path: Path) -> None:
    """A full disk must not turn into one card per sentence."""
    said: list[str] = []
    bad = tmp_path / "nope"
    bad.write_text("I am a file, not a directory")
    for _ in range(3):
        emplog.write_entry(
            mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m",
            path=bad / "empirics.jsonl", notify=said.append,
        )
    assert len(said) == 1


def test_a_notify_callback_that_itself_fails_is_contained(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    def explode(_message: str) -> None:
        raise RuntimeError("the notifier is also broken")

    with caplog.at_level("ERROR"):
        emplog.write_entry(
            mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m",
            path=_unwritable(tmp_path), notify=explode,
        )
    assert "notify callback raised" in caplog.text


def test_durations_are_rounded_rather_than_written_out_in_full(tmp_path: Path) -> None:
    path = tmp_path / "empirics.jsonl"
    emplog.write_entry(
        mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m",
        audio_duration_s=1.23456789, transcribe_s=0.987654321, path=path,
    )
    entry = _read(path)[0]
    assert entry["audio_duration_s"] == 1.235
    assert entry["transcribe_s"] == 0.988
    assert entry["cleanup_s"] is None


# ---------------------------------------------------------------------------
# Where the file lives
# ---------------------------------------------------------------------------

@pytest.mark.real_log_path
def test_the_default_path_is_under_the_state_directory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    assert emplog.log_path() == Path.home() / ".local/state/tersio/empirics.jsonl"


@pytest.mark.real_log_path
def test_an_absolute_xdg_state_home_is_honoured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", "/var/tmp/state")
    assert emplog.log_path() == Path("/var/tmp/state/tersio/empirics.jsonl")


@pytest.mark.real_log_path
def test_a_relative_xdg_state_home_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    """A relative value would put the log wherever Tersio happened to start."""
    monkeypatch.setenv("XDG_STATE_HOME", "some/relative/path")
    assert emplog.log_path() == Path.home() / ".local/state/tersio/empirics.jsonl"


# ---------------------------------------------------------------------------
# Marking a dictation wrong (GitHub issue #35)
# ---------------------------------------------------------------------------

def test_write_entry_returns_the_timestamp_it_wrote(tmp_path: Path) -> None:
    """The mark links to a dictation by timestamp, so the writer has to say it."""
    path = tmp_path / "empirics.jsonl"
    written = emplog.write_entry(
        mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m", path=path
    )
    assert written == _read(path)[0]["timestamp"]


def test_write_entry_returns_none_when_the_write_failed(tmp_path: Path) -> None:
    """No timestamp means no mark can be linked, which is the honest answer."""
    blocked = tmp_path / "a-file"
    blocked.write_text("not a directory", encoding="utf-8")
    assert (
        emplog.write_entry(
            mode="raw",
            outcome="pasted_raw",
            raw_text="hej",
            whisper_model="m",
            path=blocked / "empirics.jsonl",
        )
        is None
    )


def test_a_verdict_is_appended_as_its_own_line(tmp_path: Path) -> None:
    """Never a rewrite: the log is append-only and holds his own speech."""
    path = tmp_path / "empirics.jsonl"
    spoken = emplog.write_entry(
        mode="cleaned", outcome="pasted_cleaned", raw_text="hej", whisper_model="m",
        path=path,
    )
    assert emplog.write_verdict(dictation=spoken, verdict="wrong", path=path) is True

    lines = _read(path)
    assert len(lines) == 2
    assert lines[0]["raw_text"] == "hej", "the dictation line is left exactly as it was"
    assert lines[1] == {
        "timestamp": lines[1]["timestamp"],
        "kind": "verdict",
        "dictation": spoken,
        "verdict": "wrong",
        "reason": None,
        # Both added by GitHub issue #42, and both empty on a thumbs-down:
        # nothing was edited and no piece was taken.
        "edited_text": None,
        "took_part": False,
    }


def test_a_verdict_can_carry_a_reason(tmp_path: Path) -> None:
    path = tmp_path / "empirics.jsonl"
    spoken = emplog.write_entry(
        mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m", path=path
    )
    emplog.write_verdict(
        dictation=spoken, verdict="wrong", reason="fel siffra", path=path
    )
    assert _read(path)[1]["reason"] == "fel siffra"


def test_a_dictation_line_carries_no_kind(tmp_path: Path) -> None:
    """Absent ``kind`` means dictation — 59 lines predate the field."""
    path = tmp_path / "empirics.jsonl"
    emplog.write_entry(
        mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m", path=path
    )
    assert "kind" not in _read(path)[0]


def test_a_failed_verdict_write_says_so_rather_than_raising(tmp_path: Path) -> None:
    """Same rule as the dictation line: the log never breaks the program."""
    blocked = tmp_path / "a-file"
    blocked.write_text("not a directory", encoding="utf-8")
    said: list[str] = []
    assert (
        emplog.write_verdict(
            dictation="2026-08-23T10:00:00.000+02:00",
            verdict="wrong",
            notify=said.append,
            path=blocked / "empirics.jsonl",
        )
        is False
    )
    assert said, "the first failure of a run is announced"


def test_a_silent_failure_does_not_spend_the_once_per_run_notice(
    tmp_path: Path,
) -> None:
    """Found by review 2026-08-23, and it would have hidden a full disk.

    ``write_verdict`` passes no notifier — the mark's own caller tells the user
    itself.  If that failure still consumed the once-per-run budget, the very
    next dictation whose log line failed would be written off silently: no card,
    no "Empirics log not written", and dictations quietly stop being recorded.

    So the budget counts *cards shown*, not errors seen.
    """
    blocked = tmp_path / "a-file"
    blocked.write_text("not a directory", encoding="utf-8")
    dead = blocked / "empirics.jsonl"

    emplog.write_verdict(dictation="2026-08-23T10:00:00.000+02:00", path=dead)

    said: list[str] = []
    emplog.write_entry(
        mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m",
        notify=said.append, path=dead,
    )
    assert said, "the first failure with somebody listening is still announced"


def test_the_once_per_run_notice_is_still_only_once(tmp_path: Path) -> None:
    """The fix above must not turn the budget into one card per failure."""
    blocked = tmp_path / "a-file"
    blocked.write_text("not a directory", encoding="utf-8")
    dead = blocked / "empirics.jsonl"
    said: list[str] = []

    for _ in range(3):
        emplog.write_entry(
            mode="raw", outcome="pasted_raw", raw_text="hej", whisper_model="m",
            notify=said.append, path=dead,
        )
    assert len(said) == 1


# ---------------------------------------------------------------------------
# The four judgments (GitHub issue #42)
# ---------------------------------------------------------------------------

def test_each_of_the_five_judgments_is_its_own_line_beside_the_dictation(
    tmp_path: Path,
) -> None:
    """The ticket's fifth criterion, at this seam.

    Every judgment is a new line pointing at the dictation's timestamp, and the
    dictation's own line is byte-for-byte what it was before — which is the
    whole reason a judgment is not a field on it.
    """
    path = tmp_path / "empirics.jsonl"
    spoken = emplog.write_entry(
        mode="cleaned", outcome="boxed_cleaned", raw_text="hej", whisper_model="m",
        path=path,
    )
    before = path.read_text(encoding="utf-8")

    for judgment in emplog.JUDGMENTS:
        assert (
            emplog.write_verdict(dictation=spoken, verdict=judgment, path=path) is True
        )

    lines = _read(path)
    assert [line.get("verdict") for line in lines[1:]] == [
        "copied",
        "edited",
        "wrong",
        "unjudged",
        "never_shown",
    ]
    assert {line["dictation"] for line in lines[1:]} == {spoken}
    assert path.read_text(encoding="utf-8").startswith(before), (
        "the dictation's own line was rewritten"
    )


def test_the_five_judgments_are_the_whole_vocabulary() -> None:
    """No thumbs-up (GitHub issue #42), and one fifth word (issue #102).

    Copying an unedited sentence already says it was right, and a second way to
    say the same thing costs a decision every single time.  The fifth,
    ``never_shown``, is for a dictation that reached no box; Nicklas chose it on
    2026-08-29 over widening ``unjudged``.
    """
    assert emplog.JUDGMENTS == (
        "copied",
        "edited",
        "wrong",
        "unjudged",
        "never_shown",
    )


def test_an_edited_judgment_stores_the_sentence_that_was_copied(
    tmp_path: Path,
) -> None:
    """The ticket's second criterion: the correction is kept.

    Stored *beside* what Whisper heard and what the cleanup made of it, which
    are on the dictation's own line — all three together are what let the eval
    loop tell a cleanup failure from a change of mind.
    """
    path = tmp_path / "empirics.jsonl"
    spoken = emplog.write_entry(
        mode="cleaned", outcome="boxed_cleaned", raw_text="halv trea",
        cleaned_text="halv tio", whisper_model="m", path=path,
    )
    emplog.write_verdict(
        dictation=spoken,
        verdict=emplog.VERDICT_EDITED,
        edited_text="halv tre",
        path=path,
    )

    lines = _read(path)
    assert lines[1]["edited_text"] == "halv tre"
    assert (lines[0]["raw_text"], lines[0]["cleaned_text"]) == ("halv trea", "halv tio")


def test_a_judgment_that_is_not_an_edit_stores_no_sentence(tmp_path: Path) -> None:
    """An empty field rather than a repeat of the text nobody changed."""
    path = tmp_path / "empirics.jsonl"
    emplog.write_verdict(
        dictation="2026-08-23T10:00:00.000+02:00",
        verdict=emplog.VERDICT_COPIED,
        path=path,
    )
    assert _read(path)[0]["edited_text"] is None


def test_a_partial_copy_is_a_field_and_never_a_judgment(tmp_path: Path) -> None:
    """The amendment's third section (2026-08-27).

    Taking a piece says the user is not finished, which says nothing about
    whether the dictation was right — so it rides on the judgment's line rather
    than becoming a fifth one.  Without it, a dictation used in pieces and then
    replaced would be counted plain ``unjudged``, and the loop would be
    miscounting its own denominator.
    """
    path = tmp_path / "empirics.jsonl"
    emplog.write_verdict(
        dictation="2026-08-23T10:00:00.000+02:00",
        verdict=emplog.VERDICT_UNJUDGED,
        took_part=True,
        path=path,
    )

    line = _read(path)[0]
    assert line["verdict"] == "unjudged", "still one of the four"
    assert line["took_part"] is True
    assert line["verdict"] in emplog.JUDGMENTS


def test_a_dictation_that_was_used_whole_says_so_by_saying_nothing(
    tmp_path: Path,
) -> None:
    """``False`` is the ordinary case and is written rather than left out."""
    path = tmp_path / "empirics.jsonl"
    emplog.write_verdict(
        dictation="2026-08-23T10:00:00.000+02:00",
        verdict=emplog.VERDICT_COPIED,
        path=path,
    )
    assert _read(path)[0]["took_part"] is False


def test_a_judgment_pointing_at_nothing_is_refused(tmp_path: Path) -> None:
    """Unchanged by GitHub issue #42, and it has to be.

    A dictation whose log line was never written has nothing for a judgment to
    name.  Writing one anyway would put a line in the file that no reader can
    join to anything.
    """
    path = tmp_path / "empirics.jsonl"
    assert (
        emplog.write_verdict(
            dictation=None, verdict=emplog.VERDICT_COPIED, path=path
        )
        is False
    )
    assert not path.exists()
