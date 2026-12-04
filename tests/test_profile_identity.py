"""A profile has an identity that survives a rename (GitHub issue #385).

Three halves: the settings file (Copy writes a fresh ``"id"``, Rename and Save
keep one the profile has; Rename, and only Rename, gives a fresh one to a profile
that has none, #408; Save and loading never add one; ``"id": null``, which
``Config.load`` from no file writes, reads as no id), the record (a line's ``profile`` carries it) and
the mirror (a history is the pair name and id, so a name used again by a
different profile starts its own).  The window half is driven through
:class:`tersio.profile_edit.ProfileEditor` on a temporary ``config.json``, as
``tests/test_profile_window_actions.py`` does; the mirror half reads hand-built
record lines, :mod:`profile_identity_lines`.
"""
from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

import pytest
from profile_identity_lines import ABSENT, DIALS, line, without_id_lines, write
from test_profile_window_edit import (
    _formell,
    _on_disk,
    _opened,
    _put,
    _settings,
    _standard,
)

from tersio import emplog, mirror
from tersio.config import Config, Profile, config_path, default_profile

GOLDEN = Path(__file__).parent / "goldens" / "385-profile-labels-without-id.json"
ID_OLD = "a" * 32
ID_NEW = "b" * 32


@pytest.fixture(autouse=True)
def _own_config_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No test here may read or write the user's real settings."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))


def _is_fresh_id(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{32}", value) is not None


def _entry(name: str) -> dict:
    (entry,) = [e for e in _on_disk()["profiles"] if e["name"] == name]
    return entry


# ---------------------------------------------------------------------------
# The settings file: Copy writes; Rename gives one to a profile with none (#408);
# Rename and Save keep one that is there; Save and loading never add
# ---------------------------------------------------------------------------


def test_a_name_used_again_after_a_rename_gets_an_identity_of_its_own(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(
        _settings(
            _standard(),
            _formell(name="Work", id=ID_OLD),
            _formell(name="Other", id=ID_NEW),
        )
    )
    _, editor = _opened(monkeypatch, index=1)
    assert editor.rename("Office") is True
    assert editor.request_profile(2)

    assert editor.copy("Work") is True

    new_work, office = _entry("Work"), _entry("Office")
    assert office["id"] == ID_OLD
    assert _is_fresh_id(new_work["id"])
    assert new_work["id"] not in (ID_OLD, ID_NEW)


def test_a_copy_of_a_profile_with_an_id_gets_a_fresh_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings(_standard(), _formell(id=ID_OLD)))
    _, editor = _opened(monkeypatch)

    assert editor.copy("Kopia") is True

    assert _entry("Formell")["id"] == ID_OLD
    assert _is_fresh_id(_entry("Kopia")["id"])
    assert _entry("Kopia")["id"] != ID_OLD


def test_a_copy_of_a_profile_with_no_id_gets_one_and_the_source_stays_without(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings(_standard(), _formell()))
    _, editor = _opened(monkeypatch)

    assert editor.copy("Kopia") is True

    assert "id" not in _entry("Formell")
    assert _is_fresh_id(_entry("Kopia")["id"])


@pytest.mark.parametrize(
    "settings",
    [{"sounds": False}, {"profiles": [_formell()], "active_profile": "Standard"}],
    ids=["no profiles key", "no Standard entry"],
)
def test_a_copy_of_a_standard_the_file_does_not_spell_out_gets_an_id_and_standard_none(
    monkeypatch: pytest.MonkeyPatch, settings: dict
) -> None:
    _put(settings)
    _, editor = _opened(monkeypatch)
    assert editor.profile.name == "Standard"

    assert editor.copy("Min") is True

    assert _is_fresh_id(_entry("Min")["id"])
    assert "id" not in _entry("Standard")


def test_a_copy_of_a_standard_the_file_spells_out_gets_an_id_and_standard_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings())
    _, editor = _opened(monkeypatch, index=0)

    assert editor.copy("Min") is True

    assert _is_fresh_id(_entry("Min")["id"])
    assert "id" not in _entry("Standard")


