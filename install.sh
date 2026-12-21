#!/usr/bin/env bash
# Take Tersio from a fresh clone to a running program, in one sitting.
#
#     ./install.sh            # install, or check: run it again at any time
#     ./install.sh --print    # show the login entry it would write, write nothing
#     ./install.sh --force    # replace a login entry that is already there
#     ./install.sh --remove   # undo the login entry, the registration, the secrets
#
# GitHub issue #141, docs/adr/0009-… . This folds what used to be two scripts,
# `setup-venv.sh` and `install-autostart.sh` (both gone), into one, and adds the steps that
# used to be hand work: the models, `./run.sh setup`, the hotkey lines and the
# first start.
#
# WHAT IT DOES, IN ORDER
#   1. Checks the system packages and STOPS before writing anything if one is
#      missing, printing the exact command for Arch and for Debian.
#   2. Builds the Python environment (.venv) and installs requirements.txt.
#   3. Links the system's GTK bindings into it and checks the layer-shell
#      library loads.
#   4. Registers Tersio with the desktop: the login entry, and a copy where the
#      hotkey portal looks Tersio up.
#   5. Downloads the Whisper models config.json names, with progress on the
#      terminal.
#   6. Runs `./run.sh setup`, unless it has already been done.
#   7. Prints the hotkey lines for the user to paste.
#   8. Starts Tersio, unless one is already running.
#
# IT IS ALSO THE CHECK. Every step looks before it writes: a step whose result
# is already there says it was found and writes nothing, so a second run on a
# finished install changes no file and says so in its last line.
#
# THE FOUR THINGS IT NEVER DOES (ADR-0009)
#   - It never asks for the administrator's password. A missing system package
#     stops the script, which prints the command and waits to be run again.
#   - It never writes into the desktop's own key-binding configuration. The
#     hotkey lines are printed and the user pastes them.
#   - It never checks for a new version. The connections it makes are pip
#     reaching the package index for requirements.txt (as setup-venv.sh did)
#     and the model download, which the ADR announces on the terminal.
#   - It never deletes the record of dictations, even under --remove.
#
# EXIT CODES
#   0  installed, or found already installed
#   1  a step failed and was reported, and the script went on; the message says
#      which, and running again is safe. A command that fails outright ends the
#      script at once with its own status (`set -e`): a failing pip exits 7 as 7.
#   3  a system package is missing, or the sign and the box cannot draw -- the
#      message says what and how to get it
#  64  an argument it does not know
#
# WHY THE ENVIRONMENT IS BUILT WITH THE SYSTEM'S python3 (GitHub issue #100).
# The sign and the box draw with GTK, and GTK's Python bindings, `gi`, come from
# the operating system, not from pip. The environment keeps
# `include-system-site-packages = false`, because turning it on would put every
# system Python package beside Tersio's pinned ones, so `gi` and `cairo` (the
# package PyGObject needs to hand the sign's draw function its pycairo context,
# GitHub issue #420) alone are linked into it. `gi` carries a module compiled for one Python version: linked into an
# environment of another it fails to import, which is the same silent absence as
# no link. So the environment is built with the `python3` `gi` is read from, and
# is refused a link when the versions differ. Without the link a fresh clone
# dictates with one ERROR line as the only sign that the sign and the box are
# gone (tersio/overlay.py `_import_sign`, tersio/box.py `_import_box`).
#
# WHY A DESKTOP ENTRY RATHER THAN A SYSTEMD USER UNIT (GitHub issue #39).
# systemd's XDG autostart generator turns <name>.desktop into the unit
# app-<name>@autostart.service, and the desktop reads a program's app id back out
# of that unit name (tersio/identity.py). Named io.github.nickdin.Tersio.desktop,
# the entry hands Tersio its own identity before Tersio has to ask for it, so
# Tersio is ONE process and the desktop tracks it. The entry also shows on a
# desktop's own Autostart page, and installing it is copying one file.
# THE ENTRY'S FILE NAME IS LOAD-BEARING, and so is run.sh, which it names:
# renaming either re-runs issue #5. (On the package road it names `tersio`, whose
# file name is no part of the identity.)
#
# WHY A SECOND COPY OF THE ENTRY, in the applications directory. xdg-desktop-
# portal 1.22 accepts a host program's app id only when <app id>.desktop is found
# in an applications directory (src/xdp-app-info-host.c, get_app_from_pid, read
# 2026-09-17); without it GlobalShortcuts refuses with "An app id is required".
# Measured on Omarchy the same day. That copy starts nothing at login.
#
# WHY A RELOAD AFTER THE ENTRY IS WRITTEN (GitHub issue #100). The generator runs
# when the user manager starts or reloads, not at every login, and with lingering
# on the manager outlives a log-out: measured on Omarchy 2026-09-17, an entry was
# installed, the user logged out and in, and no unit existed for it. A reload
# starts nothing, and it is run only when an entry was actually written.
#
# NOTHING HERE NEEDS ROOT, and nothing here should ever be given it: every file
# written belongs to one user's session.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_ID="io.github.nickdin.Tersio"
TEMPLATE="$REPO/autostart/$APP_ID.desktop"

