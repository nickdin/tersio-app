"""What the README says about dictated text (GitHub issue #362).

The log lines tested here carry no dictated text, a failed server reply that repeats the
request puts that text neither in the error nor in the log, plain ``http://``
to another machine is warned about and never refused, and the two documents say
that text is kept.

Nothing here reaches a network, a keyring or a real configuration: the two
providers are stubs, and the setup questions are answered by replaced readers.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

import pytest

from cleanup_checks import PROFILE_DIALS
from tersio import cleanup, daemon, mirror, secretstore, setup_cli
from tersio.cleanup import (
    PLAIN_HTTP_WARNING,
    PROVIDER_ANTHROPIC,
    PROVIDER_OPENROUTER,
    PROVIDER_OWN_SERVER,
    SWEDISH,
    Cleaner,
    CleanerError,
)
from tersio.config import Config, Profile

REPO = Path(__file__).resolve().parent.parent

#: Long enough for every guard (four words or more) and unlike any log wording.
#: It starts with a letter outside ASCII, so a JSON-escaped echo differs from it.
SAID = "örnen flyger över sjuttiosju gula brevlådor"
#: What the stubbed model answers when it should trip one guard.
CAPS_REPLY = "ZEBRAN SPRINGER FORT"
LONG_REPLY = "giraffen " * 40
OTHER_REPLY = "kängurun hoppar jämt omkring"

#: Words that appear in the dictation or in a reply and in no log wording.
SPOKEN = ("örnen", "sjuttiosju", "brevlådor", "zebran", "giraffen", "kängurun")


class _Reply:
    def __init__(self, status: int, payload: Any = None, text: str = "") -> None:
        self.status_code = status
        self._payload = payload
        self.text = text

    def json(self) -> Any:
        if self._payload is None:
            raise ValueError("not JSON")
        return self._payload


class _Httpx:
    class TimeoutException(Exception):
        pass

    class RequestError(Exception):
        pass

    def __init__(self, reply: _Reply) -> None:
        self.reply = reply

    def post(self, url: str, **kwargs: Any) -> _Reply:
        return self.reply


def _answers(monkeypatch: pytest.MonkeyPatch, reply: _Reply) -> Cleaner:
    monkeypatch.setattr(cleanup, "_import_httpx", lambda: _Httpx(reply))
    return Cleaner(
        "", "a-model", provider=PROVIDER_OWN_SERVER, address="http://localhost:1/v1"
    )


def _model_says(text: str) -> _Reply:
    return _Reply(
        200, {"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}
    )


def _profile() -> Profile:
    return Profile(name="Standard", **PROFILE_DIALS["Standard"])


def _assert_nothing_said(text: str) -> None:
    for word in SPOKEN:
        assert word not in text.casefold()


@pytest.mark.parametrize(
    ("reply", "guard", "output_length"),
    [
        (CAPS_REPLY, "output_guard:all_caps", len(CAPS_REPLY)),
        (LONG_REPLY, "output_guard:length_explosion", len(LONG_REPLY.strip())),
        (OTHER_REPLY, "output_guard:token_divergence", len(OTHER_REPLY)),
    ],
)
def test_a_tripped_guard_logs_its_name_and_lengths_and_no_text(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    reply: str,
    guard: str,
    output_length: int,
) -> None:
    cleaner = _answers(monkeypatch, _model_says(reply))
    caplog.set_level(logging.DEBUG)

    with pytest.raises(CleanerError, match=guard) as raised:
        cleaner.clean(SAID, _profile(), language=SWEDISH)

    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert warnings[0].startswith(guard)
    assert f"{len(SAID)} chars" in warnings[0]
    assert f"{output_length} chars" in warnings[0]
    _assert_nothing_said(caplog.text)
    _assert_nothing_said(str(raised.value))


def test_the_debug_log_of_a_clean_holds_lengths_and_no_text(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    cleaner = _answers(monkeypatch, _model_says(SAID + "."))
    caplog.set_level(logging.DEBUG)

    cleaner.clean(SAID, _profile(), language=SWEDISH)

    assert f"clean(): {len(SAID)} -> {len(SAID) + 1} chars" in caplog.messages
    _assert_nothing_said(caplog.text)


#: The echo sits at the front of each body, inside any short prefix of it.
_ESCAPED = json.dumps(SAID)[1:-1]


@pytest.mark.parametrize(
    ("reply", "kept"),
    [
        (_Reply(400, None, f"bad: {SAID}"), "HTTP 400"),
        (_Reply(500, {"detail": SAID}, f"bad: {SAID}"), "HTTP 500"),
        (_Reply(200, None, f"<p>{SAID}</p>"), "not JSON (HTTP 200)"),
        (_Reply(200, {"error": {"raw": SAID, "code": 402}}), "(code 402)"),
        (_Reply(200, {"error": {"code": SAID}}), "no message in the error object"),
        (_Reply(200, {"error": [SAID]}), "unreadable error field of type list"),
        (_Reply(200, {"error": f"cannot read: {SAID}"}), "repeats the dictation"),
        # Part of the dictation, in another case.
        (
            _Reply(200, {"error": {"message": f"input {SAID[6:30].upper()} refused"}}),
            "repeats the dictation",
        ),
        # The request body quoted back, still JSON-escaped.
        (
            _Reply(200, {"error": {"message": f'body was "{_ESCAPED}"'}}),
            "repeats the dictation",
        ),
    ],
)
def test_a_failed_reply_that_repeats_the_request_leaves_the_text_out(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    reply: _Reply,
    kept: str,
) -> None:
    cleaner = _answers(monkeypatch, reply)
    caplog.set_level(logging.DEBUG)

    with pytest.raises(CleanerError) as raised:
        cleaner.clean(SAID, _profile(), language=SWEDISH)

    assert kept in str(raised.value)
    for told in (str(raised.value), caplog.text):
        _assert_nothing_said(told)
        _assert_nothing_said(told.encode().decode("unicode_escape"))


def test_an_escaped_echo_with_no_long_plain_stretch_is_still_left_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    said = "är där åtta örar på ön"
    cleaner = _answers(
        monkeypatch,
        _Reply(200, {"error": {"message": f'body was "{json.dumps(said)[1:-1]}"'}}),
    )
    with pytest.raises(CleanerError) as raised:
        cleaner.clean(said, _profile(), language=SWEDISH)

    assert "repeats the dictation" in str(raised.value)


def test_a_failed_reply_keeps_its_status_and_structured_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cleaner = _answers(
        monkeypatch, _Reply(404, {"error": {"message": "no model called a-model"}})
    )
    with pytest.raises(CleanerError) as raised:
        cleaner.clean(SAID, _profile(), language=SWEDISH)

    assert str(raised.value) == "Own server API error: HTTP 404: no model called a-model"


class _SdkError(Exception):
    """Shaped like an SDK status error: its text is the whole reply body."""

    def __init__(self, status: int, body: Any) -> None:
        super().__init__(f"Error code: {status} - {body}")
        self.status_code = status
        self.body = body


class _Anthropic:
    APIError = _SdkError

    class AuthenticationError(Exception):
        pass

    class APITimeoutError(Exception):
        pass

    class APIConnectionError(Exception):
        pass

    class RateLimitError(Exception):
        pass

    def __init__(self, error: _SdkError) -> None:
        self.error = error

    def Anthropic(self, **kwargs: Any) -> "_Anthropic":  # noqa: N802
        return self

    @property
    def messages(self) -> "_Anthropic":
        return self

    def create(self, **kwargs: Any) -> Any:
        raise self.error


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (f"<p>{SAID}</p>", "HTTP 400 (no structured error message in the reply)"),
        (
            {"error": {"message": "prompt is too long"}, "echo": SAID},
            "HTTP 400: prompt is too long",
        ),
    ],
)
def test_an_anthropic_error_names_status_and_message_and_no_reply_text(
    monkeypatch: pytest.MonkeyPatch, body: Any, expected: str
) -> None:
    fake = _Anthropic(_SdkError(400, body))
    monkeypatch.setattr(cleanup, "_import_anthropic", lambda: fake)

    with pytest.raises(CleanerError) as raised:
        Cleaner("k" * 30, "a-model", provider=PROVIDER_ANTHROPIC).clean(
            SAID, _profile(), language=SWEDISH
        )

    assert str(raised.value) == f"Claude API error: {expected}"


# ---------------------------------------------------------------------------
# Plain http
# ---------------------------------------------------------------------------

class _Store:
    def read(self, attributes: dict[str, str]) -> str | None:
        return None

    def store(self, attributes: dict[str, str], secret: str, label: str) -> str:
        return "Login keyring"


def _run_setup(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    address: str,
) -> tuple[str, str]:
    """Run setup on the own-server road; return what it said and what it saved."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(secretstore, "_import_secret_service", _Store)
    lines = iter(["3", address, "a-model", ""])
    monkeypatch.setattr(setup_cli, "_read_line", lambda prompt: next(lines))
    monkeypatch.setattr(setup_cli, "_read_secret", lambda prompt: "")
    assert setup_cli.main([]) == setup_cli.EXIT_OK
    out, err = capsys.readouterr()
    written = json.loads(
        (tmp_path / "tersio" / "config.json").read_text(encoding="utf-8")
    )
    return out + err, written["cleanup_address"]


