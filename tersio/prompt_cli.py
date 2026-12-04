"""Print the cleanup prompt exactly as it would be sent.

Run it through the wrapper that finds the virtual environment::

    ./run.sh prompt                          # active profile, Swedish
    ./run.sh prompt --language en            # ...the English prompt
    ./run.sh prompt --profile Formell        # a named profile
    ./run.sh prompt --language sv --translated   # ...the translation prompt (#298)

The text on stdout is what :func:`tersio.cleanup.build_system_prompt` returns
for that profile and language, addition included, byte for byte: nothing is
added to it and no newline follows it.  **This module never assembles a prompt
itself** — the builder is the one place that happens (``CLAUDE.md`` § Traps,
GitHub issue #40), and a second copy of the assembly is the drift both prompts
were written to prevent.  ``tests/test_prompt_cli.py`` reads this file as text
to keep it so.

One thing is appended, and only when it applies.  The Swedish prompt was tuned
and measured on :data:`tersio.cleanup.MEASURED_MODEL`, which OpenRouter spells
:data:`tersio.cleanup.MEASURED_MODEL_OPENROUTER`.  When the configured
``cleanup_model`` is another model — each engine (``cleanup_provider``) compares
against the measured model's name on that engine, ``own-server`` against the
direct one — the output ends with one line, so the reader knows what the numbers
behind the prompt mean.  Under ``--language en`` the line says instead that the
English prompt has no measurement on any model, which is true of it whatever is
configured; it is still printed only when the configured model is another one.
With the measured model configured, there is no such line.

``--translated`` prints the prompt a dictation spoken on the translate key is
sent (GitHub issue #298): for ``--language sv`` the third shipped prompt, with
the English dial sentences and the English addition under it; for
``--language en`` the ordinary English prompt, because English on the translate
key is cleaned, not translated; any other language is refused as without the
flag.  The translation prompt has no measurement on any model, so when its model
line is printed it says that; like the other two lines it is printed only for a
configured model other than the measured one.

Nothing here reaches a key, the network or a model.
"""

from __future__ import annotations

import argparse
import sys

from tersio.cleanup import (
    ENGLISH,
    MEASURED_MODEL,
    MEASURED_MODEL_OPENROUTER,
    PROVIDER_OPENROUTER,
    SWEDISH,
    CleanerError,
    build_system_prompt,
    translation_target,
)
from tersio.config import Config

EXIT_OK = 0
EXIT_FAILURE = 1


def measured_on(provider: str) -> str:
    """The name the measured model goes by on the engine *provider*."""
    return MEASURED_MODEL_OPENROUTER if provider == PROVIDER_OPENROUTER else MEASURED_MODEL


def model_line(
    configured: str, language: str = SWEDISH, *, translated: bool = False
) -> str:
    """The line for a configured model that differs from the measured one."""
    if translation_target(language, translate=translated) is not None:
        return (
            "Note: the translation prompt has not been measured on any model; "
            f"the configured model is {configured}."
        )
    if language.strip().lower() == ENGLISH:
        return (
            "Note: the English prompt has not been measured on any model; "
            f"the configured model is {configured}."
        )
    return (
        f"Note: the Swedish prompt was tuned and measured on {MEASURED_MODEL}; "
        f"the configured model is {configured}."
    )


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="tersio prompt",
        description="Print the cleanup prompt exactly as it is sent.",
    )
    parser.add_argument(
        "--profile",
        default="",
        help="cleanup profile to print the prompt for (default: the active one)",
    )
    parser.add_argument(
        "--language",
        default=SWEDISH,
        help=f"language code of the prompt to print (default: {SWEDISH})",
    )
    parser.add_argument(
        "--translated",
        action="store_true",
        help="print the prompt a dictation spoken on the translate key is sent: "
        "Swedish is translated into English, English is cleaned as usual",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    cfg = Config.load()

    profile = cfg.get_active_profile()
    if args.profile:
        named = next((p for p in cfg.profiles if p.name == args.profile), None)
        if named is None:
            available = ", ".join(p.name for p in cfg.profiles) or "none"
            print(
                f"no profile named {args.profile!r} in the config; available: {available}",
                file=sys.stderr,
            )
            return EXIT_FAILURE
        profile = named

    try:
        prompt = build_system_prompt(profile, args.language, translate=args.translated)
    except CleanerError as exc:
        print(f"no prompt for language {args.language!r}: {exc}", file=sys.stderr)
        return EXIT_FAILURE

    sys.stdout.write(prompt)
    if cfg.cleanup_model != measured_on(cfg.cleanup_provider):
        sys.stdout.write(
            "\n"
            + model_line(cfg.cleanup_model, args.language, translated=args.translated)
            + "\n"
        )
    return EXIT_OK