def test_two_copies_of_one_profile_get_two_different_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings(_standard(), _formell(id=ID_OLD)))
    _, editor = _opened(monkeypatch)
    assert editor.copy("Ett") is True
    assert editor.request_profile(1)
    assert editor.copy("Två") is True

    assert _entry("Ett")["id"] != _entry("Två")["id"]


def test_save_keeps_the_id_exactly_as_the_file_has_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    odd = "Not-Hex Id ÅÄÖ"  # a hand-written id is kept byte for byte, not tidied
    _put(_settings(_standard(), _formell(id=odd)))
    _, editor = _opened(monkeypatch)
    editor.set_dial("polish", "Hard")

    assert editor.save() is True

    assert _entry("Formell")["polish"] == 3
    assert _entry("Formell")["id"] == odd


def test_rename_keeps_the_id_exactly_as_the_file_has_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings(_standard(), _formell(id=ID_OLD)))
    _, editor = _opened(monkeypatch)

    assert editor.rename("Brev") is True

    assert _entry("Brev")["id"] == ID_OLD


def test_save_of_a_profile_with_no_id_writes_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings(_standard(), _formell()))
    _, editor = _opened(monkeypatch)
    editor.set_dial("polish", "Hard")

    assert editor.save() is True

    assert _entry("Formell")["polish"] == 3
    assert all("id" not in entry for entry in _on_disk()["profiles"])


def test_rename_of_a_profile_with_no_id_key_writes_a_fresh_one_and_standard_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings(_standard(), _formell()))
    _, editor = _opened(monkeypatch)

    assert editor.rename("Brev") is True

    assert _is_fresh_id(_entry("Brev")["id"])
    assert "id" not in _entry("Standard")


def test_rename_of_a_profile_whose_id_is_null_writes_a_fresh_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _put(_settings(_standard(), _formell(id=None)))
    _, editor = _opened(monkeypatch)

    assert editor.rename("Brev") is True

    assert _is_fresh_id(_entry("Brev")["id"])


def test_rename_to_the_name_the_profile_already_has_writes_no_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = _put(_settings(_standard(), _formell()))
    _, editor = _opened(monkeypatch)

    editor.rename("Formell")

    assert config_path().read_bytes() == before
    assert "id" not in _entry("Formell")


def test_the_file_change_for_a_rename_to_the_same_name_holds_no_id() -> None:
    """The editor may stop a same-name rename before the file change is made; the
    change itself must not write an id either."""
    from tersio.config import renamed_profile_entries

    read_as = json.dumps(_settings(_standard(), _formell()))

    entries = renamed_profile_entries(read_as, "Formell", 0, "Formell")

    assert entries == [_standard(), _formell()]


def test_loading_adds_no_id_to_the_file_or_to_standard() -> None:
    before = _put(_settings(_standard(), _formell()))

    config = Config.load()

    assert config_path().read_bytes() == before
    assert [p.id for p in config.profiles] == [None, None]
    assert default_profile().id is None


def test_an_id_in_the_file_reaches_the_profile() -> None:
    _put(_settings(_standard(), _formell(id=ID_OLD)))

    assert Config.load().get_active_profile().id == ID_OLD


@pytest.mark.parametrize("bad", [7, ["x"], {"a": 1}, True, 1.5], ids=repr)
def test_an_id_that_is_not_text_is_repaired_to_none_and_the_repair_is_named(
    bad: object,
) -> None:
    _put(_settings(_standard(), _formell(id=bad), _formell(name="Kort", id=ID_OLD)))

    config = Config.load()

    by_name = {p.name: p for p in config.profiles}
    assert by_name["Formell"].id is None
    assert by_name["Kort"].id == ID_OLD
    repairs = [r for r in config.repairs if r.setting == "id"]
    assert len(repairs) == 1
    assert repr(bad) == repairs[0].refused
    assert "Formell" in repairs[0].used
    assert _entry("Formell")["id"] == bad  # the file keeps what was written


# ---------------------------------------------------------------------------
# The record
# ---------------------------------------------------------------------------


def _recorded_profile(tmp_path: Path, profile: Profile) -> dict:
    path = tmp_path / "empirics.jsonl"
    emplog.write_entry(
        mode="cleaned",
        outcome="pasted_cleaned",
        raw_text="hej",
        cleaned_text="Hej.",
        profile=profile,
        whisper_model="m",
        path=path,
    )
    return json.loads(path.read_text(encoding="utf-8").splitlines()[0])["profile"]


