"""The test clips on disk: Nicklas's voice, and what he meant to say.

Phase 3 chooses a Whisper model by having him read several models'
transcriptions of the same handful of Swedish clips.  That needs the clips to
outlive the recording session, so they go in a directory rather than in memory:
:mod:`scripts.record_clips` writes them, :mod:`scripts.bench_models` reads them,
and this module is the one place that knows the format.

The format is deliberately dull, because the whole point is that a person can
open the directory a month later and still work out what is in it::

    clips/clip-01.wav    16 kHz mono PCM, 16-bit — plays in any audio player
    clips/clip-01.txt    what he meant to say, UTF-8, one clip per file (optional)
    clips/clip-01.lang   which language he read it in, e.g. "sv" (optional)

The ``.lang`` sidecar arrived on 2026-08-22 with English dictation (GitHub issue
#16).  It is the yardstick Whisper's *language detection* is judged against, the
same way ``.txt`` is the yardstick its *hearing* is judged against: without it a
report can say which language a model thought it heard but never whether that
was right.  Clips recorded before that date have no ``.lang`` file and read back
as ``language=None`` — **unlabelled, which is not the same as Swedish.** This
module never fills that in; :mod:`scripts.record_clips` is the one place allowed
to reason about what an unlabelled clip was, because it is the module that wrote
them.

**The clips are his voice and stay on this machine.**  ``clips/`` is gitignored
and nothing here uploads, copies or transcribes anything — reading and writing
files is all this module does.

Why 16-bit integers on disk and float32 in memory: 16-bit PCM is what every
audio player and every other tool expects from a WAV file, and float32 in
-1.0..1.0 is what Whisper expects.  The conversion happens here, once, in both
directions, so no caller has to remember the 32768 (:mod:`tersio.transcribe`
refuses integer audio outright, and this is why it can afford to).
"""

from __future__ import annotations

import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from tersio.audio import SAMPLE_RATE

#: Where clips live unless a caller says otherwise: a directory in the repo
#: root, gitignored.  Kept inside the repo rather than under ``~/.local`` so
#: that "where are my clips" has a one-word answer while Phase 3 is being run.
DEFAULT_CLIPS_DIR = Path(__file__).resolve().parent.parent / "clips"

#: Clips are numbered, not named, so that sorting them by filename puts them in
#: the order they were recorded.  Two digits is plenty: this is a handful of
#: clips recorded in one sitting, not a corpus.
_CLIP_STEM = "clip-{:02d}"

#: int16 spans -32768..32767, so this is what converts between it and the
#: -1.0..1.0 float32 range Whisper works in.
_INT16_FULL_SCALE = 32768.0

#: The sidecar naming the language a clip was read in.  Its own file rather than
#: a line inside the ``.txt``, because that one is compared character for
#: character against a transcription and anything else in it would corrupt the
#: comparison.
LANGUAGE_SUFFIX = ".lang"


class ClipError(Exception):
    """A clip could not be read or written."""


@dataclass(frozen=True)
class Clip:
    """One recorded clip and, if he typed it, what he meant to say.

    Attributes
    ----------
    clip_id:
        The stem of both files, e.g. ``"clip-01"``.  It is what identifies the
        clip in the benchmark results and in the report table.
    wav_path:
        The audio.
    said:
        What Nicklas meant to say, or ``None`` if he skipped typing it.  It is
        the yardstick a transcription is read against — without it, a reader a
        week later has only several models disagreeing and no way to tell which
        one is right.
    seconds:
        Length of the audio, from the file's own frame count.
    language:
        The two-letter code of the language he read the script in, lower-cased,
        or ``None`` when no ``.lang`` sidecar sits beside the clip.  ``None``
        means *nobody wrote it down* — never "it was Swedish".  It is what a
        detected language is compared against, so a wrong one here would make
        every model look wrong at the same place.
    """

    clip_id: str
    wav_path: Path
    said: str | None
    seconds: float
    language: str | None = None


def clip_stem(number: int) -> str:
    """The stem for clip *number* (1-based), e.g. ``3`` → ``"clip-03"``."""
    return _CLIP_STEM.format(number)


