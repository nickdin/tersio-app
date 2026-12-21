"""Read the dictation log back, so the pilot has counts instead of impressions.

Run it with::

    .venv/bin/python -m scripts.read_empirics                    # counts, whole log
    .venv/bin/python -m scripts.read_empirics --since 2026-08-21 # the pilot only
    .venv/bin/python -m scripts.read_empirics --list             # one line per dictation

Every dictation appends one line to ``~/.local/state/tersio/empirics.jsonl``
(:mod:`tersio.emplog` writes it).  This script only reads.  It never writes to
the log, and it never sends anything anywhere: the lines hold the text of
things Nicklas said out loud.

**Why ``--since`` exists.**  The log already held nineteen dictations before the
pilot started — hand-drives from Phases 1 to 5, spoken at the tool rather than
through it.  Counting those in would answer a different question from the one
the pilot asks, so the pilot's first day is passed in and everything earlier is
left out.  Without ``--since`` the whole file is counted, which is what "how
much has this thing ever done" wants.

**What this script cannot count.**  Whether a dictation *broke sense* is not in
the log and cannot be derived from it: the log knows what Whisper heard and what
the cleanup returned, not whether either matched what was said.  Only the person
who spoke can say that.  ``--list`` is for exactly that reading — it prints each
dictation numbered, with its delivered text, so the ones that came back wrong
can be named by number.

**Which application a dictation went into** is read off the window title, which
is all the focus guard ever knew.  A title is a human-readable string, not an
identifier, so the grouping is a convenience for reading, and the raw titles are
printed underneath it rather than replaced by it.

**Since GitHub issue #711 the grouping is filled on both roads.**  The window
is read at every dictation-key press whatever ``paste_into_focused_window``
says, and a box dictation carries it as ``target_window``.  A line with no
window (a failed reading) is counted as ``unknown`` because the log genuinely
does not know.  The focus-guard count is zero when pasting is off: nothing
compares the windows then, so the guard never fired.  That zero is not evidence
about anything the user did.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterable, Sequence

from tersio.emplog import log_path

#: KDE window titles end with the application name after an em dash, as in
#: ``"Namnlös * — Kwrite"``.  Konsole and a terminal-based tool share one title,
#: so the part before the dash decides between them.
_TITLE_SEPARATOR = "—"


@dataclass(frozen=True)
class Entry:
    """One dictation, reduced to what the counts are made of."""

    timestamp: str
    mode: str
    outcome: str
    window: str | None
    delivered: str | None
    app: str
    guard_fired: bool
    text: str
    #: Whether the user pressed the mark key for this dictation.  Filled in by
    #: :func:`read_log` from the verdict lines, which arrive after the
    #: dictation they name, so :func:`parse_line` cannot know it on its own.
    marked_wrong: bool = False


#: What a verdict line's ``kind`` says.  Mirrors :mod:`tersio.emplog`, which
#: writes these lines; duplicated rather than imported because ``scripts/`` is
#: read-only tooling over the log and does not otherwise depend on the app.
VERDICT_KIND = "verdict"


#: What a verdict line says when the user thumbed a dictation down.  Mirrors
#: :data:`tersio.emplog.VERDICT_WRONG`, duplicated for the reason
#: :data:`VERDICT_KIND` is.
VERDICT_WRONG = "wrong"


def _verdict_of(record: dict) -> tuple[str, str] | None:
    """A verdict line, read as JSON, as ``(dictation, verdict)``, or ``None``.

    **The verdict's value is returned, and since GitHub issue #42 it has to
    be.**  There were once only "wrong" lines, so any verdict line meant a
    dictation the user had marked; there are now five judgments and four of
    them are ordinary endings — a *copied* line read as a mark would count a
    dictation that worked as one that failed.
    """
    if record.get("kind") != VERDICT_KIND:
        return None
    marked = record.get("dictation")
    if not marked:
        return None
    # A line written before #42 carries no ``verdict`` at all only if it was
    # damaged — every writer has always set it — so a missing one is read as
    # the judgment that existed when such a line could have been written.
    return str(marked), str(record.get("verdict", VERDICT_WRONG))


#: What a line with no ``kind`` reads as in :func:`read_log_with_kinds`: a
#: dictation.  An object rather than ``None``, because ``"kind": null`` is a
#: ``kind`` that is there, and a damaged one.
_NO_KIND = object()


def _record_of(line: str) -> dict | None:
    """One log line read as a JSON object, or ``None`` if it is not one."""
    text = line.strip()
    if not text:
        return None
    try:
        record = json.loads(text)
    except json.JSONDecodeError:
        return None
    return record if isinstance(record, dict) else None


def parse_line(line: str) -> Entry | None:
    """Turn one log line into an :class:`Entry`, or ``None`` if it is not one.

    A line that is not JSON, or is JSON without the two fields every entry has,
    is skipped rather than fatal — the file is appended to by a program that
    may be killed mid-write, and one torn last line must not make the whole
    pilot unreadable.  :func:`read_log_with_kinds` counts what it skipped and
    says so.  A line carrying any ``kind`` is not a dictation either, so this
    gives ``None`` for it too; whether such a line is damage or a line of
    another kind is :func:`read_log_with_kinds`'s to decide, not this one's.
    """
    record = _record_of(line)
    if record is None:
        return None
    return _entry_of(record)


def _entry_of(record: dict) -> Entry | None:
    """:func:`parse_line` for a line already read as JSON."""
    if "kind" in record:
        # A dictation line carries no ``kind`` at all — 59 lines were written
        # before verdicts existed — so a line that has one is something else: a
        # judgment, or a line of another kind such as a newer Tersio's revision,
        # which may well carry ``mode`` and ``outcome`` (GitHub issue #641).
        return None
    if "mode" not in record or "outcome" not in record:
        return None

    target = record.get("target_window")
    delivered = record.get("delivered_window")
    # The dictation was spoken into ``target``; ``delivered`` is where it went.
    # They differ exactly when the focus guard fired, and *unknown* is not
    # *changed* — a missing reading is never reported as a guard fire.  Both
    # being required keeps this true on a road that fills ``target`` but never
    # ``delivered`` (pasting off, GitHub issue #711): a filled ``target`` beside
    # an empty ``delivered`` is a road that never compared, not a fire.
    guard_fired = bool(target and delivered and target != delivered)
    window = target or delivered

    return Entry(
        timestamp=str(record.get("timestamp") or ""),
        mode=str(record["mode"]),
        outcome=str(record["outcome"]),
        window=window,
        delivered=str(delivered) if delivered else None,
        app=app_of(window),
        guard_fired=guard_fired,
        text=str(record.get("cleaned_text") or record.get("raw_text") or ""),
    )


def app_of(window: str | None) -> str:
    """Name the application a window title belongs to.

    ``"Namnlös * — Kwrite"`` is KWrite; ``"Tersio : claude — Konsole"`` is a
    Konsole running Claude Code, which the pilot counts separately because
    AC14 names it.  Anything unrecognised keeps whatever the title said, so an
    application nobody anticipated shows up as itself instead of as "other".
    """
    if not window:
        return "unknown"
    head, _, tail = window.rpartition(_TITLE_SEPARATOR)
    app = (tail if head else window).strip()
    subject = head.strip().lower()
    if "claude" in subject or "claude" in app.lower():
        return "Claude Code"
    if "obsidian" in app.lower() or "obsidian" in subject:
        return "Obsidian"
    return app


@dataclass(frozen=True)
class LogReading:
    """What :func:`read_log_with_kinds` found in the log."""

    #: The dictations, newest last, at or after ``since``.
    entries: list[Entry]
    #: Lines that could not be read: damage, said as such.
    skipped: int
    #: Lines of a kind this script does not read, by their ``kind``: not
    #: dictations and not damage (GitHub issue #641).
    other_kinds: Counter[str]


def read_log(path: Path, since: str | None = None) -> tuple[list[Entry], int]:
    """Read the log, newest last, keeping entries at or after ``since``.

    Returns the entries and the number of lines that could not be read.
    ``since`` is compared as text against the ISO timestamp, which sorts
    correctly for a fixed timezone offset and is what this log writes.
    Lines of another kind are left out of both; :func:`read_log_with_kinds`
    counts them.
    """
    reading = read_log_with_kinds(path, since=since)
    return reading.entries, reading.skipped


def read_log_with_kinds(path: Path, since: str | None = None) -> LogReading:
    """Read the log as :func:`read_log` does, and count the lines of other kinds.

    A line's ``kind`` decides what it is, as in :func:`tersio.mirror.read_record`:
    none is a dictation, ``"verdict"`` a judgment, any other text a line of
    another kind (a newer Tersio's revision, say), counted per kind in
    :attr:`LogReading.other_kinds` and never as a dictation or as damage.

    Lines of another kind are counted whatever ``since`` says: such a line
    need not carry a timestamp, so the filter has nothing to compare.
    """
    entries: list[Entry] = []
    # Every dictation a verdict line points at.  Collected while reading rather
    # than resolved line by line, because a verdict is written after the
    # dictation it marks and a single forward pass has not seen it yet.
    marked: set[str] = set()
    skipped = 0
    other_kinds: Counter[str] = Counter()
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            record = _record_of(line)
            if record is None:
                # Not JSON, or not an object: a torn line.
                skipped += 1
                continue
            # The line's ``kind`` decides what it is, here and nowhere else.
            kind = record.get("kind", _NO_KIND)
            if kind == VERDICT_KIND:
                judged = _verdict_of(record)
                if judged is None:
                    # A judgment that names no dictation: damage, not a kind
                    # this script leaves out.
                    skipped += 1
                    continue
                dictation, verdict = judged
                # Kept whatever ``since`` says: the filter is about which
                # dictations to count, and a verdict's own timestamp is a
                # different moment from the dictation's.  Filtering on it would
                # drop a mark whose dictation was kept.
                #
                # **Only a thumbs-down is a mark.**  Every verdict line used to
                # be one; since GitHub issue #42 four of the five judgments are
                # ordinary endings, and counting them here would report every
                # copied dictation as one that went wrong.
                if verdict == VERDICT_WRONG:
                    marked.add(dictation)
                continue
            if kind is not _NO_KIND:
                if isinstance(kind, str):
                    other_kinds[kind] += 1
                else:
                    # A number or a ``null`` is no kind any Tersio writes:
                    # damage, said as such, never a dictation and never a
                    # left-out line nobody hears about.
                    skipped += 1
                continue
            entry = _entry_of(record)
            if entry is None:
                skipped += 1
                continue
            if since is not None and entry.timestamp < since:
                continue
            entries.append(entry)

    if marked:
        entries = [
            replace(entry, marked_wrong=True) if entry.timestamp in marked else entry
            for entry in entries
        ]
    return LogReading(entries=entries, skipped=skipped, other_kinds=other_kinds)


def summarise(entries: Sequence[Entry]) -> list[str]:
    """The counts AC14 asks for, as lines ready to print."""
    lines: list[str] = [f"{len(entries)} dictations"]
    if not entries:
        return lines

    lines.append("")
    lines.append("By mode:")
    lines.extend(_counted(Counter(e.mode for e in entries)))

    lines.append("")
    lines.append("By mode and outcome:")
    lines.extend(_counted(Counter(f"{e.mode} → {e.outcome}" for e in entries)))

    lines.append("")
    lines.append("By application:")
    lines.extend(_counted(Counter(e.app for e in entries)))

    lines.append("")
    lines.append("Window titles as logged:")
    lines.extend(_counted(Counter(e.window or "unknown" for e in entries)))

    guarded = [e for e in entries if e.guard_fired]
    lines.append("")
    lines.append(f"Focus changed between speaking and delivery: {len(guarded)}")
    if guarded:
        # Where it went instead is the interesting half: a window that keeps
        # stealing the focus is a hotkey problem, not a dictation problem.
        lines.extend(_counted(Counter(e.delivered or "unknown" for e in guarded)))
    marked = [e for e in entries if e.marked_wrong]
    lines.append("")
    lines.append(f"Marked wrong at the time: {len(marked)}")
    if marked:
        # The mode is what a marked dictation is most often about — a bad
        # cleanup and a mishearing are different faults with different fixes.
        lines.extend(_counted(Counter(e.mode for e in marked)))
    else:
        # Nothing marked is ambiguous, and reading it as "nothing went wrong"
        # is the mistake this line exists to prevent: it also happens when the
        # key is unbound, or when nobody is pressing it (GitHub issue #35).
        lines.append("  (none — either nothing was wrong, or nobody pressed the key)")
    lines.append("Dictations that broke sense: only Nicklas can say — see --list")
    return lines


def _counted(counter: Counter[str]) -> list[str]:
    """Counts descending, then alphabetically, so two runs read the same way."""
    return [f"  {count:>4}  {name}" for name, count in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))]


#: What a marked dictation carries in the listing.  A word rather than a symbol,
#: because this listing is read in a terminal and skimmed for exactly this.
MARKED_FLAG = "WRONG"


def listing(entries: Iterable[Entry]) -> list[str]:
    """One numbered line per dictation, so a bad one can be named by number.

    Marked dictations carry :data:`MARKED_FLAG`.  Without it the mark could be
    counted but not found: :func:`summarise` gives a total, and this is the only
    view that shows the text, so nothing joined the two.
    """
    lines: list[str] = []
    for number, entry in enumerate(entries, start=1):
        stamp = entry.timestamp[:19].replace("T", " ")
        flag = f" {MARKED_FLAG}" if entry.marked_wrong else ""
        lines.append(
            f"{number:>3}. {stamp}  {entry.mode:<7} {entry.outcome:<22} "
            f"{entry.app}{flag}"
        )
        lines.append(f"     {entry.text}")
    return lines


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="read_empirics",
        description="Count what the dictation log holds. Reads only; writes nothing.",
    )
    parser.add_argument(
        "--since",
        metavar="ISO",
        help="Keep dictations from this timestamp on, e.g. 2026-08-21 or 2026-08-21T09:00.",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        dest="show_list",
        help="Print every dictation numbered, with its delivered text.",
    )
    parser.add_argument(
        "--path",
        type=Path,
        default=None,
        help="Read a different log file instead of the real one.",
    )
    args = parser.parse_args(argv)

    path = args.path if args.path is not None else log_path()
    if not path.exists():
        print(f"No log at {path} — nothing has been dictated yet.", file=sys.stderr)
        return 1

    reading = read_log_with_kinds(path, since=args.since)
    entries, skipped = reading.entries, reading.skipped
    print(f"{path}")
    if args.since:
        print(f"from {args.since}")
    print()
    if args.show_list:
        print("\n".join(listing(entries)))
        print()
    print("\n".join(summarise(entries)))
    if skipped:
        print(f"\n{skipped} line(s) could not be read and were left out.", file=sys.stderr)
    if reading.other_kinds:
        print(f"\n{_left_out_note(reading.other_kinds)}", file=sys.stderr)
    return 0


def _left_out_note(other_kinds: Counter[str]) -> str:
    """The sentence naming the lines of another kind that were left out.

    Worded after :func:`tersio.mirror.left_out_note`, copied rather than
    imported because that one takes the mirror's ``Record``.
    """
    named = ", ".join(f"“{kind}”" for kind in sorted(other_kinds))
    return (
        f"{sum(other_kinds.values())} line(s) of a kind this script does not "
        f"read ({named}) are not dictations and are left out of the counts."
    )


if __name__ == "__main__":  # pragma: no cover — exercised by running the script
    raise SystemExit(main())
