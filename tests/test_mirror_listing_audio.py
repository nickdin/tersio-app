"""The listing's audio path follows the record's own folder (GitHub issue #203).

``tests/test_mirror_listing.py`` writes its record to the very place
``conftest.py`` points the default log at, so a listing that ignored the
record's folder and asked ``audiostore.audio_dir()`` would print the same path
and pass.  Here the record sits somewhere the default never points.
"""

from __future__ import annotations

from pathlib import Path

from test_mirror_listing import RECENT, _listings, _Record
from tersio import audiostore
from tersio.emplog import VERDICT_WRONG


def test_the_listed_audio_path_sits_beside_the_record_not_beside_the_default_log(
    tmp_path: Path,
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    record = _Record(elsewhere / "empirics.jsonl")
    stamp = record.add(VERDICT_WRONG, raw="ra", cleaned="cl")

    (row,) = _listings(record)[RECENT]

    listed = Path(row[5])
    assert listed == audiostore.path_for(stamp, elsewhere / audiostore.AUDIO_DIRNAME)
    assert elsewhere / "audio" in listed.parents
    assert audiostore.audio_dir() not in listed.parents
