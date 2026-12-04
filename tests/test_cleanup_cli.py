"""The ``clean`` subcommand, offline.

Nothing here calls a provider: the Cleaner is replaced, and the config is
redirected to a temporary directory so no test can read or write the real
``~/.config/tersio/config.json``.

What is worth measuring is the contract around the call, because that is what a
shell and a later pipeline rely on: only the cleaned text on stdout, a distinct
exit code when the key channel is down, and a failure that is loud rather than
a silently empty result.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tersio import __main__ as entry_point
from tersio import cleanup_cli, setup_cli
from tersio.cleanup import CleanerError, CredentialError
from tersio.config import Profile, config_path

RAW = "öh jag tänkte att vi liksom kanske skulle ta ett möte"
CLEANED = "Jag tänkte att vi kanske skulle ta ett möte."


class _FakeCleaner:
    def __init__(self, reply: str = CLEANED, error: Exception | None = None) -> None:
        self.reply = reply
        self.error = error
        self.calls: list[tuple[str, Profile, str | None]] = []

    def clean(
        self, text: str, profile: Profile, *, language: str | None, translate: bool = False
    ) -> str:
        self.calls.append((text, profile, language))
        if self.error is not None:
            raise self.error
        return self.reply


@pytest.fixture(autouse=True)
def _own_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test in this file gets a config directory of its own."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))


def test_it_prints_only_the_cleaned_text_on_stdout(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = _FakeCleaner()
    monkeypatch.setattr(cleanup_cli, "build_cleaner", lambda cfg: fake)

    assert cleanup_cli.main([RAW]) == cleanup_cli.EXIT_OK

    captured = capsys.readouterr()
    assert captured.out == CLEANED + "\n"
    assert fake.calls[0][0] == RAW
    # The provider and the timing are diagnostics, not output.
    assert "cleaning" in captured.err


def test_text_can_arrive_on_standard_input(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = _FakeCleaner()
    monkeypatch.setattr(cleanup_cli, "build_cleaner", lambda cfg: fake)
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO(RAW))

    assert cleanup_cli.main([]) == cleanup_cli.EXIT_OK
    assert capsys.readouterr().out == CLEANED + "\n"


def test_empty_input_is_refused_rather_than_sent(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = _FakeCleaner()
    monkeypatch.setattr(cleanup_cli, "build_cleaner", lambda cfg: fake)
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO("   \n"))

    assert cleanup_cli.main([]) == cleanup_cli.EXIT_FAILURE
    assert fake.calls == []
    assert "nothing to clean" in capsys.readouterr().err


def test_no_text_and_a_terminal_fails_rather_than_waiting(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """``sys.stdin.read()`` on a terminal blocks until Ctrl-D, printing nothing
    — the indefinite silent wait this repo forbids. Found by the Phase 4
    review."""
    class _Terminal:
        def isatty(self) -> bool:
            return True

        def read(self) -> str:  # pragma: no cover — reaching this is the defect
            raise AssertionError("stdin was read even though it is a terminal")

    fake = _FakeCleaner()
    monkeypatch.setattr(cleanup_cli, "build_cleaner", lambda cfg: fake)
    monkeypatch.setattr("sys.stdin", _Terminal())

    assert cleanup_cli.main([]) == cleanup_cli.EXIT_FAILURE
    assert fake.calls == []
    assert "nothing to clean" in capsys.readouterr().err


def test_a_missing_key_has_its_own_exit_code(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Fixed by storing a key, never in Tersio — so a shell can tell it apart
    from the API refusing the request."""
    def _refuse(cfg: object) -> None:
        raise CredentialError("no ANTHROPIC_API_KEY anywhere yet … './run.sh setup'")

    monkeypatch.setattr(cleanup_cli, "build_cleaner", _refuse)

    assert cleanup_cli.main([RAW]) == cleanup_cli.EXIT_NO_CREDENTIAL
    assert "setup" in capsys.readouterr().err


def test_a_failed_cleanup_says_so_and_prints_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """No silent fallback: a caller reading stdout must not get an empty string
    that looks like a successful cleanup of nothing."""
    fake = _FakeCleaner(error=CleanerError("output_guard:all_caps -- …"))
    monkeypatch.setattr(cleanup_cli, "build_cleaner", lambda cfg: fake)

    assert cleanup_cli.main([RAW]) == cleanup_cli.EXIT_FAILURE

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "cleanup failed" in captured.err