@pytest.mark.parametrize(
    "far",
    [
        "http://my-server:8080/v1",
        "http://192.168.1.20:8080/v1",
        "http://localhost.example.com/v1",
        "http://localhost@my-server/v1",
        "http://[2001:db8::1]:8080/v1",
        "http://0.0.0.0:8080/v1",
    ],
)
def test_setup_warns_about_plain_http_to_another_machine_and_saves_it(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    far: str,
) -> None:
    said, saved = _run_setup(monkeypatch, capsys, tmp_path, far)

    assert said.count(PLAIN_HTTP_WARNING) == 1
    assert saved == far


@pytest.mark.parametrize(
    "near",
    [
        "http://localhost:8080/v1",
        "http://LocalHost/v1",
        "http://127.0.0.1:8080/v1",
        "http://127.0.0.2/v1",
        "http://[::1]:8080/v1",
        "https://my-server:8080/v1",
    ],
)
def test_setup_warns_for_another_machine_but_not_for_this_one_or_https(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    near: str,
) -> None:
    said, saved = _run_setup(monkeypatch, capsys, tmp_path / "near", near)
    assert PLAIN_HTTP_WARNING not in said
    assert saved == near

    # The same run does warn when it should, so the silence above means something.
    said, _ = _run_setup(monkeypatch, capsys, tmp_path / "far", "http://my-server/v1")
    assert PLAIN_HTTP_WARNING in said