# TWO ROADS, ONE SCRIPT (issue #468, ADR-0013). The Arch package carries this
# file too, and its `tersio install` command runs it, so the login entry, the
# models, setup, the hotkey lines and the start are written once for both roads.
# The package's `tersio` command sets, before it runs this:
#
#   TERSIO_SEALED_ENVIRONMENT  the package's sealed environment -- its presence
#                              is what makes this the package road
#   TERSIO_COMMAND             the absolute path of the `tersio` command, which
#                              runs setup and starts Tersio the way ./run.sh does
#   TERSIO_REBUILD_COMMAND     what the user runs to get the package back
#
# On the package road the script skips the three steps that are the package's
# own work -- the system packages, the environment and the GTK links -- and
# checks the sign and the box can draw; the login entry's Exec line is the bare
# `tersio`, which the desktop finds on its path; and the messages name `tersio
# setup` and `tersio install` where a clone's name ./run.sh setup and ./install.sh.
# With none of the three set, which is every run from a clone, nothing below
# differs from what this script did before the package.
PACKAGE_ROAD=0
if [ -n "${TERSIO_SEALED_ENVIRONMENT:-}" ]; then
    PACKAGE_ROAD=1
    if [ -z "${TERSIO_COMMAND:-}" ]; then
        echo "ERROR: TERSIO_SEALED_ENVIRONMENT is set but TERSIO_COMMAND is not, so there is no command to start Tersio with — nothing was written. Run \`tersio install\`, which sets both." >&2
        exit 1
    fi
    VENV="$TERSIO_SEALED_ENVIRONMENT"
    RUN_SH="$TERSIO_COMMAND"
    EXEC_COMMAND="tersio"
    INSTALL_COMMAND="tersio install"
    SETUP_COMMAND="tersio setup"
    PYTHON_SHOWN="$VENV/bin/python"
    # `-m tersio...` resolves only from the program folder (docs/package.md: app/),
    # so the command shown to the user goes there first; it works from anywhere.
    HOTKEY_LINES_COMMAND="cd $REPO && $PYTHON_SHOWN -m tersio.desktop.hyprland"
else
    VENV="$REPO/.venv"
    RUN_SH="$REPO/run.sh"
    EXEC_COMMAND="$RUN_SH"
    INSTALL_COMMAND="./install.sh"
    SETUP_COMMAND="./run.sh setup"
    PYTHON_SHOWN=".venv/bin/python"
    HOTKEY_LINES_COMMAND="$PYTHON_SHOWN -m tersio.desktop.hyprland"
fi
PYTHON="$VENV/bin/python"
AUTOSTART_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
APPLICATIONS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
AUTOSTART_ENTRY="$AUTOSTART_DIR/$APP_ID.desktop"
APPLICATIONS_ENTRY="$APPLICATIONS_DIR/$APP_ID.desktop"
# The app icon the entry's `Icon=` line names, by theme name: this script copies
# the design system's file to where the desktop looks icons up (issue #404).
APP_ICON_SOURCE="$REPO/docs/design/assets/logos/tersio-app-icon.svg"
ICONS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/icons"
APP_ICON="$ICONS_DIR/hicolor/scalable/apps/$APP_ID.svg"

# What a machine needs from its own packages, by distribution. The Debian list
# has more names than the Arch one because Debian splits what Arch ships as one
# package (gtk4-layer-shell carries both the library and the bindings).
DEBIAN_PACKAGES="python3-venv python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-gtk4layershell-1.0 libgtk4-layer-shell0 wl-clipboard libportaudio2"
ARCH_PACKAGES="python-gobject python-cairo gtk4-layer-shell wl-clipboard portaudio"

# How long a freshly started Tersio is watched before the script says it is up.
# Short, because the only thing it can learn is that it died at once.
START_WATCH_SECONDS="${TERSIO_INSTALL_START_WATCH:-3}"

PRINT_ONLY=0
FORCE=0
REMOVE=0
for arg in "$@"; do
    case "$arg" in
        --print) PRINT_ONLY=1 ;;
        --force) FORCE=1 ;;
        --remove) REMOVE=1 ;;
        *)
            echo "ERROR: unknown argument '$arg'. Use --print, --force or --remove." >&2
            exit 64
            ;;
    esac
done

# Set to 1 whenever a step writes something, and when a step fails but the rest
# can go on. The last line is read off these two.
CHANGED=0
PROBLEMS=0

say() { printf '%s\n' "$*"; }
problem() { printf '%s\n' "$*" >&2; PROBLEMS=1; }

# ---------------------------------------------------------------------------
# The login entry
# ---------------------------------------------------------------------------

if [ ! -f "$TEMPLATE" ]; then
    echo "ERROR: no entry to install at $TEMPLATE — nothing was written." >&2
    exit 1
