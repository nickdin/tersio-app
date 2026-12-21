"""Tersio's hotkeys on Hyprland: the portal registers the names, the user binds the keys.

**Which road, and why** (GitHub issue #97 left the choice to the implementer).
Two roads were open: keep the GlobalShortcuts portal, or have plain Hyprland
binds run a command that reaches the running daemon.  **The portal won**, on
one measurement: Hyprland's ``global`` dispatcher sends the release as well as
the press.  Read in Hyprland v0.56.2's source, the version on Nicklas's laptop
(2026-09-17): ``hl.dsp.global`` marks its bind ``releasePending``
(``src/config/lua/bindings/LuaBindingsDispatchers.cpp``, ``dsp_global``), and
``KeybindManager.cpp`` dispatches a release-pending bind again when the key
comes up, with ``m_passPressed`` false — which ``Actions::global`` hands to
the portal as ``Deactivated``.  So tap-versus-hold works exactly as on KDE,
through the same :class:`~tersio.desktop.portal_hotkeys.HotkeyListener`, and
the other road would have been new machinery for a daemon holding two Whisper
models to be poked by a short-lived command.

**What Hyprland's portal does not do is attach a key.**  ``BindShortcuts``
registers each shortcut's name under Tersio's app id and answers with an empty
``trigger_description`` for every one (``xdg-desktop-portal-hyprland``
``src/portals/GlobalShortcuts.cpp``).  The user attaches the key with one
line of Hyprland config per shortcut, written from Tersio's own shortcut names
by :func:`bind_lines` for a Lua config and by :func:`classic_bind_lines` for a
classic ``hyprland.conf``; ``python -m tersio.desktop.hyprland`` prints both.

**Two config formats, and both sets are printed** (GitHub issue #361), each
under a header saying which file it is for, so nothing has to find out which
one the running Hyprland loaded.  Read in Hyprland's source:

* **Which file is read** (v0.56.2, ``src/config/supplementary/jeremy/Jeremy.cpp``,
  ``getMainConfigPath``; v0.55.0 has the same order): unless a config path is
  given, ``hypr/hyprland.lua`` in the config directory, and only when there is
  none, ``hypr/hyprland.conf``.  No ``bindings.lua`` is looked for, and
  ``example/hyprland.lua`` loads none: it is read on Omarchy because Omarchy's
  ``config/hypr/hyprland.lua`` says ``require("hypr.bindings")``
  (basecamp/omarchy).  v0.54.3 has no Lua config, and v0.57.0 removed the
  classic one (``src/config/legacy/`` is gone and ``Jeremy.cpp`` looks for
  ``.lua`` alone).
* **The classic line** (v0.56.2, ``src/config/legacy/ConfigManager.cpp``,
  ``handleBind``): the ``d`` flag makes it ``bindd = modifiers, key,
  description, dispatcher, argument``, split at the commas, and only the last
  field keeps its own (hyprutils ``src/string/VarList.cpp``).  A modifier is
  found anywhere in the first field, which is empty for a lone key
  (``src/managers/KeybindManager.cpp``, ``stringToModMask``).
* **A classic bind sends the release too** (v0.56.2, and v0.54.3,
  ``src/managers/KeybindManager.cpp``, ``handleKeybinds``): a bind whose
  handler is ``global`` is remembered at the press and dispatched again at the
  release, so holding a key works.  Read only; no classic config has been
  driven.

**Tersio can tell whether those lines are there**, and says so rather than
looking healthy.  ``hyprctl -j binds`` reports a bind's description for either
format (v0.56.2, ``src/debug/HyprCtl.cpp``).  A Lua bind's action is opaque
there — it shows as ``__lua`` — but its ``description`` is not, so every line
Tersio writes, in either format, carries the ``app id:shortcut id`` it
dispatches to in its description
(:func:`description_for`) and :func:`missing_binds` looks for exactly that.  A
line pasted for the wrong app id therefore counts as missing, which is true: it
would never fire.  **Before the lines are pasted, that is
the normal state**, so it is said as an instruction, not as a fault.
"""
from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Sequence
from typing import TYPE_CHECKING

