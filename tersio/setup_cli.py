"""``./run.sh setup`` — choose the engine, store its secret and name your languages, once per machine.

    ./run.sh setup

It asks which engine cleans a dictation — Anthropic, OpenRouter or your own
server — and then only what that engine needs:

* **Anthropic or OpenRouter:** the API key.  It is checked by shape the way a
  dictation would check it (:func:`tersio.cleanup.check_credential_shape`, the
  one home of that check), kept out of the terminal's echo, and written to the
  desktop's own secret store (:mod:`tersio.secretstore`).
* **Own server:** the address, the model's name (no default can exist for a
  server Tersio has never seen) and an optional password.  The password goes to
  the secret store; an empty one stores nothing.

The last question, on every road, is **which languages you speak**, as Whisper's
two-letter codes (``sv en``).  It is checked by the router's own check
(:func:`tersio.route.check_languages`, the one home of it), so a list setup
accepts is a list start-up accepts, and it is asked after every other answer is
read and before anything is stored, so a code Whisper does not know stops setup
with nothing written.  **An empty answer keeps what is there**, and so setup can
never clear a saved list back to *every language*: that is a hand edit
(``"allowed_languages": []`` in ``config.json``).  GitHub issue #257 added the
question; it reverses spec #129's story 58.

The engine and the model are written into ``config.json``
(:func:`tersio.config.write_cleanup_engine`), with the address for the own
server and the languages when some were typed, in one write.  **Nothing else is
asked, read or written** — the Whisper models, the microphone, the dials,
pasting and the hotkey names stay hand edits (ADR-0009).  On a key road the model written is the one the cleanup prompts
were measured on, for that engine, because a model left over from another
engine is an id the new one does not know.

**This is the only thing that ever writes the engine, the model or a secret.**
Everything else reads, except that ``./install.sh --remove`` deletes the
secrets (``tersio/install_cli.py``, issue #141).  ``docs/adr/0002-…`` is why the secrets live in the
desktop store; ADR-0007 and ADR-0009 and GitHub issue #132 are why the engine is
chosen here.

**Tersio does not have to be restarted afterwards.**  The secret store answers
a running process, so a key stored while Tersio is dictating is used by the next
cleaned dictation.  The engine, the model and the languages are read from
``config.json`` at start-up, so a change of those takes a restart, and the
command says so.

**Nothing here ever prints a key or a password**, not on success, not in an
error, not in a log line: one echoed into a terminal is in that terminal's
scrollback, in a session transcript, and in whatever records the terminal keeps.

**Little is half done.**  The settings file is checked before the first
question, every answer is checked before anything is written, and the secret
goes to the store before the configuration changes, so a refusing store leaves
the configuration as it was.  Only a settings file that cannot be written after
the secret went in leaves one half done, and the message says which half.
"""

from __future__ import annotations

import getpass
import logging
import re
import sys

from tersio import config, road, secretstore
from tersio.cleanup import (
    ENV_VAR_BY_PROVIDER,
    MEASURED_MODEL,
    MEASURED_MODEL_OPENROUTER,
    OWN_SERVER_PASSWORD_VARIABLE,
    PROVIDER_ANTHROPIC,
    PROVIDER_OPENROUTER,
    PROVIDER_OWN_SERVER,
    SETUP_COMMAND,
    CredentialError,
    check_credential_shape,
    plain_http_warning,
)
from tersio.route import check_languages

logger = logging.getLogger("tersio")

EXIT_OK = 0
EXIT_FAILURE = 1
#: What was typed is not shaped like an API key, so nothing was stored.  Kept
#: distinct from a plain failure so a shell can tell "you typed the wrong
#: thing" from "the store would not take it".
EXIT_BAD_KEY = 3
#: The secret store could not be written to -- no service, or a locked keyring.
#: Nothing was stored, and the fix is on the desktop rather than in the key.
EXIT_NO_STORE = 4
#: An answer that is not one of the choices, or an empty address or model.
EXIT_BAD_ANSWER = 5
#: ``config.json`` could not be changed.
EXIT_NO_CONFIG = 6

#: What ``set-key`` (``./run.sh set-key``, or ``tersio set-key`` on the package road) says before it exits non-zero.  The retired name is
#: refused rather than forwarded: ``setup`` asks questions, and a script that
#: fed ``set-key`` a key on standard input would have it read as an engine.
RETIRED_SET_KEY = (
    "'set-key' is retired and did nothing. "
    f"Run '{SETUP_COMMAND}' instead: it asks which engine cleans your "
    "dictations and stores that engine's key, or the address and password of "
    "your own server."
)


def retired_set_key() -> str:
    """:data:`RETIRED_SET_KEY` in the running road's own words."""
    return RETIRED_SET_KEY.replace(SETUP_COMMAND, road.setup_command())

