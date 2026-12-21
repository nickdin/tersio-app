"""Drawing the sign and the box: GTK4 on layer-shell surfaces, on one thread.

The half of the overlay and the box that touches a screen.
:mod:`tersio.overlay` and :mod:`tersio.box` hold the state machines and are
tested; this file is reached only through those modules' import seams, so no
test in this repository imports it and none of it runs without a compositor.
What it does is hand-driven against GitHub issues #33's and #41's acceptance
criteria.

Two surfaces, one thread
------------------------
The sign says one word for a second; the box holds a finished dictation until
the user copies it.  They are **separate surfaces** rather than one that
changes its mind, because a new dictation's *Listening* arriving while a box
is still up would otherwise wipe a sentence nobody had copied yet — and two
dictations overlap routinely (:mod:`tersio.overlay`, "Counting").

They cannot have a thread each.  GTK has one main loop and ``GLib.idle_add``
targets the default main context, which exactly one thread may own.  So
:class:`_GtkThread` owns it, both surfaces are built on it, and everything
crossing into it goes through the idle queue.

Why layer shell rather than a window
------------------------------------
A Wayland client cannot put its own window anywhere.  There is no "place this
at x, y" and no "keep this on top" — the compositor decides, and an ordinary
``xdg_toplevel`` lands wherever KWin wants it, in the task switcher, and behind
a full-screen window.  Every one of those is a criterion this sign fails.

``wlr-layer-shell`` is the protocol for exactly this kind of surface and KWin
serves it.  Four of the ticket's requirements come out of it by construction
rather than by trying:

* anchored to the bottom edge — the box to the right one too, so its corner is
  the corner, and the sign to nothing else, so it sits centred;
* on the ``overlay`` layer, so a full-screen window is underneath it;
* keyboard mode ``none``, so it can never take the cursor from the window the
  user is typing in;
* not a toplevel at all, so the task switcher has nothing to show.

The exclusive zone is left at zero on purpose: the sign floats over the desktop
rather than pushing it out of the way, which is what a thing that appears dozens
of times a day has to do.

**The third of those is the sign's for ever and the box's only while it is
down** (GitHub issue #42).  The sign appears during every dictation and has
nothing to type into, so it keeps ``KeyboardMode.NONE`` and the window the user
is typing in keeps its cursor.  The box has an edit field, and typing needs
keys — so :meth:`GtkBox._show_now` raises its own window as the box appears and
:meth:`GtkBox._hide_now` drops it back to ``NONE`` *before* taking the window
down.

**What the box raises it to is the detected desktop's word** (GitHub issue
#444).  :class:`GtkBox` asks for ``EXCLUSIVE``, which is what KDE and any
desktop nobody measured get.  On Hyprland an exclusive layer surface refuses
every window the keyboard *and* forces the pointer onto itself, so while a box
was up no click reached anything else; there :class:`GtkBoxOnDemand` asks for
``ON_DEMAND`` instead.  An on-demand surface takes the keyboard the moment it
maps, so typing needs no click, and a click elsewhere works.  It keeps the
keyboard only until Hyprland next looks at what is under the pointer: with
focus following the mouse (``input:follow_mouse = 1``, Omarchy's setting) the
keyboard then goes to the window there, and comes back when the pointer is over
the box (measured on the laptop, Hyprland 0.56.2, 2026-12-04).  Hyprland looks
whenever the mouse moves and whenever any layer surface unmaps — the sign
included, which is still fading out when the box maps — so the on-demand box
ends every other surface's waiting leave before it maps
(:meth:`_Motion.end_the_other_leaves`).  A sign still up for a newer dictation
is not taken down, and when it goes later the keyboard goes with it.  Hyprland
grants the keyboard when the surface *maps*, not when its mode changes, so an
on-demand box shown while its window is still mapped — the previous box fading
out (#401), or a box replacing the standing one — hides the window and
presents it again.

Three rules come with that, and each is a bug if it is undone:

* :func:`_bottom_window` still sets ``NONE`` for **both** surfaces.  It is the
  one place either window's mode is decided at build time, and a sign that took
  the keyboard would take it during every dictation for no reason at all.
* The box drops to ``NONE`` **and then** hides.  Both roads restore focus on
  Hyprland — destroying a keyboard-holding layer surface, and dropping its
  interactivity — and the second is the more explicit of the two.  Doing both
  costs one call.
* Never ``EXCLUSIVE`` on two surfaces at once: on Hyprland an exclusive layer
  surface anywhere on the system blocks focus restoration entirely, which is
  still true of ``EXCLUSIVE`` and is why the box no longer uses it there.  The
  box is the only surface that may ever ask for the keyboard at all.

**Measured where, and where not.**  Focus restoration is verified in
Hyprland's source (``src/desktop/view/LayerSurface.cpp``).  On KWin it is
**unverified**: no authoritative source was found and hand-driving is what
would settle it.  Nicklas accepted that knowingly on 2026-08-27, days before
moving his laptop to Omarchy, and no KDE machine has driven it since.  If it
misbehaves on KDE that is a measurement to record, not a reason to revert
this.

Why a thread
------------
GTK has one main loop and Tersio already has another — the asyncio loop that
serves D-Bus, and which is never allowed to block, because it is what answers
the hotkeys.  The two cannot be married without replacing Tersio's event loop
wholesale, which is a large change to make for a sign.

So GTK gets a thread and a GLib main loop of its own, and everything crossing
into it goes through :func:`GLib.idle_add`, which is the one GLib call that is
safe from any thread.  Nothing else in Tersio uses GLib, so that thread owns
the default main context outright and nobody contends for it.

The thread is a daemon thread with a bounded stop, called once at the very end
of ``python -m tersio`` (:meth:`_GtkThread.stop`, GitHub issue #691).  It once
had none, because the compositor takes the surface down with the connection;
but a main loop still dispatching Python handlers while the interpreter
finalizes crashed one quit in eleven.

What is measured and what is not
--------------------------------
Written 2026-08-24 and **not run**: the session that wrote it could not open a
window on the user's screen.  The state machine in :mod:`tersio.overlay` is
tested; every line below is hand-driven or nothing.  Treat the arrangement as
argued rather than as measured until issue #33's hand-drives are recorded.
"""
from __future__ import annotations

import ctypes
import logging
import math
import threading
import time
from collections.abc import Callable

# gtk4-layer-shell has to be in the process before GTK is, and loading it here
# is the only way to arrange that from Python.  The library patches
# libwayland-client's proxy handling as it loads; GTK caches what it finds at
# import time, so a load that happens afterwards is too late.  Nothing raises
# and nothing is logged when it is too late — `init_for_window` simply does
# nothing, `is_layer_window` answers False, and every later call complains
# "GtkWindow is not a layer surface".  The window is then an ordinary one:
# focusable, in the task switcher, and underneath a full-screen window, which
# is three of GitHub issue #33's acceptance criteria failing at once and
# looking like a design mistake rather than a load order.
#
# Measured 2026-08-24 on this machine: without this line `is_layer_window` is
# False and four warnings are printed; with it, True and silence.
#
# A failure here is left to raise.  `tersio.overlay.wrap` catches everything
# this module can throw and starts Tersio without a sign, so the cost is the
# overlay rather than the program — and a layer-shell library that will not
# load is exactly the case where there is no overlay to be had.
ctypes.CDLL("libgtk4-layer-shell.so.0")

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
# Gdk ships a 3.0 alongside the 4.0, and an unpinned import picks whichever the
# typelib loader reaches first — a warning today, the wrong toolkit tomorrow.
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")

from gi.repository import Gdk, GLib, Gtk, Gtk4LayerShell  # noqa: E402

from tersio.desktop.instruction_field_gtk import build_instruction_field  # noqa: E402
from tersio.box import (  # noqa: E402
    COPY,
    DISMISS,
    MAX_TEXT_HEIGHT_PX,
    WRONG,
    BoxError,
    Layout,
    ShowTicket,
)
from tersio.desktop.copykeys import ARRIVED  # noqa: E402
from tersio.desktop.copykeys import copy_key  # noqa: E402
from tersio.desktop.copykeys import routed  # noqa: E402
from tersio.desktop.revision_result_gtk import RevisionResult  # noqa: E402
from tersio.desktop import signgeometry  # noqa: E402
from tersio.exception_text import exception_text  # noqa: E402
from tersio.microphone_level import MicrophoneLevel  # noqa: E402
from tersio.overlay import OverlayError  # noqa: E402

#: Escape's key value, which hands a revision's box on as *Dismiss* (GitHub
#: issue #629).  GDK's ``KEY_Escape``, written here so nothing has to load GDK
#: to read it.
KEY_ESCAPE = 0xFF1B

logger = logging.getLogger(__name__)

#: How long to wait for the GTK thread to have a window ready.  Generous: it is
#: paid once, at startup, and it is a thread start plus a Wayland connection.
#: A bound rather than no bound at all, because ``CLAUDE.md`` § Traps has the
#: rule — anything that waits on the desktop needs a timeout and a visible
#: failure, never an indefinite wait and never a silent one.
START_TIMEOUT_S = 5.0

#: How long the end of the program waits for the GTK thread to leave its main
#: loop (GitHub issue #691).  Short, because the loop only has to see one idle
#: callback; a thread that needs longer is stuck, and the quit goes on without it.
STOP_TIMEOUT_S = 3.0

#: How far both surfaces' windows sit from the edges they are anchored to, in
#: pixels.  The plates carry a 16 px CSS margin of their own so their shadow has
#: room to draw, and 8 + 16 keeps the visible distance from the screen's edge at
#: 24 px (``docs/design/handoff.md`` § The sign and the box, change 2).
MARGIN_PX = 8

#: The sign picture's stroke colour, ``on-plate`` (#f4f2ee) as cairo's 0 to 1 floats.
ON_PLATE = (0xF4 / 255, 0xF2 / 255, 0xEE / 255)

