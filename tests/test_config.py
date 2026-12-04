"""The config file: what it does with a good one, and with a broken one.

Every test passes an explicit path, so nothing here ever reads or writes the
real ``~/.config/tersio/config.json``.
"""

from __future__ import annotations

import logging
import json
import os
from pathlib import Path

import pytest

from tersio.config import Config, Profile, config_path, default_profile
from tersio.transcribe import DEFAULT_DETECTING_MODEL, DEFAULT_SWEDISH_MODEL


def _write(path: Path, payload: object) -> Path:
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# Where it lives
# ---------------------------------------------------------------------------

def test_config_lives_beside_the_restore_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    assert config_path() == Path.home() / ".config" / "tersio" / "config.json"


def test_xdg_config_home_is_honoured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", "/somewhere/else")
    assert config_path() == Path("/somewhere/else/tersio/config.json")


def test_a_relative_xdg_config_home_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    """The XDG specification says a relative value is invalid.  Honouring one
    would put the config wherever the program happened to be started from."""
    monkeypatch.setenv("XDG_CONFIG_HOME", "relative/path")
    assert config_path() == Path.home() / ".config" / "tersio" / "config.json"


# ---------------------------------------------------------------------------
# Defaults, round-tripping, and the profile
# ---------------------------------------------------------------------------

def test_first_run_writes_a_file_of_defaults(tmp_path: Path) -> None:
    path = tmp_path / "sub" / "config.json"
    cfg = Config.load(path)

    assert path.exists()
    assert cfg.whisper_model_detecting == DEFAULT_DETECTING_MODEL
    assert cfg.whisper_model_swedish == DEFAULT_SWEDISH_MODEL
    assert cfg.profiles[0] == default_profile()
    assert cfg.active_profile == "Standard"


def test_the_config_directory_is_not_world_readable(tmp_path: Path) -> None:
    """It sits beside the portal restore token, which is a credential."""
    directory = tmp_path / "tersio"
    Config().save(directory / "config.json")
    assert oct(os.stat(directory).st_mode & 0o777) == "0o700"


def test_a_saved_config_reloads_unchanged(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    written = Config(
        cleanup_model="another-model",
        cleanup_timeout=9.0,
        profiles=[default_profile(), Profile(name="Fri skribent", freedom=3)],
        active_profile="Fri skribent",
    )
    written.save(path)

    assert Config.load(path) == written


def test_unknown_keys_are_ignored(tmp_path: Path) -> None:
    """A field removed in a later version must not stop the app starting."""
    path = _write(tmp_path / "config.json", {"cleanup_model": "m", "hotkey_primary": "ctrl_l"})
    assert Config.load(path).cleanup_model == "m"


def test_a_malformed_profile_is_skipped_not_fatal(tmp_path: Path) -> None:
    path = _write(tmp_path / "config.json", {
        "profiles": [{"name": "Standard"}, {"polish": 2}, "not a profile"],
        "active_profile": "Standard",
    })
    cfg = Config.load(path)
    assert [p.name for p in cfg.profiles] == ["Standard"]


def test_an_active_profile_naming_nothing_falls_back_to_standard(tmp_path: Path) -> None:
    path = _write(tmp_path / "config.json", {
        "profiles": [{"name": "Chatt", "emoji": 2}],
        "active_profile": "Borta",
    })
    cfg = Config.load(path)
    assert cfg.active_profile == "Standard"
    assert cfg.get_active_profile() == default_profile()


def test_get_active_profile_returns_standard_when_the_list_is_empty() -> None:
    """Never raises — a dictation degrades to the Standard profile rather than
    dying between the microphone and the delivery."""
    assert Config(profiles=[], active_profile="Chatt").get_active_profile() == default_profile()


# ---------------------------------------------------------------------------
# Unusable values
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("field", "bad_value"),
    [
        ("cleanup_timeout", "15"),      # a string: reaches the SDK as a string
        ("cleanup_timeout", 0),         # aborts every cleanup before it starts
        ("cleanup_timeout", -1.0),
        ("cleanup_timeout", None),
        ("cleanup_timeout", True),      # a bool is an int in Python; a typo here
        ("sample_rate", 0),             # ZeroDivisionError in duration arithmetic
        ("sample_rate", 16000.5),       # PortAudio wants a whole number
        ("sample_rate", "16000"),
        ("sample_rate", [16000]),
    ],
)
def test_an_unusable_number_falls_back_to_its_default(
    tmp_path: Path, field: str, bad_value: object
) -> None:
    path = _write(tmp_path / "config.json", {field: bad_value})
    cfg = Config.load(path)
    assert getattr(cfg, field) == getattr(Config(), field)