fi
if [ ! -x "$RUN_SH" ]; then
    echo "ERROR: $RUN_SH is not executable, so the entry would start nothing." >&2
    exit 1
fi

# The one substitution. `Exec` has to be an absolute path, and the committed
# file cannot hold one, so it carries @RUN_SH@ instead. Done with bash's own
# parameter expansion rather than sed: the path can contain characters sed
# would read as part of its own expression.
#
# The value is quoted and %-escaped for the Desktop Entry spec before it goes
# in: `Exec` is word-split on spaces and reads % as a field code, so a checkout
# under a path with either would otherwise install an entry that starts nothing,
# with no terminal anywhere to say why (wave review 2026-08-27, finding 4).
# Backslash and double-quote are escaped first, as the spec's quoting rules
# require.
EXEC_VALUE="$EXEC_COMMAND"
EXEC_VALUE="${EXEC_VALUE//\\/\\\\}"
EXEC_VALUE="${EXEC_VALUE//\"/\\\"}"
EXEC_VALUE="${EXEC_VALUE//%/%%}"
# The package road's command is the bare word `tersio`, which has nothing in it to
# quote and which the desktop finds on its path; a clone's is an absolute path.
[ "$PACKAGE_ROAD" = "1" ] || EXEC_VALUE="\"$EXEC_VALUE\""
ENTRY="$(cat "$TEMPLATE")"
ENTRY="${ENTRY//@RUN_SH@/$EXEC_VALUE}"

if [ "$PRINT_ONLY" = "1" ]; then
    printf '%s\n' "$ENTRY"
    # On standard error, so standard output stays exactly the entry that gets written.
    printf 'App icon: %s would be copied to %s\n' "$APP_ICON_SOURCE" "$APP_ICON" >&2
    exit 0
fi

# ---------------------------------------------------------------------------
# --remove
# ---------------------------------------------------------------------------

remove_entry() { # $1 = path, $2 = what it is called
    if [ -e "$1" ]; then
        rm -f "$1"
        say "Removed $2: $1"
        return 0
    fi
    say "No $2 found at $1"
    return 1
}

# Where the program keeps its record (state) and its settings (config): the XDG
# variable when it is an absolute path, otherwise the default under $HOME, exactly
# as tersio/emplog.py's log_path and tersio/config.py's config_path decide. Printed
# with ~ for $HOME so the line reads the way the docs do.
# The state base on its own, not shortened: also where the start log of step 8 goes.
state_home() {
    local base="${XDG_STATE_HOME:-}"
    [ "${base#/}" != "$base" ] || base="$HOME/.local/state"
    printf '%s' "$base"
}

