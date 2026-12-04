"""Configuration loading and persistence for Tersio.

Copied from Dikta's ``dikta/config.py`` on 2026-08-19 and **trimmed** — this is
the one file the plan asked to shrink rather than carry over (``CLAUDE.md``
§ The Dikta boundary: the reuse goes one way, by copy).  What survived is the
part that has been earning its keep: the profile dataclass, the atomic save,
the rescue of an unreadable file, and the range check on the fields that are
arithmetic.  What was cut, and why:

* **The two API-key fields.**  Tersio has none, deliberately — the key comes
  from the environment or from the desktop secret store, never from a file.
  See ``tersio/cleanup.py``, "Credentials".
* **The three migrations away from retired defaults.**  Every one of them
  recognises a value only a Windows-era Dikta config can hold, and Tersio has
  never written a config file before today, so there is nothing to migrate
  from.  Carrying them would be carrying code that can never run.

  **Tersio's own defaults have moved once since**, when the two dictation keys
  traded places on 2026-08-24 (GitHub issue #5), and a migration was weighed and
  refused again.  The reasoning is in :meth:`Config._separate_the_hotkeys`,
  where the state it would have repaired is reported instead.
* **The hotkey fields, as Dikta has them.**  Dikta stores pynput key names and
  reads them at every keypress; on Wayland the desktop owns the binding and
  its own record is the only honest one (``docs/wayland-input.md``,
  ``tersio/desktop/``).  Phase 5 answered what to store instead:
  ``hotkey_cleaned`` and ``hotkey_raw`` hold the combination Tersio *asks* for
  the first time each shortcut is registered, and nothing after that.  Editing
  one changes no key on a machine where the shortcut already exists — System
  Settings does that — which the fields' own comments say, because a setting
  that silently does nothing is worse than no setting.
* **``cleanup_enabled``, ``mic_afterglow_seconds``, ``first_run_done``.**  The
  first is decided by which of the two hotkeys was pressed rather than by a
  setting; the other two belong to features this plan puts out of scope.

Where it lives
--------------
``~/.config/tersio/config.json``, beside the restore token — the XDG location,
respecting ``$XDG_CONFIG_HOME``.  Dikta keeps its config inside the repository,
which is right for a program installed as a folder and wrong for one whose
repository is a working tree.

Usage::

    cfg = Config.load()
    cfg.cleanup_model = "claude-haiku-4-5"
    cfg.save()

Profile system
--------------
A :class:`Profile` is a named combination of five cleanup dials.  The active
profile is resolved at dictation time via :meth:`Config.get_active_profile`.

Dial ranges:
  - ``polish``            0-3  (cleanup intensity)
  - ``written_language``  0-3  (spoken→written normalisation)
  - ``freedom``           0-3  (stylistic rewriting latitude)
  - ``structure``         0-3  (structural organisation)
  - ``emoji``             0-2  (never / keep-if-spoken / add)
"""

from __future__ import annotations

import json
import logging
import math
import os
import tempfile
import threading
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from tersio.exception_text import exception_message, exception_text
from tersio.shortcuts import DEFAULT_TRIGGER as _DEFAULT_TRIGGER
from tersio.shortcuts import DEFAULT_TRIGGER_RAW as _DEFAULT_TRIGGER_RAW
from tersio.shortcuts import DEFAULT_TRIGGER_MARK as _DEFAULT_TRIGGER_MARK
from tersio.shortcuts import DEFAULT_TRIGGER_TRANSLATE as _DEFAULT_TRIGGER_TRANSLATE
from tersio.transcribe import DEFAULT_DETECTING_MODEL as _DEFAULT_DETECTING_MODEL
from tersio.transcribe import DEFAULT_SWEDISH_MODEL as _DEFAULT_SWEDISH_MODEL

logger = logging.getLogger(__name__)