#: cairo's ``LineCap.ROUND``, spelled as the integer so no ``cairo`` import is needed.
_ROUND_CAP = 1

#: Pango's ``EllipsizeMode.END``, spelled as the integer so no ``Pango`` import is needed.
_ELLIPSIZE_END = 3

#: The clock the sign's motion runs on; a name of its own so a test can set it.
_now = time.monotonic

#: The widest the box gets, in pixels.  A long dictation wraps rather than
#: stretching across the screen — the box appears in a corner, and a corner
#: stops being one at 1200 px wide.
BOX_WIDTH_PX = 460

#: The names the compositor knows these surfaces by.  KWin shows them in its
#: own debugging, and a rule written against either would match on it.
NAMESPACE = "tersio-overlay"
BOX_NAMESPACE = "tersio-box"

#: The whole appearance: the graphite plate of Tersio's design system, kept
#: word for word from ``docs/design/stylesheets/tersio-overlay.gtk.css`` (which
#: ``docs/design/handoff.md`` repeats).  Edit the design file first, then copy.
#: Both surfaces carry their own dark plate, so they read on any wallpaper.
STYLE = """
/* Tersio — the sign and the box, GTK 4. Quiet graphite.
   Plain values on purpose: CSS variables need GTK 4.16, and Tersio runs on older GTK.
   Existing class names kept; new ones: tersio-surface, tersio-sign-graphic, tersio-sign-word,
   tersio-box-button, tersio-box-copy, tersio-entering. */

/* The layer-shell windows themselves draw nothing: the plate is the widget inside. */
window.tersio-surface {
    background-color: transparent;
    box-shadow: none;
}

/* ---- The sign: graphic + word on a pill ---------------------------------- */
.tersio-sign {
    background-color: rgba(28, 27, 25, 0.92);   /* plate-sign */
    color: #f4f2ee;                              /* on-plate */
    border: 1px solid rgba(255, 255, 255, 0.18); /* plate-edge */
    border-radius: 999px;                        /* radius-pill */
    padding: 8px 16px 8px 12px;                  /* pad-sign-y, space-16, pad-sign-x */
    margin: 16px;                                /* room for the shadow: MARGIN_PX becomes 8 */
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.32), 0 1px 3px rgba(0, 0, 0, 0.24);
    transition: opacity 180ms cubic-bezier(0.2, 0, 0, 1), transform 180ms cubic-bezier(0.2, 0, 0, 1);
}
.tersio-sign-graphic {          /* a Gtk.DrawingArea; draws with its own color */
    min-width: 44px;
    min-height: 20px;
    color: #f4f2ee;
}
.tersio-sign-word {
    font-size: 14px;
    font-weight: 600;
    margin-left: 8px;           /* space-8 */
}

/* ---- The box --------------------------------------------------------------- */
.tersio-box {
    background-color: rgba(28, 27, 25, 0.94);   /* plate */
    border: 1px solid rgba(255, 255, 255, 0.18); /* plate-edge */
    border-radius: 14px;                         /* radius-box */
    padding: 14px 16px;                          /* pad-box-y pad-box-x */
    margin: 16px;                                /* room for the shadow: MARGIN_PX becomes 8 */
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.32), 0 1px 3px rgba(0, 0, 0, 0.24);
    transition: opacity 180ms cubic-bezier(0.2, 0, 0, 1), transform 180ms cubic-bezier(0.2, 0, 0, 1);
}

/* Appearing: add tersio-entering before the first frame, remove it on the next.
   Leaving: add it again, wait 120 ms, then hide. GTK skips transitions when the
   desktop has animations turned off, so nothing else is needed for that. */
.tersio-sign.tersio-entering,
.tersio-box.tersio-entering {
    opacity: 0;
    transform: translateY(6px);
}

/* The editable text. The view and the text node inside it are both set, or the
   theme's own background and colour fight the plate. */
.tersio-box-text,
.tersio-box-text text {
    background-color: transparent;
    color: #f4f2ee;
    caret-color: #f4f2ee;
    font-size: 15px;
}
.tersio-box-text text selection {
    background-color: rgba(143, 193, 181, 0.38); /* selection */
    color: #f4f2ee;
}

/* The scroller that caps the text's height: furniture, not a surface. */
.tersio-box-scroll,
.tersio-box-scroll > viewport {
    background-color: transparent;
}
.tersio-box-scroll scrollbar {
    background-color: transparent;
    border: none;
}
.tersio-box-scroll scrollbar slider {
    background-color: rgba(244, 242, 238, 0.66);
    min-width: 4px;
    border-radius: 2px;
}

.tersio-box-note {
    color: rgba(244, 242, 238, 0.66);            /* on-plate-muted */
    font-size: 12px;
    font-feature-settings: "tnum";
}

/* A revision's instruction, quoted under the revised text. */
.tersio-box-instruction {
    color: rgba(244, 242, 238, 0.66);            /* on-plate-muted */
    font-size: 12px;
}

/* The box's one message place: Tersio's own words, plain, never red. */
.tersio-box-message {
    color: #f4f2ee;                              /* on-plate */
    font-size: 13px;
}

/* The mark: the one line the user is asked to read. Amber, not red: delivered. */
.tersio-box-mark {
    color: #ffcc66;                              /* caution */
    font-size: 13px;
    font-weight: 600;
}

/* ---- The buttons: Wrong, Dismiss (quiet), Copy (primary) ------------------- */
button.tersio-box-button {
    background-image: none;
    background-color: rgba(255, 255, 255, 0.08); /* control */
    color: #f4f2ee;
    border: 1px solid rgba(255, 255, 255, 0.16);  /* control-edge */
    border-radius: 8px;                           /* radius-control */
    box-shadow: none;
    text-shadow: none;
    min-height: 28px;                             /* control-height */
    padding: 4px 12px;
    font-size: 13px;
    font-weight: 600;
    outline: 0 solid transparent;
    transition: background-color 100ms cubic-bezier(0.2, 0, 0, 1);
}
button.tersio-box-button:hover {
    background-color: rgba(255, 255, 255, 0.14);  /* control-hover */
}
button.tersio-box-button:active {
    background-color: rgba(255, 255, 255, 0.20);  /* control-active */
}
button.tersio-box-button:focus-visible {
    outline: 2px solid #8fc1b5;                   /* accent */
    outline-offset: 2px;
}
button.tersio-box-button.tersio-box-copy {
    background-color: #f4f2ee;                    /* primary */
    color: #1c1b19;                               /* on-primary */
    border-color: #f4f2ee;
}
button.tersio-box-button.tersio-box-copy:hover {
    background-color: #ffffff;                    /* primary-hover */
    border-color: #ffffff;
}
"""


class _GtkThread:
    """The one thread that owns GTK, shared by every surface Tersio draws.

    GTK insists that every call comes from the thread that initialised it, and
    ``GLib.idle_add`` targets the default main context, which exactly one
    thread may own.  So there is one of these for the life of the process, and
    both the sign and the box are built on it.

    Constructing it only *starts* the thread; every user then calls
    :meth:`ensure_ready`, which waits — bounded — for GTK to be up and raises
    if it is not.  **The split is what keeps the one-thread promise on a slow
    desktop** (GitHub issue #81): the old shape waited inside ``__init__``, so
    a start slower than the timeout raised with the module-level ``_thread``
    still ``None`` — the thread it had started came alive a moment later,
    orphaned inside ``loop.run()``, and the next caller built a **second** GTK
    thread beside it.  Now the thread is stored before anyone waits, a caller
    that times out has changed nothing, and a later caller waits on the *same*
    thread — which may well have become ready by then, in which case it gets
    its surface after all.

    :func:`tersio.overlay.wrap` and :func:`tersio.box.build` are what catch
    the raise and carry on without a surface.

    The thread is a daemon thread, and since GitHub issue #691 it has a stop:
    :meth:`stop`, called once, after the daemon's run is over.  It used to have
    none, on the reasoning that the Wayland connection closes with the process
    and the compositor takes the surfaces down with it.  That left the main
    loop dispatching, with Python handlers connected to GTK signals (``map``,
    ``notify::visible``, ``clicked``, key controllers), while the interpreter
    finalized, and one quit in eleven from the tray ended in a segmentation
    fault inside ``g_main_loop_run``.  The stop makes the loop return, from its
    own thread, and waits for the thread to end — bounded, because a loop stuck
    inside a callback never hears it, and a quit must not wait on that.  What
    the stop does **not** do is tear a surface down: widgets are left as they
    are, so nothing is emitted from the wrong thread on the way out.
    """

    def __init__(self) -> None:
        self._ready = threading.Event()
        self._loop_lock = threading.Lock()
        self._loop: "GLib.MainLoop | None" = None
        self._stop_asked = False
        self._failure: BaseException | None = None
        self._thread = threading.Thread(
            target=self._serve, name="tersio-gtk", daemon=True
        )
        self._thread.start()

    def ensure_ready(self) -> None:
        """Wait, bounded, for GTK to be up — and raise if it is not.

        Safe to call from any thread, any number of times: a caller that gave
        up does not spoil the thread for the next one.  A *real* failure
        (``Gtk.init_check`` said no display) is permanent and raises for every
        caller; a timeout may resolve itself.
        """
        if not self._ready.wait(START_TIMEOUT_S):
            raise OverlayError(
                f"GTK did not start within {START_TIMEOUT_S:.0f} s — it started "
                f"and then stopped answering"
            )
        if self._failure is not None:
            raise OverlayError(f"GTK could not be started: {self._failure}") from (
                self._failure
            )

    def _serve(self) -> None:
        """Own GTK for the life of the process."""
        try:
            # ``init_check`` rather than ``init``: the latter ends the process
            # when there is no display, which would turn a missing overlay into
            # a Tersio that will not start.
            if not Gtk.init_check():
                raise OverlayError(
                    "GTK could not reach the display — Tersio is not running in a "
                    "graphical session, or WAYLAND_DISPLAY is not set"
                )
            _install_the_style()
        except BaseException as exc:  # noqa: BLE001
            self._failure = exc
            self._ready.set()
            return

        loop = GLib.MainLoop()
        with self._loop_lock:
            if self._stop_asked:
                # Stopped before the loop ever ran: there is nothing to quit.
                self._ready.set()
                return
            self._loop = loop
        self._ready.set()
        loop.run()

    def stop(self, timeout_s: "float | None" = None) -> bool:
        """End the thread: quit its main loop from the loop's own thread, and wait.

        Returns whether the thread had ended within *timeout_s* (default
        :data:`STOP_TIMEOUT_S`).  ``False`` means it had not, and the caller
        goes on without it (GitHub issue #691).  Called from the one place, the
        end of ``python -m tersio``; calling it again is harmless.

        The quit is queued with ``GLib.idle_add`` so that it runs on the GTK
        thread, after whatever the thread is doing: the loop is never told to
        stop from another thread while it is inside a callback.
        """
        wait = STOP_TIMEOUT_S if timeout_s is None else timeout_s
        with self._loop_lock:
            self._stop_asked = True
            loop = self._loop
        if loop is not None:
            GLib.idle_add(self._quit_the_loop, loop)
        self._thread.join(wait)
        return not self._thread.is_alive()

    @staticmethod
    def _quit_the_loop(loop: "GLib.MainLoop") -> bool:
        loop.quit()
        return GLib.SOURCE_REMOVE

    def build(self, make):  # noqa: ANN001, ANN202
        """Run *make* on the GTK thread and hand back what it returned.

        Widgets have to be made there, and the caller is standing on the
        asyncio loop's worker thread waiting for a window.  The wait is bounded
        for the reason ``CLAUDE.md`` § Traps gives: anything that waits on the
        desktop needs a timeout and a visible failure, never an indefinite wait
        and never a silent one.
        """
        done = threading.Event()
        abandoned = threading.Event()
        made: dict[str, object] = {}

        def run() -> bool:
            # A caller that timed out is gone; building the window anyway would
            # leak widgets nobody holds and nobody will ever present.
            if abandoned.is_set():
                return GLib.SOURCE_REMOVE
            try:
                made["value"] = make()
            except BaseException as exc:  # noqa: BLE001
                made["error"] = exc
            finally:
                done.set()
            return GLib.SOURCE_REMOVE

        GLib.idle_add(run)
        if not done.wait(START_TIMEOUT_S):
            abandoned.set()
            raise OverlayError(
                f"GTK did not build a window within {START_TIMEOUT_S:.0f} s"
            )
        error = made.get("error")
        if error is not None:
            raise OverlayError(f"the window could not be built: {error}") from error
        return made["value"]


