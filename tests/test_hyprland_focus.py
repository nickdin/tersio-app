"""Which window has focus on Hyprland, read by ``stableId`` (GitHub issue #99).

Every way the reading can fail is ``None``: *unknown is not changed*.
"""
from __future__ import annotations

import asyncio
import json
import logging

import pytest

from tersio.desktop import Window
from tersio.desktop.hyprland.focus import FocusGuard
from tersio.desktop.hyprland.ipc import HyprlandUnanswered


def _window(**overrides: object) -> str:
    fields = {
        "address": "0x55d0c0ffee00",
        "class": "firefox",
        "title": "Inbox",
        "stableId": "1a",
    }
    fields.update(overrides)
    return json.dumps(fields)


def _answering(*answers: str | Exception):  # noqa: ANN202
    queue = list(answers)
    asked: list[str] = []

    async def request(command: str) -> str:
        asked.append(command)
        answer = queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    request.asked = asked  # type: ignore[attr-defined]
    return request


def test_the_window_is_identified_by_its_stable_id_not_its_address() -> None:
    request = _answering(_window())

    window = asyncio.run(FocusGuard(request=request).current())

    assert window == Window("1a")
    assert window.resource_class == "firefox"
    assert window.caption == "Inbox"
    assert request.asked == ["j/activewindow"]  # type: ignore[attr-defined]


def test_a_window_whose_address_was_reused_is_still_a_different_window() -> None:
    guard = FocusGuard(request=_answering(_window(stableId="1a"), _window(stableId="2b")))

    before = asyncio.run(guard.current())
    after = asyncio.run(guard.current())

    assert before != after


def test_a_changed_title_is_the_same_window() -> None:
    guard = FocusGuard(request=_answering(_window(title="a"), _window(title="ab")))

    assert asyncio.run(guard.current()) == asyncio.run(guard.current())


def test_nothing_focused_is_unknown() -> None:
    assert asyncio.run(FocusGuard(request=_answering("{}")).current()) is None


@pytest.mark.parametrize(
    "answer",
    [
        HyprlandUnanswered("Hyprland did not answer"),
        "not json",
        "[]",
        _window(stableId=""),
        _window(stableId=7),
        json.dumps({"class": "firefox"}),
    ],
)
def test_every_failed_reading_is_unknown_and_said(
    answer: str | Exception, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        assert asyncio.run(FocusGuard(request=_answering(answer)).current()) is None
    assert "without the focus guard" in caplog.text


def test_a_bug_is_not_disguised_as_an_unknown_window() -> None:
    with pytest.raises(ZeroDivisionError):
        asyncio.run(FocusGuard(request=_answering(ZeroDivisionError())).current())


def test_starting_proves_a_reading_and_turns_the_guard_on(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO):
        assert asyncio.run(FocusGuard(request=_answering(_window())).start()) is True
    assert "focus guard on" in caplog.text


def test_nothing_focused_at_start_up_still_turns_the_guard_on() -> None:
    assert asyncio.run(FocusGuard(request=_answering("{}")).start()) is True


def test_a_hyprland_that_cannot_be_asked_at_start_up_leaves_the_guard_off_and_says_so(
    caplog: pytest.LogCaptureFixture,
) -> None:
    guard = FocusGuard(request=_answering(HyprlandUnanswered("no socket")))
    with caplog.at_level(logging.WARNING):
        assert asyncio.run(guard.start()) is False
    assert "focus guard is OFF" in caplog.text
    assert "no socket" in caplog.text


def test_an_unreadable_answer_at_start_up_leaves_the_guard_off() -> None:
    assert asyncio.run(FocusGuard(request=_answering("not json")).start()) is False


def test_closing_leaves_nothing_behind_and_asks_nothing() -> None:
    request = _answering()
    asyncio.run(FocusGuard(request=request).close())
    assert request.asked == []  # type: ignore[attr-defined]