@pytest.mark.parametrize("value", [float("inf"), float("nan")])
def test_infinity_and_nan_are_refused(tmp_path: Path, value: float) -> None:
    """Python's ``json`` parses both, and both are the right type — an infinite
    timeout is a cleanup that never gives up, which is the exact hang the short
    timeout exists to prevent."""
    path = (tmp_path / "config.json")
    path.write_text(json.dumps({"cleanup_timeout": value}), encoding="utf-8")
    assert Config.load(path).cleanup_timeout == Config().cleanup_timeout


def test_a_whole_number_is_accepted_for_a_float_field(tmp_path: Path) -> None:
    """JSON has no way to spell 15.0 as anything but 15.0, so ``15`` in a
    hand-written file means fifteen seconds."""
    path = _write(tmp_path / "config.json", {"cleanup_timeout": 20})
    cfg = Config.load(path)
    assert cfg.cleanup_timeout == 20.0
    assert isinstance(cfg.cleanup_timeout, float)


def test_a_bad_value_is_not_written_back_over_the_users_line(tmp_path: Path) -> None:
    """The repair is in memory only.  The bad line stays where the user can see
    and fix it, and the warning repeats on every start until they do."""
    path = _write(tmp_path / "config.json", {"sample_rate": "16000"})
    Config.load(path)
    assert json.loads(path.read_text(encoding="utf-8"))["sample_rate"] == "16000"


# ---------------------------------------------------------------------------
# An unusable file
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("contents", ["{not json", "null", "[]", '"a string"', "3"])
def test_an_unusable_file_is_set_aside_rather_than_overwritten(
    tmp_path: Path, contents: str
) -> None:
    """Valid JSON that is not an object parses fine and is exactly as unusable
    as JSON that does not parse — a half-finished sync leaves either.

    Turns red when ``Config.load`` answers a bare ``Config()`` instead of
    ``Config._defaults_after(...)`` for an unusable file: the expected values
    below come from the shipped Standard profile and from the file's name, not
    from the loaded result's own fields.
    """
    path = tmp_path / "config.json"
    path.write_text(contents, encoding="utf-8")

    cfg = Config.load(path)

    assert (tmp_path / "config.json.corrupt").read_text(encoding="utf-8") == contents
    assert cfg.profiles == [default_profile()]
    assert cfg.active_profile == "Standard"
    assert [r.setting for r in cfg.repairs] == ["config.json"]
    assert "config.json.corrupt" in cfg.repairs[0].used
    assert json.loads(path.read_text(encoding="utf-8"))["cleanup_provider"] == "anthropic"


def test_a_second_corruption_replaces_the_first(tmp_path: Path) -> None:
    """Latest wins, and there is never a pile."""
    path = tmp_path / "config.json"
    for contents in ("first broken", "second broken"):
        path.write_text(contents, encoding="utf-8")
        Config.load(path)
    assert (tmp_path / "config.json.corrupt").read_text(encoding="utf-8") == "second broken"


