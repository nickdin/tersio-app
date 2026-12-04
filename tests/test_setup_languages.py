"""``./run.sh setup`` asks which languages you speak (GitHub issue #257).

The answer is checked by the router's own check
(:func:`tersio.route.check_languages`), so these tests drive setup the way
``tests/test_setup_cli.py`` does -- a fake person, an empty secret store, a
configuration file in a temporary directory -- and the router with no model.
Nothing here loads Whisper: where the list of known languages matters, the test
replaces ``route.known_languages``.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tersio import route, setup_cli
from tersio.route import RoutedTranscriber, SettingRefused, check_languages
from tersio.setup_cli import EXIT_BAD_ANSWER, EXIT_OK
from tests.test_setup_cli import (  # noqa: F401  (fixtures, used by name)
    ADDRESS,
    FAKE_KEY,
    OWN_MODEL,
    _saved,
    _type,
    settings,
    store,
)

KNOWN = frozenset({"sv", "en", "de", "fi"})


@pytest.fixture(autouse=True)
def whisper_knows_four(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(route, "known_languages", lambda: KNOWN)


def _seed(path: Path, **fields: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(fields, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# What is written
# ---------------------------------------------------------------------------


def test_the_answer_is_written_to_allowed_languages(monkeypatch, store, settings) -> None:
    _type(monkeypatch, lines=["1", "sv en"], secrets=[FAKE_KEY])

    assert setup_cli.main([]) == EXIT_OK

    assert _saved(settings)["allowed_languages"] == ["sv", "en"]


@pytest.mark.parametrize("answer", ["sv en", "sv, en", "sv,en", "  SV ,  en  ", "sv en sv"])
def test_spaces_and_commas_mean_the_same_list(monkeypatch, store, settings, answer) -> None:
    _type(monkeypatch, lines=["1", answer], secrets=[FAKE_KEY])

    assert setup_cli.main([]) == EXIT_OK

    assert _saved(settings)["allowed_languages"] == ["sv", "en"]


def test_no_other_key_is_touched_and_the_own_server_road_asks_it_last(
    monkeypatch, store, settings
) -> None:
    _seed(settings, microphone_gain=7, something_unknown="kept", allowed_languages=["de"])
    terminal = _type(
        monkeypatch, lines=["3", ADDRESS, OWN_MODEL, "sv"], secrets=["a-password"]
    )

    assert setup_cli.main([]) == EXIT_OK

    saved = _saved(settings)
    assert saved["allowed_languages"] == ["sv"]
    assert saved["microphone_gain"] == 7
    assert saved["something_unknown"] == "kept"
    assert saved["cleanup_address"] == ADDRESS
    assert terminal.prompts[-1].startswith(setup_cli.LANGUAGES_QUESTION)


# ---------------------------------------------------------------------------
# The empty answer keeps what is there
# ---------------------------------------------------------------------------


def test_an_empty_answer_on_a_first_run_leaves_the_language_list_empty(
    monkeypatch, store, settings
) -> None:
    _type(monkeypatch, lines=["1", ""], secrets=[FAKE_KEY])

    assert setup_cli.main([]) == EXIT_OK

    # The default file has `allowed_languages: []`: every language, as today.
    assert _saved(settings)["allowed_languages"] == []


@pytest.mark.parametrize("answer", ["", "   ", ",", " , ,"])
def test_an_empty_answer_keeps_a_saved_list(monkeypatch, store, settings, answer) -> None:
    _seed(settings, allowed_languages=["fi", "sv"])
    _type(monkeypatch, lines=["1", answer], secrets=[FAKE_KEY])

    assert setup_cli.main([]) == EXIT_OK

    assert _saved(settings)["allowed_languages"] == ["fi", "sv"]


def test_the_question_shows_the_saved_value_and_names_the_hand_edit(
    monkeypatch, store, settings
) -> None:
    _seed(settings, allowed_languages=["fi", "sv"])
    terminal = _type(monkeypatch, lines=["1", ""], secrets=[FAKE_KEY])

    setup_cli.main([])

    asked = terminal.prompts[-1]
    assert "Now: fi, sv." in asked
    assert "sv en" in asked
    assert '"allowed_languages": []' in asked
    assert "config.json" in asked


def test_the_question_says_every_language_when_nothing_is_saved(
    monkeypatch, store, settings
) -> None:
    terminal = _type(monkeypatch, lines=["1", ""], secrets=[FAKE_KEY])

    setup_cli.main([])

    assert "Now: every language." in terminal.prompts[-1]


def test_setup_has_no_word_that_clears_the_list(monkeypatch, store, settings) -> None:
    """``all`` is not a code Whisper knows, so it is refused, not read as "clear"."""
    _seed(settings, allowed_languages=["sv"])
    _type(monkeypatch, lines=["1", "all"], secrets=[FAKE_KEY])

    assert setup_cli.main([]) == EXIT_BAD_ANSWER

    assert _saved(settings)["allowed_languages"] == ["sv"]


# ---------------------------------------------------------------------------
# A code Whisper does not know
# ---------------------------------------------------------------------------


def test_an_unknown_code_is_refused_by_name_and_nothing_is_written_or_stored(
    monkeypatch, store, settings, capsys
) -> None:
    _seed(settings, allowed_languages=["sv"], cleanup_provider="openrouter")
    before = settings.read_bytes()
    _type(monkeypatch, lines=["1", "sv xx zz"], secrets=[FAKE_KEY])

    assert setup_cli.main([]) == EXIT_BAD_ANSWER

    err = capsys.readouterr().err
    assert "'xx'" in err and "'zz'" in err
    assert "'sv'" not in err
    assert store.writes == []  # checked before the secret is stored
    assert settings.read_bytes() == before


def test_it_does_not_ask_again(monkeypatch, store, settings) -> None:
    terminal = _type(monkeypatch, lines=["1", "xx", "sv"], secrets=[FAKE_KEY])

    assert setup_cli.main([]) == EXIT_BAD_ANSWER

    assert sum(p.startswith(setup_cli.LANGUAGES_QUESTION) for p in terminal.prompts) == 1


def test_the_own_server_road_refuses_before_the_password_is_stored(
    monkeypatch, store, settings
) -> None:
    _type(monkeypatch, lines=["3", ADDRESS, OWN_MODEL, "xx"], secrets=["a-password"])

    assert setup_cli.main([]) == EXIT_BAD_ANSWER

    assert store.writes == []
    assert not settings.exists()


def test_a_check_that_cannot_run_is_skipped_out_loud_not_refused(
    monkeypatch, store, settings, capsys
) -> None:
    monkeypatch.setattr(route, "known_languages", lambda: None)
    _type(monkeypatch, lines=["1", "xx sv"], secrets=[FAKE_KEY])

    assert setup_cli.main([]) == EXIT_OK

    assert _saved(settings)["allowed_languages"] == ["xx", "sv"]
    assert "not checked" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# One home for the check
# ---------------------------------------------------------------------------


def test_setup_and_the_router_agree_on_what_a_list_means(monkeypatch) -> None:
    for spelling in (["sv", " EN ", "sv", ""], ["sv", "xx"], [], ["", " "]):
        check = check_languages(spelling)
        try:
            routed = RoutedTranscriber._check_the_allowed_languages(spelling)
        except SettingRefused:
            assert check.unknown
        else:
            assert not check.unknown
            assert routed == (check.codes or route.EVERY_LANGUAGE)


def test_the_router_keeps_its_own_message_pointing_at_config_json() -> None:
    with pytest.raises(SettingRefused, match=r"'xx'.*config\.json"):
        RoutedTranscriber._check_the_allowed_languages(["sv", "xx"])


def test_check_languages_loads_no_model_and_names_every_unknown_code() -> None:
    check = check_languages(["xx", "SV", "yy", "xx"])

    assert check.codes == ("xx", "sv", "yy")
    assert check.unknown == ("xx", "yy")
    assert check.checked


def test_check_languages_says_when_it_could_not_check(monkeypatch) -> None:
    monkeypatch.setattr(route, "known_languages", lambda: None)

    check = check_languages(["xx"])

    assert check.codes == ("xx",)
    assert not check.checked
    assert check.unknown == ()


def test_setup_does_not_keep_a_second_copy_of_the_check() -> None:
    source = Path(setup_cli.__file__).read_text(encoding="utf-8")

    assert "known_languages" not in source
    assert "check_languages" in source


# ---------------------------------------------------------------------------
# Piped input, and the closing lines
# ---------------------------------------------------------------------------


def test_a_pipe_written_for_todays_questions_still_works(
    monkeypatch, store, settings
) -> None:
    import io

    monkeypatch.setattr("sys.stdin", io.StringIO(f"1\n{FAKE_KEY}\n"))

    assert setup_cli.main([]) == EXIT_OK

    saved = _saved(settings)
    assert saved["cleanup_provider"] == "anthropic"
    assert saved["allowed_languages"] == []


def test_a_pipe_can_answer_the_language_question_too(monkeypatch, store, settings) -> None:
    import io

    monkeypatch.setattr("sys.stdin", io.StringIO(f"1\n{FAKE_KEY}\nsv en\n"))

    assert setup_cli.main([]) == EXIT_OK

    assert _saved(settings)["allowed_languages"] == ["sv", "en"]


def test_the_closing_lines_say_the_languages_need_a_restart(
    monkeypatch, store, settings, capsys
) -> None:
    _type(monkeypatch, lines=["1", "sv"], secrets=[FAKE_KEY])

    setup_cli.main([])

    out = capsys.readouterr().out
    assert "Wrote the languages: sv." in out
    assert "languages are read when Tersio starts" in out
    assert "restart Tersio" in out