def next_clip_number(directory: Path) -> int:
    """The number a new clip should take in *directory* (1-based).

    Counts up from the highest existing clip rather than from how many files
    there are, so deleting a bad clip from the middle never makes the next
    recording overwrite a good one.
    """
    highest = 0
    for wav in directory.glob("clip-*.wav"):
        try:
            number = int(wav.stem.split("-", 1)[1])
        except (IndexError, ValueError):
            # Someone else's file that happens to start with "clip-". Leave it
            # alone rather than guessing what it is.
            continue
        highest = max(highest, number)
    return highest + 1


def write_clip(
    directory: Path,
    number: int,
    audio: np.ndarray,
    said: str | None = None,
    sample_rate: int = SAMPLE_RATE,
    language: str | None = None,
) -> Clip:
    """Write float32 *audio* as clip *number* in *directory*.

    Parameters
    ----------
    audio:
        Float32 samples in -1.0..1.0, shape ``(N,)`` — what
        :class:`tersio.audio.Recorder` hands back.
    said:
        What was meant to be said.  ``None`` or empty leaves no ``.txt`` file,
        so an absent sidecar means "not written down" rather than "written down
        as nothing" — and it *removes* one left by an earlier clip of the same
        number, which :func:`_write_sidecar` explains.
    language:
        The language the script was read in, e.g. ``"sv"``.  Written to a
        ``.lang`` sidecar, lower-cased and trimmed; ``None`` or empty leaves no
        file, on the same reading as *said*.

    Raises
    ------
    ClipError
        If *audio* is empty, or holds integer samples.  Integer samples are
        refused for the same reason :mod:`tersio.transcribe` refuses them: the
        conversion would succeed, the scale would be 32768× out, and nothing
        would report an error until a person noticed the clip was noise.
    """
    if audio is None or len(audio) == 0:
        raise ClipError("refusing to write an empty clip")
    if np.issubdtype(audio.dtype, np.integer):
        raise ClipError(
            f"clip audio arrived as {audio.dtype}; this writer expects float32 in "
            f"-1.0..1.0. Divide by the format's maximum (32768 for int16) first."
        )

    directory.mkdir(parents=True, exist_ok=True)
    stem = clip_stem(number)
    wav_path = directory / f"{stem}.wav"

    # Clipping rather than wrapping: a sample slightly over 1.0 (a loud plosive
    # into a hot microphone) would otherwise wrap to full-scale negative and
    # arrive as a click that Whisper hears as a word.
    clipped = np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0)
    samples = (clipped * (_INT16_FULL_SCALE - 1)).astype(np.int16)

    try:
        with wave.open(str(wav_path), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(sample_rate)
            out.writeframes(samples.tobytes())
    except (OSError, wave.Error) as exc:
        raise ClipError(f"could not write {wav_path}: {exc}") from exc

    text = (said or "").strip()
    _write_sidecar(directory / f"{stem}.txt", text)

    code = (language or "").strip().lower()
    _write_sidecar(directory / f"{stem}{LANGUAGE_SUFFIX}", code)

    return Clip(
        clip_id=stem,
        wav_path=wav_path,
        said=text or None,
        seconds=len(samples) / sample_rate,
        language=code or None,
    )


def _write_sidecar(path: Path, value: str) -> None:
    """Write *value* beside a clip, or clear the sidecar when it is empty.

    Removing is the half that matters.  Clip numbers are reused — re-recording
    ``clip-05`` over a Swedish one writes a new WAV under the same stem — and a
    sidecar that is only ever written would survive that, leaving the old
    script or the old language beside new audio.  :func:`load_clips` would then
    read it, and both sidecars are yardsticks: the bench would score the new
    clip's words against the old script, or its detected language against a
    language nobody spoke.  The returned :class:`Clip` already says the sidecar
    is absent, so leaving the file behind also makes the two disagree.
    """
    if value:
        path.write_text(value + "\n", encoding="utf-8")
        return
    path.unlink(missing_ok=True)


def read_audio(wav_path: Path) -> np.ndarray:
    """Read a clip's WAV file as float32 samples in -1.0..1.0.

    Raises
    ------
    ClipError
        If the file cannot be read, or is not the 16 kHz 16-bit mono format
        :func:`write_clip` produces.  Refusing an unexpected format is
        deliberate, and the sample rate is the reason it matters most: a
        22 kHz file read as though it were 16 kHz still transcribes, at the
        wrong speed and pitch, and every model in the benchmark would then be
        compared on audio none of them was meant to hear.
    """
    try:
        with wave.open(str(wav_path), "rb") as src:
            channels = src.getnchannels()
            width = src.getsampwidth()
            rate = src.getframerate()
            frames = src.readframes(src.getnframes())
    except (OSError, wave.Error) as exc:
        raise ClipError(f"could not read {wav_path}: {exc}") from exc

    if channels != 1 or width != 2 or rate != SAMPLE_RATE:
        raise ClipError(
            f"{wav_path.name} is {channels}-channel {width * 8}-bit audio at "
            f"{rate} Hz; this reader handles the 1-channel 16-bit "
            f"{SAMPLE_RATE} Hz files record_clips.py writes."
        )
    return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / _INT16_FULL_SCALE


def load_clips(directory: Path) -> list[Clip]:
    """Every clip in *directory*, in recording order.

    Reads each WAV's header for its length but not its samples — the benchmark
    wants to list the clips long before it wants to transcribe them.  An empty
    list means the directory holds no clips, which callers should report rather
    than treat as a benchmark of nothing.
    """
    clips: list[Clip] = []
    for wav_path in sorted(directory.glob("clip-*.wav")):
        try:
            with wave.open(str(wav_path), "rb") as src:
                seconds = src.getnframes() / src.getframerate()
        except (OSError, wave.Error) as exc:
            raise ClipError(f"could not read {wav_path}: {exc}") from exc
        clips.append(
            Clip(
                clip_id=wav_path.stem,
                wav_path=wav_path,
                said=_read_script(wav_path.with_suffix(".txt")),
                seconds=seconds,
                language=_read_language(wav_path.with_suffix(LANGUAGE_SUFFIX)),
            )
        )
    return clips


def _read_sidecar(path: Path, refusal: str) -> str | None:
    """The text of a sidecar file, trimmed, or ``None`` if there is none.

    Every sidecar is a yardstick — the script a transcription is compared
    against, the language a detection is compared against — so text that is not
    UTF-8 is refused rather than repaired.  A yardstick silently patched with
    replacement characters would make every model look wrong at the same place,
    which is worse than having no yardstick at all.  *refusal* is the sentence
    that says which yardstick this one is.

    ``UnicodeDecodeError`` is a ``ValueError``, so it does not fall under the
    ``OSError`` beside it.  That inheritance has caught this repo twice — here
    and in ``tersio/desktop/kde/hotkeys.py``'s friendly-name read, in the Phase 1 review — so
    both sidecars are read through this one function rather than each writing
    the ``except`` clauses out again.
    """
    if not path.exists():
        return None
    try:
        text = path.read_text(encoding="utf-8").strip()
    except UnicodeDecodeError as exc:
        raise ClipError(
            f"{path.name} is not UTF-8 ({exc.reason} at byte {exc.start}). {refusal}"
        ) from exc
    except OSError as exc:
        raise ClipError(f"could not read {path}: {exc}") from exc
    return text or None


def _read_script(txt_path: Path) -> str | None:
    """The script beside a clip, or ``None`` if there is none."""
    return _read_sidecar(
        txt_path,
        "It is the text a transcription is judged against, so it is refused rather "
        "than repaired — save it as UTF-8, or delete it to leave the clip unjudged.",
    )


def _read_language(lang_path: Path) -> str | None:
    """The language label beside a clip, lower-cased, or ``None`` if there is none.

    Case-folded on the way in so that ``EN`` and ``en`` are one label: a report
    listing both would look like two languages where there was one.
    """
    code = _read_sidecar(
        lang_path,
        "It is the language a detection is judged against, so it is refused rather "
        "than repaired — save it as UTF-8, or delete it to leave the clip unlabelled.",
    )
    return code.lower() if code else None


__all__ = [
    "DEFAULT_CLIPS_DIR",
    "LANGUAGE_SUFFIX",
    "Clip",
    "ClipError",
    "clip_stem",
    "load_clips",
    "next_clip_number",
    "read_audio",
    "write_clip",
]