#: What the engine is called in the question, in the order it is listed.
ENGINES: tuple[tuple[str, str], ...] = (
    (PROVIDER_ANTHROPIC, "Anthropic"),
    (PROVIDER_OPENROUTER, "OpenRouter"),
    (PROVIDER_OWN_SERVER, "Own server"),
)

#: The model written for each key road: the one the cleanup prompts were
#: measured on, under that engine's own name for it.
MODEL_BY_KEY_ENGINE: dict[str, str] = {
    PROVIDER_ANTHROPIC: MEASURED_MODEL,
    PROVIDER_OPENROUTER: MEASURED_MODEL_OPENROUTER,
}

ENGINE_PROMPT = (
    "Which engine cleans your dictations?\n"
    + "".join(f"  {number}. {name}\n" for number, (_, name) in enumerate(ENGINES, 1))
    + "Type a number or a name: "
)
KEY_PROMPT = "Paste the API key (it will not be shown): "
ADDRESS_PROMPT = "Address of your server, e.g. https://my-server:8080/v1: "
MODEL_PROMPT = "Model name your server should use: "
PASSWORD_PROMPT = "Password the server expects (leave empty for none; it will not be shown): "
LANGUAGES_QUESTION = (
    "Which languages do you speak? Whisper's two-letter codes, e.g. sv en "
    "(sv = Swedish, en = English). Only these reach you; with none chosen, "
    "Whisper may guess any language for a short dictation.\n"
    "Leave empty to keep what is there. Setting it back to every language is a "
    'hand edit: "allowed_languages": [] in config.json.\n'
)

#: The own password's name in the desktop's list of passwords.
PASSWORD_LABEL = "Tersio own-server password"


class _Refused(Exception):
    """An answer that stops setup before anything is written."""

    def __init__(self, message: str, exit_code: int) -> None:
        super().__init__(message)
        self.exit_code = exit_code


def _read_line(prompt: str) -> str:
    """Ask for one line, shown as it is typed.

    A named function because the tests replace it: nothing in the suite may
    stop and wait for a person to type.  A pipe or a file on standard input is
    read as one line per question without printing the prompt.
    """
    if sys.stdin is not None and not sys.stdin.isatty():
        return sys.stdin.readline()
    return input(prompt)


def _read_secret(prompt: str) -> str:
    """Ask for one line without echoing it.

    Named for the same reason as :func:`_read_line`.  A pipe or a file on
    standard input is read as one line instead: ``getpass`` handed a pipe falls
    back to an *echoing* read and warns about it, and piping a key in from a
    password manager is a reasonable thing to want.
    """
    if sys.stdin is not None and not sys.stdin.isatty():
        return sys.stdin.readline()
    return getpass.getpass(prompt)


def _choose_engine(answer: str) -> str:
    text = answer.strip().lower().replace("_", "-").replace(" ", "-")
    for number, (engine, name) in enumerate(ENGINES, 1):
        if text in (str(number), engine, name.lower().replace(" ", "-")):
            return engine
    raise _Refused(
        f"{answer.strip()!r} is not one of the engines: type 1, 2 or 3, or "
        "anthropic, openrouter or own server.",
        EXIT_BAD_ANSWER,
    )


def _ask_key(engine: str) -> tuple[str, str]:
    """The variable name and the checked key for a key road."""
    env_var = ENV_VAR_BY_PROVIDER[engine]
    try:
        return env_var, check_credential_shape(_read_secret(KEY_PROMPT), env_var)
    except CredentialError as exc:
        # The message diagnoses; it never repeats what was typed.
        raise _Refused(f"Nothing was stored. {exc}", EXIT_BAD_KEY) from exc


def _ask_own_server() -> tuple[str, str, str]:
    """The address, the model and the password (empty for none)."""
    address = _read_line(ADDRESS_PROMPT).strip()
    if not address.startswith(("http://", "https://")) or any(c.isspace() for c in address):
        raise _Refused(
            "The address has to start with http:// or https:// and hold no "
            "spaces, e.g. https://my-server:8080/v1.",
            EXIT_BAD_ANSWER,
        )
    warning = plain_http_warning(address)
    if warning is not None:
        # Said before the password is asked for, so it can still be left out.
        print(warning, file=sys.stderr)
    model = _read_line(MODEL_PROMPT).strip()
    if not model:
        raise _Refused(
            "A model name is needed: Tersio cannot guess what a server it has "
            "never seen calls its model.",
            EXIT_BAD_ANSWER,
        )
    password = _read_secret(PASSWORD_PROMPT).rstrip("\r\n")
    return address, model, password


