"""The small widgets and the style the profile window's modules draw with
(GitHub issue #595).

:mod:`tersio.desktop.profile_window_gtk` (the window and the Profiles page) and
:mod:`tersio.desktop.history_page_gtk` (the History page) both import from here,
and neither is imported from here.  Everything runs on the GTK thread and
nowhere else.
"""
from __future__ import annotations

import logging
import math

# First, and before ``gi``: importing it loads the layer-shell library ahead of
# GTK, whichever of the window's modules is imported first.
import tersio.desktop.layershell  # noqa: F401

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")

from gi.repository import Gdk, Gsk, Gtk  # noqa: E402

from tersio.desktop import logoshape  # noqa: E402
from tersio.exception_text import exception_text  # noqa: E402

logger = logging.getLogger(__name__)

#: The least a tab's scrolling part asks for, so the window can shrink below
#: its default height and only the *Settings* tab scrolls.
TAB_MIN_HEIGHT_PX = 120
#: Between the window's areas, and its margin (``space-12`` in the design).
SPACING_PX = 12
#: Inside a group (``space-8``).
GROUP_SPACING_PX = 8
#: The logo at half its drawn size: its upright bars then fall on whole pixels,
#: and it is no taller than the switcher beside it.  ``SPACING_PX`` around it,
#: with the drawing's own margin, is more than the clear space it must have,
#: half the mark's height (11.5 px here).
LOGO_SCALE = 0.5

#: The few things the theme has no class for: the list's tags, the locked
#: banner and the history's rows.  Written in the text's own colour, so they follow a light or a dark
#: theme without naming one.  Everything else is the theme's.
STYLE = """
.tersio-tag { font-size: smaller; padding: 0 6px; border-radius: 9px;
              border: 1px solid transparent; }
.tersio-tag-active { border-color: currentColor; }
.tersio-tag-locked { opacity: 0.6; }
.tersio-history-row { padding: 6px 4px; }
.tersio-facts > flowboxchild { padding: 0; }
.tersio-banner { padding: 8px 12px; border-radius: 6px;
                 background-color: alpha(currentColor, 0.08); }
"""

#: cairo's ``LineCap.ROUND`` and ``LineJoin.ROUND``, spelled as the integer both
#: are, so no ``cairo`` import is needed.
_ROUND = 1

#: Whether :data:`STYLE` is already loaded for the process: it goes on the
#: display, once, however many times the window is built.
_styled = False

#: Why the logo could not be drawn the last time it could not, so each reason
#: is logged once and not at every draw.
_logo_failure: "str | None" = None


def _load_style() -> None:
    global _styled
    if _styled:
        return
    display = Gdk.Display.get_default()
    if display is None:
        raise RuntimeError("the profile window has no display to put its style on")
    provider = Gtk.CssProvider()
    provider.load_from_string(STYLE)
    Gtk.StyleContext.add_provider_for_display(
        display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )
    _styled = True


def _label(words: str, *, css: "str | None" = None, wrap: bool = True) -> "Gtk.Label":
    """Words at the start of their space, wrapping unless *wrap* is false: a
    fact on a History row's facts line is one unbreakable piece (#575)."""
    label = Gtk.Label(label=words)
    label.set_xalign(0.0)
    label.set_wrap(wrap)
    label.set_selectable(False)
    if css is not None:
        label.add_css_class(css)
    return label


def _tag(mark: str) -> "Gtk.Label":
    """One of a profile's marks in the list: small, outlined or muted."""
    tag = Gtk.Label(label=mark)
    tag.add_css_class("tersio-tag")
    tag.add_css_class(f"tersio-tag-{mark}")
    return tag


def _plain_tag(words: str) -> "Gtk.Label":
    """A small outlined word that names no class of its own: a row's language
    or its mode."""
    tag = Gtk.Label(label=words)
    tag.add_css_class("tersio-tag")
    tag.add_css_class("tersio-tag-active")
    return tag


def _logo() -> "Gtk.DrawingArea":
    """The Tersio logo, mark and name together (#608)."""
    logo = Gtk.DrawingArea()
    logo.set_content_width(int(logoshape.WIDTH * LOGO_SCALE))
    logo.set_content_height(int(logoshape.HEIGHT * LOGO_SCALE))
    logo.set_halign(Gtk.Align.START)
    logo.set_valign(Gtk.Align.CENTER)
    logo.set_draw_func(_draw_logo)
    return logo


def _draw_logo(area, cr, _width, _height) -> None:  # noqa: ANN001
    """What GTK calls to draw the logo; a failure is logged, and nothing drawn.

    ``Gsk.Path`` came with GTK 4.14 and is read only while drawing, so on an
    older GTK the window still opens, without its logo.  Without the ``cairo``
    package GTK never gets as far as this function, and PyGObject writes that
    error to standard error (``install.sh`` checks for the package).
    """
    global _logo_failure
    try:
        _paint_logo(area, cr)
    except Exception as exc:  # noqa: BLE001
        reason = exception_text(exc)
        if reason != _logo_failure:
            _logo_failure = reason
            logger.error("the window's logo could not be drawn: %s", reason)


def _paint_logo(area, cr) -> None:  # noqa: ANN001
    """Paint the logo onto *cr*, a pycairo context.  The colour is asked for at
    each draw, so it follows a theme switched while the window is open."""
    text = area.get_color()
    cr.set_source_rgb(*logoshape.colour(text.red, text.green, text.blue))
    cr.scale(LOGO_SCALE, LOGO_SCALE)
    cr.set_line_width(logoshape.STROKE_WIDTH)
    cr.set_line_cap(_ROUND)
    cr.set_line_join(_ROUND)
    _stroke_paths(cr, logoshape.MARK)
    cr.translate(*logoshape.WORD_AT)
    _stroke_paths(cr, logoshape.WORD)
    cr.arc(*logoshape.WORD_RING, 0, math.tau)
    cr.stroke()
    cr.arc(*logoshape.WORD_DOT, 0, math.tau)
    cr.fill()


def _stroke_paths(cr, paths: "tuple[str, ...]") -> None:  # noqa: ANN001
    for path in paths:
        Gsk.Path.parse(path).to_cairo(cr)
        cr.stroke()


def _clear(box: "Gtk.Box") -> None:
    while (child := box.get_first_child()) is not None:
        box.remove(child)