def test_a_dictations_recorded_profile_holds_the_id_as_text(tmp_path: Path) -> None:
    recorded = _recorded_profile(tmp_path, Profile(name="Work", id=ID_OLD))

    assert recorded["id"] == ID_OLD


def test_a_dictations_recorded_profile_holds_null_for_a_profile_with_no_id(
    tmp_path: Path,
) -> None:
    recorded = _recorded_profile(tmp_path, Profile(name="Work"))

    assert "id" in recorded
    assert recorded["id"] is None


def test_the_id_in_the_file_is_what_the_record_gets(tmp_path: Path) -> None:
    _put(_settings(_standard(), _formell(id=ID_OLD)))

    recorded = _recorded_profile(tmp_path, Config.load().get_active_profile())

    assert recorded["id"] == ID_OLD


@pytest.mark.parametrize("stored", [ABSENT, None, 7, ["x"]], ids=repr)
def test_a_line_whose_id_is_absent_null_or_not_text_reads_as_no_id(
    tmp_path: Path, stored: object
) -> None:
    path = write(tmp_path / "r.jsonl", [line("2026-11-01", "Work", stored)])

    (dictation,) = mirror.read_record(path).dictations

    assert dictation.profile_id is None


def test_a_line_with_an_id_reads_it(tmp_path: Path) -> None:
    path = write(tmp_path / "r.jsonl", [line("2026-11-01", "Work", ID_OLD)])

    (dictation,) = mirror.read_record(path).dictations

    assert dictation.profile_id == ID_OLD


# ---------------------------------------------------------------------------
# The mirror
# ---------------------------------------------------------------------------


def _labelled(tmp_path: Path, lines: list[str]) -> dict[str, str]:
    """``stamp -> label`` for hand-built lines, read the way the page reads them."""
    record = mirror.read_record(write(tmp_path / "r.jsonl", lines))
    assert record.problems == []
    return mirror.profile_labels(record.dictations)


def _by_day_and_name(labels: dict[str, str]) -> list[str]:
    return list(labels.values())


OTHER_DIALS = {**DIALS, "polish": 3}


@pytest.mark.parametrize(
    "new_work_dials", [DIALS, OTHER_DIALS], ids=["same dials", "different dials"]
)
def test_a_name_used_again_after_a_rename_is_two_histories_and_the_renamed_one_stays_apart(
    tmp_path: Path, new_work_dials: dict
) -> None:
    labels = _labelled(
        tmp_path,
        [
            line("2026-11-01", "Work", ID_OLD, seq=1),
            line("2026-11-02", "Office", ID_OLD, seq=2),
            line("2026-11-06", "Work", ID_NEW, seq=3, dials=new_work_dials),
        ],
    )

    assert _by_day_and_name(labels) == [
        "Work — profile 1, from 2026-11-01",
        "Office",
        "Work — profile 2, from 2026-11-06",
    ]


@pytest.mark.parametrize(
    "old_id", [ID_OLD, None, ABSENT], ids=["old has an id", "old has null", "old has none"]
)
def test_a_name_used_again_after_a_delete_is_two_histories(
    tmp_path: Path, old_id: object
) -> None:
    labels = _labelled(
        tmp_path,
        [
            line("2026-11-01", "Work", old_id, seq=1),
            line("2026-11-06", "Work", ID_NEW, seq=2),
        ],
    )

    assert _by_day_and_name(labels) == [
        "Work — profile 1, from 2026-11-01",
        "Work — profile 2, from 2026-11-06",
    ]


def test_two_histories_that_begin_on_the_same_day_are_told_apart_by_number(
    tmp_path: Path,
) -> None:
    labels = _labelled(
        tmp_path,
        [
            line("2026-11-01", "Work", ID_OLD, seq=1),
            line("2026-11-01", "Work", ID_NEW, seq=2),
        ],
    )

    assert _by_day_and_name(labels) == [
        "Work — profile 1, from 2026-11-01",
        "Work — profile 2, from 2026-11-01",
    ]