def _current_languages(settings: dict) -> list[str]:
    """The saved list for display; anything that is not a list of text counts as none."""
    saved = settings.get("allowed_languages")
    if isinstance(saved, list) and all(isinstance(code, str) for code in saved):
        return [code for code in saved if code.strip()]
    return []


def _ask_languages(current: list[str]) -> tuple[list[str] | None, list[str]]:
    """The checked codes to write (``None`` for an empty answer) and the lines to say.

    The check is :func:`tersio.route.check_languages`, the one the router runs at
    start-up.  Spaces and commas both separate codes.  A code Whisper does not
    know refuses the whole answer, by name; nothing is re-asked.
    """
    shown = ", ".join(current) if current else "every language"
    answer = _read_line(f"{LANGUAGES_QUESTION}Now: {shown}. Languages: ")
    check = check_languages([part for part in re.split(r"[,\s]+", answer) if part])
    if not check.codes:
        return None, [f"Languages kept as they were ({shown})."]
    if check.unknown:
        raise _Refused(
            "Nothing was stored. "
            + ", ".join(repr(code) for code in check.unknown)
            + (" is not a language" if len(check.unknown) == 1 else " are not languages")
            + " Whisper knows. Use the two-letter code "
            "Whisper uses, e.g. sv for Swedish, en for English, separated by "
            "spaces.",
            EXIT_BAD_ANSWER,
        )
    note = (
        []
        if check.checked
        else [
            "The list of languages Whisper knows could not be read here, so "
            "these codes were not checked. Tersio checks them again when it starts."
        ]
    )
    return list(check.codes), note


def _store(variable: str, secret: str, label: str | None = None) -> str:
    try:
        return secretstore.store(variable, secret, label=label)
    except secretstore.SecretStoreError as exc:
        raise _Refused(f"Nothing was stored. {exc}", EXIT_NO_STORE) from exc


def _write_config(
    provider: str,
    model: str,
    address: str | None,
    languages: list[str] | None,
    *,
    stored_a_secret: bool,
) -> None:
    try:
        config.write_cleanup_engine(provider, model, address, allowed_languages=languages)
    except (config.ConfigNotUpdatable, OSError) as exc:
        # The secret went first, so say which half happened.
        half = (
            "The secret was stored, but the settings were not changed. "
            if stored_a_secret
            else "Nothing was changed. "
        )
        raise _Refused(f"{half}{exc}", EXIT_NO_CONFIG) from exc


def _run() -> list[str]:
    """Ask, check, write; return the lines that say what was done."""
    # Before the first question: a settings file that cannot be changed would
    # otherwise be found after the key was typed and stored.
    try:
        settings = config.read_settings_for_update()
    except config.ConfigNotUpdatable as exc:
        raise _Refused(f"Nothing was changed. {exc}", EXIT_NO_CONFIG) from exc

    engine = _choose_engine(_read_line(ENGINE_PROMPT))
    done: list[str] = []

    if engine == PROVIDER_OWN_SERVER:
        address, model, password = _ask_own_server()
        languages, language_lines = _ask_languages(_current_languages(settings))
        if password:
            where = _store(OWN_SERVER_PASSWORD_VARIABLE, password, PASSWORD_LABEL)
            done.append(f"Stored the server's password in {where}.")
        else:
            done.append("No password stored.")
        _write_config(engine, model, address, languages, stored_a_secret=bool(password))
        done.append(f"Wrote the engine (own server), the address {address} and the model {model}.")
    else:
        env_var, key = _ask_key(engine)
        languages, language_lines = _ask_languages(_current_languages(settings))
        model = MODEL_BY_KEY_ENGINE[engine]
        where = _store(env_var, key)
        done.append(
            f"Stored {env_var} in {where}, under {secretstore.label_for(env_var)!r}. "
            f"An {env_var} in the environment still wins over this one."
        )
        _write_config(engine, model, None, languages, stored_a_secret=True)
        done.append(f"Wrote the engine ({engine}) and the model {model}.")

    if languages is not None:
        done.append(f"Wrote the languages: {', '.join(languages)}.")
    done.extend(language_lines)
    done.append(
        "A key or password is read at the next cleaned dictation. The engine, the "
        "model and the languages are read when Tersio starts, so restart Tersio "
        "if it is running."
    )
    return done


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args:
        print(
            f"'{road.setup_command()}' takes no arguments; it asks what it needs.",
            file=sys.stderr,
        )
        return EXIT_FAILURE

    try:
        lines = _run()
    except _Refused as exc:
        print(str(exc), file=sys.stderr)
        return exc.exit_code
    except (EOFError, KeyboardInterrupt):
        print("\nStopped before anything was written.", file=sys.stderr)
        return EXIT_FAILURE

    print("\n".join(lines))
    return EXIT_OK


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stderr,
    )
    raise SystemExit(main())
