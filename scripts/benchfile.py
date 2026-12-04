"""Reading and appending the JSONL files a bench writes.

Both benches keep their measurements the same way: one JSON object per line,
appended and flushed as each one is made, so an interrupted run keeps
everything it had already paid for.  :mod:`scripts.bench_models` invented the
format and :mod:`scripts.bench_cleanup` needed exactly it, so it lives here
rather than in either of them — the shared-module half of the split GitHub
issue #22 made, beside :mod:`scripts.bench_candidates`.

**A malformed line is a hard error rather than something to skip.**  These
files are the evidence behind a decision, and quietly dropping part of one
would make a report look complete while being short a model, or short a
variant.  "Malformed" covers a line that is valid JSON but not a measurement —
one missing the keys that say what it measured.  Checking it at the door is
what lets one message name the file and the line number; a reader downstream
could only raise a bare ``KeyError`` naming neither.
"""

from __future__ import annotations

import json
from pathlib import Path


def read_records(path: Path, required: tuple[str, ...]) -> list[dict]:
    """Every record in *path*, or an empty list if the file is not there.

    *required* names the keys every record must carry — the ones that make a
    line a measurement rather than a fragment.

    Raises
    ------
    ValueError
        On a line that is not JSON, is not an object, or is missing one of
        *required*.  The message names the file and the line.
    """
    if not path.exists():
        return []
    records: list[dict] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{number} is not valid JSON: {exc}") from exc
        if not isinstance(record, dict):
            raise ValueError(f"{path}:{number} is not a record: {type(record).__name__}")
        missing = [key for key in required if key not in record]
        if missing:
            raise ValueError(f"{path}:{number} is missing {', '.join(missing)}: {line[:120]}")
        records.append(record)
    return records


def append_record(path: Path, record: dict) -> None:
    """Append one record and flush it, so an interrupted run keeps what it had."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as out:
        out.write(json.dumps(record, ensure_ascii=False) + "\n")


__all__ = ["append_record", "read_records"]
