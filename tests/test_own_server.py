"""The own-server road: a server the user runs can be the cleanup engine.

GitHub issue #131, ADR-0007.  The road is the OpenRouter call with the user's
address as its endpoint, so everything below drives the shared request through
a fake ``httpx`` -- nothing here reaches a network, a keyring or a model.

**The road is called *own server* and never *local*** (the address may be
another machine); two tests read what the road says and refuse the word.
"""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import pytest

from test_no_cleanup_key import _start_up_with_no_key
from test_pipeline import _run
from tersio import cleanup, daemon, pipeline, secretstore
from tersio.cleanup import (
    OWN_SERVER_PASSWORD_VARIABLE,
    OWN_SERVER_REACH_TIMEOUT_S,
    PROVIDER_ANTHROPIC,
    PROVIDER_OPENROUTER,
    PROVIDER_OWN_SERVER,
    Cleaner,
    CleanupSource,
    CleanupUnavailable,
)
from tersio.config import Config, default_profile

REPO = Path(__file__).resolve().parent.parent

ADDRESS = "http://my-server.lan:8080/v1"
RAW = "öh jag tänkte att vi liksom kanske skulle ta ett möte"
CLEANED = "Jag tänkte att vi kanske skulle ta ett möte."
PASSWORD = "fake-own-server-password-for-tests"
FAKE_KEY = "fake-credential-for-tests-0123456789"


class _Response:
    def __init__(self, status: int = 200, payload: Any = None) -> None:
        self.status_code = status
        self._payload = payload
        self.text = ""

    def json(self) -> Any:
        return self._payload


