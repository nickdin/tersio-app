"""A message about a library that cannot be imported ends on the running road's remedy (#511).

On the script road a missing library is fixed from the clone's own environment
(``.venv/bin/pip install -r requirements.txt``).  On the package road there is
no ``.venv`` and no ``pip``: the package carries the library, so the sealed copy
is broken and the remedy is the package's rebuild command.  ``tersio.road``
holds both sentences (``missing_library_remedy``); each of the six messages --
faster-whisper, av, the secret store's D-Bus client, the Anthropic SDK, httpx in
the chat request and httpx in the own-server check -- ends on it.

Each test builds the road the way ``tests/test_road_commands.py`` does (the code
in ``<root>/app/tersio/`` and a ``PACKAGE`` file for the package, a plain clone
folder otherwise), makes the import fail, and calls the code.

**The break these tests forbid** is putting an old message back: ``Run: pip
install httpx`` / ``Run: pip install anthropic`` on either road, or
``.venv/bin/pip install -r requirements.txt`` on the package road.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Callable

import numpy as np
import pytest

from tersio import cleanup, resample, road, secretstore, transcribe

SCRIPT_SENTENCE = "Run: .venv/bin/pip install -r requirements.txt"

#: ``conftest.py`` replaces ``secretstore._import_secret_service`` for every test
#: (the secret-store wall); the function under test is the real one, taken here
#: at import, before any test's fixture has run.
_REAL_IMPORT_SECRET_SERVICE = secretstore._import_secret_service


def _package_road(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "package"
    (root / "app" / "tersio").mkdir(parents=True)
    (root / road.MARKER).write_text("")
    here = root / "app" / "tersio" / "road.py"
    here.write_text("")
    monkeypatch.setattr(road, "__file__", str(here))


def _script_road(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = tmp_path / "clone" / "tersio"
    folder.mkdir(parents=True)
    (tmp_path / "clone" / "run.sh").write_text("")
    # A clone whose environment has its own pip (#516): without one the sentence
    # names uv's command instead.
    (tmp_path / "clone" / ".venv" / "bin").mkdir(parents=True)
    (tmp_path / "clone" / ".venv" / "bin" / "pip").write_text("")
    here = folder / "road.py"
    here.write_text("")
    monkeypatch.setattr(road, "__file__", str(here))


def _refuse(name: str) -> Callable[[], object]:
    def refuse() -> object:
        raise ImportError(f"No module named {name!r}")

    return refuse


# --- each of the six messages: the failing import, then the message ----------


def _faster_whisper(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setitem(sys.modules, "faster_whisper", None)
    with pytest.raises(transcribe.TranscriberError) as raised:
        transcribe.Transcriber("some/model", language="sv")
    return str(raised.value)


def _av(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(resample, "_import_av", _refuse("av"))
    with pytest.raises(resample.ResampleError) as raised:
        resample.to_rate(np.zeros(48000, dtype=np.float32), 48000, 16000)
    return str(raised.value)


def _secret_store_client(monkeypatch: pytest.MonkeyPatch) -> str:
    import tersio

    # ``from tersio import secretstore_dbus`` finds an attribute already set by
    # an earlier import before it looks at ``sys.modules``.
    monkeypatch.delattr(tersio, "secretstore_dbus", raising=False)
    monkeypatch.setitem(sys.modules, "tersio.secretstore_dbus", None)
    with pytest.raises(secretstore.SecretStoreError) as raised:
        _REAL_IMPORT_SECRET_SERVICE()
    return str(raised.value)


def _anthropic_sdk(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(cleanup, "_import_anthropic", _refuse("anthropic"))
    cleaner = cleanup.Cleaner("sk-ant-x", "a-model", provider=cleanup.PROVIDER_ANTHROPIC)
    with pytest.raises(cleanup.CleanerError) as raised:
        cleaner._call_anthropic("system", "user")
    return str(raised.value)


def _httpx_in_the_chat_request(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(cleanup, "_import_httpx", _refuse("httpx"))
    cleaner = cleanup.Cleaner(
        "sk-or-x", "a-model", provider=cleanup.PROVIDER_OPENROUTER
    )
    with pytest.raises(cleanup.CleanerError) as raised:
        cleaner._post_chat(
            "https://example.invalid/chat", {}, "system", "user",
            who="OpenRouter", unreachable="unreachable",
        )
    return str(raised.value)


def _httpx_in_the_own_server_check(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(cleanup, "_import_httpx", _refuse("httpx"))
    cleaner = cleanup.Cleaner(
        "", "a-model", provider=cleanup.PROVIDER_OWN_SERVER, address="http://10.0.0.1:8000"
    )
    unavailable = cleanup.check_own_server(cleaner)
    assert unavailable is not None
    # The check's two sentences: the reason names the import error, the remedy
    # is the road's sentence and nothing else.
    assert "httpx is not installed" in unavailable.reason
    return unavailable.remedy


SIX_MESSAGES = [
    pytest.param(_faster_whisper, id="faster-whisper"),
    pytest.param(_av, id="av"),
    pytest.param(_secret_store_client, id="secret-store-client"),
    pytest.param(_anthropic_sdk, id="anthropic-sdk"),
    pytest.param(_httpx_in_the_chat_request, id="httpx-chat-request"),
    pytest.param(_httpx_in_the_own_server_check, id="httpx-own-server-check"),
]

#: Words that only a source clone has; a package user cannot run any of them.
CLONE_ONLY = (".venv/bin/", "pip install", "./run.sh", "./install.sh")


@pytest.mark.parametrize("message", SIX_MESSAGES)
def test_on_the_script_road_the_message_ends_on_the_requirements_command(
    message: Callable[[pytest.MonkeyPatch], str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Shown red by the old message: a bare ``pip install httpx`` or ``anthropic``
    is not the clone's command, and the three cleanup messages carried it."""
    _script_road(tmp_path, monkeypatch)
    text = message(monkeypatch)
    assert text.endswith(SCRIPT_SENTENCE), text
    assert "pip install anthropic" not in text
    assert "pip install httpx" not in text