def test_the_setup_prompt_shows_an_https_example() -> None:
    assert "e.g. https://" in setup_cli.ADDRESS_PROMPT


class _Stop(Exception):
    """Ends ``daemon.run`` right after the lines under test."""


@pytest.mark.parametrize(
    ("provider", "address", "expected"),
    [
        (PROVIDER_OWN_SERVER, "http://my-server:8080/v1", 1),
        (" Own-Server ", "HTTP://my-server:8080/v1", 1),
        (PROVIDER_OWN_SERVER, "http://[half-an-address/v1", 1),
        (PROVIDER_OWN_SERVER, "http://localhost:8080/v1", 0),
        (PROVIDER_OWN_SERVER, "https://my-server:8080/v1", 0),
        (PROVIDER_OPENROUTER, "http://my-server:8080/v1", 0),
    ],
)
def test_start_up_logs_the_warning_for_an_address_set_by_hand(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    provider: str,
    address: str,
    expected: int,
) -> None:
    cfg = Config(cleanup_provider=provider, cleanup_address=address)
    monkeypatch.setattr(daemon.Config, "load", classmethod(lambda cls: cfg))

    def stop(config: Config) -> None:
        raise _Stop

    monkeypatch.setattr(daemon, "CleanupSource", stop)
    caplog.set_level(logging.WARNING)

    with pytest.raises(_Stop):
        asyncio.run(daemon.run())

    assert caplog.messages.count(PLAIN_HTTP_WARNING) == expected