def test_an_unknown_profile_name_is_refused(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = _FakeCleaner()
    monkeypatch.setattr(cleanup_cli, "build_cleaner", lambda cfg: fake)

    assert cleanup_cli.main(["--profile", "Borta", RAW]) == cleanup_cli.EXIT_FAILURE
    assert fake.calls == []
    assert "no profile named" in capsys.readouterr().err


def test_it_cleans_swedish_unless_told_otherwise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The default is what every invocation of this command meant before the
    cleanup had a second prompt (GitHub issue #40), so an existing command line
    keeps doing exactly what it did."""
    fake = _FakeCleaner()
    monkeypatch.setattr(cleanup_cli, "build_cleaner", lambda cfg: fake)

    assert cleanup_cli.main([RAW]) == cleanup_cli.EXIT_OK
    assert fake.calls[0][2] == "sv"


def test_the_language_flag_reaches_the_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """There is no microphone here to detect one, so the flag is the only way
    to see what the English prompt does to a piece of text."""
    fake = _FakeCleaner(reply="So I was thinking we could take a meeting.")
    monkeypatch.setattr(cleanup_cli, "build_cleaner", lambda cfg: fake)

    assert cleanup_cli.main(["--language", "en", "um so i was thinking"]) == (
        cleanup_cli.EXIT_OK
    )
    assert fake.calls[0][2] == "en"


def test_a_language_the_cleanup_has_no_prompt_for_is_refused_by_argparse(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Refused at the command line rather than after a Cleaner has been built,
    because building one reads the key out of the desktop secret store and a
    typo should not cost that round trip."""
    with pytest.raises(SystemExit):
        cleanup_cli.main(["--language", "de", "guten tag"])

    assert "invalid choice" in capsys.readouterr().err


def test_the_named_profile_is_the_one_the_cleaner_is_given(
    monkeypatch: pytest.MonkeyPatch
) -> None:
    """``--profile`` names a profile that is *not* the active one, and the cleaner gets it.

    Break it guards: ``--profile`` checked but not obeyed — ``profile = named``
    deleted from ``cleanup_cli.main``, so the name is looked up and then the
    active profile cleans anyway.  Asking for the profile that is already active
    (the default config's Standard) could not tell the two apart.
    """
    path = config_path()
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "profiles": [{"name": "Chatty", "polish": 0}, {"name": "Terse", "polish": 3}],
                "active_profile": "Chatty",
            }
        ),
        encoding="utf-8",
    )
    fake = _FakeCleaner()
    monkeypatch.setattr(cleanup_cli, "build_cleaner", lambda cfg: fake)

    assert cleanup_cli.main(["--profile", "Terse", RAW]) == cleanup_cli.EXIT_OK
    assert fake.calls[0][1].name == "Terse"


# ---------------------------------------------------------------------------
# How run.sh reaches it
# ---------------------------------------------------------------------------

def test_the_clean_subcommand_reaches_this_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    """``run.sh`` runs ``python -m tersio "$@"`` and nothing else, so the
    subcommand is how anything other than the hotkey program is reached."""
    seen: list[list[str]] = []
    monkeypatch.setattr(cleanup_cli, "main", lambda argv: seen.append(argv) or 0)

    assert entry_point.main(["clean", "--profile", "Standard", RAW]) == 0
    assert seen == [["--profile", "Standard", RAW]]


def test_the_setup_subcommand_reaches_its_own_cli(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The second subcommand, added by GitHub issue #95 as ``set-key`` and
    replaced by ``setup`` in issue #132.

    It is imported inside the branch so that nothing about starting the daemon
    depends on a module that reaches the session bus.
    """
    seen: list[list[str]] = []
    monkeypatch.setattr(setup_cli, "main", lambda argv: seen.append(argv) or 0)

    assert entry_point.main(["setup"]) == 0
    assert seen == [[]]


def test_an_unknown_subcommand_fails_loudly(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rather than falling through to the hotkey demo, which would look like
    the argument had been accepted."""
    assert entry_point.main(["dictate"]) == entry_point.EXIT_FAILURE
