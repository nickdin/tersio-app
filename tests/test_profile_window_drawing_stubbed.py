"""The profile window's drawing, run against hand-written GTK stubs (#368).

``tests/test_profile_window.py`` and its neighbours only read the drawing's
source for names, which proves a name is there and not what the code does.
Here the real drawing, :mod:`tersio.desktop.profile_window_gtk`, runs in a
**subprocess**: ``gi`` and ``Gtk`` are replaced by small fakes written by hand,
and :mod:`tersio.desktop.layershell` by a fake whole, so nothing loads a
library, opens a window or reaches a display.  A subprocess, because
``test_nothing_in_the_suite_has_imported_the_drawing`` keeps the drawing out of
the test process.

**The fakes are never ``MagicMock``.**  The drawing empties its lists with
loops that end only when GTK answers ``None``
(``while (row := names.get_row_at_index(0)) is not None``), and a mock never
answers ``None``: on 2026-12-01 one took 15 GB of a 16 GB machine and froze it.  These fakes
hold real children and really empty.  The subprocess also runs under a
memory ceiling (``RLIMIT_AS``, set by the child before anything else) as well
as a timeout, because a timeout bounds time and not how fast memory grows.

The fake GTK thread is a real second thread: each job is run on it and the
caller waits, as :meth:`tersio.desktop.layershell._GtkThread.build` does.  So
"every GTK call ran on the GTK thread" is a comparison of thread ids, not a
flag the fake sets for itself.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

#: Virtual memory the child may use.  The imports alone take a few hundred MB
#: of address space; a runaway drawing hits this in a moment and dies loudly.
MEMORY_CEILING_BYTES = 1536 * 1024 * 1024
TIMEOUT_SECONDS = 30

_CHILD = r'''
import json
import queue
import resource
import sys
import threading
import types

ROOT, CEILING = sys.argv[1], int(sys.argv[2])
resource.setrlimit(resource.RLIMIT_AS, (CEILING, CEILING))
sys.path.insert(0, ROOT)

CALLS = []      # (what, thread id) for every call the drawing made on a widget
CREATED = []    # every widget made
STARTED = []    # the name of every thread started after the fake GTK thread
ASKED = []      # how many times the drawing asked for the GTK thread
GTK_THREAD = {}


def note(what):
    CALLS.append((what, threading.get_ident()))


# ---------------------------------------------------------------- the toolkit


class Widget:
    def __init__(self, *args, **kwargs):
        self.children = []
        self.handlers = {}
        self.calls = []
        self.props = dict(kwargs)
        CREATED.append(self)
        note(type(self).__name__ + "()")

    def _note(self, name, args=()):
        self.calls.append((name, args))
        note(type(self).__name__ + "." + name)

    def __getattr__(self, name):
        if name.startswith("_") or not name.startswith(("set_", "add_")):
            raise AttributeError(
                "the fake toolkit has no " + name + ": add it by hand if the drawing "
                "really needs it"
            )

        def setter(*args, **kwargs):
            self._note(name, args)
            self.props[name] = args[0] if len(args) == 1 else args
        return setter

    def connect(self, signal, handler, *extra):
        self._note("connect", (signal,))
        self.handlers.setdefault(signal, []).append((handler, extra))

    def emit(self, signal, *emitted):
        answer = None
        for handler, extra in self.handlers.get(signal, []):
            answer = handler(self, *emitted, *extra)
        return answer

    def append(self, child):
        self._note("append")
        self.children.append(child)

    def remove(self, child):
        self._note("remove")
        self.children.remove(child)

    def get_first_child(self):
        self._note("get_first_child")
        return self.children[0] if self.children else None

    def set_child(self, child):
        self._note("set_child")
        self.children = [child]

    def present(self):
        self._note("present")

    def get_layout_manager(self):
        self._note("get_layout_manager")
        return self.props.get("set_layout_manager")


class LayoutManager:
    """``Gtk.LayoutManager``: something to subclass and hand to a widget.  This
    toolkit has no layout, so nothing ever asks one for a size (#607)."""


class Label(Widget):
    def __init__(self, label="", **kwargs):
        super().__init__(**kwargs)
        self.text = label

    def set_label(self, text):
        self._note("set_label")
        self.text = text


class Button(Label):
    pass


class MenuButton(Label):
    """Not a Button: ``find(Button, ...)`` finds only the buttons a user presses
    to act, and this one only opens its pop-over."""

    def set_popover(self, popover):
        self._note("set_popover")
        self.children = [popover]


class Popover(Widget):
    def popdown(self):
        self._note("popdown")
        self.popdowns = getattr(self, "popdowns", 0) + 1
        self.emit("closed")


class Stack(Widget):
    def add_named(self, child, name):
        self._note("add_named")
        self.children.append(child)
        self.names = getattr(self, "names", []) + [(name, None)]

    def add_titled(self, child, name, title):
        self._note("add_titled")
        self.children.append(child)
        self.names = getattr(self, "names", []) + [(name, title)]


class StackSwitcher(Widget):
    pass


class Entry(Widget):
    text = ""

    def set_text(self, text):
        self._note("set_text")
        self.text = text
        self.emit("changed")

    def get_text(self):
        self._note("get_text")
        return self.text


class Box(Widget):
    pass


class FlowBox(Box):
    """A box that moves whole items to the next line when they do not fit
    (#575).  The real one wraps each item in a ``FlowBoxChild``; this one holds
    them directly, so a test finds the items as the box's children."""


class Grid(Widget):
    def attach(self, child, column, row, width, height):
        self._note("attach")
        self.children.append(child)


class ScrolledWindow(Widget):
    pass


class Notebook(Widget):
    def append_page(self, child, tab):
        self._note("append_page")
        self.children.append(child)


class Window(Widget):
    presents = 0

    def present(self):
        self._note("present")
        Window.presents += 1


class Row(Widget):
    parent = None

    def get_index(self):
        self._note("get_index")
        return self.parent.children.index(self)


class ListBox(Widget):
    def append(self, child):
        self._note("append")
        row = Row()
        row.parent = self
        row.children = [child]
        self.children.append(row)

    def insert(self, child, position):
        """As ``append``, at *position*; -1 or past the end is the end."""
        self._note("insert")
        row = Row()
        row.parent = self
        row.children = [child]
        if position < 0:
            position = len(self.children)
        self.children.insert(position, row)

    def get_row_at_index(self, index):
        self._note("get_row_at_index")
        return self.children[index] if 0 <= index < len(self.children) else None

    def select_row(self, row):
        self._note("select_row")
        self.selected = row
        self.emit("row-selected", row)
        # Real GTK goes on to use the row once the handlers have returned (it
        # moves the cursor to it and activates it), so a handler that took the
        # row out of the list leaves GTK working on a row that is gone (#425).
        if row not in self.children:
            raise RuntimeError("GTK went on to use a row a handler had removed")


class DropDown(Widget):
    selected = 0

    @classmethod
    def new_from_strings(cls, strings):
        drop = cls()
        drop.strings = list(strings)
        return drop

    def get_selected(self):
        self._note("get_selected")
        return self.selected

    def set_selected(self, index):
        self._note("set_selected")
        self.selected = index
        self.emit("notify::selected", None)


class TextBuffer(Widget):
    text = ""

    def set_text(self, text):
        self._note("set_text")
        self.text = text
        self.emit("changed")

    def get_text(self, start, end, hidden):
        self._note("get_text")
        return self.text

    def get_start_iter(self):
        self._note("get_start_iter")
        return 0

    def get_end_iter(self):
        self._note("get_end_iter")
        return len(self.text)

    def get_iter_at_offset(self, offset):
        self._note("get_iter_at_offset")
        return offset

    def create_tag(self, name, **kwargs):
        self._note("create_tag")
        return name

    def apply_tag(self, tag, start, end):
        self._note("apply_tag")


class TextView(Widget):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.buffer = TextBuffer()

    def get_buffer(self):
        self._note("get_buffer")
        return self.buffer


class DrawingArea(Widget):
    """``text_colour`` is what the theme writes in, (red, green, blue)."""

    text_colour = (0.0, 0.0, 0.0)

    def get_color(self):
        self._note("get_color")
        red, green, blue = self.text_colour
        return types.SimpleNamespace(red=red, green=green, blue=blue, alpha=1.0)


class Path:
    """``Gsk.Path``: puts its own text on the context it is handed."""

    @classmethod
    def parse(cls, text):
        path = cls()
        path.text = text
        return path

    def to_cairo(self, cr):
        cr.path(self.text)


Gsk = types.ModuleType("Gsk")
Gsk.Path = Path


class Orientation:
    VERTICAL, HORIZONTAL = "vertical", "horizontal"


class Align:
    START, END, CENTER = "start", "end", "center"


class SelectionMode:
    BROWSE = "browse"


class WrapMode:
    WORD_CHAR = "word-char"


IDLE = []  # callbacks queued with GLib.idle_add, run by the harness after a click


class GLib:
    SOURCE_REMOVE, SOURCE_CONTINUE = False, True

    @staticmethod
    def idle_add(callback, *args):
        IDLE.append((callback, args))
        return len(IDLE)


def run_idle():
    """What GTK's main loop does once the click's emission has returned."""
    while IDLE:
        callback, args = IDLE.pop(0)
        if callback(*args) is not GLib.SOURCE_REMOVE:
            raise RuntimeError("an idle callback must answer SOURCE_REMOVE or it runs again")


STYLES = []  # (css, priority) for every style sheet put on the display


class CssProvider:
    def load_from_string(self, css):
        self.css = css


class StyleContext:
    @staticmethod
    def add_provider_for_display(display, provider, priority):
        STYLES.append((provider.css, priority))


class Display:
    @staticmethod
    def get_default():
        return "the fake display"


Gdk = types.ModuleType("Gdk")
Gdk.Display = Display

Gtk = types.ModuleType("Gtk")
for each in (
    Label, Button, MenuButton, Popover, Stack, StackSwitcher, Entry, Box, FlowBox, Grid,
    ScrolledWindow, Notebook, Window, ListBox, DropDown, TextView, Orientation,
    Align, SelectionMode, WrapMode, CssProvider, StyleContext, DrawingArea, LayoutManager,
):
    setattr(Gtk, each.__name__, each)
Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION = 600

gi = types.ModuleType("gi")
gi.require_version = lambda name, version: None
repository = types.ModuleType("gi.repository")
repository.Gtk = Gtk
repository.Gdk = Gdk
repository.Gsk = Gsk
repository.GLib = GLib
repository.Pango = types.SimpleNamespace(
    SCALE=1024, WrapMode=types.SimpleNamespace(WORD="word", WORD_CHAR="word-char")
)
gi.repository = repository
sys.modules.update({"gi": gi, "gi.repository": repository})


# ------------------------------------------------- the GTK thread, a real one


class FakeGtkThread:
    def __init__(self):
        self.jobs = queue.Queue()
        self.builds = 0
        self.thread = threading.Thread(target=self._loop, name="fake-gtk", daemon=True)
        self.thread.start()

    def _loop(self):
        GTK_THREAD["id"] = threading.get_ident()
        while True:
            make, answer, done = self.jobs.get()
            try:
                answer.append(("ok", make()))
            except BaseException as exc:  # handed back to the caller, as the real one does
                answer.append(("raised", exc))
            done.set()

    def build(self, make):
        self.builds += 1
        answer, done = [], threading.Event()
        self.jobs.put((make, answer, done))
        if not done.wait(10):
            raise RuntimeError("the fake GTK thread did not answer")
        kind, value = answer[0]
        if kind == "raised":
            raise value
        return value


fake_thread = FakeGtkThread()
while "id" not in GTK_THREAD:
    pass

layershell = types.ModuleType("tersio.desktop.layershell")


def gtk_thread():
    ASKED.append(1)
    return fake_thread


layershell.gtk_thread = gtk_thread
sys.modules["tersio.desktop.layershell"] = layershell

real_start = threading.Thread.start


def recording_start(self):
    STARTED.append(self.name)
    real_start(self)


threading.Thread.start = recording_start


# ------------------------------------------------------------ the editor


from tersio import profile_edit  # noqa: E402
from tersio.profile_edit import AdditionField, DialField  # noqa: E402
from tersio.profile_window import (  # noqa: E402
    PromptView, ProfileView, WindowView,
)


def profile(name, active):
    return ProfileView(
        name=name,
        active=active,
        locked=False,
        dials=(),
        additions=(),
        prompts=(PromptView("Swedish", "Rensa texten.", (0, 5)),),
        dial_fields=(
            DialField("polish", "Polish", ("Low", "High"), "High"),
        ),
        addition_fields=(AdditionField("sv", "Swedish addition", "mina ord"),),
    )


# What one redraw has to read from the editor's snapshot and nowhere else (#382).
SNAPSHOT_READS = frozenset((
    "content", "chosen", "profile", "notice", "offer_reload", "dirty", "lock_note",
    "question", "answers", "can_rename_and_delete", "rename_note", "dial", "addition",
))


class Snap:
    """What FakeEditor.snapshot() returns: the state as it was in that call."""

    def __init__(self, **fields):
        self.__dict__.update(fields)

    def dial(self, dial):
        return "High"

    def addition(self, language):
        return "mina ord"


class FakeEditor:
    """Hand-written, answers the editor's whole surface and records each call.

    While ``watching``, a read of anything a snapshot carries, made outside
    ``snapshot()``, is written to ``stray_reads``: one redraw has to read the
    editor once.
    """

    watching = False
    refuse_rows = False

    def __getattribute__(self, name):
        if name in SNAPSHOT_READS and object.__getattribute__(self, "watching"):
            object.__getattribute__(self, "stray_reads").append(name)
        return object.__getattribute__(self, name)

    def __init__(self):
        self.stray_reads = []
        self.snapshots = 0
        self.content = WindowView(None, (profile("Standard", True), profile("Formell", False)))
        self.chosen = 0
        self.notice = None
        self.offer_reload = True
        self.question = None
        self.answers = ((profile_edit.DISCARD, "Discard"), (profile_edit.SAVE, "Save"))
        self.can_rename_and_delete = True
        self.rename_note = None
        self.dirty = True
        self.lock_note = None
        self.calls = []
        self.close_answer = True

    @property
    def profile(self):
        return self.content.profiles[self.chosen]

    def dial(self, dial):
        return "High"

    def addition(self, language):
        return "mina ord"

    def snapshot(self):
        self.snapshots += 1
        state = vars(self)
        return Snap(
            content=state["content"],
            chosen=state["chosen"],
            profile=state["content"].profiles[state["chosen"]],
            notice=state["notice"],
            offer_reload=state["offer_reload"],
            dirty=state["dirty"],
            lock_note=state["lock_note"],
            question=state["question"],
            answers=state["answers"],
            can_rename_and_delete=state["can_rename_and_delete"],
            rename_note=state["rename_note"],
        )

    def set_dial(self, dial, word):
        self.calls.append(["set_dial", dial, word])

    def set_addition(self, language, words):
        self.calls.append(["set_addition", language, words])

    def save(self):
        self.calls.append(["save"])
        return True

    def reload(self):
        self.calls.append(["reload"])
        return True

    def copy(self, name):
        self.calls.append(["copy", name])
        return True

    def rename(self, name):
        self.calls.append(["rename", name])
        return True

    def request_delete(self):
        self.calls.append(["request_delete"])

    def request_profile(self, index):
        self.calls.append(["request_profile", index])
        if self.refuse_rows:
            # A reopening has shortened the list since the user clicked.
            self.content = WindowView(None, (profile("Standard", True),))
            self.chosen = 0
            return False
        return True

    def answer(self, choice):
        self.calls.append(["answer", choice])
        self.question = None
        return choice == profile_edit.DISCARD

    def close_requested(self, ask):
        self.calls.append(["close_requested", ask.__name__])
        if self.close_answer:
            self.question = "Save the changes?"
        ask()
        return self.close_answer


# ------------------------------------------------------------ the run

from tersio.desktop.profile_window_gtk import GtkProfileWindow  # noqa: E402

import tersio.desktop  # noqa: E402
from tersio import profile_window  # noqa: E402

# The two roads to the class, run for real (#418): the surface's own body, and
# the seam the window asks.  Neither is replaced, so a misspelt module or class
# in the surface fails here and nowhere else.
surface_answer = tersio.desktop.profile_window_surface()
seam_answer = profile_window._import_window()

editor = FakeEditor()
drawing = GtkProfileWindow(editor)
view = editor.content
editor.watching = True
failures = []
worker_ids = []


def worker():
    worker_ids.append(threading.get_ident())
    try:
        drawing.show(view)
        drawing.show(view)
    except BaseException as exc:
        failures.append(repr(exc))


thread = threading.Thread(target=worker, name="profile-worker")
thread.start()
thread.join(10)
if thread.is_alive():
    failures.append("show() did not return")

windows = [w for w in CREATED if isinstance(w, Window)]
shown = {
    "failures": list(failures),
    "worker_id": worker_ids[0] if worker_ids else None,
    "gtk_id": GTK_THREAD["id"],
    "calls_off_the_gtk_thread": sorted(
        {what for what, ident in CALLS if ident != GTK_THREAD["id"]}
    ),
    "surface_answer": surface_answer.__module__ + "." + surface_answer.__qualname__,
    "surface_is_the_drawing": surface_answer is GtkProfileWindow,
    "seam_is_the_drawing": seam_answer is GtkProfileWindow,
    "calls_made": len(CALLS),
    "started": list(STARTED),
    "asked_for_the_gtk_thread": len(ASKED),
    "builds": fake_thread.builds,
    "windows_made": len(windows),
    "presents": Window.presents,
    "window_calls": [[n, list(map(str, a))] for n, a in windows[0].calls if n.startswith("set_")],
}


def walk(widget):
    yield widget
    for child in widget.children:
        yield from walk(child)


def find(kind, **wanted):
    return [
        w for w in walk(windows[0])
        if isinstance(w, kind) and all(getattr(w, k) == v for k, v in wanted.items())
    ]


def click(label):
    (button,) = find(Button, text=label)
    button.emit("clicked")


driven = {}


def drive():
    # The drawing is driven on the GTK thread, as a real click would be.
    def after(name, action):
        editor.calls.clear()
        action()
        driven[name] = [list(call) for call in editor.calls]

    after("reload", lambda: click(profile_edit.RELOAD_LABEL))
    after("save", lambda: click(profile_edit.SAVE_LABEL))

    def name_it(label, *, by_enter):
        # The name is typed in the pop-over the list's button opens, and the
        # pop-over's own button (the only Button called *label*), or Enter in
        # its field, confirms.
        (menu,) = find(MenuButton, text=label)
        (entry,) = [w for w in walk(menu) if isinstance(w, Entry)]
        entry.set_text("Ny")
        if by_enter:
            entry.emit("activate")
        else:
            click(label)
        driven_entry_after[label] = entry.text

    driven_entry_after = {}
    after("copy", lambda: name_it(profile_edit.COPY_LABEL, by_enter=False))
    after("rename", lambda: name_it(profile_edit.RENAME_LABEL, by_enter=True))
    driven["entry_cleared_after_naming"] = driven_entry_after
    after("delete", lambda: click(profile_edit.DELETE_LABEL))

    (choice,) = find(DropDown)
    after("dial", lambda: choice.set_selected(0))

    (text,) = [t for t in find(TextView) if t.buffer.text == "mina ord"]
    after("addition", lambda: text.buffer.set_text("nya ord"))

    (names,) = find(ListBox)
    snapshots_before = editor.snapshots
    after("row", lambda: names.select_row(names.children[1]))
    driven["snapshots_in_a_row_click"] = editor.snapshots - snapshots_before

    # The close request: the editor says keep it up, then lets it hide.
    editor.calls.clear()
    editor.close_answer = True
    driven["close_keeps_it_up"] = windows[0].emit("close-request")
    driven["close_calls"] = [list(call) for call in editor.calls]
    driven["question_buttons"] = sorted(
        b.text for b in find(Button)
        if b.handlers.get("clicked") and b.handlers["clicked"][0][0].__name__ == "_answered"
    )
    after("answer_discard", lambda: click("Discard"))
    driven["hidden_after_discard"] = windows[0].props.get("set_visible")

    editor.close_answer = False
    driven["close_lets_it_hide"] = windows[0].emit("close-request")

    # A click on a row from a list the editor has since replaced: refused, and
    # the drawing shows the list the editor has now.
    editor.refuse_rows = True
    snapshots_before = editor.snapshots
    after("row_refused", lambda: names.select_row(names.children[1]))
    driven["idle_queued_by_a_refused_click"] = len(IDLE)
    driven["list_still_old_inside_the_click"] = len(names.children)
    run_idle()
    driven["snapshots_in_a_refused_click"] = editor.snapshots - snapshots_before
    editor.watching = False  # what follows is this harness reading, not the drawing
    # A row is its name, then its tags.
    driven["list_after_a_refused_click"] = [
        [part.text for part in row.children[0].children] for row in names.children
    ]
    driven["list_the_editor_has"] = [
        [p.name, *p.tags] for p in editor.content.profiles
    ]
    driven["selected_after_a_refused_click"] = names.children.index(names.selected)


try:
    fake_thread.build(drive)
except Exception as exc:
    # Reported, not raised, so the opening's results are still read: the tests
    # that need the driven part then fail on this entry.
    driven["drive_failed"] = repr(exc)

driven["stray_reads"] = list(editor.stray_reads)
print(json.dumps({"shown": shown, "driven": driven, "calls_made_total": len(CALLS)}))
'''


def _run_the_drawing() -> dict:
    """The drawing run once in a subprocess; what it saw, as the child printed it."""
    done = subprocess.run(
        [sys.executable, "-I", "-c", _CHILD, str(ROOT), str(MEMORY_CEILING_BYTES)],
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    assert done.returncode == 0, (
        f"the stubbed drawing run failed ({done.returncode}):\n{done.stderr[-3000:]}"
    )
    return json.loads(done.stdout.strip().splitlines()[-1])


@pytest.fixture(scope="module")
def run() -> dict:
    return _run_the_drawing()


# ---------------------------------------------------------------------------
# #352: one thread, one window
# ---------------------------------------------------------------------------


def test_show_called_twice_from_a_worker_draws_only_on_the_gtk_thread(run: dict) -> None:
    shown = run["shown"]

    assert shown["failures"] == []
    assert shown["calls_made"] > 0
    assert shown["worker_id"] != shown["gtk_id"]
    assert shown["calls_off_the_gtk_thread"] == []
    assert shown["builds"] == 2


def test_the_surface_and_the_windows_seam_hand_back_the_drawing_class(run: dict) -> None:
    """The real ``profile_window_surface()`` and ``_import_window()`` run, unreplaced (#418).

    Every other test replaces them or imports the drawing's module directly, so a
    misspelt module or class inside the surface would fail only when a person
    opened the window.
    """
    shown = run["shown"]

    assert shown["surface_answer"] == "tersio.desktop.profile_window_gtk.GtkProfileWindow"
    assert shown["surface_is_the_drawing"] is True
    assert shown["seam_is_the_drawing"] is True


def test_the_drawing_starts_no_thread_of_its_own(run: dict) -> None:
    shown = run["shown"]

    assert shown["asked_for_the_gtk_thread"] >= 1
    assert shown["started"] == ["profile-worker"]


def test_two_shows_make_one_window_and_present_it_twice(run: dict) -> None:
    shown = run["shown"]

    assert shown["windows_made"] == 1
    assert shown["presents"] == 2
    assert ["set_hide_on_close", ["True"]] in shown["window_calls"]


# ---------------------------------------------------------------------------
# #397's three: what a click, a close request and each action hand the editor
# ---------------------------------------------------------------------------


def test_each_click_and_edit_reaches_the_editor_with_what_the_user_did(run: dict) -> None:
    driven = run["driven"]

    assert driven["reload"] == [["reload"]]
    assert driven["save"] == [["save"]]
    assert driven["dial"] == [["set_dial", "polish", "Low"]]
    assert driven["addition"] == [["set_addition", "sv", "nya ord"]]
    assert driven["row"] == [["request_profile", 1]]


def test_the_three_actions_reach_the_editor_with_the_typed_name(run: dict) -> None:
    driven = run["driven"]

    assert driven["copy"] == [["copy", "Ny"]]
    assert driven["rename"] == [["rename", "Ny"]]
    assert driven["delete"] == [["request_delete"]]
    assert driven["entry_cleared_after_naming"] == {"Copy": "", "Rename": ""}


def test_the_close_handler_passes_the_editors_answer_on_unchanged(run: dict) -> None:
    driven = run["driven"]

    assert driven["close_keeps_it_up"] is True
    assert driven["close_calls"] == [["close_requested", "_draw_status"]]
    assert driven["question_buttons"] == ["Discard", "Save"]
    assert driven["close_lets_it_hide"] is False


def test_answering_the_question_hands_the_choice_on_and_hides_the_window_when_told(
    run: dict,
) -> None:
    driven = run["driven"]

    assert driven["answer_discard"] == [["answer", "discard"]]
    assert driven["hidden_after_discard"] is False


# ---------------------------------------------------------------------------
# #382: one snapshot per redraw, and a refused click rebuilds the list
# ---------------------------------------------------------------------------


def test_the_drawing_reads_the_editor_only_through_its_snapshot(run: dict) -> None:
    """Opening twice and every click and edit: nothing a snapshot carries was
    read from the editor in any other way."""
    assert run["driven"]["stray_reads"] == []


def test_a_row_click_takes_one_snapshot_to_see_which_row_and_one_per_redraw(
    run: dict,
) -> None:
    """The first asks whether the row is the one already shown (nothing to
    do then); the second is the one the redraw is made from.  A refused click
    redraws the whole window, and that too is one."""
    driven = run["driven"]

    assert driven["snapshots_in_a_row_click"] == 2
    assert driven["snapshots_in_a_refused_click"] == 2


def test_after_a_refused_click_the_list_is_the_editors_current_one(run: dict) -> None:
    driven = run["driven"]

    assert driven["row_refused"] == [["request_profile", 1]]
    assert driven["list_the_editor_has"] == [["Standard", "active"]]
    assert driven["list_after_a_refused_click"] == driven["list_the_editor_has"]
    assert driven["selected_after_a_refused_click"] == 0


def test_a_refused_click_leaves_the_list_alone_until_the_click_is_over(run: dict) -> None:
    """The rebuild is queued, not made inside the click (#425).

    The stub list box goes on to use the clicked row after the handlers return,
    as GTK does, and fails if the row was removed meanwhile; ``drive_failed``
    then carries that failure.
    """
    driven = run["driven"]

    assert "drive_failed" not in driven
    assert driven["idle_queued_by_a_refused_click"] == 1
    assert driven["list_still_old_inside_the_click"] == 2