def test_an_unreadable_file_never_stops_the_app_starting(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text("{}", encoding="utf-8")
    path.chmod(0o000)
    try:
        cfg = Config.load(path)
    finally:
        path.chmod(0o600)
    assert cfg == Config._defaults()


@pytest.mark.parametrize(
    "break_it",
    [
        pytest.param("unreadable", id="the file cannot be read"),
        pytest.param("unmovable", id="a corrupt file cannot be set aside"),
    ],
)
def test_every_fallback_still_carries_the_standard_profile(
    tmp_path: Path, break_it: str
) -> None:
    """Both give-up paths returned a bare ``Config()`` until the Phase 4 review:
    ``profiles`` empty while ``active_profile`` still said "Standard". A run
    with ``--profile Standard`` then answered "available: none" while the same
    run without the flag used Standard quite happily."""
    path = tmp_path / "config.json"
    if break_it == "unreadable":
        path.write_text("{}", encoding="utf-8")
        path.chmod(0o000)
        try:
            cfg = Config.load(path)
        finally:
            path.chmod(0o600)
    else:
        # A directory in the way of the .corrupt name makes os.replace fail.
        path.write_text("{not json", encoding="utf-8")
        (tmp_path / "config.json.corrupt").mkdir()
        cfg = Config.load(path)

    assert [p.name for p in cfg.profiles] == ["Standard"]
    assert cfg.active_profile == "Standard"
    assert any(p.name == cfg.active_profile for p in cfg.profiles)


# ---------------------------------------------------------------------------
# The two hotkey fields, which Phase 5 added
# ---------------------------------------------------------------------------

def test_the_two_hotkeys_default_to_what_the_hotkey_module_asks_for() -> None:
    """Imported rather than repeated, so the two cannot name different keys.

    The same arrangement as the two Whisper fields, which import their defaults
    from ``tersio/transcribe.py`` for the same reason.
    """
    from tersio.shortcuts import DEFAULT_TRIGGER, DEFAULT_TRIGGER_RAW

    cfg = Config._defaults()
    assert cfg.hotkey_cleaned == DEFAULT_TRIGGER
    assert cfg.hotkey_raw == DEFAULT_TRIGGER_RAW


def test_the_two_hotkeys_are_different_keys() -> None:
    """One key cannot mean both modes; a config that says so is a broken one."""
    cfg = Config._defaults()
    assert cfg.hotkey_cleaned != cfg.hotkey_raw


def test_a_hotkey_from_the_file_is_read_back(tmp_path) -> None:  # noqa: ANN001
    path = tmp_path / "config.json"
    path.write_text(
        '{"hotkey_cleaned": "META+D", "hotkey_raw": "META+SHIFT+D"}', encoding="utf-8"
    )
    cfg = Config.load(path)
    assert cfg.hotkey_cleaned == "META+D"
    assert cfg.hotkey_raw == "META+SHIFT+D"


def test_a_saved_config_round_trips_its_hotkeys(tmp_path) -> None:  # noqa: ANN001
    path = tmp_path / "config.json"
    cfg = Config._defaults()
    cfg.hotkey_raw = "META+SHIFT+D"
    cfg.save(path)
    assert Config.load(path).hotkey_raw == "META+SHIFT+D"


def test_two_hotkeys_asking_for_the_same_key_is_refused(tmp_path, caplog) -> None:  # noqa: ANN001
    """Found by the Phase 5 review, and it fails silently without this.

    The desktop grants a key another shortcut already holds and reports it as
    granted while attaching nothing, so a config with two identical triggers
    gives one working hotkey, one dead one and no error anywhere.
    """
    # META+D is a key Tersio never claims, deliberately. The example used to be
    # CTRL+SPACE, which stopped separating the two when the hotkeys swapped on
    # 2026-08-24 (GitHub issue #5) and CTRL+SPACE became `hotkey_raw`'s own
    # default -- a field's only fallback is its default, so a config colliding
    # ON that default cannot be repaired at all. That case is real and is tested
    # by `test_a_collision_that_the_default_would_not_solve_is_still_reported`;
    # this test is about the repair, so its example stays clear of the defaults.
    path = tmp_path / "config.json"
    path.write_text(
        '{"hotkey_cleaned": "META+D", "hotkey_raw": "META+D"}', encoding="utf-8"
    )
    with caplog.at_level("WARNING"):
        cfg = Config.load(path)
    assert cfg.hotkey_cleaned == "META+D"
    assert cfg.hotkey_raw != cfg.hotkey_cleaned
    # "modes" became "things" when the third hotkey landed: the mark key is
    # not a mode, so the old wording would have been wrong for two of the
    # three pairs this check now covers (GitHub issue #35).
    assert "cannot mean two things" in caplog.text


def test_the_same_key_written_two_ways_is_still_the_same_key(tmp_path) -> None:  # noqa: ANN001
    """A collision only the reader can see would be worse than no check."""
    path = tmp_path / "config.json"
    path.write_text(
        '{"hotkey_cleaned": "META+D", "hotkey_raw": " meta+d "}', encoding="utf-8"
    )
    cfg = Config.load(path)
    # Compared the way the check itself compares them, so an unrepaired
    # " meta+d " cannot pass this by differing from "META+D" only in the
    # whitespace and the case the check is meant to see through.
    assert cfg.hotkey_raw.strip().casefold() != cfg.hotkey_cleaned.strip().casefold()


def test_two_different_hotkeys_are_left_alone(tmp_path) -> None:  # noqa: ANN001
    """The check must not be a check that always fires."""
    path = tmp_path / "config.json"
    path.write_text(
        '{"hotkey_cleaned": "META+D", "hotkey_raw": "META+SHIFT+D"}', encoding="utf-8"
    )
    cfg = Config.load(path)
    assert (cfg.hotkey_cleaned, cfg.hotkey_raw) == ("META+D", "META+SHIFT+D")


# ---------------------------------------------------------------------------
# The two Whisper models, and the settings they replaced — GitHub issue #23
# ---------------------------------------------------------------------------

def test_both_whisper_models_are_read_back_from_the_file(tmp_path) -> None:  # noqa: ANN001
    path = tmp_path / "config.json"
    path.write_text(
        '{"whisper_model_detecting": "a/model", "whisper_model_swedish": "b/model"}',
        encoding="utf-8",
    )
    cfg = Config.load(path)
    assert cfg.whisper_model_detecting == "a/model"
    assert cfg.whisper_model_swedish == "b/model"


def test_the_two_models_are_different_by_default() -> None:
    """One model doing both jobs is the arrangement the measurement rejected.

    The detecting field must hold a model that can detect a language, and the
    Swedish fine-tune cannot — it answers ``sv`` at a confidence of 1.00 for
    everything.  Naming the same model twice would be that mistake written down.
    """
    cfg = Config._defaults()
    assert cfg.whisper_model_detecting != cfg.whisper_model_swedish


def test_a_config_holding_the_retired_whisper_keys_says_they_stopped_working(
    tmp_path,  # noqa: ANN001
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The dangerous silence this warning exists to break.

    A config written before 2026-08-23 names ``kb-whisper-small`` as
    ``whisper_model``.  That key is ignored now, which is right — but a user
    reading their own file would see a Swedish fine-tune named as *the* model
    and have no way to know it had stopped being one.  Worse, if the key had
    been kept, that model would have become the one asked to detect the
    language, and English dictation would have failed silently for ever.
    """
    path = tmp_path / "config.json"
    path.write_text(
        '{"whisper_model": "KBLab/kb-whisper-small", "whisper_language": "sv"}',
        encoding="utf-8",
    )
    with caplog.at_level(logging.WARNING):
        cfg = Config.load(path)

    assert "whisper_model" in caplog.text
    assert "whisper_language" in caplog.text
    # And the file's values are genuinely not in force.
    assert cfg.whisper_model_detecting == DEFAULT_DETECTING_MODEL
    assert cfg.whisper_model_swedish == DEFAULT_SWEDISH_MODEL


def test_the_upgrade_advice_never_points_at_the_field_that_would_break_it(
    tmp_path,  # noqa: ANN001
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Found by a review on 2026-08-23, in this table's first wording.

    Every ``whisper_model`` written before that date holds a Swedish fine-tune.
    Offering both new fields as though either would do points the reader at
    ``whisper_model_detecting`` — the one setting that fails in silence, because
    a Swedish fine-tune cannot detect a language and English dictation simply
    stops working. The advice must name the Swedish field and warn off the other.
    """
    path = tmp_path / "config.json"
    path.write_text('{"whisper_model": "KBLab/kb-whisper-small"}', encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        Config.load(path)

    advice = caplog.text
    assert "whisper_model_swedish" in advice
    # Named only to be warned off, never as somewhere the old value could go.
    assert "do NOT put it in 'whisper_model_detecting'" in advice


def test_a_config_without_the_retired_keys_says_nothing_about_them(
    tmp_path,  # noqa: ANN001
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A warning on every start is a warning nobody reads."""
    path = tmp_path / "config.json"
    path.write_text('{"whisper_model_swedish": "b/model"}', encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        Config.load(path)
    assert "no longer reads" not in caplog.text


# ---------------------------------------------------------------------------
# The third hotkey, which marks a dictation wrong (GitHub issue #35)
# ---------------------------------------------------------------------------

def test_the_mark_hotkey_defaults_to_what_the_hotkey_module_asks_for() -> None:
    from tersio.shortcuts import DEFAULT_TRIGGER_MARK

    assert Config._defaults().hotkey_mark_wrong == DEFAULT_TRIGGER_MARK


def test_all_three_hotkeys_are_different_keys() -> None:
    cfg = Config._defaults()
    keys = {cfg.hotkey_cleaned, cfg.hotkey_raw, cfg.hotkey_mark_wrong}
    assert len(keys) == 3


def test_the_mark_hotkey_round_trips(tmp_path) -> None:  # noqa: ANN001
    path = tmp_path / "config.json"
    cfg = Config._defaults()
    cfg.hotkey_mark_wrong = "META+ALT+D"
    cfg.save(path)
    assert Config.load(path).hotkey_mark_wrong == "META+ALT+D"


def test_the_mark_hotkey_colliding_with_the_cleaned_one_is_refused(
    tmp_path, caplog,  # noqa: ANN001
) -> None:
    """One key cannot mean two things, and the desktop would not say so."""
    path = tmp_path / "config.json"
    path.write_text(
        '{"hotkey_cleaned": "CTRL+SPACE", "hotkey_mark_wrong": "ctrl+space"}',
        encoding="utf-8",
    )
    with caplog.at_level("WARNING"):
        cfg = Config.load(path)

    assert cfg.hotkey_cleaned == "CTRL+SPACE", "the older key is the one kept"
    assert cfg.hotkey_mark_wrong != cfg.hotkey_cleaned
    assert "hotkey_mark_wrong" in caplog.text


def test_the_mark_hotkey_colliding_with_the_raw_one_is_refused(
    tmp_path, caplog,  # noqa: ANN001
) -> None:
    # META+SHIFT+D rather than a real Tersio key: the example was LOGO+SPACE
    # until the hotkeys swapped on 2026-08-24 (GitHub issue #5), and LOGO+SPACE
    # is now `hotkey_cleaned`'s default -- so the pair under test would have
    # been repaired by an earlier collision before this one was ever reached.
    path = tmp_path / "config.json"
    path.write_text(
        '{"hotkey_raw": "META+SHIFT+D", "hotkey_mark_wrong": "META+SHIFT+D"}',
        encoding="utf-8",
    )
    with caplog.at_level("WARNING"):
        cfg = Config.load(path)

    assert cfg.hotkey_raw == "META+SHIFT+D"
    assert cfg.hotkey_mark_wrong != cfg.hotkey_raw


def test_a_collision_that_the_default_would_not_solve_is_still_reported(
    tmp_path, caplog,  # noqa: ANN001
) -> None:
    """Two fields both set to the mark key's own default.

    Falling back to the default cannot separate them, so the warning has to
    stand rather than the code pretending it repaired something.
    """
    path = tmp_path / "config.json"
    path.write_text(
        '{"hotkey_cleaned": "CTRL+ALT+B", "hotkey_mark_wrong": "CTRL+ALT+B"}',
        encoding="utf-8",
    )
    with caplog.at_level("WARNING"):
        Config.load(path)

    assert "CTRL+ALT+B" in caplog.text


def test_a_config_written_before_the_swap_that_names_the_old_cleaned_key(
    tmp_path, caplog,  # noqa: ANN001
) -> None:
    """The case the hotkey swap created, and the decision not to repair it.

    The two dictation keys traded places on 2026-08-24 (GitHub issue #5).  A
    ``config.json`` written before that day which spells out ``CTRL+SPACE`` for
    ``hotkey_cleaned``, and says nothing about ``hotkey_raw``, now collides with
    ``hotkey_raw``'s new default — which *is* ``CTRL+SPACE``.  The repair cannot
    separate them, because a field's only fallback is its own default.

    Tersio does not guess its way out of that.  It says exactly what is wrong,
    names both hotkeys, names the swap as the likely cause, and leaves the file
    to the person who wrote it — the reasoning is in
    ``Config._separate_the_hotkeys``.  Nicklas's own config names no hotkey at
    all (verified 2026-08-24), so nothing on this machine is in this state.

    What must never happen is the quiet version: the desktop grants one shortcut
    the key, attaches nothing to the other, and reports success for both.
    """
    path = tmp_path / "config.json"
    path.write_text('{"hotkey_cleaned": "CTRL+SPACE"}', encoding="utf-8")

    with caplog.at_level("WARNING"):
        cfg = Config.load(path)

    # The stated choice is honoured; it is the other field that has nowhere to go.
    assert cfg.hotkey_cleaned == "CTRL+SPACE"
    assert cfg.hotkey_raw == "CTRL+SPACE", "the collision is left, not papered over"

    assert "hotkey_raw" in caplog.text
    assert "hotkey_cleaned" in caplog.text
    assert "BOTH of those hotkeys are now at risk" in caplog.text
    assert "2026-08-24" in caplog.text, "the swap is named as the likely cause"
    assert any(
        record.levelname == "ERROR" for record in caplog.records
    ), "a hotkey that will not work is an error, not a warning"


def test_a_repair_may_take_a_key_a_later_field_asked_for(
    tmp_path, caplog,  # noqa: ANN001
) -> None:
    """Raised by review 2026-08-23, and the end state is the right one.

    ``hotkey_raw`` collides with ``hotkey_cleaned``, so it falls back to its
    default ``CTRL+SPACE`` — which is the key the user deliberately chose for
    the mark key.  The mark key is then pushed to *its* default.

    An explicit choice does lose to an automatic repair, and there is no better
    answer available: the only fallback a field has is its own default, and
    leaving ``hotkey_raw`` colliding would mean one hotkey dying silently at the
    desktop, which is the exact failure this whole check exists to prevent.  So
    all three end up working, and the two warnings read in order are the chain.
    """
    path = tmp_path / "config.json"
    path.write_text(
        '{"hotkey_cleaned": "META+D", "hotkey_raw": "META+D",'
        ' "hotkey_mark_wrong": "CTRL+SPACE"}',
        encoding="utf-8",
    )
    with caplog.at_level("WARNING"):
        cfg = Config.load(path)

    keys = [cfg.hotkey_cleaned, cfg.hotkey_raw, cfg.hotkey_mark_wrong]
    assert keys == ["META+D", "CTRL+SPACE", "CTRL+ALT+B"]
    assert len(set(keys)) == 3, "no two hotkeys may end up on one key"
    assert caplog.text.count("cannot mean two things") == 2, "both steps are said"


# ---------------------------------------------------------------------------
# Where a finished dictation goes — GitHub issue #41
# ---------------------------------------------------------------------------

def test_pasting_is_off_by_default() -> None:
    """The whole of the ticket, in one field.

    A finished dictation appears in a box the user copies from, and nothing
    Tersio produces lands in a window on its own unless somebody asks for it.
    """
    assert Config().paste_into_focused_window is False
    assert Config._defaults().paste_into_focused_window is False


def test_a_config_file_that_says_nothing_about_pasting_leaves_it_off(
    tmp_path: Path,
) -> None:
    """Every config file written before this ticket is one of these.

    Silence means off rather than "carry on as before": pasting is now
    something a user asks for rather than something they inherit.
    """
    path = _write(tmp_path / "config.json", {"sample_rate": 16000})

    assert Config.load(path).paste_into_focused_window is False


def test_pasting_can_be_turned_back_on(tmp_path: Path) -> None:
    """The switch itself, read back off a file."""
    path = _write(tmp_path / "config.json", {"paste_into_focused_window": True})

    assert Config.load(path).paste_into_focused_window is True


def test_the_setting_round_trips_through_a_save(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    cfg = Config._defaults()
    cfg.paste_into_focused_window = True
    cfg.save(path)

    assert Config.load(path).paste_into_focused_window is True


@pytest.mark.parametrize("value", ["off", "true", 1, 0, [], None])
def test_a_yes_no_setting_that_is_not_true_or_false_falls_back(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, value: object
) -> None:
    """Python calls ``"off"`` true, which is the opposite of what was written.

    Two of the values here are truthy and would turn pasting **on** for a user
    trying to leave it alone — text into whatever window has focus, which is
    the accident this ticket removes.  So a value that is not a real boolean is
    refused rather than interpreted, and the default is used with a WARNING
    naming the field and the value.
    """
    path = _write(tmp_path / "config.json", {"paste_into_focused_window": value})

    with caplog.at_level(logging.WARNING):
        cfg = Config.load(path)

    assert cfg.paste_into_focused_window is False
    assert "paste_into_focused_window" in caplog.text


def test_a_bad_yes_no_value_is_not_written_back_over_the_users_line(
    tmp_path: Path,
) -> None:
    """The bad line stays where the user can see and fix it."""
    path = _write(tmp_path / "config.json", {"paste_into_focused_window": "off"})

    Config.load(path)

    assert json.loads(path.read_text(encoding="utf-8")) == {
        "paste_into_focused_window": "off"
    }


# ---------------------------------------------------------------------------
# Which languages may reach the user — GitHub issue #101
# ---------------------------------------------------------------------------

def test_no_languages_are_configured_by_default() -> None:
    """Empty means every language, which is exactly what Tersio did before the
    setting existed."""
    assert Config().allowed_languages == []


def test_a_config_file_written_before_this_key_existed_changes_nothing(
    tmp_path: Path,
) -> None:
    """The whole promise of the default: an existing file means the same thing
    after this change as before it."""
    path = _write(tmp_path / "config.json", {"cleanup_model": "m"})

    assert Config.load(path).allowed_languages == []


def test_a_configured_list_is_honoured(tmp_path: Path) -> None:
    path = _write(tmp_path / "config.json", {"allowed_languages": ["sv", "en"]})

    assert Config.load(path).allowed_languages == ["sv", "en"]


def test_somebody_elses_two_languages_work_the_same_way(tmp_path: Path) -> None:
    """Nicklas's are Swedish and English; the setting is not about his."""
    path = _write(tmp_path / "config.json", {"allowed_languages": ["fr", "it"]})

    assert Config.load(path).allowed_languages == ["fr", "it"]


def test_a_bare_string_is_not_a_list_of_languages(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """``"sv"`` is valid JSON and iterates — into ``"s"`` and ``"v"``, neither of
    which is a language.  The setting would look configured and would allow
    nothing the user asked for."""
    path = _write(tmp_path / "config.json", {"allowed_languages": "sv"})

    with caplog.at_level(logging.WARNING):
        cfg = Config.load(path)

    assert cfg.allowed_languages == []
    assert "allowed_languages" in caplog.text
    assert "not a list" in caplog.text
    # The repair is not the news. An empty list means *every* language is
    # allowed, which is the opposite of what somebody writing this field was
    # asking for, and a warning that names only the repair reads as a tidy-up.
    # Found by the standards review of `a0d3ac2..HEAD`.
    assert "every value is allowed" in caplog.text


def test_entries_that_are_not_text_are_dropped_and_the_rest_kept(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A list with one typo in it still says which languages the user meant, and
    throwing all of them away would quietly allow *every* language — the
    opposite of what was asked for."""
    path = _write(
        tmp_path / "config.json", {"allowed_languages": ["sv", None, 7, "en", ""]}
    )

    with caplog.at_level(logging.WARNING):
        cfg = Config.load(path)

    assert cfg.allowed_languages == ["sv", "en"]
    assert "allowed_languages" in caplog.text


def test_surrounding_whitespace_is_stripped(tmp_path: Path) -> None:
    path = _write(tmp_path / "config.json", {"allowed_languages": [" sv ", "en "]})

    assert Config.load(path).allowed_languages == ["sv", "en"]


def test_the_file_is_never_rewritten_because_of_a_bad_language_list(
    tmp_path: Path,
) -> None:
    """In memory only, like every other repair here: the bad line stays where
    the user can see it and the WARNING repeats until they fix it."""
    path = _write(tmp_path / "config.json", {"allowed_languages": "sv"})

    Config.load(path)

    assert json.loads(path.read_text(encoding="utf-8"))["allowed_languages"] == "sv"


# ---------------------------------------------------------------------------
# The start and stop sounds (GitHub issue #31)
# ---------------------------------------------------------------------------

def test_sounds_are_on_unless_the_file_says_otherwise(tmp_path: Path) -> None:
    """A file written before the key existed plays the sounds: on is the
    default, and ``false`` is how a user who finds them tiresome turns them off."""
    assert Config().sounds is True
    assert Config._defaults().sounds is True  # noqa: SLF001
    assert Config.load(_write(tmp_path / "config.json", {})).sounds is True
    assert Config.load(_write(tmp_path / "config.json", {"sounds": False})).sounds is False


def test_the_sounds_setting_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    cfg = Config._defaults()  # noqa: SLF001
    cfg.sounds = False
    cfg.save(path)

    assert Config.load(path).sounds is False


@pytest.mark.parametrize("value", ["off", "false", 0, 1, [], None])
def test_a_sounds_value_that_is_not_true_or_false_falls_back_to_on(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, value: object
) -> None:
    """Checked the way ``paste_into_focused_window`` is: ``"false"`` in quotes
    is true to Python, so it is refused rather than read as off."""
    path = _write(tmp_path / "config.json", {"sounds": value})

    with caplog.at_level(logging.WARNING):
        cfg = Config.load(path)

    assert cfg.sounds is True
    assert "sounds" in caplog.text