#: The shared thread, built on first use and never rebuilt.  Guarded because
#: the sign and the box are built one after the other from the same worker
#: thread today, and a second caller arriving from anywhere else must wait for
#: the first rather than start a second GTK.
_thread_lock = threading.Lock()
_thread: "_GtkThread | None" = None


def gtk_thread() -> _GtkThread:
    """The one GTK thread, started if it is not running yet.

    ``_thread`` is assigned the moment the object exists — *before* anyone
    waits on readiness — so a slow GTK start can never leave an orphan thread
    behind for the next caller to duplicate (GitHub issue #81).  The bounded
    wait, and the raise a caller sees when GTK is not up, live in
    :meth:`_GtkThread.ensure_ready`.
    """
    global _thread
    with _thread_lock:
        if _thread is None:
            _thread = _GtkThread()
        thread = _thread
    thread.ensure_ready()
    return thread


def stop_gtk_thread(timeout_s: "float | None" = None) -> bool:
    """Stop the GTK thread if one was ever started, and say whether it ended.

    **Never starts one**: with no thread this answers ``True`` and leaves
    ``_thread`` as it was (GitHub issue #691).  The thread stays stored, and
    stopped, so a late :func:`gtk_thread` caller gets the stopped thread and
    its surfaces are refused, never a second GTK thread.
    """
    with _thread_lock:
        thread = _thread
    if thread is None:
        return True
    return thread.stop(timeout_s)


def _install_the_style() -> None:
    """Put :data:`STYLE` on the display, once, for every surface at once.

    ``load_from_string`` rather than ``load_from_data``: the latter takes a
    length as well and its PyGObject override has changed shape across
    versions, while this one has been the documented call since GTK 4.12 and
    this machine runs 4.18.
    """
    provider = Gtk.CssProvider()
    provider.load_from_string(STYLE)
    Gtk.StyleContext.add_provider_for_display(
        Gdk.Display.get_default(),
        provider,
        Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
    )


def _bottom_window(namespace: str, *, corner: bool) -> "Gtk.Window":
    """A layer-shell surface at the bottom of the screen.

    The properties both surfaces need, in one place so that neither can lose
    one by being edited alone — above all the keyboard mode.  *corner* is the
    one thing they differ in: the box goes in the bottom-right corner, the sign
    centred at the bottom (GitHub issue #100).

    **Why the sign moved.**  It used to share the corner and sit above the
    tallest box the box could be, so the two could never overlap.  On
    Hyprland, on a laptop screen, that height put it in the middle of the right
    edge — reported from the hand-drive of issue #97 on 2026-09-17, and
    Nicklas decided the sign goes centred at the bottom.  Layer shell centres a
    surface on any axis it is not anchored on, so the sign is anchored to the
    bottom edge and to nothing else.

    **What that gives up.**  The two can overlap again, sideways now: the box
    takes the right-hand :data:`BOX_WIDTH_PX` plus its margin and padding —
    about 516 px — and the sign takes the middle.  On a screen narrower than
    roughly 1 200 logical pixels a sign drawn while a box is up covers the
    box's left edge.  Inferred from the numbers here, not measured; GitHub
    issue #86's last criterion is the hand-drive that would measure it.
    """
    window = Gtk.Window()
    window.set_decorated(False)
    window.set_resizable(False)
    # The window itself draws nothing; the plate is the widget inside it.
    window.add_css_class("tersio-surface")

    Gtk4LayerShell.init_for_window(window)
    Gtk4LayerShell.set_namespace(window, namespace)
    # Above a full-screen window.
    Gtk4LayerShell.set_layer(window, Gtk4LayerShell.Layer.OVERLAY)
    # **Neither surface asks for the keyboard when it is built** (GitHub issues
    # #33, #41 and #42).  For the sign that is permanent: it appears during
    # every dictation, it has nothing to type into, and the window the user was
    # typing in keeps its cursor.  For the box it is the resting state — the
    # box raises its own mode as it appears and drops it back here before it
    # goes down (:meth:`GtkBox._show_now`, :meth:`GtkBox._hide_now`), so a box
    # that is not on screen holds nothing.
    #
    # **Do not turn this line into a parameter.**  One function serves both
    # surfaces so that neither can lose a property by being edited alone, and
    # a mode chosen per caller is exactly how the sign would quietly acquire
    # the keyboard.  ``tests/test_box.py`` reads this file as text and fails if
    # ``EXCLUSIVE`` ever appears outside ``GtkBox``.
    Gtk4LayerShell.set_keyboard_mode(window, Gtk4LayerShell.KeyboardMode.NONE)
    Gtk4LayerShell.set_anchor(window, Gtk4LayerShell.Edge.BOTTOM, True)
    Gtk4LayerShell.set_margin(window, Gtk4LayerShell.Edge.BOTTOM, MARGIN_PX)
    if corner:
        Gtk4LayerShell.set_anchor(window, Gtk4LayerShell.Edge.RIGHT, True)
        Gtk4LayerShell.set_margin(window, Gtk4LayerShell.Edge.RIGHT, MARGIN_PX)
    return window


