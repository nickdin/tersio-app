"""Speak a sentence, see what Whisper heard.

Run it with::

    .venv/bin/python -m tersio.dictate_cli

Enter starts the recording, Enter stops it, and the transcription is printed.
The model stays loaded between rounds, so one session can go through a dozen
sentences without paying the load time again — which is the point: judging
Swedish accuracy needs several sentences, not one.

This is the phase's whole user interface on purpose.  There is no hotkey here
and no delivery into another window — those are :mod:`tersio.desktop`'s hotkeys and
delivery, and Phase 5 is where the two halves meet.

Nothing here reaches the network.  The model is read from a local cache, and
:mod:`tersio.transcribe` opens no connection.

**With ``--mode`` it goes through the whole pipeline instead** (GitHub issue
#298): the same two-model routing as the hotkeys, the cleanup, the guards and a
line in the record, in ``raw``, ``cleaned`` or ``translated`` mode, so the
translated mode can be driven without a hotkey::

    .venv/bin/python -m tersio.dictate_cli --mode translated            # microphone
    .venv/bin/python -m tersio.dictate_cli --mode translated --wav a.wav # a recording

``--wav`` takes the kind of file :mod:`tersio.audiostore` keeps (16 kHz, 16-bit,
mono) and runs one dictation.  **That reaches the cleanup engine** — the
transcribed text goes to the provider the configuration names, in the cleaned
and translated modes — and **it writes a line to the real record**, exactly as
a hotkey dictation would.  :mod:`tersio.dictate_run` is the pipeline half.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time

from pathlib import Path

from tersio import dictate_run, pipeline
from tersio.audio import Recorder, RecorderError, list_input_device_names
from tersio.config import Config
from tersio.exception_text import exception_text
from tersio.transcribe import DEFAULT_SWEDISH_MODEL, Transcriber, TranscriberError

logger = logging.getLogger("tersio")

EXIT_OK = 0
EXIT_FAILURE = 1

_DEFAULT_LANGUAGE = "sv"


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="tersio.dictate_cli",
        description="Record from the microphone and print what Whisper heard.",
    )
    # One model, named explicitly, because this tool is for listening to one
    # model at a time.  The daemon's two-model routing (tersio/route.py) is
    # deliberately not here: what this is for is hearing what a single model
    # makes of a sentence.
    parser.add_argument(
        "--model",
        default=None,
        help=f"Whisper model to load (default: {DEFAULT_SWEDISH_MODEL}); "
        "refused with --mode, which reads whisper_model_detecting and "
        "whisper_model_swedish from the config",
    )
    parser.add_argument(
        "--language",
        default=None,
        help='language code passed to Whisper, or "auto" to let it detect '
        f'the language of each dictation (default: {_DEFAULT_LANGUAGE}); '
        "refused with --mode, which reads allowed_languages from the config",
    )
    parser.add_argument(
        "--device",
        default=None,
        help="microphone name to record from (default: whatever the system uses; "
        "with --mode, the config's input_device_name)",
    )
    parser.add_argument(
        "--mode",
        choices=dictate_run.MODES,
        default=None,
        help="send the dictation through the whole pipeline in this mode and "
        "write its line to the record (default: only transcribe and print)",
    )
    parser.add_argument(
        "--wav",
        type=Path,
        default=None,
        help="with --mode: dictate this 16 kHz 16-bit mono recording instead "
        "of recording from the microphone, once",
    )
    parser.add_argument(
        "--list-devices",
        action="store_true",
        help="print the microphone names this machine offers, then exit",
    )
    args = parser.parse_args(argv)
    if args.wav is not None and args.mode is None:
        parser.error("--wav needs --mode: without it this tool only listens")
    return args


def _refused_with_mode(args: argparse.Namespace) -> str | None:
    """The error for ``--model``/``--language`` given with ``--mode``, else ``None``.

    On the ``--mode`` road the transcriber is built from the config, so an
    explicit option there would do nothing and say nothing (issue #324).
    """
    if args.mode is None:
        return None
    refused = []
    if args.model is not None:
        refused.append("--model (set whisper_model_detecting and whisper_model_swedish in the config)")
    if args.language is not None:
        refused.append("--language (set allowed_languages in the config)")
    if not refused:
        return None
    return "--mode takes its models and languages from the config, so it refuses " + " and ".join(refused)


def _prompt(message: str) -> bool:
    """Show *message* and wait for Enter.  ``False`` means the user wants out."""
    try:
        answer = input(message)
    except EOFError:
        # stdin closed — a pipe, or Ctrl+D.  Treat it as "stop", not as a crash.
        print()
        return False
    return answer.strip().lower() not in ("q", "quit", "exit")


def _one_round(recorder: Recorder, transcriber: Transcriber) -> bool:
    """Record one dictation and print what came back.

    Returns ``False`` if the user asked to quit at the stop prompt.  The round
    still finishes first: they have already spoken, and throwing the sentence
    away because of how they chose to stop it would be the wrong reading of
    ``q``.
    """
    started = time.monotonic()
    recorder.start()
    keep_going = _prompt("  recording — press Enter to stop ")
    audio = recorder.stop()

    if audio is None or len(audio) == 0:
        print("  nothing was captured. Is the right microphone selected?")
        return keep_going

    seconds = len(audio) / recorder.sample_rate
    print(f"  {seconds:.1f} s captured, transcribing…")

    transcribe_started = time.monotonic()
    text = transcriber.transcribe(audio).text
    elapsed = time.monotonic() - transcribe_started

    if not text:
        print(f"  nothing was heard ({elapsed:.1f} s). Silence, or too far from the mic.")
        return keep_going
    print(f"\n  {text}\n")
    print(
        f"  ({elapsed:.1f} s to transcribe {seconds:.1f} s of speech; "
        f"{time.monotonic() - started:.1f} s in total)"
    )
    return keep_going


def _run_pipeline(args: argparse.Namespace) -> int:
    """The ``--mode`` road: a WAV once, or the microphone round after round."""
    cfg = Config.load()
    try:
        transcriber = dictate_run.build_transcriber(cfg)
    except TranscriberError as exc:
        logger.error("%s", exception_text(exc))
        return EXIT_FAILURE

    if args.wav is not None:
        try:
            audio = dictate_run.read_wav(args.wav)
        except dictate_run.WavError as exc:
            logger.error("%s", exception_text(exc))
            return EXIT_FAILURE
        outcome = dictate_run.run_one(audio, args.mode, cfg, transcriber)
        logger.info("the dictation ended as %s", outcome)
        return EXIT_FAILURE if outcome in pipeline.FAILED_OUTCOMES else EXIT_OK

    # An explicit --device wins; otherwise the microphone the daemon would use.
    device = args.device if args.device is not None else cfg.input_device_name
    recorder = Recorder(device_name=device)
    print(f"\nBoth models are loaded; each round is a {args.mode} dictation. Type q to quit.\n")
    try:
        while _prompt("Press Enter to start recording "):
            try:
                recorder.start()
                keep_going = _prompt("  recording — press Enter to stop ")
                audio = recorder.stop()
            except RecorderError as exc:
                logger.error("%s", exception_text(exc))
                return EXIT_FAILURE
            if audio is None or len(audio) == 0:
                print("  nothing was captured. Is the right microphone selected?")
            else:
                outcome = dictate_run.run_one(audio, args.mode, cfg, transcriber)
                logger.info("the dictation ended as %s", outcome)
            if not keep_going:
                break
    except KeyboardInterrupt:
        print()
    finally:
        recorder.close()
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stderr,
    )
    args = _parse_args(argv)

    if args.list_devices:
        names = list_input_device_names()
        if not names:
            print("no microphones found")
            return EXIT_FAILURE
        for name in names:
            print(name)
        return EXIT_OK

    refusal = _refused_with_mode(args)
    if refusal is not None:
        logger.error("%s", refusal)
        return EXIT_FAILURE

    if args.mode is not None:
        return _run_pipeline(args)

    model = args.model if args.model is not None else DEFAULT_SWEDISH_MODEL
    language = args.language if args.language is not None else _DEFAULT_LANGUAGE
    try:
        transcriber = Transcriber(model_size=model, language=language)
    except TranscriberError as exc:
        logger.error("%s", exception_text(exc))
        return EXIT_FAILURE

    recorder = Recorder(device_name=args.device or "")
    print(f"\nModel {model} is loaded and stays loaded. Type q to quit.\n")
    try:
        while _prompt("Press Enter to start recording "):
            try:
                if not _one_round(recorder, transcriber):
                    break
            except RecorderError as exc:
                logger.error("%s", exception_text(exc))
                return EXIT_FAILURE
            except TranscriberError as exc:
                # One bad transcription is not a reason to end the session.
                logger.error("%s", exception_text(exc))
    except KeyboardInterrupt:
        print()
    finally:
        recorder.close()
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