def test_no_two_histories_share_a_label_when_they_interleave(tmp_path: Path) -> None:
    labels = _labelled(
        tmp_path,
        [
            line("2026-11-01", "Work", ID_OLD, seq=1),
            line("2026-11-02", "Work", ID_NEW, seq=2),
            line("2026-11-03", "Work", ID_OLD, seq=3),
            line("2026-11-04", "Work", ID_NEW, seq=4),
        ],
    )

    first, second, third, fourth = labels.values()
    assert first == third == "Work — profile 1, from 2026-11-01"
    assert second == fourth == "Work — profile 2, from 2026-11-02"


def test_profiles_are_numbered_in_the_order_their_first_dictations_were_made(
    tmp_path: Path,
) -> None:
    labels = _labelled(
        tmp_path,
        [
            line("2026-11-01", "Work", ID_OLD, seq=1),
            line("2026-11-02", "Work", ID_NEW, seq=2),
            line("2026-11-03", "Work", "c" * 32, seq=3),
        ],
    )

    assert [label.split(",")[0] for label in labels.values()] == [
        "Work — profile 1",
        "Work — profile 2",
        "Work — profile 3",
    ]


def test_the_new_works_one_change_of_polish_is_version_1_and_2_of_profile_2(
    tmp_path: Path,
) -> None:
    labels = _labelled(
        tmp_path,
        [
            line("2026-11-01", "Work", ID_OLD, seq=1),
            line("2026-11-06", "Work", ID_NEW, seq=2),
            line("2026-11-08", "Work", ID_NEW, seq=3),
            line("2026-11-10", "Work", ID_NEW, seq=4, dials=OTHER_DIALS),
        ],
    )

    assert _by_day_and_name(labels) == [
        "Work — profile 1, from 2026-11-01",
        "Work — profile 2, version 1, from 2026-11-06",
        "Work — profile 2, version 1, from 2026-11-06",
        "Work — profile 2, version 2, from 2026-11-10",
    ]


def test_a_history_that_changed_gets_its_version_number_only_in_its_own_count(
    tmp_path: Path,
) -> None:
    """Profile 1 changing twice does not number profile 2's versions."""
    labels = _labelled(
        tmp_path,
        [
            line("2026-11-01", "Work", ID_OLD, seq=1),
            line("2026-11-03", "Work", ID_OLD, seq=2, dials=OTHER_DIALS),
            line("2026-11-06", "Work", ID_NEW, seq=3),
            line("2026-11-10", "Work", ID_NEW, seq=4, dials=OTHER_DIALS),
        ],
    )

    assert _by_day_and_name(labels) == [
        "Work — profile 1, version 1, from 2026-11-01",
        "Work — profile 1, version 2, from 2026-11-03",
        "Work — profile 2, version 1, from 2026-11-06",
        "Work — profile 2, version 2, from 2026-11-10",
    ]


def test_dials_unknown_is_appended_to_a_numbered_label(tmp_path: Path) -> None:
    no_polish = {k: v for k, v in DIALS.items() if k != "polish"}
    labels = _labelled(
        tmp_path,
        [
            line("2026-11-01", "Work", ID_OLD, seq=1, dials=no_polish),
            line("2026-11-06", "Work", ID_NEW, seq=2),
        ],
    )

    assert _by_day_and_name(labels) == [
        "Work — profile 1, from 2026-11-01, dials unknown",
        "Work — profile 2, from 2026-11-06",
    ]


def test_an_id_never_joins_rows_across_names(tmp_path: Path) -> None:
    """The one id under two names is two histories, each labelled as its own name."""
    labels = _labelled(
        tmp_path,
        [
            line("2026-11-01", "Work", ID_OLD, seq=1),
            line("2026-11-02", "Office", ID_OLD, seq=2),
        ],
    )

    assert _by_day_and_name(labels) == ["Work", "Office"]


def test_a_name_with_one_history_is_labelled_as_before_whatever_its_id(
    tmp_path: Path,
) -> None:
    labels = _labelled(
        tmp_path,
        [
            line("2026-11-01", "Work", ID_OLD, seq=1),
            line("2026-11-02", "Work", ID_OLD, seq=2, dials=OTHER_DIALS),
        ],
    )

    assert _by_day_and_name(labels) == [
        "Work — version 1, from 2026-11-01",
        "Work — version 2, from 2026-11-02",
    ]