from tersio.desktop import MissingHotkeys
from tersio.desktop.hyprland import ipc
from tersio.desktop.portal_hotkeys import HotkeyListener
from tersio import road
from tersio.exception_text import exception_text
from tersio.identity import APP_ID
from tersio.shortcuts import modifiers_of

if TYPE_CHECKING:
    from dbus_fast.aio import MessageBus

    from tersio.desktop.portal import Portal
    from tersio.shortcuts import Shortcut

logger = logging.getLogger(__name__)

#: What the log says when the portal is asked to register the shortcuts.
BINDING_NOTE = (
    "Hyprland registers the names and attaches no key; the keys come from lines "
    "in your Hyprland config."
)

#: How long each of the check's requests gets to be answered.  Hyprland serves
#: its socket synchronously and a connection left open freezes the compositor
#: for up to five seconds (Hyprland wiki, ADR-0003), so this is well under that
#: and a slow answer is given up on rather than waited for.  Longer than the
#: socket module's own default, so a slow login is not "could not check".
HYPRCTL_TIMEOUT_S = 2.0

#: The XDG shortcut spec's modifier names, as Hyprland's configs spell them.
_MODIFIERS = {"LOGO": "SUPER", "CTRL": "CTRL", "ALT": "ALT", "SHIFT": "SHIFT"}

#: Takes ``hyprctl``'s arguments and returns what ``hyprctl`` would print.
#: A seam: nothing in ``tests/`` may reach a real compositor.
Hyprctl = Callable[[Sequence[str]], Awaitable[str]]


async def run_hyprctl(
    args: Sequence[str], *, request: Callable[..., Awaitable[str]] = ipc.request
) -> str:
    """Ask the running Hyprland over its socket, bounded by :data:`HYPRCTL_TIMEOUT_S`.

    *args* are ``hyprctl``'s own, a flag and a command (``["-j", "binds"]``),
    sent as ``hyprctl`` sends them: ``j/binds`` (Hyprland v0.56.2,
    ``hyprctl/src/main.cpp``).  No process is started.

    Raises :class:`RuntimeError` when Hyprland cannot be asked or does not
    answer in time.
    """
    flag, command = args
    try:
        return await request(f"{flag.removeprefix('-')}/{command}", timeout=HYPRCTL_TIMEOUT_S)
    except ipc.HyprlandUnanswered as exc:
        raise RuntimeError(str(exc)) from exc


def keys_for(trigger: str) -> str:
    """``LOGO+D`` as Hyprland's Lua config writes it: ``SUPER + D``."""
    return " + ".join(_key_names(trigger))


def _key_names(trigger: str) -> list[str]:
    """The names in *trigger*, modifiers as Hyprland spells them."""
    parts = [p.strip() for p in trigger.split("+") if p.strip()]
    return [_MODIFIERS.get(p.upper(), p.upper()) for p in parts]


class UnexpectedAnswer(ValueError):
    """``hyprctl`` answered in a shape this module does not know."""


def description_for(shortcut: Shortcut, app_id: str = APP_ID) -> str:
    """The bind's description, carrying the target :func:`missing_binds` looks for."""
    return f"Tersio: {shortcut.description} [{app_id}:{shortcut.id}]"


def _entries(answer: str, what: str) -> list[dict]:
    """``hyprctl -j``'s list of objects, or :class:`UnexpectedAnswer` naming *what*."""
    try:
        parsed = json.loads(answer)
    except json.JSONDecodeError as exc:
        raise UnexpectedAnswer(f"hyprctl {what} did not answer JSON: {exc}") from exc
    if not isinstance(parsed, list) or not all(isinstance(e, dict) for e in parsed):
        raise UnexpectedAnswer(f"hyprctl {what} did not answer a list of objects")
    return parsed


