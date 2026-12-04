"""The log records the language set the router acted on (GitHub issue #113).

``allowed_languages`` on a log line is one of the two fields a later reading
divides by, so it has to count what the router actually did.  The router
lower-cases and de-duplicates the configured list at start-up; the log used to
copy the raw configuration instead, so ``["SV", "sv", " en "]`` wrote three
entries for a set the router treated as two.

The test calls ``daemon._load_the_models`` directly, which builds the real
router over fake passes; the real pipeline then writes the line from the same
``Config``.  It does not start the daemon.
"""

from __future__ import annotations

import asyncio
import functools

from tersio import daemon
from tersio.config import Config
from tersio.route import RoutedTranscriber
from tests.test_pipeline import _run
from tests.test_route import FakePass


def _start_up_with(monkeypatch, languages: list[str]) -> Config:  # noqa: ANN001
    """Load the models for a config naming *languages*; hand the config back."""
    ready = {
        "detecting/model": FakePass("hej", language="sv", model="detecting/model"),
        "swedish/model": FakePass("hej", language="sv", model="swedish/model"),
    }
    monkeypatch.setattr(
        daemon,
        "RoutedTranscriber",
        functools.partial(
            RoutedTranscriber,
            build=lambda model_id, language: ready[model_id],  # noqa: ARG005
        ),
    )
    cfg = Config._defaults()
    cfg.whisper_model_detecting = "detecting/model"
    cfg.whisper_model_swedish = "swedish/model"
    cfg.allowed_languages = languages

    async def start() -> None:
        async def close_card(card_id: int) -> None:  # noqa: ARG001
            return None

        await asyncio.to_thread(
            daemon._load_the_models,
            cfg,
            object(),
            asyncio.get_running_loop(),
            close_card,
        )

    asyncio.run(start())
    return cfg


def test_a_mixed_case_config_with_duplicates_writes_the_one_list_the_router_acted_on(
    monkeypatch,  # noqa: ANN001
) -> None:
    cfg = _start_up_with(monkeypatch, ["SV", "sv", " en "])

    _outcome, _parts, written = _run(cfg=cfg)

    assert written[0]["allowed_languages"] == ["sv", "en"]


def test_no_configured_languages_still_writes_an_empty_list(monkeypatch) -> None:  # noqa: ANN001
    cfg = _start_up_with(monkeypatch, [])

    _outcome, _parts, written = _run(cfg=cfg)

    assert written[0]["allowed_languages"] == []