@pytest.mark.parametrize("message", SIX_MESSAGES)
def test_on_the_package_road_the_message_names_the_rebuild_and_no_clone_command(
    message: Callable[[pytest.MonkeyPatch], str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Shown red by the old message: ``.venv/bin/pip …`` and ``pip install …``
    name a folder and a program the package road does not have."""
    _package_road(tmp_path, monkeypatch)
    text = message(monkeypatch)
    assert text.endswith(road.missing_library_remedy()), text
    assert road.PACKAGE_REBUILD_COMMAND in text
    for clone_only in CLONE_ONLY:
        assert clone_only not in text, f"{clone_only!r} in {text!r}"


# --- the sentences themselves -------------------------------------------------


def test_the_remedy_is_read_when_asked_not_held_from_import(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A remedy held from import time would keep the first road's words after the
    road changed underneath it.  Turns red if ``missing_library_remedy`` in
    ``tersio/road.py`` is replaced by a constant computed when the module loads."""
    _script_road(tmp_path, monkeypatch)
    assert road.missing_library_remedy() == SCRIPT_SENTENCE
    _package_road(tmp_path, monkeypatch)
    assert road.PACKAGE_REBUILD_COMMAND in road.missing_library_remedy()
    assert road.missing_library_remedy() != SCRIPT_SENTENCE


def test_an_unreadable_road_gets_the_script_roads_sentence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unknown is not package: a failed reading must not tell a clone to rebuild.
    Turns red if ``missing_library_remedy`` in ``tersio/road.py`` lets an
    ``OSError`` from reading the road escape, or answers the package sentence
    when the reading fails."""

    def refuse(self: Path, *args: object, **kwargs: object) -> Path:
        raise OSError("cannot resolve")

    monkeypatch.setattr(Path, "resolve", refuse)
    assert road.missing_library_remedy() == SCRIPT_SENTENCE


def test_the_rebuild_command_has_one_home_and_the_cannot_draw_sentence_reads_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second spelling of the rebuild command in ``cannot_draw_remedy`` would let
    the two sentences drift apart.  Turns red if either sentence in
    ``tersio/road.py`` spells the command out instead of reading
    ``PACKAGE_REBUILD_COMMAND``, or if ``cannot_draw_remedy`` names it twice."""
    assert road.PACKAGE_REBUILD_COMMAND == "yay -S tersio"
    _package_road(tmp_path, monkeypatch)
    assert road.PACKAGE_REBUILD_COMMAND in road.cannot_draw_remedy()
    assert road.PACKAGE_REBUILD_COMMAND in road.missing_library_remedy()
    assert road.cannot_draw_remedy().count(road.PACKAGE_REBUILD_COMMAND) == 1


def test_the_package_sentence_says_the_sealed_copy_is_broken(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The package user is told what is wrong, not only what to type.  Turns red if
    the package sentence in ``missing_library_remedy`` (``tersio/road.py``) is cut
    down to the bare rebuild command."""
    _package_road(tmp_path, monkeypatch)
    assert "sealed copy" in road.missing_library_remedy()