def _unkeyed(line: str, comment_marker: str) -> str:
    """*line*, written with ``KEY`` for its key, as a comment the user can finish.

    Both sets say the same sentence, each in its own config's comment marker.
    Deleting the text up to and including the first colon leaves the live line.
    """
    return (
        f"{comment_marker} config.json names no key for this one. To use it, put a key in "
        f"place of KEY and delete the text up to and including the first colon: {line}"
    )


def bind_lines(shortcuts: Sequence[Shortcut], app_id: str = APP_ID) -> list[str]:
    """One line of Hyprland Lua config per shortcut, keyed to its default trigger.

    The keys are a suggestion — they are what Tersio would have asked KDE for —
    and the line is the user's to change.  The id and the app id are not: the
    ``global`` dispatcher finds the shortcut by ``app id:id``.

    A trigger that names no key (empty, spaces or ``+`` in ``config.json``)
    gets its line as a ``--`` comment with ``KEY`` for the user to fill in, as
    :func:`classic_bind_lines` does, so the set still loads as pasted.
    """
    lines = []
    for s in shortcuts:
        names = _key_names(s.trigger)
        line = (
            f'hl.bind("{keys_for(s.trigger) if names else "KEY"}", '
            f'hl.dsp.global("{app_id}:{s.id}"), '
            f'{{ description = "{description_for(s, app_id)}" }})'
        )
        lines.append(line if names else _unkeyed(line, "--"))
    return lines


def classic_bind_lines(shortcuts: Sequence[Shortcut], app_id: str = APP_ID) -> list[str]:
    """:func:`bind_lines` for a classic ``hyprland.conf``: one ``bindd`` line each.

    The description is :func:`description_for` without its commas, which would
    end the field and put the rest where Hyprland reads the dispatcher.  The
    ``[app id:shortcut id]`` :func:`missing_binds` looks for holds none.

    A trigger that names no key (empty, spaces or ``+`` in ``config.json``)
    gets its line as a comment with ``KEY`` for the user to fill in, so the set
    still loads as pasted.
    """
    lines = []
    for s in shortcuts:
        names = _key_names(s.trigger)
        *mods, key = names or ["KEY"]
        description = description_for(s, app_id).replace(",", " -")
        line = " ".join(["bindd =", *mods]) + f", {key}, {description}, global, {app_id}:{s.id}"
        if not names:
            line = _unkeyed(line, "#")
        lines.append(line)
    return lines


#: The two sets' headers, each a comment in the config it heads, so a set pasted
#: with its header still loads.
_LUA_HEADER = (
    "-- Tersio's hotkeys for a Lua config (Hyprland 0.55 and newer). Paste this set",
    "-- into ~/.config/hypr/hyprland.lua, or a file it loads (on Omarchy:",
    "-- ~/.config/hypr/bindings.lua). The keys are from config.json: change one",
    "-- there or here, and keep the rest.",
)
_CLASSIC_HEADER = (
    "# The same hotkeys for a classic config (Hyprland 0.56 and older). Paste this",
    "# set into ~/.config/hypr/hyprland.conf. Use one set only: where hyprland.lua",
    "# exists, Hyprland 0.55 and newer read it and not hyprland.conf. The keys",
    "# are from config.json: change one there or here, and keep the rest.",
)


def config_blocks(shortcuts: Sequence[Shortcut], app_id: str = APP_ID) -> str:
    """Both sets of lines, each under the header naming its format and its file."""
    return "\n".join(
        [
            *_LUA_HEADER,
            *bind_lines(shortcuts, app_id),
            "",
            *_CLASSIC_HEADER,
            *classic_bind_lines(shortcuts, app_id),
        ]
    )


def missing_binds(
    binds_json: str, shortcuts: Sequence[Shortcut], app_id: str = APP_ID
) -> list[Shortcut]:
    """The shortcuts no bind in ``hyprctl -j binds`` dispatches to under *app_id*.

    Raises :class:`UnexpectedAnswer` for an answer that is not Hyprland's list.
    """
    described = [str(b.get("description") or "") for b in _entries(binds_json, "binds")]
    return [
        s for s in shortcuts
        if not any(f"[{app_id}:{s.id}]" in d for d in described)
    ]