class _InputRegion:
    """Makes a window take clicks on its plate and nowhere else (GitHub issue #413).

    The plates carry 16 px of transparent CSS margin for their shadow
    (:data:`STYLE`), inside the layer-shell window.  A layer surface takes
    pointer input over its whole area unless an input region says otherwise, so
    without this the transparent band would swallow clicks meant for the window
    beneath.  The region is the plate's own allocation, read in the window's
    coordinates (which a layer surface shares).  CSS margin lies outside a
    widget's allocation in GTK 4; that is inferred from GTK's source, and
    #413's own entry in ``docs/acceptance-queue.md`` (under "Board run of
    2026-12-02") is what confirms it.

    **The region is set when the window is mapped and again whenever the
    plate's allocation differs from the last one set**: the box with longer
    text, the sign as its pill eases wider or narrower
    (:meth:`GtkSign._hold_the_plate_to`).  A change is followed a frame late at
    most, and **each change asks the window for one redraw** so the region is
    committed with a frame even when this was the last repaint (#456).  A
    surface that does not exist yet, or a plate not yet laid out (an empty
    rectangle would make the whole window click-through), is waited for.
    **A failure to set it is logged once** and the plate shows as it would
    have: nothing here is raised into the frame clock.

    **The check runs only while the plate can be changing** (#455).  A widget
    with a tick callback keeps GTK's frame clock running for as long as it is
    mapped, so a callback that never ended would wake GTK every frame for as
    long as a box stayed up.  The callback is installed by :meth:`watch` — on
    map, on every show of new contents, whenever the text of the box changes
    (it is editable), and for each step of the sign's width ease and the
    release that ends it — and **removes itself once
    :data:`SETTLED_FRAMES` frames in a row found the allocation unchanged**.
    Each :meth:`watch` starts that count again; one that finds the callback
    installed only restarts the count, so there is never a second callback on
    the window.  Waiting for a surface or a layout is not a quiet frame; a
    region that could not be set is (it was logged once, and the next
    :meth:`watch` tries again).

    Runs on the GTK thread and nowhere else.
    """

    #: Frames in a row with the allocation unchanged before the check removes
    #: itself.  GTK lays a plate out after the frame's tick callbacks, so a size
    #: asked for in one frame shows in the next; the rest is margin.
    SETTLED_FRAMES = 8

    def __init__(self, window: "Gtk.Window", plate: "Gtk.Widget", name: str) -> None:
        self._window = window
        self._plate = plate
        self._name = name
        self._set: tuple | None = None
        self._failure: str | None = None
        self._tick: int | None = None
        self._quiet = 0
        self._watch_failure: str | None = None
        window.connect("map", self._mapped)
        # Hiding the window destroys its surface; the next one has no region.
        window.connect("unmap", self._unmapped)
        # Where the surface that changes the plate's contents finds this: its
        # window, which both of them hold, so no builder has to hand it back.
        window.input_region = self

    def watch(self) -> None:
        """Check the plate on each frame until it has stayed put for a few of them.

        On the window, not the plate: the plates' own tick callbacks are the
        entrance's and the fade's, and each is counted on its own widget.

        **A failure is logged once and never raised**: callers are a box's show,
        its restore and the sign's frame, and none of them may be taken down by
        a region that cannot follow its plate (the plate shows as it would have,
        as for :meth:`_follow`).
        """
        try:
            self._quiet = 0
            if self._tick is None:
                self._tick = self._window.add_tick_callback(self._frame)
        except Exception as exc:  # noqa: BLE001
            reason = exception_text(exc)
            if reason != self._watch_failure:
                self._watch_failure = reason
                logger.error(
                    "the %s's input region could not be set to watch its plate, "
                    "so it may lag the plate's size: %s", self._name, reason
                )

    def _mapped(self, _window) -> None:  # noqa: ANN001
        self._set = None
        self._follow()
        self.watch()

    def _unmapped(self, _window) -> None:  # noqa: ANN001
        self._set = None
        # An unmapped window has no frame clock to run it.
        if self._tick is not None:
            self._window.remove_tick_callback(self._tick)
            self._tick = None

    def _frame(self, _widget, _frame_clock) -> bool:  # noqa: ANN001
        self._quiet = self._quiet + 1 if self._follow() else 0
        if self._quiet >= self.SETTLED_FRAMES:
            self._tick = None
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def _follow(self) -> bool:
        """Make the region the plate's; say whether this frame was a quiet one.

        Quiet is the plate unchanged since the region was set, or a region that
        could not be set (logged once).  Waiting for a surface or for the plate's
        layout is not quiet, and neither is a change.
        """
        try:
            surface = self._window.get_surface()
            if surface is None:
                return False
            found, rect = self._plate.compute_bounds(self._window)
            if not found:
                return False
            wanted = (
                math.floor(rect.get_x()), math.floor(rect.get_y()),
                math.ceil(rect.get_width()), math.ceil(rect.get_height()),
            )
            if wanted[2] <= 0 or wanted[3] <= 0:
                return False
            if wanted == self._set:
                return True
            # Imported here: only a surface that is about to get a region needs
            # pycairo, and a build without it says so on this line (logged
            # once below) rather than by taking the overlay down.
            import cairo  # noqa: PLC0415

            surface.set_input_region(cairo.Region(cairo.RectangleInt(*wanted)))
            self._set = wanted
            # A surface's input region takes effect with its next commit, and
            # this frame may be the last repaint (the sign's pill finishing its
            # narrowing): ask for one more so the region is committed with a
            # frame (#456).  Only after the region was set, so a region that
            # could not be set asks for nothing.
            self._window.queue_draw()
            return False
        except Exception as exc:  # noqa: BLE001
            reason = exception_text(exc)
            if reason != self._failure:
                self._failure = reason
                logger.error(
                    "the %s could not be limited to its plate for clicks, so its "
                    "transparent margin takes them too: %s", self._name, reason
                )
            return True


#: The class that puts a surface at its "not yet here" look: transparent and
#: 6 px low (:data:`STYLE`).  Added before the first frame of an appearance and
#: removed on the next, which is when the stylesheet's transition runs; added
#: again to leave.  ``docs/design/handoff.md``, code change 5.
ENTERING = "tersio-entering"

#: How long a surface waits between starting to leave and going, in
#: milliseconds: the design system's ``duration-exit`` (120 ms).
LEAVE_MS = 120

#: Every surface whose leave is waiting to hide its window, so that an
#: on-demand box can end them before it maps (GitHub issue #444; see
#: :meth:`_Motion.end_the_other_leaves`).  Touched on the GTK thread only.
_LEAVING: "set[_Motion]" = set()


def _animations_on() -> bool:
    """GTK's animation setting, ``gtk-enable-animations``, read fresh each time.

    It is the only animation setting Tersio reads.  On a desktop that passes
    its own animation setting on to GTK (KDE Plasma 6) turning that off turns
    this off too; Hyprland's own ``animations { enabled = no }`` is not read.
    """
    return bool(Gtk.Settings.get_default().get_property("gtk-enable-animations"))


class _Motion:
    """How one surface enters and leaves (GitHub issue #401).

    Runs on the GTK thread and nowhere else.  *styled* is the widget carrying
    the plate's CSS class; the window is what is shown and hidden.

    **Appearing** adds :data:`ENTERING` before the window is presented and
    takes it off on the surface's next frame.  **Leaving** adds it again, waits
    :data:`LEAVE_MS` and only then runs the caller's *finish* (which hides the
    window).  **A show that arrives during a leave cancels the leave**: the
    timer is removed, so the pending hide can never take down the newer
    surface, and the surface fades back in from where it was.  With
    GTK's animation setting (``gtk-enable-animations``) off nothing waits: it
    appears and goes at once.
    """

    def __init__(self, window: "Gtk.Window", styled: "Gtk.Widget") -> None:
        self._window = window
        self._styled = styled
        self._enter_tick: int | None = None
        self._leave_timer: int | None = None

    @property
    def leaving(self) -> bool:
        """Whether a leave is waiting to hide the window."""
        return self._leave_timer is not None

    def arriving(self, animate: bool) -> None:
        """Call just before presenting the window."""
        was_leaving = self._cancel_the_leave()
        if not animate:
            self._stop_entering()
            self._styled.remove_css_class(ENTERING)
            return
        if self._window.is_visible() and not was_leaving:
            return  # a surface already up is replaced in place, not re-entered
        self._styled.add_css_class(ENTERING)
        if self._enter_tick is None:
            self._enter_tick = self._styled.add_tick_callback(self._entered)

    def leave(self, animate: bool, finish) -> None:  # noqa: ANN001
        """Run *finish* after the leave's wait, or now with animations off."""
        self._stop_entering()
        self._cancel_the_leave()
        if not animate or not self._window.is_visible():
            self._styled.remove_css_class(ENTERING)
            finish()
            return
        self._styled.add_css_class(ENTERING)
        self._leave_timer = GLib.timeout_add(LEAVE_MS, self._left, finish)
        self._finish = finish
        _LEAVING.add(self)

    def end_the_other_leaves(self) -> None:
        """Hide now every *other* surface that is waiting to leave.

        For the on-demand box, just before it maps (GitHub issue #444).
        Hyprland gives an on-demand surface the keyboard when it maps, and every
        layer surface that unmaps afterwards makes Hyprland look again at what
        is under the pointer; with focus following the mouse, that look hands
        the keyboard to the window there.  The sign is still fading out when
        the box maps, so it has to be gone first.  Measured on the laptop
        (Hyprland 0.56.2, 2026-12-04): the sign unmapped after the box, the
        keys went to the window behind; before it, or in the same step, the
        keys went to the box.

        Not this surface's own leave: a box shown while it fades out cancels
        that in :meth:`arriving`, and its finish would clear the new text.
        """
        for motion in list(_LEAVING):
            if motion is not self:
                motion._end_the_leave_now()

    def _end_the_leave_now(self) -> None:
        if self._cancel_the_leave():
            self._finish()

    def _entered(self, _widget, _frame_clock) -> bool:  # noqa: ANN001
        """The surface's first frame is out: let the transition run."""
        self._enter_tick = None
        self._styled.remove_css_class(ENTERING)
        return GLib.SOURCE_REMOVE

    def _left(self, finish) -> bool:  # noqa: ANN001
        self._leave_timer = None
        _LEAVING.discard(self)
        finish()
        return GLib.SOURCE_REMOVE

    def _stop_entering(self) -> None:
        if self._enter_tick is not None:
            self._styled.remove_tick_callback(self._enter_tick)
            self._enter_tick = None

    def _cancel_the_leave(self) -> bool:
        """Remove a waiting leave; say whether there was one."""
        if self._leave_timer is None:
            return False
        GLib.source_remove(self._leave_timer)
        self._leave_timer = None
        _LEAVING.discard(self)
        return True


def _paint_strokes(cr, strokes) -> None:  # noqa: ANN001
    """Paint the geometry's strokes onto *cr*: the sign's and the field's."""
    red, green, blue = ON_PLATE
    cr.set_line_cap(_ROUND_CAP)
    for line in strokes:
        cr.set_source_rgba(red, green, blue, line.opacity)
        cr.set_line_width(line.width)
        cr.move_to(line.x1, line.y1)
        cr.line_to(line.x2, line.y2)
        cr.stroke()


