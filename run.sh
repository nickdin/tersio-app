#!/usr/bin/env bash
# Start Tersio.
#
#     ./run.sh                                    # the hotkey program
#     ./run.sh setup                              # choose the cleanup engine, store its key
#     ./run.sh clean "öh jag tänkte att vi ska"   # clean one piece of text
#     ./run.sh clean --language en "um so i was"  # ...with the English prompt
#     ./run.sh prompt [--profile NAME] [--language sv|en] [--translated]
#                                                 # print the cleanup prompt as sent
#
# This script used to fetch the cleanup API key from Proton Pass and hand it to
# Tersio as an environment variable. It does not any more, and the whole
# four-branch "the key is missing" table that lived here is gone with it
# (GitHub issue #95, docs/adr/0002-…). The key now lives in the desktop's own
# secret store, and Tersio reads it there whenever a cleaned dictation needs
# one — so a key stored after Tersio started is picked up without a restart,
# which is exactly what the old arrangement could not do. `./run.sh setup`
# is what puts it there, once per machine, and what writes the engine and model
# into the configuration file (GitHub issue #132). It replaced `set-key`, which
# now refuses and names it.
#
# What is left is the three things that were never about the key:
#
#   No virtual environment  -> stop. Nothing can run at all.
#   A stale environment     -> stop, say so on screen, name ./install.sh. A system
#                              Python upgrade leaves the environment's packages
#                              under the old version's folder; Tersio would die
#                              at import, before it can show a card of its own
#                              (GitHub issue #330). So this script raises the card.
#   cd to the repository    -> the package is not installed into the venv, so
#                              `python -m tersio` only resolves from here.
#
# THIS FILE MUST NOT BE DELETED OR RENAMED, small as it now is.
# ~/.config/autostart/io.github.nickdin.Tersio.desktop names it on its `Exec`
# line, and that entry's *file name* is what decides which desktop component
# Tersio's global shortcuts are filed under (tersio/identity.py, issue #5). A
# rename re-runs that whole problem. tests/test_autostart.py guards the
# arithmetic.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# THE PACKAGE ROAD (issue #468, ADR-0013). The `tersio` command that the Arch
# package installs runs THIS file, from the package's own copy of the program,
# and names the three things that differ from a clone through the environment:
#
#   TERSIO_SEALED_ENVIRONMENT  the package's sealed environment, which sits
#                              beside the program rather than in it
#   TERSIO_REBUILD_COMMAND     what the user runs to get a working one again
#                              (`yay -S tersio`), where a clone says ./install.sh
#   TERSIO_CHECK_ONLY          anything non-empty: check the environment, print
#                              and show what is wrong, and stop with the answer
#                              instead of starting Tersio -- so `tersio install`
#                              can ask the same question before it runs
#
# None of the three is set on the script road, and then every line below reads
# exactly as it did before: the one check, the one card, the one place that
# decides a stale environment, for both roads.
VENV="${TERSIO_SEALED_ENVIRONMENT:-$REPO/.venv}"
PYTHON="$VENV/bin/python"
REBUILD_COMMAND="${TERSIO_REBUILD_COMMAND:-}"

# Nothing at all -- not even a link -- is a missing environment. A link whose
# target is gone is not: it is an environment a system Python upgrade broke, and
# it is told apart below (issue #330).
if [ ! -x "$PYTHON" ] && [ ! -L "$PYTHON" ]; then
    # What the user runs to get an environment: the clone's script, quoted as it
    # always was, or the package road's command.
    REMEDY="${REBUILD_COMMAND:-\"$REPO/install.sh\"}"
    cat >&2 <<MSG
ERROR: no virtual environment at $PYTHON — nothing was run.

    $REMEDY
MSG
    exit 1
fi

# A STALE ENVIRONMENT (issue #330, decided by Nicklas 2026-11-15). It is stale
# when its interpreter does not run, or runs a major.minor other than the one
# .venv/pyvenv.cfg records as having built it. Arch replaces the system Python
# in place, and an environment whose `python` is the unversioned `python3` then
# runs the new Python with none of its packages; one linked to the versioned
# interpreter is left with a dangling link. Either way Tersio would die at import
# and show nothing, so this says it, on standard error and on screen.
#
# The card is raised with busctl, which ships with systemd: Tersio's own notifier
# (tersio/notify.py) needs dbus_fast, which lives in the broken environment. At an
# Omarchy login the notification service has not claimed its bus name yet when
# this runs (issue #212), so the call is retried for a bounded time, 30 seconds
# unless TERSIO_CARD_WAIT says otherwise. A healthy start never reaches any of it.
#
# The recorded version is read from pyvenv.cfg. With none, there is nothing to
# compare against, so no version is compared; the interpreter must still run, as
# install.sh also requires.
recorded_version() {
    local key value rest
    [ -r "$VENV/pyvenv.cfg" ] || return 0
    # `version` is what `python -m venv` writes; uv writes `version_info`.
    while IFS='=' read -r key value; do
        key="${key//[[:space:]]/}"
        if [ "$key" = "version" ] || [ "$key" = "version_info" ]; then
            value="${value//[[:space:]]/}"
            case "$value" in *.*) ;; *) return 0 ;; esac
            rest="${value#*.}"
            printf '%s.%s' "${value%%.*}" "${rest%%.*}"
            return 0
        fi
    done < "$VENV/pyvenv.cfg"
}

