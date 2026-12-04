"""The guided recording session, with the microphone replaced.

Only the session loop is tested — what starts a clip, what redoes one, what
ends the session, and what reaches disk. The recording itself belongs to
`tests/test_audio.py` and the file format to `tests/test_clipstore.py`.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from scripts import record_clips
from scripts.clipstore import load_clips, write_clip
from tersio.audio import SAMPLE_RATE


class FakeRecorder:
    """Hands back a fixed length of audio and counts how often it was started."""

    sample_rate = SAMPLE_RATE

    def __init__(self, seconds: float = 4.0) -> None:
        self.seconds = seconds
        self.starts = 0
        self.closed = False

    def start(self) -> None:
        self.starts += 1

    def stop(self) -> np.ndarray | None:
        if self.seconds <= 0:
            return None
        return np.full(int(self.seconds * SAMPLE_RATE), 0.1, dtype=np.float32)

    def close(self) -> None:
        self.closed = True


def _answers(monkeypatch: pytest.MonkeyPatch, answers: list[str]) -> list[str]:
    """Feed *answers* to `input()` in order; EOFError once they run out."""
    queue = list(answers)

    def fake_input(prompt: str = "") -> str:  # noqa: ARG001
        if not queue:
            raise EOFError
        return queue.pop(0)

    monkeypatch.setattr("builtins.input", fake_input)
    return queue


def _run(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    answers: list[str],
    recorder: FakeRecorder | None = None,
    count: int = 2,
    language: str = "sv",
) -> tuple[int, FakeRecorder]:
    fake = recorder or FakeRecorder()
    monkeypatch.setattr(record_clips, "Recorder", lambda **_kwargs: fake)
    _answers(monkeypatch, answers)
    exit_code = record_clips.main(
        ["--count", str(count), "--dir", str(tmp_path), "--language", language]
    )
    return exit_code, fake


#: One clip, kept: start, stop, keep. The script is the yardstick, so nothing
#: is typed.
_ONE_CLIP = ["", "", ""]


def test_a_clip_is_stored_with_the_script_he_was_reading(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The yardstick is the script, not something he has to remember afterwards."""
    exit_code, _ = _run(monkeypatch, tmp_path, _ONE_CLIP, count=1)

    assert exit_code == record_clips.EXIT_OK
    clips = load_clips(tmp_path)
    assert len(clips) == 1
    assert clips[0].said == record_clips.SCRIPTS_BY_LANGUAGE["sv"][0]
    assert clips[0].seconds == pytest.approx(4.0, abs=0.01)