class GtkSign:
    """A layer-shell surface centred at the bottom, driven from anywhere.

    Constructing it starts the shared GTK thread and builds the window, and
    raises :class:`tersio.overlay.OverlayError` if either fails — so a machine
    that cannot draw finds out at startup rather than mid-dictation.
    :func:`tersio.overlay.wrap` is what catches that and carries on without a
    sign.

    It sits centred at the bottom rather than in the box's corner
    (:func:`_bottom_window`, GitHub issue #100), because both are up at once
    whenever a new dictation is spoken before the last one's box has been
    copied.

    **What it draws (GitHub issue #402).**  A horizontal plate holding a small
    moving picture and the word.  *Which strokes* the picture shows at a given
    moment is :mod:`tersio.desktop.signgeometry`'s arithmetic; this class only
    paints them and keeps the clock.  The picture redraws on the widget's frame
    clock, and **only while the sign is visible**: the tick callback is added
    when the sign is shown and removed the moment it is hidden, and a tick that
    arrives for a hidden window removes itself.  With GTK's animation setting
    (``gtk-enable-animations``) off every state is its still frame and no tick
    is ever added; Hyprland's own ``animations { enabled = no }`` is not read.
    A change of state cross-fades the picture and the word.
    The sign never takes the keyboard or the pointer.  Everything but the
    constructor and :meth:`show` and :meth:`hide` runs on the one GTK thread;
    the constructor installs the draw function (``set_draw_func``) from the
    thread that builds the sign, as :class:`GtkBox`'s ``connect`` calls do.

    **Listening follows the microphone (GitHub issue #403).**  Built with the
    recorder's :class:`~tersio.microphone_level.MicrophoneLevel`, the sign reads
    it once per frame, on the GTK thread, and draws Listening's bars from it
    (:class:`~tersio.desktop.signgeometry.LevelBars`) instead of the stand-in
    loop.  The level takes no lock, so reading it never makes the recorder wait.
    A sign built without one draws the loop.

    :meth:`show` and :meth:`hide` return immediately from whichever thread
    calls them.  They are safe to call from the asyncio loop and they are safe
    to call out of order; the last one queued is the one the user sees.
    """

    def __init__(self, level: "MicrophoneLevel | None" = None) -> None:
        self._gtk = gtk_thread()
        self._attach(*self._gtk.build(self._make), level=level)

    def _attach(
        self,
        window: "Gtk.Window",
        plate: "Gtk.Box",
        graphic: "Gtk.DrawingArea",
        label: "Gtk.Label",
        *,
        level: "MicrophoneLevel | None" = None,
    ) -> None:
        """Hold the built widgets and start with nothing drawn."""
        self._window, self._plate, self._graphic, self._label = (
            window, plate, graphic, label,
        )
        # GTK-thread state: which state is drawn, since when, the tick
        # callback's id while one is installed, and a change of state
        # part-way through its cross-fade.
        self._state: str | None = None
        self._started = 0.0
        self._tick_id: int | None = None
        self._animate = True
        # [words, state, begun_at, applied]: *applied* turns true on the first
        # frame past the half-way point, so the new state is applied once.
        self._fade: "list | None" = None
        # The word the label holds, and the width easing between two words:
        # [from, to, begun_at, span], or None when the plate rests at its natural width.
        self._word = ""
        self._width: "list | None" = None
        self._drawing_failure: str | None = None
        # Listening's bars (GitHub issue #403): the level is the recorder's own
        # object, read here on the GTK thread and nowhere else; the bars are
        # this sign's own state.  ``None`` is a sign with no microphone to
        # follow, which draws Listening's stand-in loop.
        self._level = level
        self._bars = signgeometry.LevelBars()
        self._bars_at = 0.0
        self._graphic.set_draw_func(self._draw)
        self._motion = _Motion(window, plate)

    @staticmethod
    def _make() -> "tuple[Gtk.Window, Gtk.Box, Gtk.DrawingArea, Gtk.Label]":
        """Runs on the GTK thread.  Makes the window, the plate, the picture and the word."""
        window = _bottom_window(NAMESPACE, corner=False)
        plate = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        plate.add_css_class("tersio-sign")
        graphic = Gtk.DrawingArea()
        graphic.add_css_class("tersio-sign-graphic")
        graphic.set_content_width(signgeometry.WIDTH)
        graphic.set_content_height(signgeometry.HEIGHT)
        label = Gtk.Label(label="")
        label.add_css_class("tersio-sign-word")
        # Ellipsize (Pango's END) so the label can be held to fewer letters than
        # its text (``set_max_width_chars``): that is what lets the plate ease
        # narrower than the word it is leaving while that word fades out (#441,
        # #445).
        label.set_ellipsize(_ELLIPSIZE_END)
        plate.append(graphic)
        plate.append(label)
        # Never the pointer and never the keyboard: nothing in the sign can be
        # the target of a click or hold focus.
        for widget in (plate, graphic, label):
            widget.set_can_target(False)
            widget.set_focusable(False)
        window.set_child(plate)
        _InputRegion(window, plate, "sign")
        return window, plate, graphic, label

    def show(self, words: str) -> None:
        """Put *words* on screen, replacing whatever is there."""
        GLib.idle_add(self._show_now, words)

    def hide(self) -> None:
        """Take the sign off screen."""
        GLib.idle_add(self._hide_now)

    # ------------------------------------------------------------------
    # Everything below runs on the GTK thread and nowhere else.
    # ------------------------------------------------------------------

    @staticmethod
    def _animations_on() -> bool:
        """GTK's ``gtk-enable-animations``, read fresh each time the sign appears."""
        return _animations_on()

    def _apply(self, words: str, state: "str | None") -> None:
        """Make *words* and *state* what is drawn now."""
        self._label.set_text(words)
        self._word = words
        # The word is the sign's accessible name (the Sign card, Rules).
        self._plate.update_property([Gtk.AccessibleProperty.LABEL], [words])
        self._state = state
        self._started = _now()
        if state == signgeometry.LISTENING:
            # Each Listening begins at rest, not at the last one's loudest bar.
            self._bars = signgeometry.LevelBars()
            self._bars_at = self._started
        self._graphic.set_visible(state is not None)
        self._graphic.queue_draw()

    def _show_now(self, words: str) -> bool:
        """Called on the GTK thread by the idle queue.  Never runs twice."""
        try:
            state = signgeometry.state_for_words(words)
            if state is None:
                logger.error("the sign was asked for %r, which is none of its words", words)
            self._animate = self._animations_on()
            # A sign on its way out is not one to cross-fade from: it enters anew.
            visible = self._window.is_visible() and not self._motion.leaving
            if visible and self._animate and self._fade is not None:
                self._carry_the_fade_on(words, state)
            elif visible and self._animate and state != self._state:
                self._fade = [words, state, _now(), False]
                self._ease_the_width_to(words)
            else:
                self._fade = None
                self._release_the_width()
                self._set_opacity(1.0)
                self._apply(words, state)
            self._motion.arriving(self._animate)
            self._window.present()
            self._follow_the_frame_clock()
        except Exception as exc:  # noqa: BLE001
            # Raising here would land inside GLib, which has nowhere to put it.
            # Said out loud instead — the tree's fail-loud rule — and the
            # dictation carries on, which is the point of the whole file.
            logger.error(
                "the sign could not be made to say %r: %s", words, exception_text(exc)
            )
        return GLib.SOURCE_REMOVE

    def _carry_the_fade_on(self, words: str, state: "str | None") -> None:
        """A change of state arrived while a cross-fade runs: go on from its opacity.

        Before the half-way point the fade is still falling, so only its
        target changes.  Past it the old picture is gone and the fade is
        rising: the state already on screen is left to finish rising, and any
        other state begins a new fade that falls from the opacity reached, not
        from full.
        """
        fade = self._fade
        if not fade[3]:
            fade[0], fade[1] = words, state
            self._ease_the_width_to(words)
            return
        if state == self._state:
            return
        half = signgeometry.CROSSFADE_SECONDS / 2
        reached = min(max((_now() - fade[2] - half) / half, 0.0), 1.0)
        self._fade = [words, state, _now() - half * (1.0 - reached), False]
        self._ease_the_width_to(words)

    def _natural_width(self, words: str) -> float:
        """The plate's width when it holds *words* and nothing holds it wider.

        The label is given *words* for the length of the measurement and its own
        word back after, on the one GTK thread, so no frame sees the swap.
        """
        self._label.set_text(words)
        try:
            self._label.set_max_width_chars(-1)
            self._plate.set_size_request(-1, -1)
            return float(self._plate.measure(Gtk.Orientation.HORIZONTAL, -1)[1])
        finally:
            self._label.set_text(self._word)

    def _shown_width(self) -> float:
        """The plate's width on screen this moment."""
        if self._width is None:
            return self._natural_width(self._word)
        start, end, since, span = self._width
        return signgeometry.width_at(start, end, _now() - since, span)

    def _ease_the_width_to(self, words: str) -> None:
        """Begin easing the plate from the width it shows now to *words*' width.

        Runs on the cross-fade's clock: the ease lasts as long as the fade has
        left, so the width is at its end on the tick the fade is.  A change that
        arrives mid-ease starts from the width shown at that moment (#445, #448).
        """
        start = self._shown_width()
        remaining = self._fade[2] + signgeometry.CROSSFADE_SECONDS - _now()
        self._width = [start, self._natural_width(words), _now(), remaining]
        self._hold_the_plate_to(start)
        self._watch_the_plate()

    def _hold_the_plate_to(self, width: float) -> None:
        """Make the plate *width* wide, whatever the word it still holds asks for.

        This is the one place the plate's size changes while the width eases
        (:class:`_InputRegion` follows the plate's allocation, #413).
        ``set_size_request`` is only a minimum, so a word wider than *width* is
        first held to as many letters as fit; the request then makes up the last
        pixels.
        """
        target = math.ceil(width)
        letters = len(self._word)
        self._label.set_max_width_chars(-1)
        self._plate.set_size_request(-1, -1)
        while (
            letters > 1
            and self._plate.measure(Gtk.Orientation.HORIZONTAL, -1)[1] > target
        ):
            letters -= 1
            self._label.set_max_width_chars(letters)
        self._plate.set_size_request(target, -1)

    def _release_the_width(self) -> None:
        """The plate rests at its word's natural width again."""
        self._width = None
        self._label.set_max_width_chars(-1)
        self._plate.set_size_request(-1, -1)
        self._watch_the_plate()

    def _watch_the_plate(self) -> None:
        """The plate's size was just asked to change: have the input region watch it.

        Called where the size request changes (:meth:`_ease_the_width_to`,
        :meth:`_step_the_width`, :meth:`_release_the_width`), so the region's
        check is running from the start of an ease to a few frames after the
        release that ends it (#455).
        """
        self._window.input_region.watch()

    def _step_the_width(self) -> None:
        """One frame of the width: hold the plate to it, and end the ease at its end."""
        if self._width is None:
            return
        start, end, since, span = self._width
        elapsed = _now() - since
        if elapsed >= span:
            self._release_the_width()
        else:
            self._hold_the_plate_to(signgeometry.width_at(start, end, elapsed, span))
            self._watch_the_plate()

    def _follow_the_frame_clock(self) -> None:
        """Install the tick callback if the picture has to move; never twice."""
        if self._animate and self._tick_id is None:
            self._tick_id = self._graphic.add_tick_callback(self._tick)

    def _stop_following_the_frame_clock(self) -> None:
        if self._tick_id is not None:
            self._graphic.remove_tick_callback(self._tick_id)
            self._tick_id = None

    def _set_opacity(self, opacity: float) -> None:
        self._graphic.set_opacity(opacity)
        self._label.set_opacity(opacity)

    def _tick(self, _widget, _frame_clock) -> bool:  # noqa: ANN001
        """One frame.  A frame for a hidden sign draws nothing and ends the clock."""
        try:
            if not self._window.is_visible():
                self._tick_id = None
                return GLib.SOURCE_REMOVE
            if self._fade is not None:
                words, state, since, applied = self._fade
                opacity, switch = signgeometry.crossfade(_now() - since)
                if switch and not applied:
                    self._apply(words, state)
                    self._fade[3] = True
                if opacity >= 1.0 and switch:
                    self._fade = None
                self._set_opacity(opacity)
            self._step_the_width()
            self._follow_the_microphone()
            self._graphic.queue_draw()
        except Exception as exc:  # noqa: BLE001
            logger.error("the sign's frame failed and its picture stops: %s", exception_text(exc))
            self._tick_id = None
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def _follows_the_microphone(self) -> bool:
        """Whether Listening's picture is the microphone's level this frame.

        Not with animations off (the still frame stays, #402), and not for a
        sign built with no level to read.
        """
        return (
            self._animate
            and self._level is not None
            and self._state == signgeometry.LISTENING
        )

    def _follow_the_microphone(self) -> None:
        """One frame of Listening's bars: read the level once and move them on.

        Runs on the GTK thread from the frame clock.  The level is one attribute
        read and takes no lock, so the recorder's audio thread is never waited
        for (:mod:`tersio.microphone_level`).
        """
        if not self._follows_the_microphone():
            return
        now = _now()
        self._bars.step(self._level.value, now - self._bars_at)
        self._bars_at = now

    def _draw(self, _area, cr, _width, _height) -> None:  # noqa: ANN001
        """Paint the strokes the geometry gives for this moment.

        GTK calls this for every frame, and a failure raised here would land in
        GLib's standard error at the frame rate.  It is said once through the
        logger instead (again only if the reason changes) and nothing is drawn.
        """
        if self._state is None:
            return
        try:
            self._paint(cr)
        except Exception as exc:  # noqa: BLE001
            reason = exception_text(exc)
            if reason != self._drawing_failure:
                self._drawing_failure = reason
                logger.error("the sign's picture could not be drawn: %s", reason)

    def _paint(self, cr) -> None:  # noqa: ANN001
        """Paint the state's strokes onto *cr*, a pycairo context."""
        if self._follows_the_microphone():
            strokes = self._bars.strokes()
        elif self._animate:
            strokes = signgeometry.shapes(self._state, _now() - self._started)
        else:
            strokes = signgeometry.still(self._state)
        _paint_strokes(cr, strokes)

    def _hide_now(self) -> bool:
        """Called on the GTK thread by the idle queue.  Never runs twice."""
        try:
            self._stop_following_the_frame_clock()
            self._fade = None
            self._release_the_width()
            self._motion.leave(_animations_on(), self._take_down)
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "the sign could not be taken off screen: %s", exception_text(exc)
            )
        return GLib.SOURCE_REMOVE

    def _take_down(self) -> None:
        """The end of the leave: the window goes."""
        try:
            self._window.set_visible(False)
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "the sign could not be taken off screen: %s", exception_text(exc)
            )