# Whether busctl's error says the notification service has no owner yet: the one
# refusal worth waiting for (issue #212; `tersio/notify.py` holds Tersio's own
# cards to the same rule, and CLAUDE.md § Traps states it). busctl prints the
# error's message, not its name -- "was not provided by any .service files" for
# ServiceUnknown, "no such name" for NameHasNoOwner -- so the message is matched;
# that wording is inferred from busctl's behaviour, not measured on a live login.
# Anything else -- a service that is there and says no, no session bus at all --
# is a refusal, and waiting for it would cost a stale start thirty seconds.
no_owner_yet() { # $1 = busctl's error text
    case "$1" in
        *ServiceUnknown* | *NameHasNoOwner* | *"not provided by any .service files"* \
            | *"no such name"* | *"not activatable"*) return 0 ;;
    esac
    return 1
}

stale_card() { # $1 = the words
    # The wait is a copy of SERVICE_WAIT_S in tersio/notify.py, 30 seconds, and
    # cannot be read from there: it is Python, and this runs because the
    # environment that would run it is the broken one.
    local deadline=$(( SECONDS + ${TERSIO_CARD_WAIT:-30} )) error
    if ! command -v busctl >/dev/null 2>&1; then
        echo "No card was shown: there is no busctl to ask the notification service with." >&2
        return 0
    fi
    while :; do
        # Notify(app_name, replaces_id, icon, summary, body, actions, hints,
        # expire_timeout): an expiry of 0 never expires, and the one hint,
        # urgency = 2 (Critical, a byte), is what keeps the card up on Omarchy,
        # whose shell floors a Normal card to eight seconds whatever it asks for
        # (measured on the laptop, issue #330; tersio/notify.py's
        # CRITICAL_URGENCY does the same for Tersio's own cards, issue #100).
        # The icon name and the second hint, desktop-entry, are Tersio's app id,
        # a copy of APP_ID in tersio/identity.py (its one home; this is shell and
        # cannot import it).  The id is the name ./install.sh files the app icon
        # under, so the card carries Tersio's own picture (issue #687).  The
        # notification specification defines no error for an icon name the theme
        # does not hold, so a card is still sent, and shown, when it is not
        # installed yet.
        if error="$(busctl --user --timeout=5 call org.freedesktop.Notifications \
            /org/freedesktop/Notifications org.freedesktop.Notifications Notify \
            'susssasa{sv}i' Tersio 0 io.github.nickdin.Tersio "Tersio did not start" "$1" 0 2 urgency y 2 desktop-entry s io.github.nickdin.Tersio 0 \
            2>&1 >/dev/null)"; then
            return 0
        fi
        if ! no_owner_yet "$error"; then
            echo "No card was shown: the notification service refused it (${error:-no reason given})." >&2
            return 0
        fi
        if [ "$SECONDS" -ge "$deadline" ]; then
            echo "No card was shown: the notification service still had no owner after ${TERSIO_CARD_WAIT:-30} seconds." >&2
            return 0
        fi
        sleep 0.5
    done
}

stale() { # $1 = what is wrong, in a sentence
    local words
    if [ -n "$REBUILD_COMMAND" ]; then
        words="$1 Run $REBUILD_COMMAND to rebuild it."
    else
        words="$1 Run ./install.sh in $REPO to rebuild it."
    fi
    echo "ERROR: $words Tersio was not started." >&2
    stale_card "$words"
    exit 1
}

RECORDED_VERSION="$(recorded_version)"
if [ -L "$PYTHON" ] && [ ! -x "$PYTHON" ]; then
    stale "Tersio's Python environment was built with Python ${RECORDED_VERSION:-(unknown version)}, and that interpreter is gone."
else
    RUNNING_VERSION="$("$PYTHON" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)" || RUNNING_VERSION=""
    if [ -z "$RUNNING_VERSION" ]; then
        stale "Tersio's Python environment was built with Python ${RECORDED_VERSION:-(unknown version)}, and its interpreter does not run."
    elif [ -n "$RECORDED_VERSION" ] && [ "$RUNNING_VERSION" != "$RECORDED_VERSION" ]; then
        stale "Tersio's Python environment was built with Python $RECORDED_VERSION, and this system now runs Python $RUNNING_VERSION."
    fi
fi

# Asked to check and nothing more (see TERSIO_CHECK_ONLY above): the environment
# runs, so say so with the exit code and start nothing.
[ -z "${TERSIO_CHECK_ONLY:-}" ] || exit 0

# Run from the repository. The package is not installed into the venv, so
# `python -m tersio` only resolves with the repo on the import path -- from any
# other directory it dies with "No module named tersio".
#
# The working directory has to survive one more step than it looks like. Tersio
# re-executes itself into a systemd scope of its own before it does anything
# else, so that the desktop files its global hotkeys under Tersio's name rather
# than under whatever started it (tersio/identity.py, GitHub issue #5).
# `systemd-run --user --scope` inherits the environment, the working directory
# and the standard streams -- measured 2026-08-24 -- so this `cd` reaches the
# process that actually runs. Anything added here that does NOT survive an exec
# would be lost at that point.
cd "$REPO"

exec "$PYTHON" -m tersio "$@"