#: ``hyprctl -j binds``'s ``modmask`` bits, in the XDG spec's names.
_MODMASK_BITS = {1: "SHIFT", 4: "CTRL", 8: "ALT", 64: "LOGO"}


def bound_modifiers(
    binds_json: str, shortcuts: Sequence[Shortcut], app_id: str = APP_ID
) -> dict[str, frozenset[str]]:
    """The modifiers of the bind each shortcut has, by shortcut id.

    A shortcut with no bind, or a bind without a numeric ``modmask``, is left
    out.  Raises :class:`UnexpectedAnswer` for an answer that is not
    Hyprland's list.
    """
    found: dict[str, frozenset[str]] = {}
    for bind in _entries(binds_json, "binds"):
        mask = bind.get("modmask")
        for s in shortcuts:
            if f"[{app_id}:{s.id}]" in str(bind.get("description") or "") and isinstance(
                mask, int
            ):
                found[s.id] = frozenset(
                    name for bit, name in _MODMASK_BITS.items() if mask & bit
                )
    return found


def registered_app_ids(globalshortcuts_json: str, shortcuts: Sequence[Shortcut]) -> set[str]:
    """The app ids ``hyprctl -j globalshortcuts`` has Tersio's shortcut ids under.

    Each entry's name is ``app id:shortcut id`` (Hyprland v0.56.2,
    ``src/debug/HyprCtl.cpp``, ``globalShortcutsRequest``).
    """
    ids = {s.id for s in shortcuts}
    found = set()
    for entry in _entries(globalshortcuts_json, "globalshortcuts"):
        app_id, _, shortcut_id = str(entry.get("name") or "").rpartition(":")
        if shortcut_id in ids:
            found.add(app_id)
    return found


#: Where each format's lines go, as the card and the tray say it.
_ADD_THE_SET = (
    "add the set for your config (Lua: ~/.config/hypr/hyprland.lua or a file it "
    "loads, on Omarchy ~/.config/hypr/bindings.lua; classic: "
    "~/.config/hypr/hyprland.conf), then reload Hyprland."
)


def _print_lines_remedy(command: str) -> str:
    return f"Print the lines with {command}, " + _ADD_THE_SET


def _cannot_check_remedy(command: str) -> str:
    return f"If a key does nothing, print the lines to add with {command}."


_LINES_MODULE = "tersio.desktop.hyprland"

#: What the card and the tray tell the user to do.  One sentence, and it names
#: the command that prints the lines; the lines themselves are never written
#: into the user's configuration.  This is the script road's wording, which the
#: tests and a clone read; the running road's is :func:`print_lines_remedy`.
PRINT_LINES_REMEDY = _print_lines_remedy(road.script_module_command(_LINES_MODULE))

#: What the tray and the card tell the user when Hyprland could not be asked
#: whether the keys are bound: *unknown*, which is not *missing*, so it asks for
#: nothing to be pasted -- only for the lines if a key does nothing.
CANNOT_CHECK_REMEDY = _cannot_check_remedy(road.script_module_command(_LINES_MODULE))


def print_lines_remedy() -> str:
    """:data:`PRINT_LINES_REMEDY` in the running road's own command."""
    return _print_lines_remedy(road.module_command(_LINES_MODULE))


def cannot_check_remedy() -> str:
    """:data:`CANNOT_CHECK_REMEDY` in the running road's own command."""
    return _cannot_check_remedy(road.module_command(_LINES_MODULE))