class _RepairsReported:
    """What each kind of repair last said, so a repeat is not said again.

    Ticket #392.  The profiles are re-read as each dictation begins, when the
    tray menu opens and on every action of the profile window, and each read
    repairs what it finds.  A repair is logged at WARNING when it differs from
    what the last read of the same kind reported, in this process, start-up
    included.  A read of a kind that found nothing empties that kind's memory,
    so a fault that is fixed and comes back is said again.  A repeated repair is
    never moved to a lower level: a repair is never silent.

    Reads of one kind are one stream, whichever road made them, because the
    roads all read the same file.  A kind is warned and remembered as soon as its
    repairs are found, so a read that raises afterwards (a name that is a list,
    met by a re-read) has already said and remembered what it found before it
    raised.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last: dict[str, frozenset[str]] = {}

    def warn(self, kind: str, said: "list[tuple[str, tuple[Any, ...]]]") -> None:
        """Log each ``(format, args)`` in *said* not reported by the last read of *kind*."""
        with self._lock:
            previous = self._last.get(kind, frozenset())
            self._last[kind] = frozenset(fmt % args for fmt, args in said)
            for fmt, args in said:
                if fmt % args not in previous:
                    logger.warning(fmt, *args)

    def forget(self) -> None:
        """Start as a new process would.  For tests."""
        with self._lock:
            self._last.clear()


_repairs_reported = _RepairsReported()


def forget_reported_repairs() -> None:
    """Start as a new process would: no repair counts as already reported.

    For tests, which empty it before each one so that one test's repair never
    silences the next test's WARNING (ticket #430).
    """
    _repairs_reported.forget()


def config_path() -> Path:
    """Where ``config.json`` lives: ``~/.config/tersio/config.json``.

    ``$XDG_CONFIG_HOME`` is honoured when it is set to an absolute path, which
    is what the XDG specification says to do with it; anything else falls back
    to ``~/.config``, because a relative value would put the file somewhere
    that depends on the working directory the program happened to start in.
    """
    xdg = os.environ.get("XDG_CONFIG_HOME", "")
    base = Path(xdg) if xdg.startswith("/") else Path.home() / ".config"
    return base / "tersio" / "config.json"


# ---------------------------------------------------------------------------
# Numeric fields
# ---------------------------------------------------------------------------
# The config values that are arithmetic rather than text, and the kind of
# number each one has to be.  A hand-edited config.json can put a string, a
# list or a JSON null in any of them, and the dataclass constructor stores
# whatever it is given — the failure then surfaces far away and long after the
# load: sample_rate reaches PortAudio at stream-open, cleanup_timeout reaches
# the Anthropic SDK.  load() checks them instead, and an unusable value is
# replaced by the field's own default with a WARNING (see
# _reset_invalid_numeric_fields).
#
# Only these two are checked.  A full schema check over every field is
# deliberately not this — see the note in _reset_invalid_numeric_fields.
# Each entry is (kind of number, lowest value, is that lowest value itself
# allowed?).  The bounds are not tidiness — each one names a value that is the
# right type and still breaks something downstream.
_NUMERIC_FIELDS: dict[str, tuple[type, float, bool]] = {
    # A timeout of 0 (or less) aborts every cleanup before it can start.
    "cleanup_timeout": (float, 0, False),
    # 0 is a ZeroDivisionError in the duration arithmetic and a negative rate
    # is refused by PortAudio at stream-open.
    "sample_rate": (int, 0, False),
}


# The fields that are a yes/no answer, checked for the same reason the numbers
# above are: a value of the wrong type does not fail where it is written, it
# fails somewhere else and much later.  "off" and 0 and [] are all perfectly
# good JSON and Python calls two of them false and one of them true, so a user
# who writes `"paste_into_focused_window": "off"` gets pasting turned ON — the
# exact setting they were trying to leave alone, and one that puts text into
# other people's windows.  A non-boolean is refused rather than interpreted.
_BOOLEAN_FIELDS = ("paste_into_focused_window", "sounds")


# The fields that hold a list of short strings.  Checked for a third version of
# the same fault: a bare `"allowed_languages": "sv"` is valid JSON and iterates
# — into the letters `"s"` and `"v"`, neither of which is a language — so the
# setting would appear to work and would allow nothing the user asked for.
_STRING_LIST_FIELDS = ("allowed_languages",)


def _is_usable_number(value: object, kind: type, floor: float, floor_ok: bool) -> bool:
    """Is *value* a number this field can actually be run on?

    ``bool`` is rejected even though Python counts it as an ``int``:
    ``"sample_rate": true`` is a typo, not a sample rate of 1, and letting it
    through would make the field's arithmetic silently meaningless.

    A ``float`` is rejected where an ``int`` is wanted rather than truncated —
    a truncation is a repair nobody asked for, and the WARNING that follows
    tells the user exactly what to write instead.  An ``int`` *is* accepted
    where a ``float`` is wanted: JSON has no way to spell ``15.0`` as anything
    but ``15.0``, so ``15`` in a hand-written file means fifteen seconds.

    ``NaN`` and ``Infinity`` are rejected explicitly.  Python's ``json`` parses
    both, and both are the right type: an infinite ``cleanup_timeout`` is a
    cleanup that never gives up, which is the exact hang the short timeout
    exists to prevent.  (``NaN`` would fail the bound below on its own, since
    every comparison against it is false — the explicit check is so that a
    reader does not have to know that.)
    """
    if isinstance(value, bool):
        return False
    if kind is int:
        if not isinstance(value, int):
            return False
    elif not isinstance(value, (int, float)):
        return False
    elif not math.isfinite(value):
        return False
    return value >= floor if floor_ok else value > floor


# ---------------------------------------------------------------------------
# Profile dataclass
# ---------------------------------------------------------------------------

@dataclass
class Profile:
    """A named cleanup profile — a combination of five dial levels.

    Parameters
    ----------
    name:
        Human-readable profile name (used as unique identifier).
    polish:
        Cleanup intensity, 0–3.
        0 = minimal (only öh/eh), 1 = light (filler + repetitions baseline),
        2 = more (false starts, staccato→flow), 3 = hard (compress to core).
    written_language:
        Spoken→written normalisation, 0–3.
        0 = keep spoken, 1 = light (obvious errors, dom→de/dem),
        2 = conventional (spoken words out, standard phrases),
        3 = formal register.
    freedom:
        Stylistic rewriting latitude, 0–3.
        0 = exact words, 1 = grammar/word-order ok, 2 = rephrase for flow,
        3 = free rewrite (keep meaning).
    structure:
        Structural organisation, 0–3.
        0 = none, 1 = paragraphs, 2 = bullet lists where fitting,
        3 = active structuring.
    emoji:
        Emoji handling, 0–2.
        0 = never, 1 = keep if spoken (e.g. "smiley" → 🙂), 2 = add where fitting.
    addition_swedish, addition_english:
        The user's own words, appended under Tersio's prompt for that language
        and never replacing it (ADR-0010).  Empty by default, which means the
        shipped prompt byte for byte.  One per language because an addition
        follows the language of the dictation it goes with.  Not dials: they
        are text, and ``build_system_prompt`` is the only place they are read.
    id:
        The profile's identity, which survives a rename (#385): a fresh UUID4 in
        hex, written by Copy, and by Rename into a profile that has none (#408).  The mirror keeps one history
        per (name, id), so a name used again by a different profile starts a
        history of its own.  ``None`` for every profile made before #385 and for
        Standard; ``Config.save`` writes that as ``"id": null`` for a profile
        with none (Standard on a first run, and after an unusable file), and
        null reads as no id.  Save and loading **never add one to a profile that already
        exists**, since that would split the profile's next dictation from its own
        past; Rename does, so that a name freed and taken by a different profile
        is not joined to the old one's history.  The cost, accepted by Nicklas
        on 2026-12-02: a profile with none renamed away and back shows as two.
        Not a dial and not read by the cleanup.

    The profile names and dial meanings are Dikta's, unchanged: they are what
    the cleanup prompt was tuned against, so a renamed dial would be a
    different instrument measured with the same corpus.
    """

    name: str
    polish: int = 1
    written_language: int = 1
    freedom: int = 0
    structure: int = 0
    emoji: int = 0
    addition_swedish: str = ""
    addition_english: str = ""
    id: str | None = None


def default_profile() -> Profile:
    """Return the Standard profile: light cleanup, tonal fidelity.

    Levels:
      polish=1            light cleanup — filler words + repetitions removed
      written_language=1  light normalisation — obvious spoken-language errors, dom→de/dem
      freedom=0           exact words preserved, no stylistic rewriting
      structure=0         no structural reorganisation
      emoji=0             never add or translate emoji
    """
    return Profile(
        name="Standard",
        polish=1,
        written_language=1,
        freedom=0,
        structure=0,
        emoji=0,
    )


#: Settings that used to exist, and the one line each that says what to do now.
#:
#: A key nobody recognises is ignored in silence, which is right for a
#: forward-compatibility rule and wrong for a setting that was **deliberately**
#: taken away: the user chose that value, and it has stopped having an effect.
#: Every entry here is a value that would otherwise disappear without a word.
#:
#: **The advice must never send a value toward the field that would break it.**
#: Every ``whisper_model`` written before 2026-08-23 holds a Swedish fine-tune,
#: so offering both new fields as though either would do points the reader at
#: the one setting that fails silently.  Found by a review on 2026-08-23, in the
#: first wording of this table.
#:
#: The two below were retired on 2026-08-23 when Tersio went from one Whisper
#: model to two (GitHub issue #23).  ``whisper_model`` is the dangerous one:
#: left in place it would have kept naming a Swedish fine-tune as the model that
#: detects the language, which is the one thing that model cannot do — see
#: :mod:`tersio.route`.  English dictation would never have worked, and nothing
#: would have said why.
_RETIRED_KEYS: dict[str, str] = {
    "whisper_model": (
        "Tersio now runs two models. The value you had is a Swedish model, so "
        "it belongs in 'whisper_model_swedish' and nowhere else — do NOT put it "
        "in 'whisper_model_detecting', which needs a model that can work out "
        "which language was spoken. A Swedish fine-tune cannot, and putting one "
        "there stops English dictation working with nothing said about it"
    ),
    "whisper_language": (
        "the language is no longer a setting — the first model always detects "
        "it and the Swedish model is always locked to Swedish"
    ),
}


def _warn_about_retired_keys(path: Path, data: dict[str, Any]) -> None:
    """Say, once per retired key found, that a setting has stopped working.

    Called with the raw file contents rather than the filtered ones, because
    the whole point is the keys that did *not* survive filtering.
    """
    for key, advice in _RETIRED_KEYS.items():
        if key in data:
            logger.warning(
                "%s sets %r, which Tersio no longer reads: %s", path, key, advice
            )


@dataclass(frozen=True)
class Repair:
    """One thing :meth:`Config.load` changed or ignored in what the user wrote.

    Collected where it happens so the daemon can put every one of them on one
    card that stays (GitHub issues #197 and #201): started at login there is no
    terminal, and a WARNING in the log reaches nobody.  *refused* is the value
    as written (already formatted, so a file's reason can stand in for one),
    and *used* says what Tersio did instead.
    """

    setting: str
    refused: str
    used: str

    def sentence(self) -> str:
        return f"{self.setting} was {self.refused}: {self.used}"


def _write_atomically(path: Path, payload: str) -> None:
    """Replace *path* with *payload* through a temp file in the same directory.

    A crash mid-write cannot corrupt the file.  The directory is created if it
    does not exist, with mode 700 — it sits beside the portal restore token,
    which is a credential (``docs/wayland-input.md``), so the directory is not a
    place for default permissions.  A failure is logged and raised.

    A *path* that is a symbolic link is written through: the temporary file (and
    the 700 directory, if one is made) is in the link's target's directory, not
    beside the link, and replaces the target, so the link stays and the file it
    points to holds the new text (ticket #380).  A link in a loop is logged and
    refused with ``OSError``, the link left as it is (ticket #424).
    """
    try:
        # A path that exists or is a link (a dangling one included) is resolved
        # strictly where it can be: ``Path.resolve()`` no longer raises on a link
        # loop (Python 3.13), so a loop is caught here by ``os.stat`` and refused
        # rather than replaced by a plain file.  A dangling link and a first write
        # with nothing there are resolved non-strictly and created where asked.
        if path.is_symlink() or path.exists():
            try:
                path = path.resolve(strict=True)
            except FileNotFoundError:
                path = path.resolve()  # a dangling link: its target gets created
        else:
            path = path.resolve()
    except (OSError, RuntimeError) as exc:  # a link loop, or an unreadable link
        logger.error("failed to save the config to %s: %s", path, exception_text(exc))
        raise OSError(f"{path} cannot be resolved: {exc}") from exc
    directory = path.parent
    try:
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, tmp_path = tempfile.mkstemp(dir=directory, prefix=".config_tmp_", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
            os.replace(tmp_path, path)
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise
    except OSError as exc:
        logger.error("failed to save the config to %s: %s", path, exception_text(exc))
        raise


class ConfigNotUpdatable(Exception):
    """The settings file exists and cannot be changed without guessing.

    Its message is read by a person, in the profile window and on the setup
    command's line, so it is in words and holds a Python class name only where
    the exception that caused it had no words of its own, when
    :func:`tersio.exception_text.exception_message` falls back to the class
    (GitHub issue #434).  What the message leaves out goes to the log instead:
    ``log_detail`` is the parser's class and message, or the Python type of
    what the file held, and :func:`refusal_in_log` is the one spelling of both
    (GitHub issue #458).
    """

    def __init__(self, message: str, *, log_detail: str | None = None) -> None:
        super().__init__(message)
        self.log_detail = log_detail


def refusal_in_log(exc: BaseException) -> str:
    """*exc* for a log line: its class and message, then what its message omits.

    For a :class:`ConfigNotUpdatable` that is its ``log_detail`` or, failing
    that, the class and message of the exception it was raised from.
    """
    text = exception_text(exc)
    detail = getattr(exc, "log_detail", None)
    if detail is None and exc.__cause__ is not None:
        detail = exception_text(exc.__cause__)
    return f"{text} ({detail})" if detail else text


def what_the_file_holds(data: Any) -> str:
    """What a person would call *data*, a value that is not a JSON object.

    Never the name of the Python type it was parsed into.
    """
    # bool before the numbers: ``True`` is an ``int`` in Python.
    if isinstance(data, bool):
        held = "a true-or-false value"
    elif isinstance(data, (int, float)):
        held = "a number"
    elif isinstance(data, str):
        held = "a piece of text"
    elif isinstance(data, list):
        held = "a series of values in square brackets"
    elif data is None:
        held = "nothing (null)"
    else:
        held = "something that is not an object"
    return held


def not_an_object_message(path: Path, data: Any) -> str:
    """Say in words that the file at *path* holds *data*, not an object.

    The settings file has to be one JSON object.  *data* is what it held
    instead (:func:`what_the_file_holds`).  The Python type goes to the log
    through ``log_detail``.
    """
    return (
        f"{path} is not valid settings: it must hold one object, "
        f"named entries between curly braces, and holds "
        f"{what_the_file_holds(data)} instead"
    )


def _not_an_object(path: Path, data: Any) -> ConfigNotUpdatable:
    """The refusal for a file that parsed to *data*, not an object."""
    return ConfigNotUpdatable(
        not_an_object_message(path, data),
        log_detail=f"the file holds a Python {type(data).__name__}",
    )


def _parse_settings_file(path: Path) -> dict[str, Any]:
    """The file at *path* as a JSON object, or :class:`ConfigNotUpdatable`.

    One reading for :func:`read_settings_for_update` and the profile reading,
    so the two say the same thing of the same file (GitHub issue #459).
    """
    try:
        data: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        # The window's own reading says the same of a file nested too deeply.
        why = (
            "it is nested too deeply to be followed"
            if isinstance(exc, RecursionError)
            else exception_message(exc)
        )
        raise ConfigNotUpdatable(f"{path} could not be read as settings ({why})") from exc
    if not isinstance(data, dict):
        raise _not_an_object(path, data)
    return data


def read_settings_for_update(path: Path | None = None) -> dict[str, Any]:
    """The settings file as plain data, ready for one field to be changed.

    A missing file answers with the defaults, as :meth:`Config.load` would
    create.  A file that does not parse, or is not a JSON object, raises
    :class:`ConfigNotUpdatable` and is left untouched: a writer that only
    changes three fields has no business moving a user's file aside, which is
    what ``load`` does at the next start.
    """
    path = path or config_path()
    if not path.exists():
        return asdict(Config._defaults())
    return _parse_settings_file(path)


def write_cleanup_engine(
    provider: str,
    model: str,
    address: str | None = None,
    *,
    allowed_languages: list[str] | None = None,
    path: Path | None = None,
) -> Path:
    """Write the engine, the model, the address and the languages — nothing else.

    **The one writer of those four fields**, called by ``./run.sh setup``
    (:mod:`tersio.setup_cli`).  ``address=None`` leaves ``cleanup_address``
    exactly as it is: the two key roads have no address to set.
    ``allowed_languages=None`` leaves that list exactly as it is, which is what
    an empty answer to setup's language question means (GitHub issue #257);
    an empty list is *not* ``None`` and would clear it, which setup never asks
    for -- clearing is a hand edit.

    It edits the file as data (:func:`read_settings_for_update`) rather than
    loading a :class:`Config` and saving it: :meth:`Config.load` repairs, resets
    and fills in what it finds, and :meth:`Config.save` writes every field, so a
    round trip through them would change fields the user never mentioned and
    drop any key this version does not know.  Here every other key keeps its
    value and its place.  The file is written in the layout :meth:`Config.save`
    uses, so a file Tersio wrote keeps every other byte; a file laid out by hand
    keeps every other *value* and is re-laid-out.
    """
    path = path or config_path()
    data = read_settings_for_update(path)
    data["cleanup_provider"] = provider
    data["cleanup_model"] = model
    if address is not None:
        data["cleanup_address"] = address
    if allowed_languages is not None:
        data["allowed_languages"] = list(allowed_languages)
    _write_atomically(path, json.dumps(data, indent=2, ensure_ascii=False))
    return path


#: Held across a read of the settings file and the write that follows it, so
#: that a second writer in this process cannot undo the first.  Two switches
#: from the tray run on two worker threads, and the profile window's Save
#: (:func:`write_profiles`) on a third.
_SETTINGS_FILE_LOCK = threading.Lock()


def write_active_profile(name: str, *, path: Path) -> bool:
    """Write ``active_profile`` into the file at *path* — nothing else.

    The file is edited as data, from one reading, for the reasons
    :func:`write_cleanup_engine` gives.  *name* has to be a profile that
    reading holds (:func:`profile_names_in`), or :class:`ProfileGone` is raised
    and nothing is written.  Returns whether anything was written: a file that
    already names *name* is left byte for byte.

    Choosing Standard for a file that spells out no Standard also writes the
    shipped entry first in ``profiles`` (#450).

    A file that is missing, cannot be read or does not parse raises
    :class:`ConfigNotUpdatable`.  It is never created, moved aside or repaired.
    A write that fails raises what :func:`_write_atomically` raises.
    """
    with _SETTINGS_FILE_LOCK:
        data = _read_for_profiles(path)
        if name not in profile_names_in(data, path=path)[0]:
            raise ProfileGone(f"{path} has no profile called {name!r}")
        if data.get("active_profile") == name:
            return False
        data["active_profile"] = name
        # Standard is listed for a file that spells none out, but a later load
        # counts an active "Standard" with no such entry as an unknown name and
        # reports a repair on every start (#450).  Write the shipped entry, as
        # write_profiles' keep_standard does, so the next load has nothing to
        # repair.
        entries = data.get("profiles")
        if (
            name == default_profile().name
            and isinstance(entries, list)
            and entries
            and _standard_as_written(entries) == _standard_as_written(None)
        ):
            data["profiles"] = [_shipped_standard_entry(), *entries]
        _write_atomically(path, json.dumps(data, indent=2, ensure_ascii=False))
        return True


class ProfileGone(Exception):
    """The profile asked for is not one the settings file holds."""


def _read_for_profiles(path: Path) -> dict[str, Any]:
    """The file at *path* as plain data.  Unlike
    :func:`read_settings_for_update`, a missing file is a failure here."""
    return _parse_settings_file(path)


def profile_names_in(data: dict[str, Any], *, path: Path) -> "tuple[tuple[str, ...], str]":
    """The profile names in *data*, each once and in order, and the active one.

    With the checks :meth:`Config.reread_profiles` makes, so these are what the
    next dictation would find: a file with no profile has Standard, and so does
    one whose active profile is unknown.
    """
    filtered = {k: data[k] for k in ("profiles", "active_profile") if k in data}
    try:
        Config._coerce_profiles(filtered)
        settled = Config(**filtered)
        settled._settle_profiles()
        names = tuple(dict.fromkeys(p.name for p in settled.profiles))
    # Nothing the file holds should raise this (a list or an object where a
    # name belongs is skipped, #422); a surprise is refused loudly, not guessed.
    except TypeError as exc:
        raise ConfigNotUpdatable(
            f"{path} could not be read as settings ({exception_message(exc)})"
        ) from exc
    return names, settled.active_profile


def read_profile_names(path: Path) -> "tuple[tuple[str, ...], str]":
    """:func:`profile_names_in` for the file at *path*.  It only reads."""
    return profile_names_in(_read_for_profiles(path), path=path)


class ConfigChangedOnDisk(ConfigNotUpdatable):
    """The settings file is not what the writer read, so nothing was written."""


class LockedProfile(Exception):
    """Standard was about to be changed.  It is locked (ADR-0012)."""


#: Which :class:`Profile` field holds the addition for each language, by the
#: code the language is heard as.
_ADDITION_FIELDS: "dict[str, str]" = {
    "sv": "addition_swedish",
    "en": "addition_english",
}


def addition_text(profile: "Profile", language: str) -> str:
    """The user's own words for *language*, exactly as *profile* holds them.

    For editing them.  What is *sent* is
    :func:`tersio.cleanup.build_system_prompt`'s to say, and nothing else's.
    """
    return getattr(profile, _ADDITION_FIELDS[language])


def edited_profile_entries(
    read_as: str,
    name: str,
    nth: int,
    *,
    dials: "dict[str, int]",
    additions: "dict[str, str]",
) -> list[Any]:
    """The ``profiles`` list in the settings text *read_as*, with one profile edited.

    The profile is the *nth* (from 0) of those called *name*, counting the
    entries :meth:`Config.load` takes as profiles.  *dials* maps a dial to its
    new level and *additions* a language code to its new words.  **Only those
    values change.**  The list is the file's own, not a :class:`Config`'s: a
    key this version does not know, an entry that is no profile and a value
    that was reset in memory all stay as the file has them.
    """
    entries, found = _entries_as_written(read_as, name)
    index = _nth_of(found, name, nth)
    changed = dict(entries[index])
    changed.update(dials)
    for language, words in additions.items():
        changed[_ADDITION_FIELDS[language]] = words
    entries[index] = changed
    return entries


def _entries_as_written(read_as: str, name: str) -> "tuple[list[Any], list[int]]":
    """The ``profiles`` list in the settings text *read_as* (empty when that is
    no list), and where in it the profiles called *name* are."""
    entries = json.loads(read_as).get("profiles")
    if not isinstance(entries, list):
        entries = []
    found = [
        index
        for index, entry in enumerate(entries)
        if isinstance(entry, dict) and "name" in entry and entry["name"] == name
    ]
    return entries, found


def _nth_of(found: "list[int]", name: str, nth: int) -> int:
    if nth >= len(found):
        raise ConfigNotUpdatable(f"the file holds no profile {name!r} to change")
    return found[nth]


def copied_profile_entries(
    read_as: str, name: str, nth: int, new_name: str
) -> list[Any]:
    """The file's ``profiles`` list with a copy of one profile, called
    *new_name*, added last.  The profile is picked as
    :func:`edited_profile_entries` picks it, and the copy keeps every key of its
    entry, known to this version or not.  A Standard the file does not spell out
    is copied as it ships."""
    entries, found = _entries_as_written(read_as, name)
    if not found and name == default_profile().name:
        source = _shipped_standard_entry()
    else:
        source = entries[_nth_of(found, name, nth)]
    # A fresh identity, whatever the source had: a copy that kept its source's
    # would be the same profile to the mirror (#385).
    return [*entries, {**source, "name": new_name, "id": uuid.uuid4().hex}]


def _shipped_standard_entry() -> "dict[str, Any]":
    """Standard as it ships, spelled out as a settings entry: no identity,
    because Standard is never given one (#385).  A file ``Config.save`` creates
    holds ``"id": null`` on Standard, and null is no identity."""
    entry = asdict(default_profile())
    del entry["id"]
    return entry


def renamed_profile_entries(
    read_as: str, name: str, nth: int, new_name: str
) -> list[Any]:
    """The file's ``profiles`` list with one profile called *new_name* and
    nothing else changed, except that an entry with no identity (no ``id`` key,
    or ``null``) is given a fresh one, so a different profile that later takes
    the freed name starts a history of its own (#408).  An ``id`` the entry
    has is kept exactly; renaming to the name it already has changes nothing."""
    entries, found = _entries_as_written(read_as, name)
    index = _nth_of(found, name, nth)
    entry = {**entries[index], "name": new_name}
    if new_name != name and entry.get("id") is None:
        entry["id"] = uuid.uuid4().hex
    entries[index] = entry
    return entries


def deleted_profile_entries(read_as: str, name: str, nth: int) -> list[Any]:
    """The file's ``profiles`` list without one profile."""
    entries, found = _entries_as_written(read_as, name)
    del entries[_nth_of(found, name, nth)]
    return entries


def _standard_as_written(entries: object) -> str:
    """Every entry called Standard, spelled out so that ``1``, ``1.0`` and
    ``true`` are three different things."""
    standard = default_profile().name
    return json.dumps(
        [
            entry
            for entry in (entries if isinstance(entries, list) else [])
            if isinstance(entry, dict) and entry.get("name") == standard
        ],
        sort_keys=True,
    )


def _unchanged_but_for_the_active_profile(
    text: str, read_as: str
) -> "dict[str, Any] | None":
    """The file *text* as data, when it holds what *read_as* held except
    possibly ``active_profile``; ``None`` when anything else differs, or either
    text does not parse as a settings object.

    Contents are compared, not bytes: a switch from the tray rewrites the whole
    file, so a compact hand-written file changes its bytes though nothing was
    edited.  They are compared as the sorted text they dump to, so that ``true``
    and ``1``, which Python calls equal, still count as a change.
    """
    if text == read_as:
        return _settings_object(text)
    now, then = _settings_object(text), _settings_object(read_as)
    if now is None or then is None:
        return None
    for data in (now, then):
        data.pop("active_profile", None)
    try:
        same = json.dumps(now, sort_keys=True) == json.dumps(then, sort_keys=True)
    except RecursionError:
        return None
    return json.loads(text) if same else None


def _settings_object(text: str) -> "dict[str, Any] | None":
    """*text* as a JSON object, or ``None`` when it is not one."""
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def write_profiles(
    entries: list[Any],
    *,
    read_as: str,
    path: Path | None = None,
    active_move: "tuple[str, str] | None" = None,
    keep_standard: bool = False,
) -> Path:
    """Replace ``profiles`` in the settings file with *entries*, and
    ``active_profile`` too when *active_move* says so — nothing else.

    *active_move* is ``(old, new)``: a file whose ``active_profile`` is *old*
    gets *new*, in the same write, and one that names another keeps it.  A
    rename or a delete passes it.  With *keep_standard*, a file that would then
    name Standard as active and spell out no Standard gets the shipped one,
    first in the list, so that the next load has nothing to repair.

    *read_as* is the whole text of the file as the caller read it, and *entries*
    was made from that reading.  A file whose contents differ from that reading
    in any key but ``active_profile``, that no longer parses, or is gone, raises
    :class:`ConfigChangedOnDisk`.  One that cannot be read raises
    :class:`ConfigNotUpdatable`.

    ``active_profile`` is the tray's to change while a window is open (#353), so
    a difference in it alone is not a change (#390): the write goes ahead and
    keeps the ``active_profile`` the file holds *now*, and *active_move* is
    applied against that one.  One difference still refuses: a delete (*entries*
    shorter than the file's list) when the tray has switched to the very
    profile it removes, which the user never saw chosen.  A rename meeting such
    a switch follows it: the file then names the new name.

    **Standard is never changed.**  *entries* must hold the same entries called
    Standard as the file does, or :class:`LockedProfile` is raised: no edit,
    removal, addition or rename to that name gets through in *entries*.  The
    one Standard this function adds itself is the shipped one, under
    *keep_standard* as above.

    It edits the file as data, as :func:`write_cleanup_engine` does and for the
    same reason: :meth:`Config.save` would write every setting this process
    holds over what the file says now.  In every refusal, and when the write
    itself fails (``OSError``), the file is left as it was.
    """
    path = path or config_path()
    changed = f"{path} changed on disk since it was read"
    # From the read to the write: a switch from the tray in between would be
    # written over, and one that starts meanwhile has to read what this wrote.
    with _SETTINGS_FILE_LOCK:
        try:
            text = path.read_text(encoding="utf-8")
        except (FileNotFoundError, UnicodeDecodeError) as exc:
            raise ConfigChangedOnDisk(changed) from exc
        except OSError as exc:
            raise ConfigNotUpdatable(f"{path} could not be read ({exc})") from exc
        data = _unchanged_but_for_the_active_profile(text, read_as)
        if data is None:
            raise ConfigChangedOnDisk(changed)
        on_disk = data.get("profiles")
        read_active = json.loads(read_as).get("active_profile")
        if (
            isinstance(on_disk, list)
            and len(entries) < len(on_disk)
            and active_move is not None
            and data.get("active_profile") == active_move[0] != read_active
        ):
            # A delete, and the tray has since switched to the very profile it
            # removes: the user never saw that choice, so it is not theirs to
            # undo.  (A rename that meets the same switch follows it, below.)
            raise ConfigChangedOnDisk(changed)
        if _standard_as_written(entries) != _standard_as_written(data.get("profiles")):
            raise LockedProfile(
                f"{default_profile().name} is locked, so the profiles were not written"
            )
        data["profiles"] = entries
        if active_move is not None and data.get("active_profile") == active_move[0]:
            data["active_profile"] = active_move[1]
        standard = default_profile().name
        if (
            keep_standard
            and data.get("active_profile", standard) == standard
            and _standard_as_written(entries) == _standard_as_written(None)
        ):
            data["profiles"] = [_shipped_standard_entry(), *entries]
        _write_atomically(path, json.dumps(data, indent=2, ensure_ascii=False))
    return path


@dataclass
class Config:
    """Application configuration.

    All fields have sane defaults so the app can start without a config file.

    **No field here holds a credential**, and none ever may: the API key comes
    from the environment (``tersio/cleanup.py``, "Credentials").  A key field
    added back would put a secret in a file that is not a secret store, which
    is the arrangement Tersio was built to avoid.
    """

    # --- Cloud cleanup: which engine, and which model ---
    # Which service cleaned mode sends the transcription to.  "anthropic" is
    # the default and the only one that has ever shipped; "openrouter" routes
    # the same text through OpenRouter to whatever model cleanup_model names;
    # "own-server" sends it to cleanup_address.
    # A value that is none of these is not repaired here — build_cleaner refuses it
    # at startup and cleanup.py refuses it again at call time.
    #
    # PRIVACY: this field decides who receives your dictated text in cleaned
    # mode.  Changing it away from "anthropic" adds a recipient.  Audio never
    # leaves the machine either way.
    cleanup_provider: str = "anthropic"
    # Where "own-server" sends the text: the base address of a server you run,
    # on this machine or another, speaking the OpenRouter protocol, e.g.
    # "http://my-server:8080/v1".  Read only under "own-server"; empty there
    # means cleaned dictation is off and says so.  Its optional password is in
    # the desktop secret store, never here.
    cleanup_address: str = ""
    # Model used for cleanup, in the provider's own id namespace: an Anthropic
    # model id under "anthropic" (Haiku 4.5 is fast and cost-effective for this
    # lightweight instruction-following task), an OpenRouter id such as
    # "openai/gpt-4o-mini" under "openrouter".  Changing the provider without
    # changing this leaves a model id the new provider does not know.
    cleanup_model: str = "claude-haiku-4-5"
    # Timeout in seconds for the cleanup API call. Short so it falls back
    # quickly to raw text instead of blocking the user.
    cleanup_timeout: float = 15.0

    # --- Whisper: two models, one per job ---
    # Tersio holds both at once and routes each dictation to the one that hears
    # its language (tersio/route.py, GitHub issue #23).  Both constants live in
    # tersio/transcribe.py with the measurement behind them, and are imported
    # rather than copied so the two cannot drift.
    #
    # The model that goes FIRST and works out which language was spoken.  It
    # also produces the delivered text for every language except Swedish.  It
    # MUST be a model that can detect a language, which is exactly what a
    # Swedish fine-tune cannot do — naming one here breaks English dictation and
    # says nothing about it.  That is why the field is named for the job rather
    # than for the model; tersio/route.py has the measurement.
    whisper_model_detecting: str = _DEFAULT_DETECTING_MODEL
    # The model that hears the dictation AGAIN when the first pass reports
    # Swedish, and whose text is then the one delivered.  It is always locked to
    # Swedish and never asked to detect anything.
    whisper_model_swedish: str = _DEFAULT_SWEDISH_MODEL

    # --- Which languages may reach the user ---
    # The only languages a dictation may be delivered in, as Whisper's own
    # two-letter codes: ["sv", "en"] for Nicklas, ["fr", "it"] for somebody
    # else.  A dictation heard as anything outside this list is heard AGAIN,
    # locked to the best-scoring language inside it (tersio/route.py, GitHub
    # issue #101).
    #
    # EMPTY — the default, and what a config file written before this key
    # existed means — allows every language and is exactly what Tersio did
    # before.  So no existing config file changes meaning, and nothing extra
    # runs for anybody who has not asked for this.
    #
    # A code Whisper does not know is refused at startup by name, before either
    # model loads.  Which languages have a cleanup prompt is a SEPARATE question
    # answered in tersio/cleanup.py: allowing a language with no prompt is
    # correct and gives raw text in it.
    allowed_languages: list[str] = field(default_factory=list)

    # --- The two hotkeys ---
    # The key combination each shortcut ASKS FOR the first time it is
    # registered with the desktop, and nothing more than that.  Once a shortcut
    # exists, the desktop owns its key: changing the value here rebinds nothing
    # and the change is invisible until the shortcut is removed and asked for
    # again.  System Settings -> Shortcuts is where a key is actually changed,
    # and the desktop's own record is the only honest one of which key a
    # shortcut holds (docs/wayland-input.md, tersio/desktop/).
    #
    # Which of the two was pressed IS the cleanup decision — Tersio has no
    # cleanup_enabled setting for it to combine with, which is what the v1 plan
    # chose over Dikta's default-plus-modifier arrangement.
    #
    # The format is the portal's own: modifiers and the key joined by "+", e.g.
    # "CTRL+SPACE".  tersio/shortcuts.py holds the defaults.
    hotkey_cleaned: str = _DEFAULT_TRIGGER
    hotkey_raw: str = _DEFAULT_TRIGGER_RAW
    # The key that marks the last dictation wrong (GitHub issue #35).  It starts
    # no recording: one press means one thing, and holding it means nothing.
    # Same caveat as the two above — editing this changes no key on a machine
    # where the shortcut already exists.
    hotkey_mark_wrong: str = _DEFAULT_TRIGGER_MARK
    # The translate dictation's key (GitHub issue #299): Swedish in, English
    # out.  Same caveat as the others — a first-registration wish only.
    hotkey_translate: str = _DEFAULT_TRIGGER_TRANSLATE

    # --- Where a finished dictation goes ---
    # OFF by default, and that default is the whole of GitHub issue #41: a
    # finished dictation appears in a box the user copies from, and nothing
    # Tersio produces lands in a window on its own.
    #
    # Turned on, the box is gone and Tersio pastes into the window the
    # dictation was spoken into, exactly as it did before that ticket — focus
    # guard included (tersio/present.py's PastingPresenter, tersio/desktop/).
    # It is kept for the day the eval loop says the text can be trusted without
    # being read first (milestone 3), which is what would make the box the
    # exception rather than the rule.
    #
    # A config file written before #41 has no such key and therefore behaves as
    # off, which is the intended reading: pasting is now something a user asks
    # for rather than something they inherit.
    paste_into_focused_window: bool = False

    # --- Sounds ---
    # A short rising tone when the microphone is open and delivering, and a
    # falling one when the recording ends (tersio/sounds.py, GitHub issue
    # #31).  On by default: the sound is a diagnostic — silence after a press
    # is a hotkey or a microphone that died — so a file written before the key
    # existed gets it.  `false` turns both off; a value that is not a real
    # boolean is refused like paste_into_focused_window's, because `"false"` in
    # quotes is true to Python and would leave the sounds on.
    sounds: bool = True

    # --- Audio ---
    sample_rate: int = 16000  # Hz; Whisper expects 16 kHz
    # Explicitly chosen input device, stored as the device NAME (names are
    # stable, PortAudio indices are not).  EMPTY STRING = "follow the system
    # default device", which is the default.  A name that is no longer present
    # falls back to the system default with a warning — resolution and fallback
    # live in tersio/audio.py, never here.
    input_device_name: str = ""

    # --- Cleanup profiles ---
    # List of named cleanup profiles.  If empty or absent in the JSON, load()
    # creates the Standard profile and sets it active.
    profiles: list[Profile] = field(default_factory=list)
    # Name of the currently active profile.  Resolved to a Profile object via
    # get_active_profile(); falls back to Standard if the name is not found.
    active_profile: str = "Standard"

    def __post_init__(self) -> None:
        # Not a dataclass field, so it is never saved to config.json and never
        # read back from it: it describes one load, not a setting.
        self.repairs: list[Repair] = []
        # The file :meth:`load` read, and the only one :meth:`reread_profiles`
        # ever reads.  ``None`` for a config that was never loaded from a file.
        # Not a field either, for the same reason.
        self.source: Path | None = None
        # The whole text of the file, set by the profile window's reading so
        # that Save can tell whether the file changed since.  Not a field.
        self.file_text: str | None = None

    def _repaired(self, setting: str, refused: object, used: str) -> None:
        """Note a repair, with *refused* shown as the user wrote it."""
        self.repairs.append(Repair(setting, repr(refused), used))

    @classmethod
    def _defaults_after(cls, setting: str, refused: str, used: str) -> "Config":
        """The defaults, carrying the repair that made them necessary."""
        cfg = cls._defaults()
        cfg.repairs.append(Repair(setting, refused, used))
        return cfg

    @classmethod
    def _defaults(cls) -> "Config":
        """A default config that already carries the Standard profile.

        The bare ``Config()`` leaves ``profiles`` empty, which is right for the
        dataclass and wrong for anything a caller will use: a file with no
        profiles makes the next load log "no profiles in the config" about a
        file this program wrote a moment earlier.  Dikta writes exactly that
        file on its first run and repairs it on the second; this is the same
        code with the repair moved to where the file is created.

        **Every path out of :meth:`load` returns one of these**, including the
        two that give up and run on defaults.  Those two returned a bare
        ``Config()`` until the Phase 4 review: ``profiles`` empty while
        ``active_profile`` still said ``"Standard"``, so ``--profile Standard``
        answered "no profile named 'Standard' … available: none" in a run that
        would have used Standard quite happily without the flag.
        """
        return cls(profiles=[default_profile()], active_profile="Standard")

    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        """Load config from *path* (default: :func:`config_path`).

        Writes a file of defaults if none exists, so the first run leaves
        something the user can edit.  Any unrecognised keys in the JSON are
        silently ignored (forward compatibility).

        Unusable file — bytes that are not UTF-8, JSON that will not parse, or
        JSON that parses to something other than an object (``null``, a list, a
        bare string or number):
          - The file is not overwritten in place.  It is moved to
            ``config.json.corrupt`` first and defaults are written to
            ``config.json``.  A WARNING names both paths.  A later corruption
            **replaces** that copy: latest wins, and there is never more than
            one.
          - See :meth:`_rescue_unreadable` for what happens when the move or
            the write fails.  Neither raises: this never stops the app
            starting.

        Unusable values:
          - The numeric fields are checked against the kind and range of number
            they need, and fall back to their own defaults with a WARNING — see
            :meth:`_reset_invalid_numeric_fields`.  String fields are
            deliberately not checked.

        Profile handling:
          - If ``profiles`` is absent or empty in the file, the Standard
            profile is created automatically.
          - Each profile dict is coerced to a :class:`Profile` instance here;
            ``cls(**filtered)`` alone cannot do this, since dataclass
            constructors do not recursively convert nested dicts.
          - If ``active_profile`` names a profile that does not exist in the
            list, or is a list or an object and so no name at all, it is reset
            to "Standard" and the Standard profile is inserted.
        """
        path = path or config_path()
        cfg = cls._load_from(path)
        # On every road out, the ones that gave up on the file too: a fix the
        # user makes to it reaches the next dictation's re-read.
        cfg.source = path
        return cfg

    @classmethod
    def _load_from(cls, path: Path) -> "Config":
        """:meth:`load`, for a path already settled."""
        if not path.exists():
            logger.info("no config at %s — creating one with defaults", path)
            cfg = cls._defaults()
            try:
                cfg.save(path)
            except OSError:
                # save() already logged the cause.  A config that cannot be
                # written is not a reason to refuse to run on defaults.
                logger.warning("running on defaults in memory; %s was not written", path)
            return cfg

        try:
            raw: str = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            return cls._rescue_unreadable(path, str(exc))
        except OSError as exc:
            logger.warning(
                "could not read %s: %s — using defaults", path, exception_text(exc)
            )
            return cls._defaults_after(
                path.name, f"unreadable ({exc})", "Tersio is running on defaults"
            )

        try:
            data: Any = json.loads(raw)
        except json.JSONDecodeError as exc:
            return cls._rescue_unreadable(path, str(exc))
        except RecursionError:
            # Nested past what the parser can follow: not a file it can read.
            return cls._rescue_unreadable(
                path, "it is nested too deeply to be read as JSON"
            )
        except ValueError as exc:
            # A number longer than Python will convert (4,300 digits) is a
            # plain ValueError, not a JSONDecodeError (#421): still a file the
            # parser cannot read.
            return cls._rescue_unreadable(path, str(exc))

        # Valid JSON that is not an object — `null`, a list, a bare string or
        # number.  Every one of them parses, so the branch above never sees it,
        # and `data.items()` below would raise AttributeError on all of them.
        if not isinstance(data, dict):
            return cls._rescue_unreadable(
                path, f"the file holds {what_the_file_holds(data)}, not one object"
            )

        # Build instance from defaults, then overlay known keys from the file.
        # Unknown keys are ignored so an old config works after a field is added.
        known_fields = {f.name for f in cls.__dataclass_fields__.values()}  # type: ignore[attr-defined]
        filtered: dict[str, Any] = {k: v for k, v in data.items() if k in known_fields}

        _warn_about_retired_keys(path, data)

        repairs: list[Repair] = []
        for key in data:
            if key in _RETIRED_KEYS:
                repairs.append(
                    Repair(key, repr(data[key]), "no longer read — it does nothing")
                )
            elif key not in known_fields:
                repairs.append(
                    Repair(
                        key,
                        repr(data[key]),
                        "not a setting Tersio has, so it is ignored — is it "
                        "misspelt?",
                    )
                )

        repairs.extend(cls._coerce_profiles(filtered))

        cfg = cls(**filtered)
        cfg.repairs.extend(repairs)

        cfg._settle_profiles()

        cfg._reset_invalid_numeric_fields()
        cfg._reset_invalid_boolean_fields()
        cfg._reset_invalid_string_lists()
        cfg._reset_invalid_additions()
        cfg._reset_invalid_ids()
        cfg._separate_the_hotkeys()

        return cfg

    @staticmethod
    def _coerce_profiles(filtered: dict[str, Any]) -> list[Repair]:
        """Turn ``filtered["profiles"]`` into :class:`Profile` instances, in place.

        An entry that cannot be one is left out.  Returns what was left out or
        replaced, each of which is logged unless the last read of its kind
        reported the same one (see :class:`_RepairsReported`).  Shared by
        :meth:`load`, :meth:`reread_profiles`, :meth:`profile_names_in` and the
        profile window's ``_read_once``.

        A name that is a list or an object cannot be looked up among the names,
        so such an entry is left out like a malformed one, on every road that
        reads ``profiles`` (#374 at start-up, #422 on the rest).  The file is
        never rewritten by a read: the entry stays in it as written.
        """
        repairs: list[Repair] = []
        said: list[tuple[str, tuple[Any, ...]]] = []
        # Coerce nested profile dicts to Profile instances.
        raw_profiles = filtered.get("profiles", [])
        if isinstance(raw_profiles, list):
            coerced: list[Profile] = []
            profile_known = {f.name for f in Profile.__dataclass_fields__.values()}  # type: ignore[attr-defined]
            for item in raw_profiles:
                if isinstance(item, dict):
                    p_filtered = {k: v for k, v in item.items() if k in profile_known}
                    try:
                        profile = Profile(**p_filtered)
                    except TypeError as exc:
                        said.append(
                            (
                                "skipping malformed profile %r: %s",
                                (item, exception_text(exc)),
                            )
                        )
                        repairs.append(
                            Repair("profiles", repr(item), "malformed, so it is skipped")
                        )
                        continue
                    if isinstance(profile.name, (list, dict)):
                        said.append(
                            (
                                "skipping a profile whose name is not text: %r",
                                (profile.name,),
                            )
                        )
                        repairs.append(
                            Repair(
                                "profiles",
                                repr(item),
                                "its name is not text, so it is skipped",
                            )
                        )
                        continue
                    coerced.append(profile)
                elif isinstance(item, Profile):
                    coerced.append(item)
                else:
                    said.append(("skipping unrecognised profile entry: %r", (item,)))
                    repairs.append(
                        Repair("profiles", repr(item), "not a profile, so it is skipped")
                    )
            filtered["profiles"] = coerced
        else:
            if "profiles" in filtered:
                said.append(
                    (
                        "config.json: profiles is %r, which is not a list — using "
                        "the Standard profile",
                        (raw_profiles,),
                    )
                )
                repairs.append(
                    Repair(
                        "profiles",
                        repr(filtered["profiles"]),
                        "not a list, so Tersio uses the Standard profile",
                    )
                )
            filtered["profiles"] = []
        _repairs_reported.warn("profile entries", said)
        return repairs

    def _settle_profiles(self) -> None:
        """Make sure there is a profile, and that ``active_profile`` names one.

        Shared by :meth:`load`, :meth:`reread_profiles`, :func:`profile_names_in`
        and the profile window's reading, so all four settle the same file the
        same way.  A list or an object where the name belongs cannot be looked up
        among the names; it takes the road an unknown name takes, so Standard is
        active (#393).  A list or an object as a *profile's* name is not settled
        here: :meth:`_coerce_profiles` has already left that entry out (#374,
        #422).
        """
        # Ensure at least one profile exists.
        if not self.profiles:
            logger.info("no profiles in the config — creating the Standard profile")
            std = default_profile()
            self.profiles = [std]
            self.active_profile = std.name

        # Ensure active_profile names a known profile (falls back to Standard).
        profile_names = {p.name for p in self.profiles}
        unusable = isinstance(self.active_profile, (list, dict))
        if not (unusable or self.active_profile not in profile_names):
            # Nothing to repair: the next fault of this kind is a new one.
            _repairs_reported.warn("active profile", [])
            return
        _repairs_reported.warn(
            "active profile",
            [
                (
                    "active_profile %r is not in profiles — resetting to Standard",
                    (self.active_profile,),
                )
            ],
        )
        if "Standard" not in profile_names:
            self.profiles.insert(0, default_profile())
        self._repaired(
            "active_profile", self.active_profile, "no such profile, so Standard is used"
        )
        self.active_profile = "Standard"

    def reread_profiles(self) -> None:
        """Take ``profiles`` and ``active_profile`` from :attr:`source` again.

        Called as each dictation begins (ADR-0012).  **Only those two**: every
        other key keeps the value :meth:`load` gave it until Tersio restarts.
        The two get the checks ``load`` makes on them.

        **It only reads.**  It never writes, creates, repairs or sets aside the
        file.  A file that is missing, cannot be read or does not parse as a
        JSON object leaves the profiles last read in force, with a WARNING
        saying so and why.  A config with no :attr:`source` reads nothing.

        Never raises for anything the file holds.  What it repairs is logged
        and left off :attr:`repairs`, which is the start-up card's list.
        """
        path = self.source
        if path is None:
            return
        try:
            data: Any = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError(
                    f"the file contains {type(data).__name__}, not a JSON object"
                )
            filtered = {
                k: data[k] for k in ("profiles", "active_profile") if k in data
            }
            self._coerce_profiles(filtered)
            fresh = type(self)(**filtered)
            fresh._settle_profiles()
            fresh._reset_invalid_additions()
            fresh._reset_invalid_ids()
        # ValueError covers JSON that will not parse and bytes that are not
        # UTF-8; TypeError, a value the settings cannot be built from (a list
        # or an object where a profile's name belongs is skipped, #422, and is
        # not one); RecursionError, JSON nested past what Python will follow.
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            logger.warning(
                "%s was not read as this dictation began (%s) — keeping the "
                "profiles last read, with %r active",
                path,
                exception_text(exc),
                self.active_profile,
            )
            return
        # Assigned, never mutated in place: :meth:`get_active_profile`.
        self.profiles = fresh.profiles
        self.active_profile = fresh.active_profile

    @staticmethod
    def _same_file(a: Path, b: Path) -> bool:
        """Whether *a* and *b* are one file, or resolve to one path."""
        try:
            if b.exists() and os.path.samefile(a, b):
                return True
        except OSError:
            pass
        return a.resolve() == b.resolve()

    @classmethod
    def _rescue_unreadable(cls, path: Path, reason: str) -> "Config":
        """Set an unusable ``config.json`` aside, write defaults, return them.

        *reason* says in plain words why the file could not be used; it is
        quoted in the WARNING.  It is called for bytes that are not UTF-8, for
        JSON that will not parse and for JSON that is not an object.

        A plain file is MOVED to ``<name>.corrupt`` before anything is written
        over it — it is the only copy of the user's profiles, and "your config would
        not parse" is not a reason to destroy them.  A later corruption
        replaces that copy: latest wins, and there is never a pile.

        When *path* is a symbolic link (a dotfiles setup) it is not moved,
        because moving it would carry the link away and leave the file it points
        to unread for good (ticket #426).  The target's bytes are copied to
        ``<name>.corrupt`` instead, as a plain file beside the link, and the
        defaults are written through the link, so the link stays and its target
        holds them.  A link whose target is the ``.corrupt`` name itself is
        neither copied nor written through (that would overwrite the only copy):
        it takes the road of a copy that cannot be made.  A link whose target is
        missing never gets here (that is the missing-file road).

        Both failure paths keep the same priority — the old bytes matter more
        than a working ``config.json``, because an unreadable file can be
        rescued by hand and a deleted one cannot:

        * **the move fails** (target occupied, permissions; for a link, the
          copy) — nothing is written at all, and this session runs on defaults
          in memory;
        * **the move succeeds but the write fails** (disk full, read-only
          directory) — the rescued copy is the user's data now, so say where it
          is and carry on with defaults rather than raising into startup.
        """
        corrupt_path = path.with_name(path.name + ".corrupt")
        is_link = path.is_symlink()
        try:
            if is_link and cls._same_file(path, corrupt_path):
                # The link's target IS the copy's name: copying onto it, or
                # writing the defaults through the link, would overwrite the
                # only copy of the unusable text.  Take the road of a copy that
                # cannot be made.
                raise OSError(
                    f"the link points at {corrupt_path.name} itself, which "
                    "would be overwritten"
                )
            if is_link:
                # The bytes the link points to, not the link's own text, into a
                # temporary file beside the copy and then onto it, so an earlier
                # copy (even one that is itself a link) is replaced rather than
                # written through, and a copy that fails halfway leaves none.
                payload = path.read_bytes()
                fd, tmp_name = tempfile.mkstemp(
                    dir=corrupt_path.parent, prefix=".config_corrupt_tmp_"
                )
                try:
                    with os.fdopen(fd, "wb") as fh:
                        fh.write(payload)
                    os.replace(tmp_name, corrupt_path)
                except BaseException:
                    try:
                        os.unlink(tmp_name)
                    except OSError:
                        pass
                    raise
            else:
                # os.replace, not Path.rename: a second corruption must be able
                # to replace the first.
                os.replace(path, corrupt_path)
        except OSError as move_exc:
            logger.warning(
                "%s is unusable (%s) and could not be set aside as %s (%s) — "
                "running on defaults and leaving the file untouched",
                path,
                reason,
                corrupt_path,
                exception_text(move_exc),
            )
            return cls._defaults_after(
                path.name,
                reason,
                f"it could not be set aside as {corrupt_path.name}, so it is "
                "left untouched and Tersio is running on defaults",
            )

        if is_link:
            logger.warning(
                "%s is a link and the file it points to is unusable (%s) — its "
                "text was copied to %s (replacing any earlier one) and defaults "
                "are written through the link",
                path,
                reason,
                corrupt_path,
            )
            kept = (
                f"its text was copied to {corrupt_path.name}, the link stays "
                "and Tersio is running on defaults"
            )
        else:
            logger.warning(
                "%s is unusable (%s) — the file was moved to %s (replacing any "
                "earlier one) and %s was written with defaults",
                path,
                reason,
                corrupt_path,
                path,
            )
            kept = (
                f"the file was moved to {corrupt_path.name} and Tersio is "
                "running on defaults"
            )
        cfg = cls._defaults_after(path.name, reason, kept)
        try:
            cfg.save(path)
        except OSError:
            # save() already logged the cause.  The user's data is safe in the
            # .corrupt copy, and a startup crash here would be worse than a
            # session on defaults.
            logger.warning(
                "defaults could not be written to %s — this session runs on "
                "defaults in memory; the rescued file is %s",
                path,
                corrupt_path,
            )
        return cfg

    def _reset_invalid_numeric_fields(self) -> None:
        """Replace any unusable value in the numeric fields.

        A string, a list, a JSON null, ``true``, or a number outside the
        field's range in ``cleanup_timeout`` or ``sample_rate`` is dropped, the
        field's own default is put back, and a WARNING names the field, the
        rejected value and the default used.  The dictation then runs on the
        default instead of the app dying somewhere downstream — with a
        ``TypeError`` for a wrong type, or a ``ZeroDivisionError`` or an
        unending wait for a wrong-but-well-typed one.  ``_NUMERIC_FIELDS``
        names the specific failure each bound prevents.

        **In memory only — the file is never rewritten because of this.**  The
        bad line stays where the user can see and fix it, and the WARNING
        repeats on every start until they do.  The one thing that overwrites it
        is the user saving the config explicitly, and by then they have seen
        the warning.

        **Scope: the numbers only.**  The string fields are not checked here.
        A wrong type in those does not crash the app, so validating them would
        be a schema check of a different kind rather than a fix for this fault.
        """
        for name, (kind, floor, floor_ok) in _NUMERIC_FIELDS.items():
            value = getattr(self, name)
            if _is_usable_number(value, kind, floor, floor_ok):
                # An int given for a float field is widened, so downstream code
                # sees the declared type either way.
                if kind is float and not isinstance(value, float):
                    setattr(self, name, float(value))
                continue

            wanted = "a whole number" if kind is int else "a number"
            wanted += f" of at least {floor}" if floor_ok else f" greater than {floor}"
            default = Config.__dataclass_fields__[name].default  # type: ignore[attr-defined]
            logger.warning(
                "config.json: %s is %r, which is not %s — using the default %r "
                "instead. Fix the value in config.json to keep your own setting.",
                name,
                value,
                wanted,
                default,
            )
            self._repaired(name, value, f"{wanted} is needed, so {default!r} is used")
            setattr(self, name, default)

    def _reset_invalid_boolean_fields(self) -> None:
        """Replace anything that is not a real ``true`` or ``false``.

        Same treatment as the numbers, and for a sharper reason.  Python calls
        ``"off"`` true and ``0`` false, so a mistyped yes/no does not fail — it
        quietly means the opposite of what was written.  For
        ``paste_into_focused_window`` that is text going into whatever window
        happens to have focus, which is the accident GitHub issue #41 exists to
        remove.

        **In memory only** — the file is never rewritten because of this, so
        the bad line stays where the user can see and fix it and the WARNING
        repeats on every start until they do.
        """
        for name in _BOOLEAN_FIELDS:
            value = getattr(self, name)
            if isinstance(value, bool):
                continue
            default = Config.__dataclass_fields__[name].default  # type: ignore[attr-defined]
            logger.warning(
                "config.json: %s is %r, which is not true or false — using the "
                "default %r instead. Write it without quotes to keep your own "
                "setting.",
                name,
                value,
                default,
            )
            self._repaired(
                name, value, f"not true or false, so {default!r} is used"
            )
            setattr(self, name, default)

    def _reset_invalid_additions(self) -> None:
        """Reset a prompt addition that is not text to empty, announcing it.

        The additions are typed by hand into ``config.json``, and
        ``build_system_prompt`` calls ``.strip()`` on them: ``null``, a number
        or a list would otherwise fail there, on every cleaned dictation, as a
        generic cleanup error that names no field, and deliver raw text (issue
        #159).  Empty means the shipped prompt, which is what an unreadable
        addition should not silently turn into anything else.

        **In memory only** — the file keeps what the user wrote, so the WARNING
        repeats on every start until they fix it.
        """
        said: list[tuple[str, tuple[Any, ...]]] = []
        for profile in self.profiles:
            for field in ("addition_swedish", "addition_english"):
                value = getattr(profile, field)
                if isinstance(value, str):
                    continue
                said.append(
                    (
                        "config.json: profile %r has %s set to %r, which is not "
                        "text — using no addition for it, so the shipped prompt "
                        "goes out unchanged. Write it as a JSON string.",
                        (profile.name, field, value),
                    )
                )
                self._repaired(
                    field,
                    value,
                    f"not text (profile {profile.name!r}), so no addition is used",
                )
                setattr(profile, field, "")
        _repairs_reported.warn("additions", said)

    def _reset_invalid_ids(self) -> None:
        """Reset a profile identity that is not text to none, announcing it.

        The identity is written by Copy, and by Rename into a profile with none (#408), but ``config.json`` is also
        written by hand, and the record writes the value into every line: a
        number or a list would otherwise reach the mirror as a name's history
        key (#385).  A profile with no identity is a profile the mirror already
        knows how to follow, so that is what an unreadable one becomes — never
        a fresh identity, which would split the profile from its own past.

        **In memory only** — the file keeps what the user wrote, so the WARNING
        repeats on every start until they fix it.
        """
        said: list[tuple[str, tuple[Any, ...]]] = []
        for profile in self.profiles:
            value = profile.id
            if value is None or isinstance(value, str):
                continue
            said.append(
                (
                    "config.json: profile %r has an id of %r, which is not text — "
                    "using no id for it. Write it as a JSON string, or leave it out.",
                    (profile.name, value),
                )
            )
            self._repaired(
                "id",
                value,
                f"not text (profile {profile.name!r}), so no id is used",
            )
            profile.id = None
        _repairs_reported.warn("ids", said)

    def _reset_invalid_string_lists(self) -> None:
        """Drop anything in a list-of-strings field that is not a usable string.

        Same treatment as the numbers and the booleans, for the same fault seen
        a third time: the wrong type does not fail where it is written.
        ``"allowed_languages": "sv"`` iterates into ``"s"`` and ``"v"``, so the
        setting would look configured and would allow two languages that do not
        exist — the user's own two silently among the ones refused.

        **Bad entries are dropped and the good ones kept**, rather than the
        whole field being reset.  A list with one typo in it still says which
        languages the user meant, and throwing all of them away would quietly
        turn the setting off — which for this field means *every* language
        allowed, the opposite of what was asked for.  A field that is not a list
        at all has nothing to keep, and becomes empty.

        **Whether a well-formed code is a language Whisper knows is not asked
        here**, and cannot be: this module knows nothing about models.
        ``tersio/route.py`` refuses an unknown code at startup, by name, before
        either model loads.

        **In memory only** — the file keeps what the user wrote, so the WARNING
        repeats on every start until they fix it.
        """
        for name in _STRING_LIST_FIELDS:
            value = getattr(self, name)
            if not isinstance(value, list):
                # The consequence is named, not just the repair. For
                # ``allowed_languages`` an empty list means *every* language is
                # allowed — the opposite of what somebody writing this field
                # was asking for — and a warning that says only "using an empty
                # one" reads as a tidy-up rather than as the setting being off.
                # Fail loud: a fallback is allowed only when it announces
                # itself, and announcing the repair without the effect is half
                # an announcement.
                logger.warning(
                    "config.json: %s is %r, which is not a list — using an empty "
                    "one instead, so nothing is restricted and every value is "
                    "allowed. Write it as a JSON list, e.g. [\"sv\", \"en\"].",
                    name,
                    value,
                )
                self._repaired(
                    name,
                    value,
                    "not a list, so an empty one is used — nothing is restricted "
                    "and every language is allowed",
                )
                setattr(self, name, [])
                continue

            kept = [
                item.strip() for item in value if isinstance(item, str) and item.strip()
            ]
            if len(kept) != len(value):
                logger.warning(
                    "config.json: %s holds %d entry/entries that are not usable "
                    "text and they are ignored — %s is what is being used. Fix "
                    "the list in config.json to keep your own setting.",
                    name,
                    len(value) - len(kept),
                    kept,
                )
                self._repaired(
                    name,
                    value,
                    f"{len(value) - len(kept)} entry/entries are not text and "
                    f"are ignored — {kept} is used",
                )
            setattr(self, name, kept)

    #: The hotkey fields in precedence order: an earlier one keeps its key and a
    #: later one gives way.  ``hotkey_cleaned`` is first because cleaned is the
    #: mode nearly every dictation uses, so it is the one a user is most likely
    #: to have meant; ``hotkey_translate`` is last because it is the newest (issue
    #: #299) and the one whose loss costs least — a config written before it
    #: existed must keep every key it already names, and the mark key was there
    #: first.
    #:
    #: **The other half of that reasoning went stale on 2026-08-24 and has been
    #: removed.**  It used to add that ``hotkey_cleaned`` holds "the key Tersio
    #: has held since Phase 1", which was Ctrl+Space — and Ctrl+Space is the raw
    #: key now (GitHub issue #5).  The pedigree belongs to the shortcut *id*
    #: ``tersio-dictate``, which did not move, rather than to the key, which
    #: did.  The order is unchanged, because the reason that survives was always
    #: the stronger of the two.
    _HOTKEY_FIELDS = (
        "hotkey_cleaned",
        "hotkey_raw",
        "hotkey_mark_wrong",
        "hotkey_translate",
    )

    def _separate_the_hotkeys(self) -> None:
        """Refuse a config where two hotkeys ask for the same key.

        One key cannot mean two things, and asking for it twice does not fail —
        it fails *silently*, which is the reason this check exists rather than
        being left to the user noticing.  The desktop grants a key that another
        shortcut already holds and reports it as granted while attaching
        nothing (the desktop layer, ``tersio/desktop/``), so a config
        with two identical triggers produces one working hotkey, one dead one,
        and no error anywhere.  ``hotkey.py`` would log the failure, but only on
        the run that first registers them.

        **Every pair, not just the first two.**  Four hotkeys make six pairs
        (GitHub issues #35 and #299), and a check written for one pair would have let the
        mark key silently kill either dictation key.  The field that gives way
        is always the later one in :attr:`_HOTKEY_FIELDS`.

        In memory only, like the numeric fields — the file keeps the value the
        user wrote, so the WARNING repeats until they fix it.

        **A repair can take a key a later field asked for, and that is
        accepted.**  Set both dictation keys to ``META+D`` and the mark key to
        ``CTRL+SPACE``, and ``hotkey_raw`` falls back to its default —
        ``CTRL+SPACE`` — which pushes the mark key to *its* default in turn.  An
        explicit choice loses to an automatic repair, which is surprising, and
        there is nothing better available: a field's only fallback is its own
        default, and leaving the collision in place would mean one hotkey dying
        silently at the desktop, which is what this check exists to prevent.
        The two warnings read in order are the chain.  Raised by review
        2026-08-23.

        **A fallback that does not separate them is reported as an error, and
        nothing else is done about it.**  If the colliding value happens to be
        the field's own default, putting the default back changes nothing, and
        two shortcuts then ask the desktop for one key — one of them will be
        granted it and the other will silently get nothing.

        **That state became reachable on 2026-08-24 and the decision was to
        report it, not to repair it** (GitHub issue #5).  The two dictation keys
        traded places that day, so a ``config.json`` written before then which
        names ``hotkey_cleaned`` as ``CTRL+SPACE`` and leaves ``hotkey_raw``
        alone now collides with ``hotkey_raw``'s new default, which is
        ``CTRL+SPACE``.  Three answers were weighed:

        * **A migration** — recognise the old defaults and swap them too.
          Rejected.  It would have to guess that an explicit ``CTRL+SPACE``
          meant "the old cleaned default" rather than "this key, deliberately",
          and it would override a stated choice on that guess.  It is also the
          thing this module's own docstring cut the three Dikta migrations for:
          code written for configs that may not exist.  Nicklas's own file
          names no hotkey at all — verified 2026-08-24 — so on the one machine
          Tersio runs on, a migration could never fire.
        * **Repairing it some other way** — dropping the losing shortcut, or
          picking a free key.  Rejected: nothing here can tell which keys the
          desktop has taken (``docs/wayland-input.md`` § Choosing a key: the
          desktop's own launcher holds Alt+Space and appears in no config file
          at all), and dropping a
          shortcut costs the user a hotkey to avoid telling them about one.
        * **Saying it exactly, and leaving the file to its owner.**  Chosen.
          The message below names both fields, says both hotkeys are at risk,
          says which file to edit, and names the swap and its date as the
          likely cause.  Nothing is silent and nothing is guessed.

        Compared case-insensitively and without surrounding whitespace:
        ``ctrl+space`` and ``CTRL+SPACE`` are the same key, and a config that
        collided only in the reader's eye would be worse than useless.
        """
        def key(name: str) -> str:
            return str(getattr(self, name)).strip().casefold()

        for index, name in enumerate(self._HOTKEY_FIELDS[1:], start=1):
            earlier = [e for e in self._HOTKEY_FIELDS[:index] if key(e) == key(name)]
            if not earlier:
                continue

            default = Config.__dataclass_fields__[name].default  # type: ignore[attr-defined]
            logger.warning(
                "config.json: %s and %s both ask for %r, and one key cannot mean two "
                "things — using the default %r for %s instead. The desktop would have "
                "granted the second one without attaching a key and said nothing, "
                "leaving one hotkey silently dead.",
                earlier[0],
                name,
                getattr(self, name),
                default,
                name,
            )
            self._repaired(
                name,
                getattr(self, name),
                f"{earlier[0]} asks for the same key, so {default!r} is used",
            )
            setattr(self, name, default)

            still_colliding = [
                e for e in self._HOTKEY_FIELDS[:index] if key(e) == key(name)
            ]
            if still_colliding:
                # An ERROR rather than a second WARNING: at this point the
                # repair has failed and two shortcuts are going to ask the
                # desktop for one key, which is a hotkey that will not work.
                # It is the same failure `tersio/desktop/` reports at binding
                # time, known one step earlier, and it deserves the same voice.
                logger.error(
                    "config.json: %s is left asking for %r, which is what %s asks for "
                    "too — that key is %s's own default, and a field has no fallback "
                    "but its default. BOTH of those hotkeys are now at risk: the "
                    "desktop grants the key to one shortcut and silently attaches "
                    "nothing to the other. Set %s to a free key in config.json by "
                    "hand; nothing here can choose one for you. If this file was "
                    "written before 2026-08-24, the two dictation keys traded places "
                    "that day (GitHub issue #5) — issue #5 moved cleaned to LOGO+SPACE "
                    "and raw to CTRL+SPACE (cleaned has since moved again, to "
                    "LOGO+D, issue #240) — so a config that names one of them now has to "
                    "name the other as well.",
                    name,
                    default,
                    still_colliding[0],
                    name,
                    name,
                )

    def save(self, path: Path | None = None) -> None:
        """Persist the current config to *path* (default: :func:`config_path`).

        Writes atomically via a temp file in the same directory as the file
        (through a link, the link's target's directory), so a crash
        mid-write cannot corrupt the file.  The directory is created if it does
        not exist, with mode 700 — it sits beside the portal restore token,
        which is a credential (``docs/wayland-input.md``), so the directory is
        not a place for default permissions.
        """
        path = path or config_path()
        _write_atomically(path, json.dumps(asdict(self), indent=2, ensure_ascii=False))

    def get_active_profile(self) -> Profile:
        """Resolve ``active_profile`` to a :class:`Profile` instance.

        Falls back to the Standard profile if ``active_profile`` matches no
        profile name, or if ``profiles`` is empty.  Never raises — always
        returns a usable Profile.

        Thread safety
        -------------
        Called from whichever thread runs a dictation while another may
        reassign ``profiles`` / ``active_profile`` (:meth:`reread_profiles`).
        The contract is lock-free:

        * **Readers snapshot** — both attributes are read exactly once into
          locals below (each read is a single atomic attribute load under the
          GIL) and only the snapshot is iterated.
        * **Writers replace, never mutate in place** — a writer builds a new
          list and swaps it in with one attribute assignment (copy-on-write),
          so a snapshot taken by a reader is always a complete, internally
          consistent list.

        Worst case under interleaving (the name is reassigned between the two
        snapshot reads): the lookup misses and the Standard fallback is
        returned for that one dictation — degraded but safe, never a broken or
        partial profile.
        """
        profiles = self.profiles           # atomic snapshot reference
        active_name = self.active_profile  # atomic snapshot

        for profile in profiles:
            if profile.name == active_name:
                return profile

        logger.warning(
            "get_active_profile: %r is not in profiles (count=%d) — using Standard",
            active_name,
            len(profiles),
        )
        return default_profile()


__all__ = [
    "Config",
    "ConfigChangedOnDisk",
    "ConfigNotUpdatable",
    "LockedProfile",
    "Profile",
    "Repair",
    "addition_text",
    "config_path",
    "copied_profile_entries",
    "default_profile",
    "deleted_profile_entries",
    "edited_profile_entries",
    "read_settings_for_update",
    "renamed_profile_entries",
    "write_cleanup_engine",
    "write_profiles",
]