def test_each_clip_gets_the_next_script(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _run(monkeypatch, tmp_path, _ONE_CLIP * 3, count=3)

    assert [c.said for c in load_clips(tmp_path)] == record_clips.SCRIPTS_BY_LANGUAGE["sv"][:3]


def test_a_later_session_continues_with_the_scripts_it_has_not_reached_yet(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Clip 7 reads script 7, however many sessions it took to get there.

    Indexing by the position within the session would make every session
    re-record the first scripts under new clip numbers, so a script added
    after a round of clips could never be reached — which is exactly what
    Phase 6's pilot needed to do.
    """
    _run(monkeypatch, tmp_path, _ONE_CLIP * 3, count=3)
    _run(monkeypatch, tmp_path, _ONE_CLIP * 2, count=2)

    assert [c.said for c in load_clips(tmp_path)] == record_clips.SCRIPTS_BY_LANGUAGE["sv"][:5]


def test_the_scripts_wrap_round_once_every_one_has_been_recorded(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Recording past the end repeats the list rather than failing."""
    total = len(record_clips.SCRIPTS_BY_LANGUAGE["sv"])
    _run(monkeypatch, tmp_path, _ONE_CLIP * (total + 1), count=total + 1)

    clips = load_clips(tmp_path)
    assert len(clips) == total + 1
    assert clips[total].said == record_clips.SCRIPTS_BY_LANGUAGE["sv"][0]


def test_every_clip_records_which_language_it_was_read_in(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Without the label the bench can say what a model heard, never whether it was right."""
    _run(monkeypatch, tmp_path, _ONE_CLIP, count=1, language="sv")

    assert load_clips(tmp_path)[0].language == "sv"


def test_the_english_session_reads_the_english_scripts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _run(monkeypatch, tmp_path, _ONE_CLIP * 2, count=2, language="en")

    clips = load_clips(tmp_path)
    assert [c.said for c in clips] == record_clips.SCRIPTS_BY_LANGUAGE["en"][:2]
    assert [c.language for c in clips] == ["en", "en"]


def test_both_languages_live_in_one_directory_and_number_on_from_each_other(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """One directory means one bench run, one report, and both languages side by side."""
    _run(monkeypatch, tmp_path, _ONE_CLIP * 2, count=2, language="sv")
    _run(monkeypatch, tmp_path, _ONE_CLIP * 2, count=2, language="en")

    clips = load_clips(tmp_path)
    assert [c.clip_id for c in clips] == ["clip-01", "clip-02", "clip-03", "clip-04"]
    assert [c.language for c in clips] == ["sv", "sv", "en", "en"]


def test_the_first_english_clip_reads_the_first_english_script(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Script progress is counted per language, not per directory.

    Counting every clip in the directory would have the first English clip
    read English script 3 because three Swedish ones came before it, and the
    first two English scripts would never be reached.
    """
    _run(monkeypatch, tmp_path, _ONE_CLIP * 3, count=3, language="sv")
    _run(monkeypatch, tmp_path, _ONE_CLIP, count=1, language="en")

    assert load_clips(tmp_path)[3].said == record_clips.SCRIPTS_BY_LANGUAGE["en"][0]


def test_a_clip_from_before_the_labels_existed_counts_as_a_swedish_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """This script offered Swedish and nothing else until 2026-08-22.

    So an unlabelled clip was read from the Swedish list, and the next Swedish
    session has to carry on past it rather than re-record script 1.
    """
    write_clip(tmp_path, 1, np.full(SAMPLE_RATE, 0.1, dtype=np.float32), said="gammal")

    _run(monkeypatch, tmp_path, _ONE_CLIP, count=1, language="sv")

    assert load_clips(tmp_path)[1].said == record_clips.SCRIPTS_BY_LANGUAGE["sv"][1]


def test_an_unlabelled_clip_does_not_push_the_english_scripts_along(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    write_clip(tmp_path, 1, np.full(SAMPLE_RATE, 0.1, dtype=np.float32), said="gammal")

    _run(monkeypatch, tmp_path, _ONE_CLIP, count=1, language="en")

    assert load_clips(tmp_path)[1].said == record_clips.SCRIPTS_BY_LANGUAGE["en"][0]


def test_a_language_with_no_scripts_is_refused(tmp_path: Path) -> None:
    """A silent empty session would look like a finished measurement."""
    assert (
        record_clips.main(["--dir", str(tmp_path), "--language", "de"])
        == record_clips.EXIT_FAILURE
    )


def test_a_short_command_may_be_a_short_clip(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """One-or-two-word commands are the suspected weak spot for detection (spec #15).

    The 1.5 s floor exists to catch a script he never read out. Applied to a
    two-word command it rejects every honest reading instead, and the redo loop
    has no exit but quitting.
    """
    short = min(record_clips.SCRIPTS_BY_LANGUAGE["en"], key=lambda s: len(s.split()))
    assert len(short.split()) <= record_clips.SHORT_SCRIPT_WORDS

    assert record_clips.minimum_seconds(short) == record_clips.MIN_SHORT_SECONDS
    assert (
        record_clips.minimum_seconds(record_clips.SCRIPTS_BY_LANGUAGE["en"][0])
        == record_clips.MIN_USEFUL_SECONDS
    )


def test_a_short_reading_of_a_short_script_is_kept(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """0.8 s is an honest reading of a two-word command and a rejected one of a paragraph."""
    scripts = record_clips.SCRIPTS_BY_LANGUAGE["en"]
    first_short = next(
        i for i, s in enumerate(scripts) if len(s.split()) <= record_clips.SHORT_SCRIPT_WORDS
    )
    # Stand the session in front of the first short script by filling in the
    # ones before it, rather than reading them all at 0.8 s each.
    audio = np.full(2 * SAMPLE_RATE, 0.1, dtype=np.float32)
    for index in range(first_short):
        write_clip(tmp_path, index + 1, audio, said=scripts[index], language="en")

    _run(monkeypatch, tmp_path, _ONE_CLIP, recorder=FakeRecorder(seconds=0.8),
         count=1, language="en")

    clips = load_clips(tmp_path)
    assert len(clips) == first_short + 1
    assert clips[first_short].said == scripts[first_short]
    assert clips[first_short].seconds == pytest.approx(0.8, abs=0.01)


def test_the_english_set_has_a_script_short_enough_to_need_the_short_floor() -> None:
    """The floor and the corpus have to agree, or one of them is dead code.

    What the English scripts *say* is ticket #17's to settle at the sitting, and
    is deliberately not asserted here. That there is at least one short command
    is this ticket's, because `SHORT_SCRIPT_WORDS` exists only to let one be
    recorded.
    """
    scripts = record_clips.SCRIPTS_BY_LANGUAGE["en"]

    assert any(len(s.split()) <= record_clips.SHORT_SCRIPT_WORDS for s in scripts)
    assert any(len(s.split()) > record_clips.SHORT_SCRIPT_WORDS for s in scripts)


def test_the_script_is_shown_before_the_recording_starts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """He cannot read out what he was never shown."""
    _run(monkeypatch, tmp_path, _ONE_CLIP, count=1)

    printed = capsys.readouterr().out
    # Wrapped for the terminal, so the check is on a phrase rather than the line.
    assert "Jag hinner inte till mötet" in printed
    assert "Clip 1 of 1" in printed


def test_r_records_the_same_clip_again_without_consuming_its_number(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A rejected clip must not leave a hole in the numbering."""
    exit_code, fake = _run(monkeypatch, tmp_path, ["", "", "r", "", "", ""], count=1)

    assert exit_code == record_clips.EXIT_OK
    assert fake.starts == 2
    clips = load_clips(tmp_path)
    assert [c.clip_id for c in clips] == ["clip-01"]
    assert clips[0].said == record_clips.SCRIPTS_BY_LANGUAGE["sv"][0]


def test_a_redo_shows_the_same_script_again(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    _run(monkeypatch, tmp_path, ["", "", "r", "", "", ""], count=1)

    assert capsys.readouterr().out.count("Clip 1 of 1") == 2


def test_q_at_the_start_prompt_ends_the_session_with_nothing_saved(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    exit_code, fake = _run(monkeypatch, tmp_path, ["q"])

    assert exit_code == record_clips.EXIT_OK
    assert fake.starts == 0
    assert load_clips(tmp_path) == []
    assert fake.closed


def test_q_at_the_stop_prompt_keeps_the_clip_he_already_read_out(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Same reading of `q` as the dictation CLI: the script is already spoken."""
    exit_code, _ = _run(monkeypatch, tmp_path, ["", "q"], count=3)

    assert exit_code == record_clips.EXIT_OK
    clips = load_clips(tmp_path)
    assert len(clips) == 1
    assert clips[0].said == record_clips.SCRIPTS_BY_LANGUAGE["sv"][0]


def test_a_clip_too_short_to_judge_is_recorded_again(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeRecorder(seconds=0.4)
    monkeypatch.setattr(record_clips, "Recorder", lambda **_kwargs: fake)
    _answers(monkeypatch, ["", "", "", "", "q"])

    record_clips.main(["--count", "1", "--dir", str(tmp_path)])

    assert fake.starts >= 2
    assert load_clips(tmp_path) == []


def test_a_microphone_that_captured_nothing_does_not_write_an_empty_clip(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    fake = FakeRecorder(seconds=0.0)
    monkeypatch.setattr(record_clips, "Recorder", lambda **_kwargs: fake)
    _answers(monkeypatch, ["", "", "q"])

    record_clips.main(["--count", "1", "--dir", str(tmp_path)])

    assert load_clips(tmp_path) == []
    assert "nothing was captured" in capsys.readouterr().out


def test_a_second_session_numbers_on_from_the_first(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _run(monkeypatch, tmp_path, _ONE_CLIP, count=1)
    _run(monkeypatch, tmp_path, _ONE_CLIP, count=1)

    assert [c.clip_id for c in load_clips(tmp_path)] == ["clip-01", "clip-02"]


def test_the_session_says_when_there_are_still_too_few_clips(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """The criterion asks for four; stopping at two must not look finished."""
    _run(monkeypatch, tmp_path, _ONE_CLIP, count=1)

    assert "at least four clips" in capsys.readouterr().out


def test_four_clips_point_at_the_benchmark_as_the_next_step(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    _run(monkeypatch, tmp_path, _ONE_CLIP * 4, count=4)

    assert "scripts.bench_models" in capsys.readouterr().out


def test_a_count_of_zero_is_refused(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(record_clips, "Recorder", lambda **_kwargs: FakeRecorder())

    assert record_clips.main(["--count", "0", "--dir", str(tmp_path)]) == record_clips.EXIT_FAILURE


def test_the_microphone_is_released_even_when_the_session_is_interrupted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeRecorder()
    monkeypatch.setattr(record_clips, "Recorder", lambda **_kwargs: fake)

    def interrupt(prompt: str = "") -> str:  # noqa: ARG001
        raise KeyboardInterrupt

    monkeypatch.setattr("builtins.input", interrupt)
    record_clips.main(["--count", "1", "--dir", str(tmp_path)])

    assert fake.closed


def test_an_unreadable_old_sidecar_does_not_stop_the_session(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The reading is the expensive part, so a stray bad file must not block it.

    Counting the existing clips is only how the next script is chosen. Losing a
    whole recording session to a file left behind by an earlier one would cost
    far more than repeating a script he has already read.
    """
    write_clip(tmp_path, 1, np.full(SAMPLE_RATE, 0.1, dtype=np.float32), said="gammal")
    (tmp_path / "clip-01.lang").write_bytes(b"sv\xff\n")

    _run(monkeypatch, tmp_path, _ONE_CLIP, count=1, language="sv")

    saved = sorted(p.name for p in tmp_path.glob("clip-*.wav"))
    assert saved == ["clip-01.wav", "clip-02.wav"]
    assert (tmp_path / "clip-02.txt").read_text(encoding="utf-8").strip() == (
        record_clips.SCRIPTS_BY_LANGUAGE["sv"][0]
    )


# ----------------------------------------------------------------------
# The input level
# ----------------------------------------------------------------------


class QuietRecorder(FakeRecorder):
    """A microphone whose gain is wrong — audible, but far too quiet to measure.

    0.02 is the level the internal microphone actually produced on 2026-08-22
    with its capture gain 30 dB down, which is the defect that overturned the
    pilot's conclusion (`tersio.pipeline.QUIET_PEAK`).
    """

    def stop(self) -> np.ndarray | None:
        if self.seconds <= 0:
            return None
        return np.full(int(self.seconds * SAMPLE_RATE), 0.02, dtype=np.float32)


def test_a_clip_recorded_too_quietly_is_recorded_again(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """The gain lesson, applied where it can still be acted on.

    A quiet clip is not a bad reading — it is a broken input level, and every
    clip after it will be broken the same way. Saying so at the microphone costs
    one re-record; saying nothing costs the whole sitting and, worse, produces a
    model verdict measured on audio no dictation will ever sound like.

    The break this turns red: a quiet clip that returns instead of warning and
    recording again. The second start is what shows the script offered the same
    sentence again, and ``peaked at`` is the warning's own wording, which
    pytest's folder name for this test (printed by the script) does not contain.
    """
    _, recorder = _run(
        monkeypatch,
        tmp_path,
        # start, stop — rejected for its level — start, stop — rejected again —
        # then quit rather than loop.
        ["", "", "", "", "q"],
        recorder=QuietRecorder(),
        count=1,
        language="en",
    )

    assert recorder.starts == 2
    assert "peaked at" in capsys.readouterr().out
    assert load_clips(tmp_path) == []


def test_the_level_is_named_as_a_number_he_can_watch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    """Every clip prints its peak, not only the rejected ones.

    A number that appears only on failure cannot be watched drifting downwards,
    and drifting downwards is exactly what a capture gain does.
    """
    _run(monkeypatch, tmp_path, _ONE_CLIP, count=1, language="en")

    assert "peak 0.10" in capsys.readouterr().out


def test_a_healthy_level_is_kept_without_comment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _run(monkeypatch, tmp_path, _ONE_CLIP, count=1, language="en")

    assert len(load_clips(tmp_path)) == 1


def test_a_quiet_clip_he_stopped_with_q_is_still_kept(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`q` at the stop prompt keeps the clip, and the level does not override that.

    The existing rule (see `_record_one`): he has already read it out, and the
    key that ended the recording is not a verdict on the recording.
    """
    _run(monkeypatch, tmp_path, ["", "q"], recorder=QuietRecorder(), count=1, language="en")

    assert len(load_clips(tmp_path)) == 1
