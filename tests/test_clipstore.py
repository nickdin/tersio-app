"""The clips on disk: what gets written, what gets refused, what comes back.

Nothing here touches a microphone — the audio is generated. What is being
tested is the file format and the guards around it, because those are what a
benchmark's numbers rest on.
"""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np
import pytest

from scripts import clipstore
from tersio.audio import SAMPLE_RATE


def _tone(seconds: float = 0.5, amplitude: float = 0.5) -> np.ndarray:
    """A quiet sine wave — audio-shaped, and cheap to compare."""
    t = np.arange(int(seconds * SAMPLE_RATE), dtype=np.float32) / SAMPLE_RATE
    return (amplitude * np.sin(2 * np.pi * 220.0 * t)).astype(np.float32)


def test_a_written_clip_reads_back_as_the_same_audio(tmp_path: Path) -> None:
    clip = clipstore.write_clip(tmp_path, 1, _tone())

    back = clipstore.read_audio(clip.wav_path)

    assert back.dtype == np.float32
    assert len(back) == len(_tone())
    # 16-bit quantisation loses a little; one step is 1/32768.
    assert np.max(np.abs(back - _tone())) < 1e-4


def test_the_wav_is_the_format_every_audio_player_expects(tmp_path: Path) -> None:
    clip = clipstore.write_clip(tmp_path, 1, _tone())

    with wave.open(str(clip.wav_path), "rb") as src:
        assert src.getnchannels() == 1
        assert src.getsampwidth() == 2
        assert src.getframerate() == SAMPLE_RATE


def test_what_he_said_is_written_beside_the_audio(tmp_path: Path) -> None:
    clip = clipstore.write_clip(tmp_path, 3, _tone(), said="  hej på dig  ")

    assert clip.said == "hej på dig"
    assert (tmp_path / "clip-03.txt").read_text(encoding="utf-8") == "hej på dig\n"


def test_the_language_he_spoke_is_written_beside_the_audio(tmp_path: Path) -> None:
    """Which language a clip was read in is the yardstick detection is judged against."""
    clip = clipstore.write_clip(tmp_path, 3, _tone(), said="hello", language="en")

    assert clip.language == "en"
    assert (tmp_path / "clip-03.lang").read_text(encoding="utf-8") == "en\n"


def test_a_clip_recorded_before_languages_existed_reads_back_unlabelled(
    tmp_path: Path,
) -> None:
    """Absent means "nobody wrote it down", never "it was Swedish"."""
    clipstore.write_clip(tmp_path, 1, _tone(), said="hej")

    assert clipstore.load_clips(tmp_path)[0].language is None
    assert not (tmp_path / "clip-01.lang").exists()


def test_the_language_label_survives_a_round_trip(tmp_path: Path) -> None:
    clipstore.write_clip(tmp_path, 1, _tone(), said="hej", language="sv")
    clipstore.write_clip(tmp_path, 2, _tone(), said="hello", language="en")

    assert [c.language for c in clipstore.load_clips(tmp_path)] == ["sv", "en"]


def test_a_language_label_is_read_case_folded_and_trimmed(tmp_path: Path) -> None:
    """`EN\n` and `en` are the same label; a report that showed both would look wrong."""
    clipstore.write_clip(tmp_path, 1, _tone())
    (tmp_path / "clip-01.lang").write_text("  EN \n", encoding="utf-8")

    assert clipstore.load_clips(tmp_path)[0].language == "en"


def test_an_empty_language_label_reads_as_unlabelled(tmp_path: Path) -> None:
    clipstore.write_clip(tmp_path, 1, _tone(), language="   ")

    assert clipstore.load_clips(tmp_path)[0].language is None
    assert not (tmp_path / "clip-01.lang").exists()


def test_a_language_label_that_is_not_utf8_is_refused(tmp_path: Path) -> None:
    clipstore.write_clip(tmp_path, 1, _tone())
    (tmp_path / "clip-01.lang").write_bytes(b"\xe9")

    with pytest.raises(clipstore.ClipError, match="clip-01.lang"):
        clipstore.load_clips(tmp_path)


def test_clips_of_one_language_can_be_counted(tmp_path: Path) -> None:
    """`record_clips` needs it to know which script the next English clip reads."""
    clipstore.write_clip(tmp_path, 1, _tone(), language="sv")
    clipstore.write_clip(tmp_path, 2, _tone(), language="en")
    clipstore.write_clip(tmp_path, 3, _tone(), language="en")

    clips = clipstore.load_clips(tmp_path)

    assert [c.clip_id for c in clips if c.language == "en"] == ["clip-02", "clip-03"]


def test_no_sidecar_is_written_when_he_skipped_it(tmp_path: Path) -> None:
    """An absent file means "not written down", never "he said nothing"."""
    clip = clipstore.write_clip(tmp_path, 1, _tone(), said="   ")

    assert clip.said is None
    assert not (tmp_path / "clip-01.txt").exists()


def test_empty_audio_is_refused(tmp_path: Path) -> None:
    with pytest.raises(clipstore.ClipError, match="empty"):
        clipstore.write_clip(tmp_path, 1, np.zeros(0, dtype=np.float32))