# ---------------------------------------------------------------------------
# What the documents say
# ---------------------------------------------------------------------------

def _read(name: str) -> str:
    return (REPO / name).read_text(encoding="utf-8")


def test_the_record_page_says_the_text_is_kept_and_how_to_delete_it() -> None:
    page = _read("docs/record.md")
    assert "the text is kept until you delete it" in page
    assert (
        "rm -f ~/.local/state/tersio/empirics.jsonl "
        "~/.local/state/tersio/mirror.html" in page
    )
    assert "the text of every edited and thumbed-down dictation" in page


def test_the_readme_says_what_is_kept_and_what_http_costs() -> None:
    readme = _read("README.md")
    assert "the text is kept until you delete it" in readme
    assert "keeps your dictated words out of its log" in readme
    assert "docs/record.md#deleting-it" in readme
    assert "travel unencrypted" in readme


def test_the_mirror_page_holds_text_and_its_docstring_says_so(tmp_path: Path) -> None:
    record = tmp_path / "empirics.jsonl"
    stamp = "2026-12-01T10:00:00.000+01:00"
    record.write_text(
        json.dumps(
            {"timestamp": stamp, "mode": "cleaned", "outcome": "boxed_cleaned",
             "raw_text": SAID, "cleaned_text": SAID + "."}
        )
        + "\n"
        + json.dumps(
            {"kind": "verdict", "dictation": stamp, "verdict": "wrong",
             "timestamp": stamp}
        )
        + "\n",
        encoding="utf-8",
    )

    written = mirror.build_page(record=record).read_text(encoding="utf-8")

    assert SAID in written
    doc = " ".join(mirror.build_page.__doc__.split())
    assert "only as counts" not in doc
    assert "text of every edited and thumbed-down dictation" in doc


# ---------------------------------------------------------------------------
# An address that comes from the file (GitHub issue #377)
# ---------------------------------------------------------------------------


def test_start_up_warns_about_a_plain_http_address_read_from_config_json(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    tmp_path: Path,
) -> None:
    # Set before anything loads: a wrong path would write the real config.
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    written = tmp_path / "tersio" / "config.json"
    written.parent.mkdir()
    written.write_text(
        json.dumps(
            {"cleanup_provider": "own-server", "cleanup_address": "http://nas:8080/v1"}
        ),
        encoding="utf-8",
    )
    loaded: list[Config] = []

    def stop(config: Config) -> None:
        loaded.append(config)
        raise _Stop

    monkeypatch.setattr(daemon, "CleanupSource", stop)
    caplog.set_level(logging.WARNING)

    with pytest.raises(_Stop):
        asyncio.run(daemon.run())

    assert loaded[0].source == written
    assert loaded[0].cleanup_address == "http://nas:8080/v1"
    assert caplog.messages.count(PLAIN_HTTP_WARNING) == 1


# ---------------------------------------------------------------------------
# The exceptions the documents state (GitHub issue #376)
# ---------------------------------------------------------------------------


def test_the_readme_states_where_a_dictated_word_can_still_be_in_a_log() -> None:
    (paragraph,) = [
        line
        for line in _read("README.md").splitlines()
        if line.startswith("About that record:")
    ]
    assert "writes none of your dictated words" not in paragraph
    assert "except in the three cases that follow" in paragraph
    # The numbers are the code's own, so the two cannot drift apart.
    assert f"first {cleanup._ERROR_MESSAGE_LIMIT} characters" in paragraph
    assert f"{cleanup._ECHO_RUN_CHARS} characters of your dictation in a row" in paragraph
    assert "A shorter echo is not caught" in paragraph
    assert "lines that older versions wrote stay in the system log" in paragraph
    assert "tersio-install-start.log" in paragraph
    assert "`ANTHROPIC_LOG=debug`" in paragraph


def test_the_record_page_leaves_the_log_exceptions_to_the_readme() -> None:
    page = _read("docs/record.md")
    assert "they carry no dictated words" not in page
    assert "[the README](../README.md) says where they can still appear" in page