class GtkBox:
    """The box: one finished dictation, its language, and two buttons.

    A second layer-shell surface, in the bottom-right corner, on the same thread
    (GitHub issue #41).  It draws and nothing else — every decision about what
    it says, and what a press achieves, is :mod:`tersio.box`'s, which is where
    those decisions can be tested.

    **Every press hands straight back over the thread boundary.**  They are
    called on the GTK thread; the callables they were given
    (:class:`tersio.box.Buttons`) are what know how to reach Tersio's event
    loop from there — and, for dismiss, that it need not.  Nothing about the
    clipboard, the text or the closing is decided here.

    The text scrolls rather than growing without limit
    (:data:`tersio.box.MAX_TEXT_HEIGHT_PX`), so a ten-minute dictation cannot
    push the surface past the top of the screen (GitHub issue #86).

    **The text is editable and the box takes the keyboard while it is up**
    (GitHub issue #42).  The one decision made in this file is *which* of the
    two copying gestures a ``Ctrl+C`` is — the buffer is the only thing that
    knows whether anything is selected — and even that is handed straight back
    as :attr:`~tersio.box.Buttons.copy` or
    :attr:`~tersio.box.Buttons.take_part`.
    """

    def __init__(self, level: "MicrophoneLevel | None" = None) -> None:
        # Re-labelled as the box's own failure. Everything below this point is
        # shared with the sign and raises the sign's error, and
        # :func:`tersio.box.build` is written against `BoxError` — a failure
        # arriving under the other name would take the generic branch and lose
        # the sentence that says what to install.
        try:
            self._gtk = gtk_thread()
            built = self._gtk.build(self._make)
        except OverlayError as exc:
            raise BoxError(f"the box cannot be drawn: {exc}") from exc
        (
            self._window,
            self._text,
            self._note,
            self._mark,
            self._copy,
            self._dismiss,
            self._wrong,
            self._keys,
            self._field,
        ) = built
        #: What this box's buttons do (:class:`tersio.box.Buttons`), replaced on
        #: every :meth:`show`.  ``None`` between boxes, so a press on a box
        #: being replaced cannot copy the text of the one before it.
        self._buttons = None
        #: The revision's layout this box was last arranged for, or ``None``
        #: for a dictation's (GitHub issue #629).  Read with ``getattr`` and a
        #: ``None`` default everywhere: the suite runs this class's methods
        #: over fake widgets without this constructor, and a harness that only
        #: knows a dictation's box must keep drawing one.
        self._laid_out: "Layout | None" = None
        self._motion = _Motion(self._window, self._window.get_child())
        self._copy.connect("clicked", self._copy_clicked)
        self._dismiss.connect("clicked", self._dismiss_clicked)
        self._wrong.connect("clicked", self._wrong_clicked)
        self._revision_result = RevisionResult(Gtk, self)
        self._keys.connect("key-pressed", self._key_pressed)
        self._field.report_to(lambda: self._buttons)
        if level is not None:
            self._field.progress.level = level

    @staticmethod
    def _make() -> tuple:
        """Runs on the GTK thread.  Makes the window and everything on it."""
        window = _bottom_window(BOX_NAMESPACE, corner=True)
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        column.add_css_class("tersio-box")
        column.set_size_request(BOX_WIDTH_PX, -1)

        # A view rather than a label, because the user edits it (GitHub issue
        # #42).  Everything else about it is what the label did: it wraps to the
        # box's width, it does not grow past `MAX_TEXT_HEIGHT_PX`, and it is the
        # only thing on the box that can hold the cursor.
        text = Gtk.TextView()
        text.add_css_class("tersio-box-text")
        text.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        text.set_editable(True)
        text.set_monospace(False)
        text.set_left_margin(0)
        text.set_right_margin(0)

        # The height cap (GitHub issue #86).  `propagate_natural_height` is
        # what keeps a one-line dictation in a one-line box: the scroller asks
        # for exactly as much room as the label wants, and stops asking at
        # `MAX_TEXT_HEIGHT_PX`.  Without it every box would be the maximum
        # height whatever it held.
        #
        # `NEVER` horizontally, because the view already wraps to
        # `BOX_WIDTH_PX` — a horizontal scrollbar here would mean the wrapping
        # had failed rather than that the user should scroll.
        scroller = Gtk.ScrolledWindow()
        scroller.add_css_class("tersio-box-scroll")
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_propagate_natural_height(True)
        scroller.set_max_content_height(MAX_TEXT_HEIGHT_PX)
        scroller.set_child(text)

        # The mark's own line, above the row and below the text (GitHub issue
        # #24). Its own label rather than more of the note, because it is
        # styled to be read and the note is styled to be ignored — and it is
        # hidden rather than emptied when there is nothing to say, so an
        # unmarked box is exactly as tall as it was before the mark existed.
        mark = Gtk.Label(label="")
        mark.add_css_class("tersio-box-mark")
        mark.set_wrap(True)
        mark.set_xalign(0.0)
        mark.set_max_width_chars(48)
        mark.set_visible(False)

        # A revision's instruction field (GitHub issues #629 and #632), hidden
        # on a dictation's box so that box is exactly as tall as it was.
        field = build_instruction_field(
            Gtk, Gdk, GLib,
            paint=_paint_strokes, animations_on=lambda: _animations_on(),
        )

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        note = Gtk.Label(label="")
        note.add_css_class("tersio-box-note")
        note.set_xalign(0.0)
        note.set_hexpand(True)
        # Read left to right, and the one that keeps the dictation is the one
        # under the hand: the two that throw it away come first, and copy last.
        # Thumbs-down sits beside dismiss because the two do the same thing to
        # the box and differ only in what they say about the text.
        wrong = Gtk.Button(label=WRONG)
        dismiss = Gtk.Button(label=DISMISS)
        copy = Gtk.Button(label=COPY)
        # Wrong and Dismiss are quiet; Copy is the one bright button.
        for button in (wrong, dismiss, copy):
            button.add_css_class("tersio-box-button")
        copy.add_css_class("tersio-box-copy")
        row.append(note)
        row.append(wrong)
        row.append(dismiss)
        row.append(copy)

        # `Ctrl+C` on the window rather than on the view, and in the capture
        # phase, so it runs *before* GTK's own copy handler (GitHub issue #42).
        # GTK would put the selection on GDK's clipboard, which on Wayland dies
        # with this process — `tersio/desktop/kde/deliver.py` deliberately spawns a helper
        # that outlives it, and both gestures have to travel that road.
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        window.add_controller(keys)

        column.append(scroller)
        column.append(field.widget)
        column.append(mark)
        column.append(row)
        window.set_child(column)
        region = _InputRegion(window, column, "box")
        # The text is the one thing on either plate the user changes with the
        # window up and no show: typing a line grows the box (#455).
        text.get_buffer().connect("changed", lambda _buffer: region.watch())
        return window, text, note, mark, copy, dismiss, wrong, keys, field

    def show(self, text: str, note: str, buttons, *, mark=None, layout=None):  # noqa: ANN001, ANN201
        """Put *text* in the corner with *note* under it, replacing any box.

        *layout* is a revision's arrangement (:class:`tersio.box.Layout`,
        GitHub issue #629); ``None`` is a dictation's box, drawn as before.

        *mark* is the caution about the text itself, or ``None`` for the
        ordinary dictation that needs none (:data:`tersio.box.NUMBERS_CHANGED`,
        GitHub issue #24).

        Returns the confirmation :class:`tersio.box.Box` asks for — a callable
        that waits, bounded, and answers whether the box really came up.  The
        queueing itself cannot fail, but the drawing happens later on the GTK
        thread, and before this existed a draw that failed there was logged as
        a delivered dictation while the screen showed nothing (GitHub issue
        #82).  A GTK loop that has stopped answers the same way: the callback
        never runs, the wait times out, and the answer is False.
        """
        ticket = ShowTicket()
        GLib.idle_add(self._show_now, text, note, mark, buttons, ticket, layout)
        return ticket.confirm

    def hide(self) -> None:
        """Take the box off screen."""
        GLib.idle_add(self._hide_now)

    def show_progress(self, stage: "str | None", words: str) -> None:
        """The instruction field's graphic and word (GitHub issue #633)."""
        GLib.idle_add(self._show_progress_now, stage, words)

    # ------------------------------------------------------------------
    # Everything below runs on the GTK thread and nowhere else.
    # ------------------------------------------------------------------

    def _show_progress_now(self, stage: "str | None", words: str) -> bool:
        try:
            self._field.show_progress(stage, words)
            self._window.input_region.watch()
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "the field's progress could not be shown: %s", exception_text(exc)
            )
        return GLib.SOURCE_REMOVE

    def _show_now(  # noqa: ANN202
        self, text: str, note: str, mark, buttons, ticket, layout=None  # noqa: ANN001
    ):
        """Called on the GTK thread by the idle queue.  Never runs twice.

        **A show the presenter gave up on draws nothing** (GitHub issue #103).
        The ticket is claimed before the window is touched: a draw that landed
        after the timeout would replace the standing box with one no press is
        accepted on, and — with the keyboard raised below — hold the keyboard
        away from every other window.  Refusing the whole draw is the one place
        the question can be decided without a second call that gives the
        keyboard back.
        """
        if not ticket.claim():
            logger.info("a box whose show was given up on was not drawn")
            return GLib.SOURCE_REMOVE
        shown = False
        standing = None
        # `is True`: only a window GTK says is up has a box worth putting back.
        if self._window.get_visible() is True:
            try:
                standing = self._standing_contents()
            except Exception as exc:  # noqa: BLE001
                # A box that cannot be read cannot be put back, so it is not
                # drawn over (GitHub issue #259).  Reporting "no box standing"
                # here would let an abandoned draw take it down with the
                # sentence the user had not copied; instead the show is
                # reported not shown, the presenter's clipboard road carries
                # the new text, and the standing box and its keyboard stay as
                # they are.
                logger.error(
                    "the standing box could not be read, so it was not drawn "
                    "over: %s", exception_text(exc)
                )
                ticket.finish(False)
                return GLib.SOURCE_REMOVE
        try:
            self._buttons = buttons
            self._text.get_buffer().set_text(text)
            self._note.set_text(note)
            self._mark.set_text(mark or "")
            self._mark.set_visible(mark is not None)
            # Only a revision's box, or the first box after one, is laid out
            # again (GitHub issue #629): a dictation after a dictation calls
            # nothing new, so it is drawn exactly as before.
            if layout is not None or getattr(self, "_laid_out", None) is not None:
                self._lay_out(layout)
            # The keys go to the text field, every show (#444).  The window is
            # reused, and a click on one of its buttons leaves GTK's focus on
            # that button through the hide: the next box then came up with
            # typed letters going nowhere until Tersio restarted.
            # On a revision's box at the press they go to the instruction
            # field instead (GitHub issue #632).
            typing_into = None
            if layout is not None and layout.field is not None:
                typing_into = getattr(self._field, "entry", None)
            self._window.set_focus(self._text if typing_into is None else typing_into)
            # The keyboard is taken here rather than at build time, so a box
            # that is not on screen holds nothing (GitHub issue #42).  It is
            # given back in `_hide_now`, and the sign never asks at all.
            #
            # **Which mode is the desktop's word** (GitHub issue #444).  A box
            # that holds the keyboard exclusively stops every click and pointer
            # movement reaching any other window on Hyprland, so there it asks
            # on demand: still given the keyboard when its surface maps, and
            # the keyboard follows a click.  `getattr` and not a plain read
            # because a box built without the desktop's word is the exclusive
            # one: unknown is not Hyprland.
            on_demand = getattr(self, "_keyboard_on_demand", False)
            if on_demand:
                # A surface that unmaps after the box maps hands the keyboard
                # to the window under the pointer, and the sign is still fading
                # out here: it goes first (#444, `_Motion.end_the_other_leaves`).
                self._motion.end_the_other_leaves()
            if on_demand and self._window.get_visible() is True:
                # On demand, the keyboard is given when the surface *maps*; a
                # mode change on a surface that stays mapped gives nothing.  A
                # window still mapped here is the previous box fading out
                # (#401), or the standing box the user clicked away from, so
                # it is mapped again.  The text is already replaced, so the
                # remap shows the new box.
                self._window.set_visible(False)
            Gtk4LayerShell.set_keyboard_mode(
                self._window,
                Gtk4LayerShell.KeyboardMode.ON_DEMAND
                if on_demand
                else Gtk4LayerShell.KeyboardMode.EXCLUSIVE,
            )
            self._motion.arriving(_animations_on())
            # The text and the note are new, so the plate may be another size
            # (#455).  On a standing box no map follows to say so.
            self._window.input_region.watch()
            self._window.present()
            shown = True
        except Exception as exc:  # noqa: BLE001
            logger.error("the box could not be shown: %s", exception_text(exc))
        finally:
            wanted = ticket.finish(shown)
        if wanted and shown:
            return GLib.SOURCE_REMOVE
        # The draw did not end as a wanted, shown box: the presenter gave up on
        # it while it was under way (GitHub issues #220 and #228), or it raised
        # partway (GitHub issue #244).  Either way the new text is on the
        # clipboard, not on screen, and a half-drawn box answers no press.
        if standing is not None:
            # The box that was standing is still the one the user can act on,
            # so it comes back exactly as it was.  Its keyboard was never given
            # back, so it needs no second call: this method stays the one place
            # that raises it.
            logger.info("a draw that did not end as a shown box was replaced "
                        "by the one that was standing")
            restored = self._standing_restore(standing)
            if restored and self._window.get_visible() is not True:
                # A remap (above) hid the window before the draw failed.  Only
                # a box that was put back is shown again: one that could not be
                # was taken down, and presenting it would show an empty box the
                # presenter believes is gone (GitHub issue #481).
                self._window.present()
        else:
            # A box nobody can press must not hold the keyboard, so it goes
            # down; the `_hide_now` call also drops the keyboard before the
            # window goes.
            logger.info("a draw that did not end as a shown box was taken down")
            self._hide_now()
        return GLib.SOURCE_REMOVE

    def _standing_contents(self):  # noqa: ANN202
        """What the box on screen holds now, or ``None`` when none is standing.

        Read before a draw overwrites anything, so a draw that does not end as a
        shown box can put it back (GitHub issues #228 and #244).  The text is
        read from the edit field, so an edit the user made is kept.

        **A box that cannot be read raises; it does not answer ``None``**
        (GitHub issue #259).  ``None`` means no box is standing, and the caller
        takes the window down on that word; a box whose sentence nobody could
        read must not be answered the same way.
        """
        if self._buttons is None:
            return None
        buffer = self._text.get_buffer()
        return (
            buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False),
            self._note.get_text(),
            self._mark.get_text(),
            self._mark.get_visible(),
            self._buttons,
            getattr(self, "_laid_out", None),
        )

    def _standing_restore(self, standing) -> bool:  # noqa: ANN001
        """Put back what :meth:`_standing_contents` read.  The window stays up.

        Answers whether the box was put back; ``False`` means it could not be
        and was taken down instead (the presenter is told), so the caller must
        not show the window again.
        """
        text, note, mark, mark_visible, buttons, layout = standing
        try:
            self._buttons = buttons
            self._text.get_buffer().set_text(text)
            self._note.set_text(note)
            self._mark.set_text(mark)
            self._mark.set_visible(mark_visible)
            if layout is not None or getattr(self, "_laid_out", None) is not None:
                self._lay_out(layout)
            self._window.input_region.watch()
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "the standing box could not be put back: %s", exception_text(exc)
            )
            self._hide_now()
            # The box is gone and nobody pressed anything: the presenter has to
            # be told, or it believes the box stands and a cap-ended dictation's
            # key stays swallowed for ever (GitHub issue #281).
            try:
                buttons.gone()
            except Exception as gone_exc:  # noqa: BLE001
                logger.error(
                    "could not report the box's going down: %s",
                    exception_text(gone_exc),
                )
            return False
        return True

    def _lay_out(self, layout: "Layout | None") -> None:
        """Arrange the box for *layout*, or for a dictation when ``None``.

        GitHub issue #629.  Called only for a revision's box or the first box
        after one, so a dictation after a dictation never comes here and is
        drawn exactly as before the revision existed.  Raises on a part that
        cannot be set, which the caller's draw treats as a failed draw.
        """
        shape = layout if layout is not None else Layout()
        self._text.set_editable(shape.editable)
        self._text.set_cursor_visible(shape.editable)
        self._wrong.set_visible(shape.wrong)
        result = getattr(self, "_revision_result", None)
        if result is not None:
            result.lay_out(shape)
        self._copy.set_visible(shape.copy)
        if shape.kept_line is None:
            self._field.set_text(shape.field or "")
        else:
            self._field.set_text(shape.field or "", kept=shape.kept_line)
        self._field.set_visible(shape.field is not None)
        self._laid_out = layout

    def _hide_now(self) -> bool:
        """Called on the GTK thread by the idle queue.  Never runs twice.

        The text is cleared as the box goes down.  A hidden window holding the
        last dictation is a copy of it nobody asked to keep, and the next
        :meth:`show` would otherwise flash it before setting its own.

        **The keyboard goes back before the window does**, which is the order
        GitHub issue #42 asks for: dropping the interactivity and destroying the
        surface both restore focus on Hyprland, and the first is the more
        explicit of the two.  Doing both costs one call.
        """
        try:
            self._buttons = None
            Gtk4LayerShell.set_keyboard_mode(
                self._window, Gtk4LayerShell.KeyboardMode.NONE
            )
            # The wait comes after the keyboard is back (GitHub issue #401): a
            # box that is only fading out must not hold the keyboard for it.
            self._motion.leave(_animations_on(), self._take_down)
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "the box could not be taken off screen: %s", exception_text(exc)
            )
        # A box on its way out shows no moving graphic (GitHub issue #633).
        # After the keyboard is back: nothing here may stand in its way.
        end_progress = getattr(getattr(self, "_field", None), "show_progress", None)
        if end_progress is not None:
            try:
                end_progress(None, "")
            except Exception as exc:  # noqa: BLE001
                logger.error(
                    "the field's graphic could not be stopped: %s", exception_text(exc)
                )
        return GLib.SOURCE_REMOVE

    def _take_down(self) -> None:
        """The end of the leave: the text is cleared and the window goes."""
        try:
            self._text.get_buffer().set_text("")
            self._note.set_text("")
            result = getattr(self, "_revision_result", None)
            if result is not None:
                result.clear()
            self._mark.set_text("")
            self._mark.set_visible(False)
            clear_typed = getattr(getattr(self, "_field", None), "clear", None)
            if clear_typed is not None:
                clear_typed()
            self._window.set_visible(False)
        except Exception as exc:  # noqa: BLE001
            logger.error(
                "the box could not be taken off screen: %s", exception_text(exc)
            )

    def _copy_clicked(self, _button: "Gtk.Button") -> None:
        """The user pressed copy.  Hand it back with what is in the field now."""
        self._press("copy", lambda buttons: lambda: buttons.copy(self._whole_text()))

    def _dismiss_clicked(self, _button: "Gtk.Button") -> None:
        """The user pressed dismiss.  Hand it back and decide nothing.

        The window is **not** taken down here.  Whether a press closes the box
        is :mod:`tersio.box`'s decision, in the one place where all three
        buttons' rules can be read and tested together (GitHub issue #86).
        """
        self._press("dismiss", lambda buttons: buttons.dismiss)

    def _wrong_clicked(self, _button: "Gtk.Button") -> None:
        """The user pressed thumbs-down.  Hand it back and decide nothing."""
        self._press("thumbs-down", lambda buttons: buttons.wrong)

    def _key_pressed(self, _controller, keyval, _keycode, state) -> bool:  # noqa: ANN001
        """The copy keys in the box, and Escape on a revision's (GitHub issues #42, #151, #629).

        ``Ctrl+C``, ``Ctrl+Insert`` and ``Super+C`` are one gesture;
        ``tersio/desktop/copykeys.py`` decides which presses are one, and the
        press is logged under the key that arrived.

        Two gestures wearing one shortcut, and the **buffer is the only thing
        that can tell them apart**: with a selection the user is taking a piece
        and the box stays up, and with none they are copying the dictation and
        it closes.  Only the reading of the selection happens in this file,
        because nothing outside GTK can see one; ``copykeys.routed`` decides
        what the press becomes.

        Every other key falls through to the widgets, which is what makes the
        field editable at all.  ``Ctrl+C`` does not: GTK's own handler would put
        the text on GDK's clipboard, which on Wayland dies with this process
        (``tersio/desktop/kde/deliver.py``).

        With the instruction field focused a copy key is about its selection
        (GitHub issue #648), and with none there nothing is copied.
        """
        field = getattr(self, "_field", None)
        typed_key = copy_key(int(keyval), int(state))
        if (
            typed_key is not None
            and hasattr(field, "has_focus")
            and field.has_focus(self._window.get_focus())
        ):
            logger.info(ARRIVED, typed_key)
            selected = field.selection()
            if selected:
                self._press(typed_key, lambda buttons: lambda: buttons.copy_typed(selected))
            return True
        layout = getattr(self, "_laid_out", None)
        if int(keyval) == KEY_ESCAPE and layout is not None and layout.escape_dismisses:
            # A revision's box only (GitHub issue #629): Escape is *Dismiss*.
            # A dictation's box does not answer Escape, except one brought back from
            # under a revision's box (issue #636), which is a revision's layout again.
            logger.info("Escape in a revision's box, handed on as dismiss")
            self._press("escape", lambda buttons: buttons.dismiss)
            return True
        key = copy_key(int(keyval), int(state))
        if key is None:
            return False
        logger.info(ARRIVED, key)
        # The selection is read from the view that is showing (GitHub issue #652).
        result = getattr(self, "_revision_result", None)
        if result is not None and result.showing:
            selection = result.selection()
        else:
            buffer = self._text.get_buffer()
            bounds = buffer.get_selection_bounds()
            selection = buffer.get_text(*bounds, False) if bounds else None
        self._press(key, routed(key, selection, self._whole_text))
        # Stop, always: a press this method answered must not also reach GTK's
        # own copy, and a press it could not answer (no box) must not either.
        return True

    def read_box_text(self) -> "Callable[[float], str | None]":
        """What is in the edit field, asked of the GTK thread (GitHub issue #636).

        Answers at once with the wait: it gives the text, or ``None`` when no
        box is up, the read failed or the GTK thread did not answer in time.
        """
        done = threading.Event()
        answer: "list[str | None]" = [None]
        GLib.idle_add(self._read_box_text_now, answer, done)

        def wait(timeout: float) -> "str | None":
            return answer[0] if done.wait(timeout) else None

        return wait

    def _read_box_text_now(self, answer: "list[str | None]", done) -> bool:  # noqa: ANN001
        """The GTK thread's half of :meth:`read_box_text`."""
        try:
            if self._buttons is not None:
                answer[0] = self._whole_text()
        except Exception as exc:  # noqa: BLE001
            logger.error("the box's text could not be read: %s", exception_text(exc))
        finally:
            done.set()
        return GLib.SOURCE_REMOVE

    def _whole_text(self) -> str:
        """Everything in the edit field right now, selection or no selection."""
        buffer = self._text.get_buffer()
        return buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)

    def _press(self, name: str, pick) -> None:  # noqa: ANN001
        """One press, handed back over the thread boundary.

        Every gesture behaves identically from here: find this box's handlers,
        call the one that was pressed, and let nothing out into GTK's signal
        dispatch, which has nowhere to put an exception.
        """
        buttons = self._buttons
        if buttons is None:
            # A press landing between one box going down and the next going up.
            # There is nothing to act on, and acting on the last dictation
            # would be the wrong sentence rather than none.
            logger.info("%s was pressed with no dictation in the box", name)
            return
        try:
            pick(buttons)()
        except Exception as exc:  # noqa: BLE001
            logger.error("%s could not be answered: %s", name, exception_text(exc))


class GtkBoxOnDemand(GtkBox):
    """The box for a desktop where an exclusive surface blocks every other window.

    Identical to :class:`GtkBox` except that it asks for
    ``KeyboardMode.ON_DEMAND`` where :class:`GtkBox` asks for ``EXCLUSIVE``
    (GitHub issue #444), and maps its window again when shown on one that is
    still mapped.  :func:`tersio.desktop.box_surface` hands it out when the
    detected desktop says so.
    """

    _keyboard_on_demand = True


__all__ = [
    "BOX_NAMESPACE",
    "BOX_WIDTH_PX",
    "MARGIN_PX",
    "NAMESPACE",
    "START_TIMEOUT_S",
    "GtkBox",
    "GtkBoxOnDemand",
    "GtkSign",
]