def remedy_for(app_id: str) -> str:
    """The remedy for lines keyed to *app_id*.

    Hyprland may hold Tersio's shortcuts under an app id other than
    :data:`APP_ID`, and a line written for the wrong id does nothing, so the
    printing command is told which id to write.
    """
    if app_id == APP_ID:
        return print_lines_remedy()
    return (
        f"Hyprland holds Tersio's shortcuts under the app id {app_id}. Print the "
        f"lines with {road.module_command(_LINES_MODULE)} --app-id {app_id}, "
        + _ADD_THE_SET
    )


class MissingState:
    """The newest answer to *which shortcuts have no bind*, shared with the desktop.

    Written by :class:`HyprlandHotkeys` when it checks, read through
    :attr:`tersio.desktop.Desktop.missing_hotkeys`.  A separate object because
    the desktop is built before the listener the daemon asks it for.
    """

    def __init__(self) -> None:
        self.missing: MissingHotkeys | None = None
        #: Set by :class:`HyprlandHotkeys` when it is built: the way to ask
        #: Hyprland again.  ``None`` until the listener exists.
        self.recheck_with: Callable[[], Awaitable[MissingHotkeys | None]] | None = None

    def get(self) -> MissingHotkeys | None:
        return self.missing

    async def recheck(self) -> MissingHotkeys | None:
        """Ask Hyprland again; raises when it cannot be asked, or no listener exists."""
        if self.recheck_with is None:
            raise RuntimeError("the hotkeys have not been built, so nothing can be rechecked")
        return await self.recheck_with()


