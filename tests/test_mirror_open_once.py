"""Issue #195: clicking the mirror item opens the page once, whatever xdg-open exits with.

``xdg-open`` can exit non-zero after it has already handed the page to the
browser, and a scope refused by systemd looks the same from outside: a non-zero
exit.  The opener therefore never decides by that exit code whether to try
again.  It asks first, with a harmless command in a scope, whether a scope can
be made at all, and then runs ``xdg-open`` exactly once.

Every test replaces ``mirror._spawn``, so no real process starts and no real
browser opens.
"""
from __future__ import annotations

import logging
import subprocess
from pathlib import Path

import pytest

from tersio import mirror

PAGE = Path("/state/mirror.html")


class _FakeProcess:
    def __init__(self, code: int | None) -> None:
        self._code = code

    def wait(self, timeout: float | None = None) -> int:
        if self._code is None:
            raise subprocess.TimeoutExpired("fake", timeout or 0)
        return self._code


class _Machine:
    """Stands where ``subprocess.Popen`` is, answering by what was asked.

    *scope_probe* is what the harmless command run in a scope does (``0`` works,
    anything else is a refusal, an exception class is raised by the launcher);
    *xdg_open* is the exit code of ``xdg-open`` itself.  Every launch is recorded.
    """

    def __init__(
        self,
        *,
        scope_probe: int | None | type[Exception] = 0,
        xdg_open: int | None | type[Exception] = 0,
    ) -> None:
        self.scope_probe = scope_probe
        self.xdg_open = xdg_open
        self.launched: list[list[str]] = []
        #: The launches that actually started a process (a missing program starts none).
        self.started: list[list[str]] = []

    def __call__(self, argv: list[str], **_kwargs: object) -> _FakeProcess:
        self.launched.append(list(argv))
        scoped = argv[0] == "systemd-run"
        if scoped and argv[-1] != str(PAGE):
            answer = self.scope_probe  # a harmless command in a scope
        else:
            answer = self.xdg_open
            if scoped and isinstance(self.scope_probe, type):
                answer = self.scope_probe  # the launcher itself is missing
        if isinstance(answer, type):
            raise answer()
        self.started.append(list(argv))
        return _FakeProcess(answer)

    @property
    def opens(self) -> list[list[str]]:
        """Every process that was started to open the page."""
        return [argv for argv in self.started if argv[-1] == str(PAGE)]


def _use(monkeypatch: pytest.MonkeyPatch, machine: _Machine) -> _Machine:
    monkeypatch.setattr(mirror, "_spawn", machine)
    return machine


def test_a_scope_that_works_and_an_xdg_open_that_fails_opens_once_and_names_the_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    machine = _use(monkeypatch, _Machine(scope_probe=0, xdg_open=1))

    with pytest.raises(mirror.MirrorError, match=str(PAGE)):
        mirror.xdg_open(PAGE)

    assert len(machine.opens) == 1


def test_a_refused_scope_runs_one_plain_xdg_open_and_says_what_was_given_up(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    machine = _use(monkeypatch, _Machine(scope_probe=1, xdg_open=0))

    with caplog.at_level(logging.WARNING):
        mirror.xdg_open(PAGE)

    assert machine.opens == [["xdg-open", str(PAGE)]]
    assert any("control group of its own" in r.message for r in caplog.records)


def test_a_missing_systemd_run_runs_one_plain_xdg_open_and_says_what_was_given_up(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    machine = _use(monkeypatch, _Machine(scope_probe=FileNotFoundError, xdg_open=0))

    with caplog.at_level(logging.WARNING):
        mirror.xdg_open(PAGE)

    assert machine.opens == [["xdg-open", str(PAGE)]]
    assert any("control group of its own" in r.message for r in caplog.records)


def test_a_working_scope_and_a_successful_xdg_open_is_one_call_and_no_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    machine = _use(monkeypatch, _Machine(scope_probe=0, xdg_open=0))

    mirror.xdg_open(PAGE)

    assert len(machine.opens) == 1
    assert machine.opens[0][:3] == ["systemd-run", "--user", "--scope"]
    assert machine.opens[0][-2:] == ["xdg-open", str(PAGE)]


def test_the_scope_is_asked_about_before_xdg_open_is_started(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    machine = _use(monkeypatch, _Machine())

    mirror.xdg_open(PAGE)

    probe, opening = machine.launched
    assert probe[:3] == ["systemd-run", "--user", "--scope"]
    assert "xdg-open" not in probe
    assert opening[-2:] == ["xdg-open", str(PAGE)]


def test_the_probes_scope_name_never_begins_with_app_either(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    machine = _use(monkeypatch, _Machine())

    mirror.xdg_open(PAGE)

    for argv in machine.launched:
        (unit,) = [a for a in argv if a.startswith("--unit=")]
        assert not unit.removeprefix("--unit=").startswith("app-")


def test_a_refused_scope_and_a_failing_plain_xdg_open_is_one_call_and_an_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    machine = _use(monkeypatch, _Machine(scope_probe=1, xdg_open=3))

    with pytest.raises(mirror.MirrorError, match=str(PAGE)):
        mirror.xdg_open(PAGE)

    assert len(machine.opens) == 1


def test_a_missing_plain_xdg_open_is_an_error_naming_the_page_after_one_try(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    machine = _use(monkeypatch, _Machine(scope_probe=1, xdg_open=FileNotFoundError))

    with pytest.raises(mirror.MirrorError, match="xdg-open is not installed"):
        mirror.xdg_open(PAGE)

    # A program that is not installed starts no process, so count the attempts.
    attempts = [argv for argv in machine.launched if argv[-1] == str(PAGE)]
    assert attempts == [["xdg-open", str(PAGE)]]
