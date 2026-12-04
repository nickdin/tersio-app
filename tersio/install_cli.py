"""The Python half of ``./install.sh`` — the steps a shell script should not do itself.

    .venv/bin/python -m tersio.install_cli <step>

``install.sh`` (GitHub issue #141, ADR-0009) is a shell script because it runs
before the environment exists.  Once the environment does exist, four steps are
better asked of Tersio's own code than re-derived in shell, and each is one
subcommand here:

``models``
    Make sure the Whisper models ``config.json`` names are on disk, downloading
    the ones that are not, announced on the terminal through
    :class:`tersio.transcribe.TerminalFetchReporter` (issue #138).  A model
    already cached is reported and left alone, so this is also the check.  It
    downloads without loading: a model in memory is a gigabyte the install does
    not need.  ``models --report-fetched`` exits :data:`EXIT_FETCHED` (5) instead
    of 0 when it downloaded something, so the script can say it changed a machine.

``setup-state``
    Say whether ``./run.sh setup`` has already left Tersio able to clean —
    exit 0 when a cleaning engine has what it needs, 1 when it has not.  It
    asks :func:`tersio.cleanup.build_cleaner`, which reads the configuration
    and the secret store and **reaches no network**, so an own-server address
    is not called by an install.  This is what lets a second run of the
    install skip the questions.

``running``
    Whether a Tersio already holds the desktop — exit 0 yes, 1 no, 2 the bus
    would not say.  Asked before starting one because a second Tersio refuses
    itself and says so on a card that stays, which an install must not cause
    just by being run twice.  Unknown is *not running*: the same rule as
    :mod:`tersio.single_instance`.

``forget-secrets``
    Delete every secret ``setup`` can have stored, then say where the record
    and the settings are and that they were left.  **It never touches either.**
    The record (``~/.local/state/tersio``) is the one thing that cannot be
    re-made (ADR-0009, the fourth line).

Nothing here names a desktop: which desktop's hotkey lines are printed is the
script's business, and the lines come from the desktop layer's own entry point.
"""
from __future__ import annotations

import asyncio
import logging
import sys
from collections.abc import Callable, Sequence

from tersio import config, emplog, secretstore
from tersio.cleanup import (
    ENV_VAR_BY_PROVIDER,
    OWN_SERVER_PASSWORD_VARIABLE,
    CredentialError,
    build_cleaner,
)
from tersio.exception_text import exception_text
from tersio.transcribe import FetchReporter, TerminalFetchReporter

logger = logging.getLogger("tersio")

EXIT_OK = 0
EXIT_NO = 1
#: The question could not be answered.  Distinct from "no" because the caller
#: decides what an unknown answer means, and for ``running`` it means start.
EXIT_UNKNOWN = 2
#: A model could not be downloaded, or the secret store could not be asked.
EXIT_FAILED = 4
#: ``models --report-fetched`` only: every model is on disk and at least one was
#: downloaded just now.  Lets ``install.sh`` count the download as a change.
EXIT_FETCHED = 5

#: Every secret ``./run.sh setup`` can have written: one API key per key road
#: and the own server's password.  Listed from the same table the cleanup reads
#: its keys by, so a third road added there is removed here without a second
#: edit.
SECRET_VARIABLES: tuple[str, ...] = (
    *ENV_VAR_BY_PROVIDER.values(),
    OWN_SERVER_PASSWORD_VARIABLE,
)


# ---------------------------------------------------------------------------
# The models
# ---------------------------------------------------------------------------


def _import_download_model() -> Callable[..., object]:
    """``faster_whisper``'s own downloader, with the byte-by-byte bar switched back on.

    A seam in the shape of the other ``_import_*`` functions: the tests replace
    it, so no test reaches the network or a cache.

    ``faster_whisper.utils.download_model`` hands ``huggingface_hub`` a disabled
    bar (``disabled_tqdm``, read from its own module at call time), so on its own
    ~2 GB shows nothing between the reporter's two lines.  #141 asks for progress
    on the terminal, so for the length of one call that name points at
    ``huggingface_hub``'s own bar, and is put back afterwards: Tersio's start-up
    download keeps the quiet one.
    """
    import faster_whisper.utils  # noqa: PLC0415
    from huggingface_hub.utils import tqdm as hub_tqdm  # noqa: PLC0415

    quiet_download = faster_whisper.utils.download_model

    def download_with_progress(*args: object, **kwargs: object) -> object:
        quiet_bar = faster_whisper.utils.disabled_tqdm
        faster_whisper.utils.disabled_tqdm = hub_tqdm
        try:
            return quiet_download(*args, **kwargs)
        finally:
            faster_whisper.utils.disabled_tqdm = quiet_bar

    return download_with_progress


def _is_a_cache_miss(exc: Exception) -> bool:
    """Whether *exc* means "the model is not on disk", as opposed to anything else."""
    try:
        from huggingface_hub.errors import LocalEntryNotFoundError  # noqa: PLC0415
    except ImportError:
        return False
    return isinstance(exc, LocalEntryNotFoundError)


