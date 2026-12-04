"""An unreachable own server is its own outcome, not a missing key (issue #173).

Before this, a cleaned dictation refused because the own server could not be
reached was logged as ``no_cleanup_key``, so the record and the mirror counted
a stopped server as a missing key and pointed at the wrong repair.  The fakes
are the ones ``tests/test_own_server.py`` and ``tests/test_no_cleanup_key.py``
already use; nothing here reaches a network, a keyring or a model.
"""
from __future__ import annotations

from typing import Any

import pytest

from test_no_cleanup_key import REASON, _run_one_cleaned_dictation
from test_own_server import ADDRESS, _cfg, _FakeHttpx, _Store
from tersio import cleanup, mirror, pipeline, secretstore
from tersio.cleanup import REMEDY_SETUP, CleanupSource, CleanupUnavailable

UNREACHABLE = "cleanup_server_unreachable"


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


def test_a_dictation_with_the_own_server_down_is_logged_as_unreachable(
    server: _FakeHttpx, store: _Store
) -> None:
    server.reachable = False
    answer = CleanupSource(_cfg()).current()
    assert isinstance(answer, CleanupUnavailable)

    outcome, parts, written = _run_one_cleaned_dictation(answer)

    assert outcome == UNREACHABLE
    assert written[0]["outcome"] == UNREACHABLE
    assert parts["presenter"].shown == []
    assert parts["delivery"].pasted == [] and parts["delivery"].copied == []
    assert len(parts["notifier"].said) == 1 and ADDRESS in parts["notifier"].said[0]


def test_a_dictation_with_the_own_server_timing_out_is_logged_as_unreachable(
    server: _FakeHttpx, store: _Store
) -> None:
    def slow(url: str, **kwargs: Any) -> None:
        raise _FakeHttpx.TimeoutException("slow")

    server.get = slow  # type: ignore[method-assign]
    answer = CleanupSource(_cfg()).current()
    assert isinstance(answer, CleanupUnavailable)

    outcome, _, _ = _run_one_cleaned_dictation(answer)

    assert outcome == UNREACHABLE


def test_a_server_that_refuses_the_password_is_still_a_missing_key(
    server: _FakeHttpx, store: _Store
) -> None:
    server.get_status = 401
    answer = CleanupSource(_cfg()).current()
    assert isinstance(answer, CleanupUnavailable)

    outcome, _, _ = _run_one_cleaned_dictation(answer)

    assert outcome == "no_cleanup_key"


def test_no_key_on_a_key_road_is_still_no_cleanup_key() -> None:
    outcome, _, written = _run_one_cleaned_dictation(
        CleanupUnavailable(REASON, REMEDY_SETUP)
    )

    assert outcome == "no_cleanup_key"
    assert written[0]["outcome"] == "no_cleanup_key"


def test_the_kind_is_a_field_with_a_default() -> None:
    assert CleanupUnavailable("why", "what to do").kind == "no_cleanup_key"


def test_the_new_word_is_an_outcome_and_has_a_silent_notice_row() -> None:
    assert UNREACHABLE in pipeline.OUTCOMES
    assert pipeline.OUTCOME_NOTICE[UNREACHABLE] is None


def test_the_mirror_counts_the_new_word_as_nothing_to_judge_and_not_as_a_key() -> None:
    assert UNREACHABLE in mirror.NOTHING_TO_JUDGE
    assert "no_cleanup_key" in mirror.NOTHING_TO_JUDGE
