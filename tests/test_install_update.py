"""Updating over a running Tersio (finding #239 against ticket #143).

``./install.sh`` step 8 finds a Tersio already running and starts nothing, so an
update leaves the old code dictating.  The script has to say so, and say how to
get the new code running.  Run against ``tests/installsandbox.py``'s fake
toolchain, with the running check answering "running".
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests import installsandbox
from tests.installsandbox import Sandbox


@pytest.fixture(scope="module")
def tools(tmp_path_factory) -> Path:
    return installsandbox.system_tools(tmp_path_factory.mktemp("system-bin"))


@pytest.fixture
def sandbox(tmp_path: Path, tools: Path) -> Sandbox:
    return Sandbox(tmp_path, tools)


def test_a_running_tersio_is_told_to_be_quit_and_started_again_to_update(
    sandbox: Sandbox,
) -> None:
    result = sandbox.run(FAKE_RUNNING="0")

    assert "Tersio: found running." in result.stdout
    assert "started before this install" in result.stdout
    assert "Quit" in result.stdout
    assert "next login" in result.stdout


def test_no_tersio_running_means_no_restart_advice(sandbox: Sandbox) -> None:
    result = sandbox.run(FAKE_RUNNING="1")

    assert "started before this install" not in result.stdout