tersio_dir() { # $1 = state or config
    local base
    case "$1" in
        state) base="$(state_home)" ;;
        config) base="${XDG_CONFIG_HOME:-}"; [ "${base#/}" != "$base" ] || base="$HOME/.config" ;;
    esac
    case "$base" in
        "$HOME"/*) base="~${base#"$HOME"}" ;;
    esac
    printf '%s/tersio' "$base"
}

if [ "$REMOVE" = "1" ]; then
    RELOAD=0
    remove_entry "$AUTOSTART_ENTRY" "login entry" && RELOAD=1
    remove_entry "$APPLICATIONS_ENTRY" "applications-directory registration" || true
    remove_entry "$APP_ICON" "app icon" || true
    if [ "$RELOAD" = "1" ] && command -v systemctl >/dev/null 2>&1; then
        systemctl --user daemon-reload \
            || problem "WARNING: \`systemctl --user daemon-reload\` failed, so the login units were not rebuilt. Run it yourself, or reboot."
    fi

    if [ -x "$PYTHON" ]; then
        "$PYTHON" -m tersio.install_cli forget-secrets \
            || problem "WARNING: not every stored secret could be removed; the lines above say which. Remove the rest from your desktop's list of passwords."
    else
        say "There is no working environment at $VENV (it is missing, or its interpreter is gone), so the stored secrets were left alone."
        if [ "$PACKAGE_ROAD" = "1" ]; then
            say "Run ${TERSIO_REBUILD_COMMAND:-reinstall the package}, then $INSTALL_COMMAND --remove, to remove them."
        else
            say "Run ./install.sh, then ./install.sh --remove, to remove them."
        fi
        say "Left in place: your record of dictations, in $(tersio_dir state)"
        say "Left in place: your settings, in $(tersio_dir config)"
    fi
    START_LOG="$(state_home)/tersio-install-start.log"
    [ ! -e "$START_LOG" ] || say "Left in place: the log of the Tersio this script started, $START_LOG"
    if [ "$PACKAGE_ROAD" = "1" ]; then
        say "Left in place: the package itself. Remove it with your package manager (\`pacman -R tersio\`) when you are done with it."
    else
        say "Left in place: this folder and its .venv. Delete the folder yourself when you are done with it."
    fi
    say "A Tersio that is running keeps running until you choose Quit in its tray menu."
    exit "$PROBLEMS"
fi

# ---------------------------------------------------------------------------
# 1. Before anything is written: python3, system packages, entries in the way
# ---------------------------------------------------------------------------

if [ "$PACKAGE_ROAD" = "0" ]; then
    if ! command -v python3 >/dev/null 2>&1; then
        echo "ERROR: there is no python3 on PATH, so no environment was built." >&2
        exit 1
    fi

    package_installed() { # $1 = package name; uses $PACKAGE_MANAGER
        case "$PACKAGE_MANAGER" in
            pacman) pacman -Q "$1" >/dev/null 2>&1 ;;
            dpkg) dpkg-query -W -f='${Status}' "$1" 2>/dev/null | grep -q 'install ok installed' ;;
        esac
    }

    if command -v pacman >/dev/null 2>&1; then
        PACKAGE_MANAGER=pacman
        WANTED="$ARCH_PACKAGES"
    elif command -v dpkg-query >/dev/null 2>&1; then
        PACKAGE_MANAGER=dpkg
        WANTED="$DEBIAN_PACKAGES"
    else
        PACKAGE_MANAGER=""
        WANTED=""
    fi

    MISSING=""
    for package in $WANTED; do
        package_installed "$package" || MISSING="$MISSING $package"
    done

    if [ -n "$MISSING" ]; then
        cat >&2 <<MSG
These system packages are missing:$MISSING

Nothing was written. Install them as the administrator, then run ./install.sh
again. This script never asks for the administrator's password.

    Debian:  apt install $DEBIAN_PACKAGES
    Arch:    pacman -S --needed $ARCH_PACKAGES
MSG
        exit 3
    fi
    if [ -z "$PACKAGE_MANAGER" ]; then
        say "System packages: could not check them here (no pacman or dpkg-query). Tersio needs"
        say "  GTK 4 with its Python bindings, gtk4-layer-shell, wl-clipboard and PortAudio."
    else
        say "System packages: all found."
    fi
else
    say "System packages and environment: the package supplies them, sealed in $VENV."
fi

# An entry that is there and is not the one this script would write may have been
# edited by hand, or by a desktop's own Autostart page; replacing it silently is
# how such a change disappears. Looked at before anything is written, so a refusal
# leaves the machine as it was.
#
# Only what the entry DOES is compared: comment lines are not. The template's
# comments change between releases (#141 renamed the installer they name), and an
# entry this script's predecessor wrote must be brought up to date, not refused
# as hand-edited; write_entry below rewrites it when its text differs at all.
without_comments() { printf '%s\n' "$1" | sed '/^[[:space:]]*#/d'; }
WANT_ENTRY_KEYS="$(without_comments "$ENTRY")"

# The entries earlier releases of this script wrote, kept as data in
# autostart/earlier/ (issue #442): a plain run must bring such an entry up to date,
# not refuse it as hand-edited, or every change to a non-comment line of the
# template would refuse on every installed machine. Each file is filled in with
# @RUN_SH@ exactly as the current template is. A hand edit matches none of them.
# A missing folder means no earlier entries, and the guard is as strict as before.
KNOWN_ENTRY_KEYS=("$WANT_ENTRY_KEYS")
for earlier in "$REPO"/autostart/earlier/*; do
    [ -f "$earlier" ] || continue
    earlier_text="$(cat "$earlier")"
    KNOWN_ENTRY_KEYS+=("$(without_comments "${earlier_text//@RUN_SH@/$EXEC_VALUE}")")
done

is_known_entry() {
    local keys="$(without_comments "$(cat "$1")")" known
    for known in "${KNOWN_ENTRY_KEYS[@]}"; do
        [ "$keys" = "$known" ] && return 0
    done
    return 1
}

for existing in "$AUTOSTART_ENTRY" "$APPLICATIONS_ENTRY"; do
    if [ -e "$existing" ] && [ "$FORCE" = "0" ] && ! is_known_entry "$existing"; then
        cat >&2 <<MSG
ERROR: there is already an entry at
    $existing
and it is not the one this script writes, so nothing was written and it was left
alone. It may have been edited by hand, or by a desktop's own Autostart page.

Read it, then either delete it or run this again with --force.
MSG
        exit 1
    fi
done

# ---------------------------------------------------------------------------
# 2. The environment
# ---------------------------------------------------------------------------

# The version of the Python an interpreter runs, as major.minor. Also used for
# the comparison against the system's python3 in step 3.
VERSION_QUERY='import sys; print("%d.%d" % sys.version_info[:2])'

MOVED_ASIDE=""
if [ "$PACKAGE_ROAD" = "0" ]; then
    # The major.minor `.venv/pyvenv.cfg` records as having built the environment, or
    # nothing when there is no record. `version` is what `python -m venv` writes; uv
    # writes `version_info`. run.sh reads the same file the same way, on its own,
    # because it must work with no help from this script.
    recorded_version() {
        local key value rest
        [ -r "$VENV/pyvenv.cfg" ] || return 0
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

    # A STALE ENVIRONMENT (issue #330): its interpreter does not run, or runs a
    # major.minor other than the one that built it. Arch replaces the system Python
    # in place, so an environment whose `python` is the unversioned `python3` runs the
    # new Python without the old one's packages, and one linked to the versioned
    # interpreter has a dangling link. Either is rebuilt here, with the old folder
    # moved aside rather than deleted. Decided before anything is written, so a
    # refusal leaves the machine as it was.
    MOVED_ASIDE=""
    STALE_REASON=""
    RECORDED_VERSION=""
    if [ -x "$PYTHON" ] || [ -L "$PYTHON" ]; then
        RECORDED_VERSION="$(recorded_version)"
        if [ ! -x "$PYTHON" ]; then
            STALE_REASON="its interpreter is gone"
        else
            RUNNING_VERSION="$("$PYTHON" -c "$VERSION_QUERY" 2>/dev/null)" || RUNNING_VERSION=""
            if [ -z "$RUNNING_VERSION" ]; then
                STALE_REASON="its interpreter does not run"
            elif [ -n "$RECORDED_VERSION" ] && [ "$RUNNING_VERSION" != "$RECORDED_VERSION" ]; then
                STALE_REASON="its interpreter now runs Python $RUNNING_VERSION"
            fi
        fi
    fi

    if [ -n "$STALE_REASON" ]; then
        ASIDE="$REPO/.venv.python${RECORDED_VERSION:-unknown}"
        if [ -e "$ASIDE" ] || [ -L "$ASIDE" ]; then
            cat >&2 <<MSG
ERROR: the environment at $VENV is stale ($STALE_REASON), and the folder it would
be moved to already exists:
    $ASIDE

Nothing was changed. Delete that folder, or move it somewhere else, and run this
again.
MSG
            exit 1
        fi
        say "Environment: $VENV was built with Python ${RECORDED_VERSION:-(unknown version)}, and $STALE_REASON."
        mv "$VENV" "$ASIDE"
        MOVED_ASIDE="$ASIDE"
        say "Environment: moved the old one to $ASIDE; nothing was deleted."
    fi

    if [ -x "$PYTHON" ]; then
        say "Environment: found $VENV"
    else
        python3 -m venv "$VENV"
        CHANGED=1
        say "Environment: created $VENV with $(command -v python3)"
    fi

    # The requirements are installed once per version of requirements.txt and per
    # Python, and the fact is kept in the environment itself. The Python is part of
    # the stamp because packages installed under one Python are not the packages
    # another Python imports (issue #330). Run again with nothing changed, this step
    # reaches for neither pip nor the network -- except the first run after #330
    # landed: the stamp written before it carries no Python, so that run reinstalls
    # once and writes the new stamp.
    STAMP_PYTHON="$("$PYTHON" -c "$VERSION_QUERY")"
    WANT_STAMP="$(sha256sum "$REPO/requirements.txt" | cut -d' ' -f1) python$STAMP_PYTHON"
    STAMP_FILE="$VENV/.tersio-requirements"
    if [ -f "$STAMP_FILE" ] && [ "$(cat "$STAMP_FILE")" = "$WANT_STAMP" ]; then
        say "Requirements: found installed."
    else
        # An environment built by uv has no pip of its own; uv installs into it instead.
        if [ -x "$VENV/bin/pip" ]; then
            "$VENV/bin/pip" install -r "$REPO/requirements.txt"
        elif command -v uv >/dev/null 2>&1; then
            uv pip install --python "$PYTHON" -r "$REPO/requirements.txt"
        else
            echo "ERROR: $VENV has no pip and there is no uv on PATH, so nothing was installed." >&2
            exit 1
        fi
        printf '%s\n' "$WANT_STAMP" > "$STAMP_FILE"
        CHANGED=1
        say "Requirements: installed $REPO/requirements.txt"
    fi
fi

# ---------------------------------------------------------------------------
# 3. The system's GTK bindings, linked into the environment
# ---------------------------------------------------------------------------

without_drawing() {
    cat >&2 <<MSG

WARNING: $1

Tersio would start and dictate, but without the sign and the box: every
dictation would go to the clipboard with a notification instead. Fix this, then
run $INSTALL_COMMAND again; what is already done is found and left alone.
MSG
    exit 3
}

if [ "$PACKAGE_ROAD" = "0" ]; then
    SYSTEM_VERSION="$(python3 -c "$VERSION_QUERY")"
    VENV_VERSION="$("$PYTHON" -c "$VERSION_QUERY")"
    if [ "$SYSTEM_VERSION" != "$VENV_VERSION" ]; then
        without_drawing "the environment runs Python $VENV_VERSION and the system's python3 is $SYSTEM_VERSION.
The system's GTK bindings only load in Python $SYSTEM_VERSION, so they were not linked.
To rebuild the environment with the system's python3, move $VENV aside and run this again."
    fi

    if ! SYSTEM_GI="$(python3 -c 'import gi, os; print(os.path.dirname(gi.__file__))' 2>&1)"; then
        without_drawing "the system's python3 has no GTK bindings (gi), so there was nothing to link:
$(printf '%s\n' "$SYSTEM_GI" | tail -n 1)
Install them as the administrator:
    Debian:  apt install $DEBIAN_PACKAGES
    Arch:    pacman -S --needed $ARCH_PACKAGES"
    fi

    SITE="$("$PYTHON" -c 'import sysconfig; print(sysconfig.get_path("purelib"))')"

    # Link one of the system's Python packages into the environment: $1 = its name,
    # $2 = the directory the system's python3 found it in, $3 = what to call it.
    link_system_package() {
        local link="$SITE/$1"
        if [ -L "$link" ]; then
            local current
            current="$(readlink "$link")"
            if [ "$current" = "$2" ]; then
                say "$3: found linked, $link -> $2"
            else
                ln -sfn "$2" "$link"
                CHANGED=1
                say "$3: linked $link -> $2 (it pointed at $current)"
            fi
        elif [ -e "$link" ]; then
            without_drawing "$link exists and is not a link this script made, so it left it alone.
It may be a pip-installed copy. Remove it and run this again to use the system's package."
        else
            ln -s "$2" "$link"
            CHANGED=1
            say "$3: linked $link -> $2"
        fi
    }

    link_system_package gi "$SYSTEM_GI" "GTK bindings"

    # The sign's picture is drawn by a function GTK calls with a pycairo context,
    # and PyGObject can only hand one over when `cairo` imports in the interpreter
    # that runs Tersio (GitHub issue #420). Without it the word shows and the
    # picture stays blank, with an error on standard error for every frame. The
    # logo in the profile window is painted the same way (GitHub issue #608).
    if ! SYSTEM_CAIRO="$(python3 -c 'import cairo, os; print(os.path.dirname(cairo.__file__))' 2>&1)"; then
        without_drawing "the system's python3 has no cairo, so the sign's picture could not be painted:
$(printf '%s\n' "$SYSTEM_CAIRO" | tail -n 1)
Install it as the administrator:
    Debian:  apt install $DEBIAN_PACKAGES
    Arch:    pacman -S --needed $ARCH_PACKAGES"
    fi
    link_system_package cairo "$SYSTEM_CAIRO" "Cairo"
fi

# What to tell a user whose environment cannot draw. A clone's user installs
# system packages; the package road's user gets the package's own set back, since
# the package manager supplied every library this check looks for.
if [ "$PACKAGE_ROAD" = "1" ]; then
    DRAWING_ADVICE="Run ${TERSIO_REBUILD_COMMAND:-the package manager} again to bring the package's own copy back. If this keeps happening, the package is missing a library: report it on Tersio's issue tracker."
else
    DRAWING_ADVICE="Install the packages as the administrator:
    Debian:  apt install $DEBIAN_PACKAGES
    Arch:    pacman -S --needed $ARCH_PACKAGES"
fi

# The library is loaded before GTK, the way tersio/desktop/layershell.py loads
# it, because that order is the one that works: Debian's bindings package does
# not pull in the library, and the failure then reads like a missing function
# (`Could not locate gtk_layer_init_for_window`) rather than a missing package.
# Importing the bindings opens no window, so this runs without a screen.
LAYER_SHELL_CHECK='
import ctypes
ctypes.CDLL("libgtk4-layer-shell.so.0")
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gtk4LayerShell
'
if ! LAYER_SHELL_ERROR="$("$PYTHON" -c "$LAYER_SHELL_CHECK" 2>&1)"; then
    without_drawing "the GTK bindings are linked, but gtk4-layer-shell does not load in the environment:
$(printf '%s\n' "$LAYER_SHELL_ERROR" | tail -n 1)
$DRAWING_ADVICE"
fi
CAIRO_CHECK='
import gi
gi.require_foreign("cairo")
'
if ! CAIRO_ERROR="$("$PYTHON" -c "$CAIRO_CHECK" 2>&1)"; then
    without_drawing "cairo is linked, but the GTK bindings cannot hand it a picture to paint:
$(printf '%s\n' "$CAIRO_ERROR" | tail -n 1)
$DRAWING_ADVICE"
fi
say "The sign and the box can draw."

# ---------------------------------------------------------------------------
# 4. The login entry and the registration
# ---------------------------------------------------------------------------

# The app icon first, so an entry never names an icon that is not there.
if [ ! -f "$APP_ICON_SOURCE" ]; then
    problem "ERROR: the app icon is missing at $APP_ICON_SOURCE, so the launcher will show no Tersio picture."
elif [ -f "$APP_ICON" ] && cmp -s "$APP_ICON_SOURCE" "$APP_ICON"; then
    say "App icon: found at $APP_ICON"
else
    mkdir -p "$(dirname "$APP_ICON")"
    cp "$APP_ICON_SOURCE" "$APP_ICON"
    chmod 644 "$APP_ICON"
    CHANGED=1
    say "App icon: wrote $APP_ICON"
fi

# The command an entry's text starts, as it is on disk: the Exec line without a
# trailing carriage return (an entry saved with Windows line endings) or
# surrounding blanks, without the surrounding pair of double quotes a clone's
# entry puts round its path, and with the Desktop Entry spec's escapes undone
# (\\ to \, \" to ", %% to %) that EXEC_VALUE above applied. Prints nothing and
# returns 1 when the text has no Exec line at all (a hand-edited entry), which
# is not the same as an Exec line that is empty.
exec_command_of() { # $1 = the text of an entry
    local line value="" rest char next
    while IFS= read -r line || [ -n "$line" ]; do
        if [[ "$line" =~ ^Exec[[:space:]]*=(.*)$ ]]; then
            line="${BASH_REMATCH[1]}"
            [[ "$line" =~ ^[[:space:]]*(.*[^[:space:]])[[:space:]]*$ ]] && line="${BASH_REMATCH[1]}" || line=""
            if [[ "$line" =~ ^\"(.*)\"$ ]]; then
                line="${BASH_REMATCH[1]}"
            fi
            rest="$line"
            while [ -n "$rest" ]; do
                char="${rest:0:1}"
                next="${rest:1:1}"
                if { [ "$char" = "\\" ] && { [ "$next" = "\\" ] || [ "$next" = '"' ]; }; } \
                    || { [ "$char" = "%" ] && [ "$next" = "%" ]; }; then
                    value+="$next"
                    rest="${rest:2}"
                else
                    value+="$char"
                    rest="${rest:1}"
                fi
            done
            printf '%s' "$value"
            return 0
        fi
    done <<< "$1"
    return 1
}

ENTRY_WRITTEN=0
WANT_EXEC="$(exec_command_of "$ENTRY")"
write_entry() { # $1 = directory, $2 = path, $3 = what it is called
    local old_entry="" old_exec="" said="wrote $2"
    if [ -e "$2" ]; then
        old_entry="$(cat "$2")"
        if [ "$old_entry" = "$ENTRY" ]; then
            say "$3: found at $2"
            return 0
        fi
        # The file is about to be overwritten: say which command it started, when
        # that is not the command this run writes (#559). A changed comment or an
        # earlier release's entry starts the same command, and stays "wrote".
        if old_exec="$(exec_command_of "$old_entry")"; then
            if [ -z "$old_exec" ]; then
                said="replaced one that started nothing (empty Exec line); it now starts $WANT_EXEC"
            else
                [ "$old_exec" = "$WANT_EXEC" ] \
                    || said="replaced the one that started $old_exec; it now starts $WANT_EXEC"
            fi
        else
            said="replaced one that started nothing (no Exec line); it now starts $WANT_EXEC"
        fi
    fi
    mkdir -p "$1"
    printf '%s\n' "$ENTRY" > "$2"
    chmod 644 "$2"
    CHANGED=1
    say "$3: $said"
    return 1
}

write_entry "$AUTOSTART_DIR" "$AUTOSTART_ENTRY" "Login entry" || ENTRY_WRITTEN=1
write_entry "$APPLICATIONS_DIR" "$APPLICATIONS_ENTRY" "Registration with the desktop portal" || true

if [ "$ENTRY_WRITTEN" = "1" ]; then
    # A desktop without systemd reads the autostart directory itself, so no
    # systemctl is not a failure.
    if command -v systemctl >/dev/null 2>&1; then
        if systemctl --user daemon-reload; then
            say "Rebuilt the login units (systemctl --user daemon-reload), so the next login sees the entry."
        else
            problem "ERROR: the entry is written, but \`systemctl --user daemon-reload\` failed, so the login units were not rebuilt. If your user manager stays running between logins (lingering), the next login will not start Tersio. Run that command yourself, or reboot."
        fi
    fi
fi

# ---------------------------------------------------------------------------
# 5. The speech models
# ---------------------------------------------------------------------------

# Exit 5 means every model is on disk and at least one was downloaded just now.
MODELS_STATUS=0
"$PYTHON" -m tersio.install_cli models --report-fetched || MODELS_STATUS=$?
case "$MODELS_STATUS" in
    0) ;;
    5) CHANGED=1 ;;
    *) problem "WARNING: not every speech model could be downloaded. Tersio will try again when it starts, and say so on a card." ;;
esac

# ---------------------------------------------------------------------------
# 6. Setup, unless it has been done
# ---------------------------------------------------------------------------

if "$PYTHON" -m tersio.install_cli setup-state; then
    say "To change the engine or its key, run: $SETUP_COMMAND"
else
    say "Running setup: it asks which engine cleans your dictations."
    CHANGED=1
    "$RUN_SH" setup || problem "WARNING: setup did not finish. Raw dictation works without it; run $SETUP_COMMAND to turn cleaned dictation on."
fi

# ---------------------------------------------------------------------------
# 7. The hotkey lines
# ---------------------------------------------------------------------------

# Printed, never written: the file that holds every one of the user's keyboard
# shortcuts is not this script's to edit. A desktop that asks for its hotkeys
# with a dialog of its own needs no lines.
if [ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]; then
    say ""
    say "Hotkeys: paste one set of the lines below into your Hyprland config. This script never edits that file."
    say "Lua config (Hyprland 0.55 and newer): ~/.config/hypr/hyprland.lua, or a file it loads (on Omarchy: ~/.config/hypr/bindings.lua)."
    say "Classic config (Hyprland 0.56 and older, with no hyprland.lua): ~/.config/hypr/hyprland.conf."
    "$PYTHON" -m tersio.desktop.hyprland \
        || problem "WARNING: the hotkey lines could not be printed. Run: $HOTKEY_LINES_COMMAND"
    say ""
else
    say "Hotkeys: your desktop asks for permission the first time Tersio starts; answer the dialog it shows."
fi

# ---------------------------------------------------------------------------
# 8. Start Tersio
# ---------------------------------------------------------------------------

# Asked first, because a second Tersio refuses itself and says so on a card that
# stays, which running this script twice must not cause. Unknown starts one: a
# missing answer is not a running Tersio (tersio/single_instance.py).
RUNNING=0
"$PYTHON" -m tersio.install_cli running >/dev/null || RUNNING=$?
if [ "$RUNNING" = "0" ]; then
    say "Tersio: found running."
    say "The running Tersio is the one started before this install. An update takes effect once you choose Quit in its tray menu and start Tersio again, or at your next login."
else
    # A named file that stays, overwritten at the next install: the Tersio started
    # here keeps writing to it for as long as it runs, and a file deleted after the
    # watch would leave every later line, a hotkey consent that timed out among
    # them, unreadable (issue #219). This start is not systemd's, so its output is
    # not in the journal either. Standard error stays a file, which
    # tersio/logdestination.py leaves alone.
    START_STATE="$(state_home)"
    LOG="$START_STATE/tersio-install-start.log"
    KEEP_LOG=1
    # The new start writes to a file of its own and takes the name only once it is
    # known to be the Tersio that runs: a Tersio an earlier install started may
    # still hold the named file open, and emptying it under that one would lose its
    # lines and leave a run of NUL bytes in front of its next ones (issue #230).
    if NEW_LOG="$(mkdir -p "$START_STATE" && mktemp "$START_STATE/.tersio-install-start.XXXXXX")" 2>/dev/null; then
        :
    else
        NEW_LOG="$(mktemp)"
        KEEP_LOG=0
        problem "WARNING: could not write $LOG; this start's log is kept only until the check below finishes."
    fi
    # Detached from this terminal, so closing it does not end Tersio.
    setsid "$RUN_SH" >"$NEW_LOG" 2>&1 </dev/null &
    PID=$!
    sleep "$START_WATCH_SECONDS"
    # The name is taken by the start that stays or that failed; the one that found
    # another Tersio running leaves the running one's file alone.
    take_the_name() {
        [ "$KEEP_LOG" = "1" ] || return 0
        if mv -f "$NEW_LOG" "$LOG" 2>/dev/null; then
            NEW_LOG="$LOG"
        else
            LOG="$NEW_LOG"
            problem "WARNING: could not rename the start log into place; it is at $LOG."
        fi
    }
    if kill -0 "$PID" 2>/dev/null; then
        take_the_name
        say "Tersio: started (process $PID). From the next login the desktop starts it."
        [ "$KEEP_LOG" = "0" ] || say "Its log: $LOG (replaced by the next install)."
        CHANGED=1
    else
        STATUS=0
        wait "$PID" || STATUS=$?
        if [ "$STATUS" = "3" ]; then
            say "Tersio: found running."
            rm -f "$NEW_LOG"
        else
            take_the_name
            problem "ERROR: Tersio stopped straight after it started (status $STATUS). What it said:
$(tail -n 20 "$NEW_LOG")
$( [ "$KEEP_LOG" = "0" ] || printf 'The whole log: %s' "$LOG" )"
        fi
    fi
    [ "$KEEP_LOG" = "1" ] || rm -f "$NEW_LOG"
fi

# ---------------------------------------------------------------------------

# The last thing said, so it is not lost above a long run: an environment moved
# aside by this run is the user's to delete (§ Deleting in the tree's rules).
old_environment_note() {
    [ -n "$MOVED_ASIDE" ] || return 0
    say "The old environment, $MOVED_ASIDE ($(du -sh "$MOVED_ASIDE" | cut -f1)), is no longer used and can be deleted."
}

if [ "$PROBLEMS" = "1" ]; then
    old_environment_note
    exit 1
fi
if [ "$CHANGED" = "0" ]; then
    say "Everything was already in place; nothing was changed."
else
    say "Done. What was changed is listed above."
fi
old_environment_note