def test_integer_audio_is_refused_rather_than_scaled(tmp_path: Path) -> None:
    """The same guard `tersio.transcribe` has, for the same reason."""
    with pytest.raises(clipstore.ClipError, match="32768"):
        clipstore.write_clip(tmp_path, 1, np.zeros(10, dtype=np.int16))


def test_samples_over_full_scale_clip_instead_of_wrapping(tmp_path: Path) -> None:
    """A wrap would turn a loud plosive into a click Whisper hears as a word."""
    loud = np.array([2.0, -2.0, 0.0], dtype=np.float32)

    clip = clipstore.write_clip(tmp_path, 1, loud)
    back = clipstore.read_audio(clip.wav_path)

    assert back[0] > 0.99
    assert back[1] < -0.99


def test_audio_at_the_wrong_sample_rate_is_refused(tmp_path: Path) -> None:
    """Reading 22 kHz as 16 kHz transcribes fine, at the wrong speed."""
    wrong = tmp_path / "clip-01.wav"
    with wave.open(str(wrong), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(22_050)
        out.writeframes(np.zeros(100, dtype=np.int16).tobytes())

    with pytest.raises(clipstore.ClipError, match="22050 Hz"):
        clipstore.read_audio(wrong)


def test_stereo_is_refused(tmp_path: Path) -> None:
    stereo = tmp_path / "clip-01.wav"
    with wave.open(str(stereo), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        out.writeframes(np.zeros(200, dtype=np.int16).tobytes())

    with pytest.raises(clipstore.ClipError, match="2-channel"):
        clipstore.read_audio(stereo)


def test_numbering_counts_up_from_the_highest_not_from_how_many(tmp_path: Path) -> None:
    """Deleting a bad clip must never make the next recording overwrite a good one."""
    clipstore.write_clip(tmp_path, 1, _tone())
    clipstore.write_clip(tmp_path, 2, _tone())
    clipstore.write_clip(tmp_path, 3, _tone())
    (tmp_path / "clip-02.wav").unlink()

    assert clipstore.next_clip_number(tmp_path) == 4


def test_numbering_starts_at_one_in_an_empty_directory(tmp_path: Path) -> None:
    assert clipstore.next_clip_number(tmp_path) == 1


def test_a_stranger_s_file_does_not_disturb_the_numbering(tmp_path: Path) -> None:
    (tmp_path / "clip-notes.wav").write_bytes(b"")
    clipstore.write_clip(tmp_path, 1, _tone())

    assert clipstore.next_clip_number(tmp_path) == 2


def test_clips_load_in_recording_order_with_their_lengths(tmp_path: Path) -> None:
    clipstore.write_clip(tmp_path, 2, _tone(seconds=0.25), said="andra")
    clipstore.write_clip(tmp_path, 1, _tone(seconds=0.5), said="första")

    clips = clipstore.load_clips(tmp_path)

    assert [c.clip_id for c in clips] == ["clip-01", "clip-02"]
    assert [c.said for c in clips] == ["första", "andra"]
    assert clips[0].seconds == pytest.approx(0.5, abs=0.01)
    assert clips[1].seconds == pytest.approx(0.25, abs=0.01)


def test_an_empty_directory_holds_no_clips(tmp_path: Path) -> None:
    assert clipstore.load_clips(tmp_path) == []


def test_a_sidecar_that_is_not_utf8_is_refused_not_repaired(tmp_path: Path) -> None:
    """A mangled yardstick is worse than a missing one.

    `UnicodeDecodeError` is a `ValueError`, so it does not fall under the
    `OSError` beside it — the same inheritance that caught `tersio/desktop/kde/hotkeys.py`
    in the Phase 1 review. Found here by `/cheap-review` on `966226a`.
    """
    clipstore.write_clip(tmp_path, 1, _tone(), said="hej")
    (tmp_path / "clip-01.txt").write_bytes("buffé och dessert".encode("latin-1"))

    with pytest.raises(clipstore.ClipError, match="not UTF-8"):
        clipstore.load_clips(tmp_path)


def test_one_bad_sidecar_names_itself(tmp_path: Path) -> None:
    """The message has to say which file, or he has six to open by hand."""
    clipstore.write_clip(tmp_path, 1, _tone())
    clipstore.write_clip(tmp_path, 2, _tone())
    (tmp_path / "clip-02.txt").write_bytes(b"\xe9")

    with pytest.raises(clipstore.ClipError, match="clip-02.txt"):
        clipstore.load_clips(tmp_path)


def test_re_recording_a_clip_clears_the_old_language_label(tmp_path: Path) -> None:
    """A stale label would score new audio against a language nobody spoke."""
    clipstore.write_clip(tmp_path, 5, _tone(), said="hej", language="sv")

    clip = clipstore.write_clip(tmp_path, 5, _tone(), said="hello")

    assert clip.language is None
    assert not (tmp_path / "clip-05.lang").exists()
    assert clipstore.load_clips(tmp_path)[0].language is None


def test_re_recording_a_clip_clears_the_old_script(tmp_path: Path) -> None:
    """The same hazard on the other sidecar: words judged against an old script."""
    clipstore.write_clip(tmp_path, 5, _tone(), said="hej på dig")

    clip = clipstore.write_clip(tmp_path, 5, _tone())

    assert clip.said is None
    assert not (tmp_path / "clip-05.txt").exists()
    assert clipstore.load_clips(tmp_path)[0].said is None