def ensure_models(
    names: Sequence[str],
    *,
    reporter: FetchReporter,
    stream=None,
    download_model: Callable[..., object] | None = None,
) -> bool:
    """Make every model in *names* available locally; return whether all are.

    A name that appears twice is fetched once.  A model on disk gets one line
    saying so; a model that is not is announced through *reporter* before the
    first byte is asked for, which is the whole of ADR-0005's "announced".
    """
    out = stream if stream is not None else sys.stdout
    fetch = download_model if download_model is not None else _import_download_model()
    ok = True
    for name in dict.fromkeys(names):
        try:
            fetch(name, local_files_only=True)
        except Exception as exc:  # noqa: BLE001 — told apart just below
            if not _is_a_cache_miss(exc):
                reporter.failed(name, str(exc))
                ok = False
                continue
        else:
            print(f"The speech model {name} is already downloaded.", file=out, flush=True)
            continue

        reporter.fetching(name)
        try:
            fetch(name)
        except Exception as exc:  # noqa: BLE001 — the reason is the report
            reporter.failed(name, str(exc))
            ok = False
        else:
            reporter.fetched(name)
    return ok


class _CountingReporter(TerminalFetchReporter):
    """The terminal reporter, remembering whether a download finished."""

    def __init__(self, stream=None) -> None:
        super().__init__(stream=stream)
        self.fetched_any = False

    def fetched(self, model_id: str) -> None:
        self.fetched_any = True
        super().fetched(model_id)


def _models(*, report_fetched: bool = False) -> int:
    cfg = config.Config.load()
    names = (cfg.whisper_model_detecting, cfg.whisper_model_swedish)
    reporter = _CountingReporter(stream=sys.stdout)
    if not ensure_models(names, reporter=reporter):
        return EXIT_FAILED
    return EXIT_FETCHED if report_fetched and reporter.fetched_any else EXIT_OK


# ---------------------------------------------------------------------------
# Has setup been done
# ---------------------------------------------------------------------------


def _setup_state() -> int:
    cfg = config.Config.load()
    try:
        build_cleaner(cfg)
    except CredentialError as exc:
        print(f"Cleaned dictation is not set up yet: {exc}")
        return EXIT_NO
    print(f"Cleaned dictation is set up (engine: {cfg.cleanup_provider}).")
    return EXIT_OK


# ---------------------------------------------------------------------------
# Is Tersio running
# ---------------------------------------------------------------------------


async def _import_session_bus() -> object:
    """Connect to the session bus.  A seam, for the tests."""
    from dbus_fast.aio import MessageBus  # noqa: PLC0415

    return await MessageBus().connect()


async def is_running(*, connect: Callable[[], object] | None = None) -> bool | None:
    """Whether the name that says "a Tersio is here" has an owner; ``None`` if unknown.

    Asks the same name :mod:`tersio.single_instance` takes, without taking it.
    Every way the question can fail is ``None``, and it never raises.
    """
    from tersio import busname, single_instance  # noqa: PLC0415

    connect = connect if connect is not None else _import_session_bus
    try:
        bus = await asyncio.wait_for(connect(), timeout=busname.CALL_TIMEOUT_S)
        try:
            return await busname.has_owner(bus, single_instance.SERVICE_NAME)
        finally:
            disconnect = getattr(bus, "disconnect", None)
            if disconnect is not None:
                disconnect()
    except Exception as exc:  # noqa: BLE001 — unknown is not "no"
        logger.debug(
            "could not ask the bus whether Tersio runs: %s", exception_text(exc)
        )
        return None


def _running() -> int:
    answer = asyncio.run(is_running())
    if answer is None:
        print("The session bus did not say whether Tersio is running.")
        return EXIT_UNKNOWN
    print("Tersio is running." if answer else "Tersio is not running.")
    return EXIT_OK if answer else EXIT_NO


# ---------------------------------------------------------------------------
# Leaving
# ---------------------------------------------------------------------------


def forget_secrets(*, service: secretstore.SecretService | None = None, stream=None) -> int:
    """Delete every stored secret, then say where the record and settings stay.

    The store is asked about each variable even after one fails, so one locked
    answer does not leave the others behind unmentioned; the exit code is
    :data:`EXIT_FAILED` if any could not be removed.
    """
    out = stream if stream is not None else sys.stdout
    failed = False
    for variable in SECRET_VARIABLES:
        try:
            removed = secretstore.delete(variable, service=service)
        except secretstore.SecretStoreError as exc:
            print(f"Could not remove {variable} from the secret store: {exc}", file=out)
            failed = True
            continue
        if removed:
            print(f"Removed {variable} from the desktop secret store.", file=out)
        else:
            print(f"No {variable} was stored.", file=out)
    record = emplog.log_path().parent
    settings = config.config_path()
    print(f"Left in place: your record of dictations, in {record}", file=out)
    print(f"Left in place: your settings, in {settings}", file=out)
    return EXIT_FAILED if failed else EXIT_OK


# ---------------------------------------------------------------------------


_STEPS: dict[str, Callable[[], int]] = {
    "models": _models,
    "setup-state": _setup_state,
    "running": _running,
    "forget-secrets": lambda: forget_secrets(),
}


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args == ["models", "--report-fetched"]:
        return _models(report_fetched=True)
    if len(args) != 1 or args[0] not in _STEPS:
        print(f"usage: python -m tersio.install_cli {{{'|'.join(_STEPS)}}}", file=sys.stderr)
        return 64
    return _STEPS[args[0]]()


__all__ = ["SECRET_VARIABLES", "ensure_models", "forget_secrets", "is_running", "main"]


if __name__ == "__main__":
    sys.exit(main())