def _chat_ok(text: str = CLEANED) -> _Response:
    return _Response(
        200, {"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}
    )


class _FakeHttpx:
    """``httpx`` with a server behind it that either answers or refuses."""

    class TimeoutException(Exception):
        pass

    class RequestError(Exception):
        pass

    def __init__(
        self,
        *,
        reachable: bool = True,
        get_status: int = 200,
        chat: _Response | Exception | None = None,
    ) -> None:
        self.reachable = reachable
        self.get_status = get_status
        self.chat = _chat_ok() if chat is None else chat
        self.gets: list[dict[str, Any]] = []
        self.posts: list[dict[str, Any]] = []

    def get(self, url: str, **kwargs: Any) -> _Response:
        self.gets.append({"url": url, **kwargs})
        if not self.reachable:
            raise self.RequestError("connection refused")
        return _Response(self.get_status, {"data": []})

    def post(self, url: str, **kwargs: Any) -> _Response:
        self.posts.append({"url": url, **kwargs})
        if isinstance(self.chat, Exception):
            raise self.chat
        return self.chat


class _Store:
    def __init__(self, **items: str) -> None:
        self.items = dict(items)
        self.reads: list[dict[str, str]] = []

    def read(self, attributes: dict[str, str]) -> str | None:
        self.reads.append(attributes)
        return self.items.get(attributes[secretstore.VARIABLE_ATTRIBUTE])

    def store(self, attributes, secret, label):  # noqa: ANN001, ANN201
        raise AssertionError("the own-server road never writes the store")


class _FakeAnthropic:
    """Any use of it is a failure: on the own-server road it must stay unused."""

    def __init__(self) -> None:
        self.used = 0

    def __getattr__(self, name: str) -> Any:
        self.used += 1
        raise AssertionError(f"the Anthropic road was reached ({name})")


def _cfg(address: str = ADDRESS) -> Config:
    cfg = Config._defaults()
    cfg.cleanup_provider = PROVIDER_OWN_SERVER
    cfg.cleanup_address = address
    cfg.cleanup_model = "some-model"
    return cfg


@pytest.fixture
def httpx_(monkeypatch: pytest.MonkeyPatch) -> _FakeHttpx:
    fake = _FakeHttpx()
    monkeypatch.setattr(cleanup, "_import_httpx", lambda: fake)
    return fake


@pytest.fixture
def anthropic_(monkeypatch: pytest.MonkeyPatch) -> _FakeAnthropic:
    fake = _FakeAnthropic()
    monkeypatch.setattr(cleanup, "_import_anthropic", lambda: fake)
    return fake


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> _Store:
    made = _Store()
    monkeypatch.setattr(secretstore, "_import_secret_service", lambda: made)
    return made


# ---------------------------------------------------------------------------
# Criterion 1 -- a cleaned dictation goes to the configured address
# ---------------------------------------------------------------------------


def test_a_cleaned_dictation_goes_to_the_configured_address(
    httpx_: _FakeHttpx, anthropic_: _FakeAnthropic
) -> None:
    cleaner = CleanupSource(_cfg()).current()
    assert isinstance(cleaner, Cleaner)

    assert cleaner.clean(RAW, default_profile(), language="sv") == CLEANED

    assert [p["url"] for p in httpx_.posts] == [f"{ADDRESS}/chat/completions"]
    assert httpx_.posts[0]["json"]["model"] == "some-model"


def test_a_trailing_slash_on_the_address_is_tolerated(httpx_: _FakeHttpx) -> None:
    cleaner = CleanupSource(_cfg(ADDRESS + "/")).current()
    cleaner.clean(RAW, default_profile(), language="sv")

    assert httpx_.posts[0]["url"] == f"{ADDRESS}/chat/completions"


def test_the_cleaned_text_comes_back_through_the_pipeline(
    httpx_: _FakeHttpx,
) -> None:
    """The road through the pipeline, as it goes for OpenRouter."""
    httpx_.chat = _chat_ok("Det här är en mening.")
    cfg = _cfg()
    cleaner = CleanupSource(cfg).current()

    outcome, parts, _written = _run(cleaner=cleaner, cfg=cfg)

    assert outcome == "pasted_cleaned"
    assert parts["delivery"].pasted == ["Det här är en mening."]
    assert httpx_.posts[0]["url"] == f"{ADDRESS}/chat/completions"


def test_the_prompts_are_the_ones_openrouter_is_sent(httpx_: _FakeHttpx) -> None:
    """Prompt assembly is shared: the same two messages out on both roads."""
    Cleaner(FAKE_KEY, "m", provider=PROVIDER_OPENROUTER).clean(
        RAW, default_profile(), language="sv"
    )
    Cleaner("", "m", provider=PROVIDER_OWN_SERVER, address=ADDRESS).clean(
        RAW, default_profile(), language="sv"
    )

    via_openrouter, via_own = (p["json"]["messages"] for p in httpx_.posts)
    assert via_openrouter == via_own


# ---------------------------------------------------------------------------
# Criterion 2 -- the password, from the secret store, optional
# ---------------------------------------------------------------------------


def test_the_password_is_read_under_the_keys_attribute_scheme(
    httpx_: _FakeHttpx, store: _Store
) -> None:
    store.items[OWN_SERVER_PASSWORD_VARIABLE] = PASSWORD

    cleaner = CleanupSource(_cfg()).current()
    cleaner.clean(RAW, default_profile(), language="sv")

    assert store.reads[0] == secretstore.attributes_for(OWN_SERVER_PASSWORD_VARIABLE)
    assert store.reads[0][secretstore.APPLICATION_ATTRIBUTE] == secretstore.APPLICATION
    assert httpx_.posts[0]["headers"]["Authorization"] == f"Bearer {PASSWORD}"
    # The reachability request carries it too, or a server that wants it
    # would answer 401 to a question it should have said yes to.
    assert httpx_.gets[0]["headers"]["Authorization"] == f"Bearer {PASSWORD}"


def test_a_missing_password_sends_no_authorisation_header(
    httpx_: _FakeHttpx,
) -> None:
    """The conftest wall's empty store is what answers."""
    cleaner = CleanupSource(_cfg()).current()
    cleaner.clean(RAW, default_profile(), language="sv")

    assert "Authorization" not in httpx_.posts[0]["headers"]
    assert "Authorization" not in httpx_.gets[0]["headers"]


def test_a_keyring_that_cannot_be_asked_goes_on_without_a_password(
    monkeypatch: pytest.MonkeyPatch,
    httpx_: _FakeHttpx,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Optional means optional: a headless machine may have no keyring at all."""

    class Locked:
        def read(self, attributes):  # noqa: ANN001, ANN201
            raise secretstore.SecretStoreError("the desktop keyring is locked")

    monkeypatch.setattr(secretstore, "_import_secret_service", lambda: Locked())

    answer = CleanupSource(_cfg()).current()

    assert isinstance(answer, Cleaner)
    assert "going on without one" in caplog.text


def test_an_own_server_password_is_not_read_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, httpx_: _FakeHttpx
) -> None:
    """The environment comes first on the two key roads only."""
    monkeypatch.setenv(OWN_SERVER_PASSWORD_VARIABLE, PASSWORD)

    CleanupSource(_cfg()).current().clean(RAW, default_profile(), language="sv")

    assert "Authorization" not in httpx_.posts[0]["headers"]


# ---------------------------------------------------------------------------
# Criterion 3 -- an address that does not answer is cleanup off
# ---------------------------------------------------------------------------


def test_an_address_that_refuses_is_cleanup_off_with_the_address_in_the_remedy(
    httpx_: _FakeHttpx,
) -> None:
    httpx_.reachable = False

    answer = CleanupSource(_cfg()).current()

    assert isinstance(answer, CleanupUnavailable)
    assert ADDRESS in answer.remedy
    assert ADDRESS in answer.dictation_notice
    assert "setup" not in answer.remedy


def test_the_reachability_request_is_bounded_by_a_named_constant(
    httpx_: _FakeHttpx,
) -> None:
    CleanupSource(_cfg()).current()

    assert httpx_.gets[0]["timeout"] == OWN_SERVER_REACH_TIMEOUT_S
    assert 0 < OWN_SERVER_REACH_TIMEOUT_S <= 5


def test_the_reachability_request_is_one_get_of_the_listing_and_carries_no_words(
    httpx_: _FakeHttpx,
) -> None:
    """The request README.md names (GitHub issue #357, ADR-0005's amendment)."""
    CleanupSource(_cfg()).current()

    assert [g["url"] for g in httpx_.gets] == [f"{ADDRESS}/models"]
    assert set(httpx_.gets[0]) == {"url", "headers", "timeout"}
    assert httpx_.posts == []


def test_a_server_that_times_out_is_cleanup_off(httpx_: _FakeHttpx) -> None:
    def slow(url: str, **kwargs: Any) -> _Response:
        raise _FakeHttpx.TimeoutException("slow")

    httpx_.get = slow  # type: ignore[method-assign]

    answer = CleanupSource(_cfg()).current()

    assert isinstance(answer, CleanupUnavailable)
    assert ADDRESS in answer.remedy


def test_a_server_that_answers_404_to_the_listing_is_still_there(
    httpx_: _FakeHttpx,
) -> None:
    """Not every server has ``/models``; the ask is whether the address is alive."""
    httpx_.get_status = 404

    assert isinstance(CleanupSource(_cfg()).current(), Cleaner)


@pytest.mark.parametrize("status", [401, 403])
def test_a_server_that_refuses_the_password_is_cleanup_off(
    httpx_: _FakeHttpx, status: int
) -> None:
    httpx_.get_status = status

    answer = CleanupSource(_cfg()).current()

    assert isinstance(answer, CleanupUnavailable)
    assert ADDRESS in answer.remedy


def test_an_empty_address_is_cleanup_off_and_names_the_setting(
    httpx_: _FakeHttpx,
) -> None:
    answer = CleanupSource(_cfg("")).current()

    assert isinstance(answer, CleanupUnavailable)
    assert "cleanup_address" in answer.remedy
    assert httpx_.gets == [], "no address, so nothing to ask"


def test_every_ask_asks_again(httpx_: _FakeHttpx) -> None:
    """At start-up and per dictation: a server that comes up is found."""
    source = CleanupSource(_cfg())
    httpx_.reachable = False
    assert isinstance(source.current(), CleanupUnavailable)

    httpx_.reachable = True
    assert isinstance(source.current(), Cleaner)
    assert len(httpx_.gets) == 2


def _start_the_daemon_on_the_own_server(
    monkeypatch: pytest.MonkeyPatch,
):  # noqa: ANN202
    """The no-key start-up helper, with the real source and an own-server config."""
    notifier = _start_up_with_no_key(monkeypatch)
    monkeypatch.setattr(daemon, "CleanupSource", CleanupSource)
    monkeypatch.setattr(
        daemon.Config, "load", classmethod(lambda cls, *a: _cfg())  # noqa: ARG005
    )
    return notifier


def test_the_daemon_starts_with_the_card_naming_the_address(
    monkeypatch: pytest.MonkeyPatch, httpx_: _FakeHttpx
) -> None:
    httpx_.reachable = False
    notifier = _start_the_daemon_on_the_own_server(monkeypatch)

    asyncio.run(daemon.run())

    assert len(notifier.stayed) == 1
    assert ADDRESS in notifier.stayed[0]
    assert "Cleaned dictation is off" in notifier.stayed[0]


def test_the_daemon_starts_silently_when_the_server_answers(
    monkeypatch: pytest.MonkeyPatch, httpx_: _FakeHttpx
) -> None:
    notifier = _start_the_daemon_on_the_own_server(monkeypatch)

    asyncio.run(daemon.run())

    assert notifier.stayed == []


def test_a_dictation_asks_off_the_event_loop() -> None:
    """The request blocks up to a timeout, so it must never run on the loop."""
    text = (REPO / "tersio" / "daemon.py").read_text(encoding="utf-8")
    assert "await asyncio.to_thread(self._cleanup.current)" in text


# ---------------------------------------------------------------------------
# Criterion 4 -- a call that fails after the engine was reachable
# ---------------------------------------------------------------------------


def test_a_call_that_fails_after_the_server_was_reachable_delivers_raw_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = _FakeHttpx(chat=_FakeHttpx.RequestError("connection reset"))
    monkeypatch.setattr(cleanup, "_import_httpx", lambda: fake)
    cfg = _cfg()
    cleaner = CleanupSource(cfg).current()
    assert isinstance(cleaner, Cleaner), "the ask succeeded; the call is what fails"

    outcome, parts, written = _run(cleaner=cleaner, cfg=cfg)

    assert outcome == "fallback_raw"
    assert parts["delivery"].pasted == ["öh det här är en mening"]
    assert parts["notifier"].said == [pipeline.OUTCOME_NOTICE["fallback_raw"]]
    assert ADDRESS in written[0]["fallback_reason"]


# ---------------------------------------------------------------------------
# Criterion 5 -- never another engine
# ---------------------------------------------------------------------------


def test_no_engine_is_switched_to_when_the_own_server_fails(
    httpx_: _FakeHttpx, anthropic_: _FakeAnthropic, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The other engines' fakes are never called, on either failure."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    monkeypatch.setenv("OPENROUTER_API_KEY", FAKE_KEY)

    httpx_.reachable = False
    assert isinstance(CleanupSource(_cfg()).current(), CleanupUnavailable)

    httpx_.reachable = True
    httpx_.chat = _FakeHttpx.RequestError("connection reset")
    cleaner = CleanupSource(_cfg()).current()
    with pytest.raises(cleanup.CleanerError):
        cleaner.clean(RAW, default_profile(), language="sv")

    assert anthropic_.used == 0
    urls = [r["url"] for r in httpx_.gets + httpx_.posts]
    assert urls and all(u.startswith(ADDRESS) for u in urls)
    assert not any("openrouter.ai" in u for u in urls)


def test_the_own_server_road_never_reads_the_two_keys(
    httpx_: _FakeHttpx, store: _Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    CleanupSource(_cfg()).current()

    variables = {r[secretstore.VARIABLE_ATTRIBUTE] for r in store.reads}
    assert variables <= {OWN_SERVER_PASSWORD_VARIABLE}


def test_the_key_roads_never_ask_the_own_server(
    httpx_: _FakeHttpx, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    cfg = Config._defaults()

    assert isinstance(CleanupSource(cfg).current(), Cleaner)
    assert cfg.cleanup_provider == PROVIDER_ANTHROPIC
    assert httpx_.gets == []


# ---------------------------------------------------------------------------
# Criterion 6 -- never called local
# ---------------------------------------------------------------------------


def test_nothing_the_road_says_calls_it_local(httpx_: _FakeHttpx) -> None:
    """Messages, remedies, and the identifiers this ticket added."""
    words: list[str] = []
    httpx_.reachable = False
    down = CleanupSource(_cfg()).current()
    words += [down.reason, down.remedy, down.startup_notice, down.dictation_notice]

    empty = CleanupSource(_cfg("")).current()
    words += [empty.reason, empty.remedy]

    httpx_.reachable = True
    httpx_.chat = _FakeHttpx.RequestError("boom")
    with pytest.raises(cleanup.CleanerError) as excinfo:
        CleanupSource(_cfg()).current().clean(RAW, default_profile(), language="sv")
    words.append(str(excinfo.value))

    identifiers = [PROVIDER_OWN_SERVER, OWN_SERVER_PASSWORD_VARIABLE, "cleanup_address"]
    assert not [w for w in words + identifiers if re.search(r"local", w, re.I)]


def test_the_source_of_the_road_never_says_local() -> None:
    """The road's own code and comments, read as text."""
    text = (REPO / "tersio" / "cleanup.py").read_text(encoding="utf-8")
    lines = [
        line
        for line in text.splitlines()
        if "own server" in line.lower() or "own-server" in line.lower()
    ]
    assert lines
    assert not [line for line in lines if re.search(r"\blocal\b", line, re.I)]


# ---------------------------------------------------------------------------
# The setting
# ---------------------------------------------------------------------------


def test_the_default_engine_is_still_the_measured_one() -> None:
    cfg = Config._defaults()
    assert (cfg.cleanup_provider, cfg.cleanup_model) == ("anthropic", "claude-haiku-4-5")
    assert cfg.cleanup_address == ""


def test_a_config_file_carries_the_address(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"cleanup_provider": "own-server", "cleanup_address": ADDRESS}),
        encoding="utf-8",
    )
    cfg = Config.load(path)

    assert (cfg.cleanup_provider, cfg.cleanup_address) == ("own-server", ADDRESS)