class HyprlandHotkeys:
    """The portal listener, followed by a check that the keys are bound."""

    def __init__(
        self,
        listener: HotkeyListener,
        shortcuts: Sequence[Shortcut],
        hyprctl: Hyprctl = run_hyprctl,
        state: MissingState | None = None,
    ) -> None:
        self._state = state if state is not None else MissingState()
        self._state.recheck_with = self.recheck
        self._listener = listener
        self._shortcuts = tuple(shortcuts)
        self._hyprctl = hyprctl
        #: The modifiers of the binds Hyprland last answered with.
        self._bound: dict[str, frozenset[str]] = {}

    def release_loss_modifiers(self, shortcut_id: str) -> frozenset[str]:
        """The modifiers of the key's bind (GitHub issue #645).

        Hyprland loses a key's release when its modifier comes up first.  The
        bind is the user's to change, so Hyprland's own answer wins over
        ``config.json``'s key, which stands in until one has been read.
        """
        bound = self._bound.get(shortcut_id)
        if bound is not None:
            return bound
        for shortcut in self._shortcuts:
            if shortcut.id == shortcut_id:
                return modifiers_of(shortcut.trigger)
        return frozenset()

    def held(self, shortcut_id: str) -> bool:
        return self._listener.held(shortcut_id)

    def reset(self, shortcut_id: str, generation: "int | None" = None) -> "bool | None":
        """Reset the key's gesture and pass the listener's answer on (GitHub issue #733)."""
        if generation is None:
            return self._listener.reset(shortcut_id)
        return self._listener.reset(shortcut_id, generation)

    async def start(self) -> None:
        """Register the names, then say which keys the config still lacks.

        Raises what the listener raises; the check itself never does — a
        Hyprland that cannot be asked is said in the log and, as an *unknown*
        answer (GitHub issue #249), on the tray, and dictation still starts,
        because the keys may well be bound.
        """
        await self._listener.start()
        await self._check()

    async def _read(self) -> tuple[str, set[str], list[Shortcut]]:
        """Ask Hyprland which shortcuts have no bind: app id in use, ids held, missing.

        Raises the ways Hyprland can fail to answer: with the default
        :func:`run_hyprctl`, only :class:`RuntimeError` and
        :class:`UnexpectedAnswer`.  :class:`OSError` and
        :class:`asyncio.TimeoutError` can come only from another ``hyprctl=``.
        Anything else is a bug here and propagates rather than reading as a
        missing compositor.
        """
        registered = await self._hyprctl(["-j", "globalshortcuts"])
        binds = await self._hyprctl(["-j", "binds"])
        app_ids = registered_app_ids(registered, self._shortcuts)
        app_id = APP_ID
        if app_ids and APP_ID not in app_ids:
            app_id = sorted(app_ids)[0]
        self._bound = bound_modifiers(binds, self._shortcuts, app_id)
        return app_id, app_ids, missing_binds(binds, self._shortcuts, app_id)

    async def recheck(self) -> MissingHotkeys | None:
        """Ask again now and record the answer; raises when Hyprland cannot be asked.

        The tray calls this when its menu opens, because the user pastes the
        lines and reloads Hyprland while Tersio runs.  Unlike the start-up
        check it says nothing in the log and never raises the card again.  It
        raises rather than recording *unknown*: the tray keeps the last answer
        when its menu opens and Hyprland cannot be asked, and a successful
        answer here clears an *unknown* the start-up check left.
        """
        app_id, _app_ids, missing = await self._read()
        self._state.missing = self._missing_hotkeys(missing, app_id)
        return self._state.missing

    @staticmethod
    def _missing_hotkeys(missing: Sequence[Shortcut], app_id: str) -> MissingHotkeys | None:
        if not missing:
            return None
        return MissingHotkeys(tuple(s.description for s in missing), remedy_for(app_id))

    async def _check(self) -> None:
        try:
            app_id, app_ids, missing = await self._read()
        except (OSError, RuntimeError, asyncio.TimeoutError) as exc:
            self._state.missing = MissingHotkeys.could_not_check(cannot_check_remedy())
            logger.warning(
                "could not ask Hyprland whether Tersio's keys are bound (%s). If a "
                "hotkey does nothing, print the lines to add with: %s",
                exception_text(exc), road.module_command(_LINES_MODULE),
            )
            return
        except UnexpectedAnswer as exc:
            self._state.missing = MissingHotkeys.could_not_check(cannot_check_remedy())
            logger.warning("could not read Hyprland's answer (%s)", exception_text(exc))
            return
        if app_id != APP_ID:
            logger.warning(
                "Hyprland has Tersio's shortcuts under the app id %s, not %s — the "
                "lines below use the one Hyprland has, and lines written for the "
                "other will do nothing.",
                ", ".join(sorted(app_ids)),
                APP_ID,
            )
        if not missing:
            logger.info("Hyprland: every Tersio hotkey has a bind")
            self._state.missing = None
            return
        self._state.missing = self._missing_hotkeys(missing, app_id)
        logger.warning(
            "Hyprland: %d of Tersio's %d hotkeys %s no key yet, so pressing "
            "anything does nothing for %s. Add the set below for your config "
            "(each says which file; change the keys if you like, keep the "
            "rest), then reload Hyprland:\n%s",
            len(missing),
            len(self._shortcuts),
            "has" if len(missing) == 1 else "have",
            "it" if len(missing) == 1 else "them",
            config_blocks(missing, app_id),
        )


def hotkeys(
    bus: MessageBus,
    portal: Portal,
    on_gesture: Callable[..., Awaitable[None]],
    shortcuts: Sequence[Shortcut] | None,
    *,
    state: MissingState | None = None,
) -> HyprlandHotkeys:
    """Hyprland's hotkeys, for :attr:`tersio.desktop.Desktop.hotkeys`.

    *state* is where a check leaves what it found; the desktop keeps the same
    object to answer :attr:`tersio.desktop.Desktop.missing_hotkeys`.
    """
    listener = HotkeyListener(bus, portal, on_gesture, shortcuts, binding_note=BINDING_NOTE)
    return HyprlandHotkeys(listener, listener.shortcuts, state=state)


__all__ = [
    "BINDING_NOTE",
    "CANNOT_CHECK_REMEDY",
    "HyprlandHotkeys",
    "MissingState",
    "UnexpectedAnswer",
    "bind_lines",
    "classic_bind_lines",
    "config_blocks",
    "hotkeys",
    "keys_for",
    "missing_binds",
    "registered_app_ids",
    "run_hyprctl",
]
