"""Fixes to the own-server road that wave 1's reviews asked for.

GitHub issue #131 built the road; findings #158, #160 and #164 are what its
two reviews found wrong.  Everything here drives a fake ``httpx`` and a fake
secret store -- nothing reaches a network, a keyring or a model.
"""
from __future__ import annotations

import pytest

from test_own_server import ADDRESS, _cfg, _FakeHttpx, _Store
from tersio import cleanup, secretstore
from tersio.cleanup import (
    OWN_SERVER_PASSWORD_VARIABLE,
    Cleaner,
    CleanupSource,
    CleanupUnavailable,
)


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> _FakeHttpx:
    fake = _FakeHttpx()
    monkeypatch.setattr(cleanup, "_import_httpx", lambda: fake)
    return fake


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> _Store:
    made = _Store()
    monkeypatch.setattr(secretstore, "_import_secret_service", lambda: made)
    return made


def _sent_password(server: _FakeHttpx) -> str:
    """The password the newest reachability request carried."""
    return server.gets[-1]["headers"].get("Authorization", "")


# ---------------------------------------------------------------------------
# Finding #158 -- the password road
# ---------------------------------------------------------------------------


def test_a_refused_password_is_not_remembered_until_restart(
    server: _FakeHttpx, store: _Store
) -> None:
    """Replace a wrong password in the keyring and the next ask sends the new one.

    If the wrong one stayed cached, the second ask would send it again.
    """
    store.items[OWN_SERVER_PASSWORD_VARIABLE] = "wrong-password"
    server.get_status = 401
    source = CleanupSource(_cfg())
    assert isinstance(source.current(), CleanupUnavailable)
    assert _sent_password(server) == "Bearer wrong-password"

    store.items[OWN_SERVER_PASSWORD_VARIABLE] = "right-password"
    server.get_status = 200
    answer = source.current()

    assert isinstance(answer, Cleaner)
    assert _sent_password(server) == "Bearer right-password"


def test_the_refusal_remedy_names_a_step_the_user_can_take_today(
    server: _FakeHttpx, store: _Store
) -> None:
    """The remedy names ``./run.sh setup``, the one command that stores this password.

    Before GitHub issue #132 nothing could store it, so the remedy spelled out
    the keyring's item names; setup asks for the password as part of choosing
    the own server, so the step the user can take is that command.
    """
    server.get_status = 403
    answer = CleanupSource(_cfg()).current()

    assert isinstance(answer, CleanupUnavailable)
    assert ADDRESS in answer.reason
    assert cleanup.SETUP_COMMAND in answer.remedy
    assert "own server" in answer.remedy
    assert "secret-tool" not in answer.remedy


def test_a_keyring_nobody_could_ask_reads_as_that_not_as_a_missing_password(
    server: _FakeHttpx, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _Locked:
        def read(self, attributes: dict[str, str]) -> str | None:
            raise secretstore.SecretStoreError("the keyring is locked")

    monkeypatch.setattr(secretstore, "_import_secret_service", lambda: _Locked())
    server.get_status = 401
    answer = CleanupSource(_cfg()).current()

    assert isinstance(answer, CleanupUnavailable)
    assert "the keyring is locked" in answer.reason
    assert "keyring" in answer.remedy.lower()
    assert "Store the password" not in answer.remedy


# ---------------------------------------------------------------------------
# Finding #160 -- the bench on the own-server road
# ---------------------------------------------------------------------------


def test_the_bench_builds_an_own_server_cleaner_pointed_at_the_address(
    store: _Store,
) -> None:
    from scripts import bench_cleanup

    cleaner = bench_cleanup.build_cleaner("the-benched-model", _cfg())

    assert cleaner._provider == cleanup.PROVIDER_OWN_SERVER
    assert cleaner._address == ADDRESS
    assert cleaner._model == "the-benched-model"


def test_the_refusal_of_an_unknown_provider_lists_only_roads_that_have_a_key() -> None:
    with pytest.raises(cleanup.CredentialError) as raised:
        cleanup.env_var_for("nonsense")

    assert cleanup.PROVIDER_OWN_SERVER not in str(raised.value)


# ---------------------------------------------------------------------------
# Finding #164 -- the own server down, through a dictation
# ---------------------------------------------------------------------------


def test_a_cleaned_dictation_with_the_own_server_down_delivers_nothing_and_names_the_address(
    server: _FakeHttpx, store: _Store
) -> None:
    """Per dictation, through the pipeline: the source's answer is what it is handed."""
    from test_no_cleanup_key import _run_one_cleaned_dictation

    server.reachable = False
    answer = CleanupSource(_cfg()).current()
    assert isinstance(answer, CleanupUnavailable)

    outcome, parts, written = _run_one_cleaned_dictation(answer)

    assert outcome == "cleanup_server_unreachable"
    assert parts["presenter"].shown == []
    assert parts["delivery"].pasted == []
    assert parts["delivery"].copied == []
    assert len(parts["notifier"].said) == 1
    assert ADDRESS in parts["notifier"].said[0]
    assert server.posts == [], "a server that did not answer was sent no text"