def test_a_profile_without_an_id_and_one_with_are_two_histories_under_one_name(
    tmp_path: Path,
) -> None:
    labels = _labelled(
        tmp_path,
        [
            line("2026-11-01", "Work", ABSENT, seq=1),
            line("2026-11-02", "Work", None, seq=2),
            line("2026-11-06", "Work", ID_NEW, seq=3),
        ],
    )

    assert _by_day_and_name(labels) == [
        "Work — profile 1, from 2026-11-01",
        "Work — profile 1, from 2026-11-01",
        "Work — profile 2, from 2026-11-06",
    ]


def test_lines_with_no_id_key_and_lines_with_null_are_one_history_labelled_as_today(
    tmp_path: Path,
) -> None:
    """Guard: saved from the code before #385, which knew only names."""
    labels = _labelled(tmp_path, without_id_lines())

    assert labels == json.loads(GOLDEN.read_text(encoding="utf-8"))


def test_the_page_counts_the_two_works_in_two_rows(tmp_path: Path) -> None:
    record = write(
        tmp_path / "empirics.jsonl",
        [
            line("2026-11-01", "Work", ID_OLD, seq=1),
            line("2026-11-02", "Office", ID_OLD, seq=2),
            line("2026-11-06", "Work", ID_NEW, seq=3),
        ],
    )

    page = mirror.build_page(record=record, page=tmp_path / "mirror.html")

    text = page.read_text(encoding="utf-8")
    assert "Work — profile 1, from 2026-11-01" in text
    assert "Work — profile 2, from 2026-11-06" in text
    assert "Office" in text


def test_a_name_freed_by_renaming_a_profile_with_no_id_and_taken_by_another_is_two_histories(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """#408: both profiles predate #385; the record's lines are what the daemon
    writes, with the ids the file holds at each dictation."""
    _put(_settings(_standard(), _formell(name="Work"), _formell(name="Home")))
    _, editor = _opened(monkeypatch, index=1)
    assert editor.rename("Office") is True
    office_id = _entry("Office").get("id", ABSENT)
    assert editor.request_profile(2)
    assert editor.rename("Work") is True
    new_work_id = _entry("Work").get("id", ABSENT)

    labels = _labelled(
        tmp_path,
        [
            line("2026-11-01", "Work", ABSENT, seq=1),
            line("2026-11-02", "Office", office_id, seq=2),
            line("2026-11-06", "Work", new_work_id, seq=3),
        ],
    )

    assert _by_day_and_name(labels) == [
        "Work — profile 1, from 2026-11-01",
        "Office",
        "Work — profile 2, from 2026-11-06",
    ]


def test_a_profile_with_no_id_renamed_away_and_back_is_two_profiles_the_accepted_cost(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """#408, Nicklas 2026-12-02: renaming away and back shows two rows."""
    _put(_settings(_standard(), _formell(name="Work")))
    _, editor = _opened(monkeypatch, index=1)
    assert editor.rename("Office") is True
    office_id = _entry("Office").get("id", ABSENT)
    assert editor.rename("Work") is True
    back_id = _entry("Work").get("id", ABSENT)
    assert back_id == office_id

    labels = _labelled(
        tmp_path,
        [
            line("2026-11-01", "Work", ABSENT, seq=1),
            line("2026-11-02", "Office", office_id, seq=2),
            line("2026-11-06", "Work", back_id, seq=3),
        ],
    )

    assert _by_day_and_name(labels) == [
        "Work — profile 1, from 2026-11-01",
        "Office",
        "Work — profile 2, from 2026-11-06",
    ]


def test_a_fresh_id_is_a_uuid4_in_hex(monkeypatch: pytest.MonkeyPatch) -> None:
    _put(_settings(_standard(), _formell()))
    _, editor = _opened(monkeypatch)
    assert editor.copy("Kopia") is True

    parsed = uuid.UUID(hex=_entry("Kopia")["id"])

    assert parsed.version == 4
    assert parsed.hex == _entry("Kopia")["id"]
