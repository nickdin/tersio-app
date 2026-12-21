"""A revision waits longer than a cleanup (ticket #631, the rule settled on #621).

The revision bench timed a full-length text (4,000 characters, the revision's
length limit) against cleanup's wait, ``cleanup_timeout`` (15 s by default),
and a Swedish page did not come back within it.  By #621's rule the wait grows
for a revision and the length limit stays: a revision waits
:data:`tersio.revision_prompt.REVISION_TIMEOUT_S`, or ``cleanup_timeout`` when
the user has set that longer.  A cleanup's wait is untouched.

Offline, as ``tests/test_revision_engine.py`` is: the SDK and ``httpx`` are
replaced through :func:`tersio.cleanup._import_anthropic` and
:func:`tersio.cleanup._import_httpx`, and each test reads back the wait the
fake was handed.
"""

from __future__ import annotations

from typing import Any

import pytest

from tersio import cleanup
from tersio.cleanup import PROVIDER_ANTHROPIC, PROVIDER_OPENROUTER, PROVIDER_OWN_SERVER, Cleaner
from tersio.config import Config, Profile
from tersio.revision_prompt import REVISION_TIMEOUT_S, revision_timeout

FAKE_KEY = "fake-credential-for-tests-0123456789"
ADDRESS = "http://127.0.0.1:8080/v1"
TEXT = "Hej Anna,\n\nmötet är på torsdag kl. 14.00 i rum 3.\n\nMvh Nils"
REVISED = "KIND: revised\n<<<REVISED>>>Hej Anna,\n\nmötet är på fredag.<<<END REVISED>>>"
#: A cleanup reply every guard accepts: the dictation, cleaned of nothing.
CLEANED = "Mötet är på torsdag klockan två."
DICTATION = "mötet är på torsdag klockan två"


class _FakeAnthropic:
    """Enough of the ``anthropic`` SDK to answer once and record the client's wait."""

    class AuthenticationError(Exception):
        pass

    class APITimeoutError(Exception):
        pass

    class APIConnectionError(Exception):
        pass

    class RateLimitError(Exception):
        pass

    class APIError(Exception):
        pass

    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.timeouts: list[float] = []

    def Anthropic(self, **kwargs: Any) -> "_FakeAnthropic":  # noqa: N802 -- the SDK's name
        self.timeouts.append(kwargs["timeout"])
        return self

    @property
    def messages(self) -> "_FakeAnthropic":
        return self

    def create(self, **kwargs: Any) -> Any:
        block = type("Block", (), {"type": "text", "text": self.reply})()
        return type("Response", (), {"stop_reason": "end_turn", "content": [block]})()


class _FakeResponse:
    status_code = 200
    text = ""

    def __init__(self, reply: str) -> None:
        self._payload = {"choices": [{"message": {"content": reply}, "finish_reason": "stop"}]}

    def json(self) -> Any:
        return self._payload


class _FakeHttpx:
    """Enough of ``httpx`` for the OpenAI-shaped roads; records each post's wait."""

    class TimeoutException(Exception):
        pass

    class RequestError(Exception):
        pass

    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.timeouts: list[float] = []

    def post(self, url: str, **kwargs: Any) -> _FakeResponse:
        self.timeouts.append(kwargs["timeout"])
        return _FakeResponse(self.reply)


def _cleaner(road: str, timeout: float) -> Cleaner:
    if road == PROVIDER_OWN_SERVER:
        return Cleaner("", "m", timeout=timeout, provider=road, address=ADDRESS)
    return Cleaner(FAKE_KEY, "m", timeout=timeout, provider=road)


def _fake_road(monkeypatch: pytest.MonkeyPatch, road: str, reply: str) -> Any:
    if road == PROVIDER_ANTHROPIC:
        fake: Any = _FakeAnthropic(reply)
        monkeypatch.setattr(cleanup, "_import_anthropic", lambda: fake)
    else:
        fake = _FakeHttpx(reply)
        monkeypatch.setattr(cleanup, "_import_httpx", lambda: fake)
    return fake


ROADS = [PROVIDER_ANTHROPIC, PROVIDER_OPENROUTER, PROVIDER_OWN_SERVER]


def test_with_the_default_settings_a_revision_waits_longer_than_a_cleanup() -> None:
    """Break: a revision wait at or under cleanup's default, which the bench
    measured a full-length Swedish page running past (#631), or a default
    ``cleanup_timeout`` raised past the revision's wait without it following."""
    default = Config().cleanup_timeout

    assert revision_timeout(default) == REVISION_TIMEOUT_S > default


@pytest.mark.parametrize("road", ROADS)
def test_a_revision_waits_the_revision_wait(monkeypatch: pytest.MonkeyPatch, road: str) -> None:
    """Break: ``revise`` sent with ``cleanup_timeout``, so a full page fails
    on a clock set for a sentence (#621)."""
    fake = _fake_road(monkeypatch, road, REVISED)

    _cleaner(road, timeout=15.0).revise(TEXT, "byt torsdag mot fredag")

    assert fake.timeouts == [REVISION_TIMEOUT_S]


@pytest.mark.parametrize("road", ROADS)
def test_a_longer_cleanup_timeout_also_lengthens_the_revision(
    monkeypatch: pytest.MonkeyPatch, road: str
) -> None:
    """Break: the revision wait used as a cap, so a user who set
    ``cleanup_timeout`` longer than it gets a revision that gives up sooner
    than the dictation it revises."""
    fake = _fake_road(monkeypatch, road, REVISED)
    longer = REVISION_TIMEOUT_S + 30.0

    _cleaner(road, timeout=longer).revise(TEXT, "byt torsdag mot fredag")

    assert fake.timeouts == [longer]


@pytest.mark.parametrize("road", ROADS)
def test_a_cleanup_still_waits_cleanup_timeout(monkeypatch: pytest.MonkeyPatch, road: str) -> None:
    """Break: the revision's wait leaking into the cleaner as a whole, so a
    dictation's cleanup waits the longer time too."""
    fake = _fake_road(monkeypatch, road, CLEANED)

    _cleaner(road, timeout=15.0).clean(DICTATION, Profile(name="Standard"), language="sv")

    assert fake.timeouts == [15.0]
