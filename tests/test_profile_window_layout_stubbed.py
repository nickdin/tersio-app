"""The profile window's layout, as its design card draws it (#477).

Runs the real drawing against the hand-written GTK fakes of
``tests/test_profile_window_drawing_stubbed.py`` (their toolkit, GTK thread and
editor, everything above that file's own "the run" line), then drives it through
the states the card names: the list's buttons under the list, two tabs, a
bottom bar, a pop-over for a name, a locked profile, a question.  Nothing opens
a window; none of it has run on a screen, so the proportions, the spacing and
how the theme draws the tags are hand-driven (``docs/acceptance-queue.md``).

The tree is checked by relation (this is inside that, this is a sibling of the
other), never by position, so a rearrangement that keeps the card still passes.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys

import pytest

from tests.test_profile_window_drawing_stubbed import (
    _CHILD,
    MEMORY_CEILING_BYTES,
    ROOT,
    TIMEOUT_SECONDS,
)

_RUN_LINE = re.search(r"\n# -+ the run\n", _CHILD)
assert _RUN_LINE is not None, (
    "tests/test_profile_window_drawing_stubbed.py lost its 'the run' line, where "
    "this file takes its fakes from"
)
_FAKES = _CHILD[: _RUN_LINE.start()]

_SCENARIO = r'''
import dataclasses

from tersio.desktop.profile_window_gtk import GtkProfileWindow  # noqa: E402
from tersio import profile_window  # noqa: E402,F401

editor = FakeEditor()
view = editor.content
drawing = GtkProfileWindow(editor)
editor.watching = True


def walk(widget):
    yield widget
    for child in widget.children:
        yield from walk(child)


def find(kind, **wanted):
    return [
        w for w in walk(window)
        if isinstance(w, kind) and all(getattr(w, k) == v for k, v in wanted.items())
    ]


def classes(widget):
    return [args[0] for name, args in widget.calls if name == "add_css_class"]


def handler_name(button):
    return button.handlers["clicked"][0][0].__name__


def shown(widget):
    return widget.props.get("set_visible", True)


def sensitive(widget):
    return widget.props.get("set_sensitive", True)


def redraw():
    drawing.show(view)


redraw()
(window,) = [w for w in CREATED if isinstance(w, Window)]
parent = {}
for each in walk(window):
    for child in each.children:
        parent[id(child)] = each


def above(widget):
    while id(widget) in parent:
        widget = parent[id(widget)]
        yield widget


def inside(widget, ancestor):
    return any(a is ancestor for a in above(widget))


def save_button():
    # The window's own Save, never the answer called Save or a pop-over's button.
    (button,) = [b for b in find(Button, text="Save") if handler_name(b) == "_save_clicked"]
    return button


def answers():
    return [b for b in find(Button) if handler_name(b) == "_answered"]


facts = {}

# ---- the arrangement, in the state the window opens in
(names,) = find(ListBox)
list_side = parent[id(parent[id(names)])]
(copy_menu,) = find(MenuButton, text="Copy")
(rename_menu,) = find(MenuButton, text="Rename")
(delete,) = find(Button, text="Delete…")
(tabs,) = [s for s in find(Stack) if getattr(s, "names", [None])[0] == ("settings", "Settings")]
profile_side = parent[id(tabs)]
facts["list_buttons_stand_with_the_list"] = all(
    inside(b, list_side) for b in (copy_menu, rename_menu, delete)
)
facts["list_buttons_not_on_the_profile_side"] = not any(
    inside(b, profile_side) for b in (copy_menu, rename_menu, delete)
)
facts["tab_names"] = [list(pair) for pair in tabs.names]
entries = find(Entry)
facts["entries"] = len(entries)
facts["every_entry_is_in_a_pop_over_of_copy_or_rename"] = all(
    any(
        isinstance(a, Popover) and isinstance(parent[id(a)], MenuButton)
        and parent[id(a)].text in ("Copy", "Rename")
        for a in above(e)
    )
    for e in entries
)
settings_page, prompt_page = tabs.children
facts["dials_and_additions_are_on_the_settings_tab"] = (
    len([w for w in walk(settings_page) if isinstance(w, DropDown)]) == 1
    and any(isinstance(w, TextView) and w.buffer.text == "mina ord" for w in walk(settings_page))
)
facts["settings_tab_scrolls"] = isinstance(settings_page, ScrolledWindow)
(notebook,) = find(Notebook)
facts["prompts_are_on_the_prompt_tab"] = inside(notebook, prompt_page) or notebook is prompt_page
between = []
for each in above(notebook):
    if each is tabs:
        break
    between.append(each)
facts["nothing_between_the_prompt_tab_and_the_prompt_scrolls"] = not any(
    isinstance(a, ScrolledWindow) for a in between
)
facts["no_scroller_above_the_tabs"] = not any(
    isinstance(a, ScrolledWindow) for a in above(tabs)
)
facts["switcher_for_the_tabs"] = any(isinstance(w, StackSwitcher) for w in walk(profile_side))

save = save_button()
bar = parent[id(save)]
body = parent[id(list_side)]
facts["save_is_suggested_action"] = "suggested-action" in classes(save)
(reload,) = [b for b in find(Button, text="Reload")]
facts["reload_is_in_the_bar_before_save"] = (
    parent[id(reload)] is bar and bar.children.index(reload) < bar.children.index(save)
)
facts["bar_is_under_the_body_not_inside_it"] = (
    parent[id(bar)] is parent[id(body)]
    and not inside(bar, body)
    and parent[id(body)].children.index(body) < parent[id(body)].children.index(bar)
)
facts["save_is_the_last_thing_in_the_bar"] = bar.children[-1] is save
facts["styles"] = [[css, priority] for css, priority in STYLES]

# ---- the list: a name and its tags
facts["rows"] = [
    [[part.text, classes(part)] for part in row.children[0].children] for row in names.children
]

# ---- an unlocked profile has no banner
(banner,) = [w for w in find(Label) if "tersio-banner" in classes(w)]
facts["banner_visible_when_not_locked"] = shown(banner)
(title,) = [w for w in find(Label) if "title-3" in classes(w)]
facts["title"] = [title.text, shown(title)]

# ---- the questions, drawn in the order the editor holds them
asked = "Formell has unsaved edits. Stay, discard them, or save them?"
editor.question, editor.answers = asked, profile_edit.ANSWERS
redraw()
facts["unsaved_question_buttons"] = [b.text for b in answers()]
facts["unsaved_question_in_the_bar"] = (
    [w.text for w in find(Label) if inside(w, bar) and w.text == asked and shown(w)]
)
top = window.children[0].children[0]
facts["question_not_among_the_warnings"] = not any(
    w.text == asked for w in walk(top) if isinstance(w, Label)
)
facts["unsaved_answer_classes"] = [classes(b) for b in answers()]
facts["body_sensitive_while_asking"] = sensitive(body)
facts["bar_sensitive_while_asking"] = sensitive(bar)
facts["save_and_reload_hidden_while_asking"] = [shown(save), shown(reload)]
facts["note_hidden_while_asking"] = shown(bar.children[0])

deleting = "Delete Formell?"
editor.question, editor.answers = deleting, profile_edit.DELETE_ANSWERS
redraw()
facts["delete_question_buttons"] = [b.text for b in answers()]
facts["delete_answer_classes"] = [classes(b) for b in answers()]

editor.question = None
redraw()
facts["answers_gone_when_not_asking"] = [len(answers()), sensitive(body), shown(save)]

# ---- a name the editor refuses is said in the pop-over, which stays open
copy_popover, rename_popover = copy_menu.children[0], rename_menu.children[0]
copy_entry = [w for w in walk(copy_popover) if isinstance(w, Entry)][0]
copy_go = [w for w in walk(copy_popover) if isinstance(w, Button)][0]
refusal = [w for w in walk(copy_popover) if isinstance(w, Label) and "error" in classes(w)][0]
note_in_the_bar = bar.children[0]


def refuse_with(words):
    def copy(name):
        editor.calls.append(["copy", name])
        editor.notice = words
        return False
    editor.copy = copy


refuse_with(profile_edit.NAME_EMPTY)
copy_entry.set_text("")
copy_go.emit("clicked")
facts["empty_name"] = {
    "pop_over_closed": getattr(copy_popover, "popdowns", 0),
    "said_in_the_pop_over": [refusal.text, shown(refusal)],
    "bar_note": [note_in_the_bar.text, shown(note_in_the_bar)],
}

refuse_with(profile_edit.NAME_TAKEN.format(name="Ny"))
copy_entry.set_text("Ny")
copy_entry.emit("activate")
facts["taken_name"] = {
    "pop_over_closed": getattr(copy_popover, "popdowns", 0),
    "said_in_the_pop_over": [refusal.text, shown(refusal)],
    "bar_note": note_in_the_bar.text,
}
copy_entry.set_text("N")
facts["refusal_goes_when_typing_on"] = shown(refusal)

other = profile_edit.SAVE_FIRST.format(name="Formell")
refuse_with(other)
copy_entry.set_text("Ny")
copy_go.emit("clicked")
facts["another_refusal"] = {
    "pop_over_closed": getattr(copy_popover, "popdowns", 0),
    "refusal_shown_in_the_pop_over": shown(refusal),
    "bar_note": [note_in_the_bar.text, shown(note_in_the_bar)],
}

# ---- the rename note is in the Rename pop-over and nowhere else
editor.rename_note = profile_edit.RENAME_NOTE
redraw()
notes = lambda root: [w.text for w in walk(root) if isinstance(w, Label) and w.text == profile_edit.RENAME_NOTE and shown(w)]
facts["rename_note_in"] = {
    "rename_pop_over": notes(rename_popover),
    "copy_pop_over": notes(copy_popover),
    "bar": notes(bar),
}

# ---- the warnings across the top: no room until there is something to say
facts["warnings_hidden_when_none"] = shown(top)
editor.content = profile_window.WindowView(
    "Cleanup is off.", view.profiles, "config.json is broken."
)
redraw()
facts["warnings"] = {
    "area_shown": shown(top),
    "lines": [[w.text, classes(w)] for w in walk(top) if isinstance(w, Label)],
    "outside_the_parts": not any(
        inside(w, parent[id(bar)]) for w in walk(top) if w is not top
    ),
}
editor.content = view
redraw()
facts["warnings_hidden_again"] = shown(top)

# ---- Standard, locked: a banner, Copy still on, the rest off
locked = dataclasses.replace(view.profiles[0], locked=True)
editor.content = profile_window.WindowView(None, (locked, view.profiles[1]))
editor.chosen = 0
editor.lock_note = profile_edit.LOCKED_NOTE
editor.can_rename_and_delete = False
editor.rename_note = None
redraw()
facts["locked"] = {
    "banner": [banner.text, shown(banner)],
    "copy_sensitive": sensitive(copy_menu),
    "rename_sensitive": sensitive(rename_menu),
    "delete_sensitive": sensitive(delete),
    "dials_sensitive": [sensitive(d) for d in find(DropDown)],
    "additions_sensitive": [sensitive(t) for t in find(TextView) if t.buffer.text == "mina ord"],
    "rename_note_shown": notes(rename_popover),
}

editor.watching = False
facts["stray_reads"] = list(editor.stray_reads)
print(json.dumps(facts))
'''


def _drive() -> dict:
    done = subprocess.run(
        [sys.executable, "-I", "-c", _FAKES + _SCENARIO, str(ROOT), str(MEMORY_CEILING_BYTES)],
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    assert done.returncode == 0, (
        f"the layout run failed ({done.returncode}):\n{done.stderr[-3000:]}"
    )
    return json.loads(done.stdout.strip().splitlines()[-1])


@pytest.fixture(scope="module")
def facts() -> dict:
    return _drive()


# ---------------------------------------------------------------------------
# The arrangement
# ---------------------------------------------------------------------------


def test_copy_rename_and_delete_stand_with_the_list_and_not_with_the_profile(
    facts: dict,
) -> None:
    assert facts["list_buttons_stand_with_the_list"] is True
    assert facts["list_buttons_not_on_the_profile_side"] is True


def test_the_only_name_fields_are_the_two_pop_overs(facts: dict) -> None:
    """No name field is left in the window; the two there are inside the pop-overs."""
    assert facts["entries"] == 2
    assert facts["every_entry_is_in_a_pop_over_of_copy_or_rename"] is True


def test_the_profile_has_two_tabs_with_settings_first(facts: dict) -> None:
    assert facts["tab_names"] == [
        ["settings", "Settings"],
        ["prompt", "The prompt as sent"],
    ]
    assert facts["switcher_for_the_tabs"] is True
    assert facts["dials_and_additions_are_on_the_settings_tab"] is True
    assert facts["prompts_are_on_the_prompt_tab"] is True


def test_only_the_settings_tab_scrolls(facts: dict) -> None:
    """The prompt fills its tab and scrolls inside itself; nothing around it does."""
    assert facts["settings_tab_scrolls"] is True
    assert facts["nothing_between_the_prompt_tab_and_the_prompt_scrolls"] is True
    assert facts["no_scroller_above_the_tabs"] is True


def test_the_bar_is_under_the_body_with_reload_before_save_and_save_last(
    facts: dict,
) -> None:
    assert facts["bar_is_under_the_body_not_inside_it"] is True
    assert facts["reload_is_in_the_bar_before_save"] is True
    assert facts["save_is_the_last_thing_in_the_bar"] is True
    assert facts["save_is_suggested_action"] is True


def test_the_list_shows_a_profiles_marks_as_tags_beside_its_name(facts: dict) -> None:
    assert facts["rows"] == [
        [["Standard", []], ["active", ["tersio-tag", "tersio-tag-active"]]],
        [["Formell", []]],
    ]


def test_the_tag_and_banner_style_is_put_on_the_display_once(facts: dict) -> None:
    (css, priority), = facts["styles"]
    assert priority == 600
    for name in ("tersio-tag", "tersio-tag-active", "tersio-tag-locked", "tersio-banner"):
        assert f".{name} " in css


def test_an_unlocked_profile_has_no_banner_and_its_name_is_the_title(facts: dict) -> None:
    assert facts["banner_visible_when_not_locked"] is False
    assert facts["title"] == ["Standard", True]


# ---------------------------------------------------------------------------
# The questions
# ---------------------------------------------------------------------------


def test_the_unsaved_question_stands_in_the_bar_with_the_main_answer_last(
    facts: dict,
) -> None:
    assert facts["unsaved_question_in_the_bar"] == [
        "Formell has unsaved edits. Stay, discard them, or save them?"
    ]
    assert facts["question_not_among_the_warnings"] is True
    assert facts["question_not_among_the_warnings"] is True
    assert facts["unsaved_question_buttons"] == ["Stay", "Discard", "Save"]
    assert facts["unsaved_answer_classes"][-1] == ["suggested-action"]


def test_the_delete_question_has_delete_last_and_marked_destructive(facts: dict) -> None:
    assert facts["delete_question_buttons"] == ["Keep it", "Delete"]
    assert facts["delete_answer_classes"] == [[], ["destructive-action"]]


def test_a_question_makes_the_body_insensitive_but_not_the_bar_it_is_answered_in(
    facts: dict,
) -> None:
    assert facts["body_sensitive_while_asking"] is False
    assert facts["bar_sensitive_while_asking"] is True
    assert facts["save_and_reload_hidden_while_asking"] == [False, False]
    assert facts["note_hidden_while_asking"] is False


def test_answering_ends_the_question_and_gives_the_body_back(facts: dict) -> None:
    assert facts["answers_gone_when_not_asking"] == [0, True, True]


def test_the_answers_stand_in_the_editors_order_main_answer_last() -> None:
    """The order is data in the editor; the window draws it as given."""
    from tersio import profile_edit

    assert [words for _, words in profile_edit.ANSWERS] == ["Stay", "Discard", "Save"]
    assert [words for _, words in profile_edit.DELETE_ANSWERS] == ["Keep it", "Delete"]


# ---------------------------------------------------------------------------
# The name pop-overs
# ---------------------------------------------------------------------------


def test_an_empty_name_is_said_in_the_pop_over_which_stays_open_and_not_in_the_bar(
    facts: dict,
) -> None:
    from tersio import profile_edit

    refused = facts["empty_name"]
    assert refused["pop_over_closed"] == 0
    assert refused["said_in_the_pop_over"] == [profile_edit.NAME_EMPTY, True]
    assert refused["bar_note"] == ["", True]


def test_a_taken_name_is_said_in_the_pop_over_whichever_way_it_was_confirmed(
    facts: dict,
) -> None:
    from tersio import profile_edit

    refused = facts["taken_name"]
    assert refused["pop_over_closed"] == 0
    assert refused["said_in_the_pop_over"] == [
        profile_edit.NAME_TAKEN.format(name="Ny"),
        True,
    ]
    assert refused["bar_note"] == ""


def test_typing_on_takes_the_refusal_away(facts: dict) -> None:
    assert facts["refusal_goes_when_typing_on"] is False


def test_any_other_refusal_goes_to_the_bar_and_closes_the_pop_over(facts: dict) -> None:
    from tersio import profile_edit

    other = facts["another_refusal"]
    assert other["pop_over_closed"] == 1
    assert other["refusal_shown_in_the_pop_over"] is False
    assert other["bar_note"] == [profile_edit.SAVE_FIRST.format(name="Formell"), True]


def test_the_rename_note_is_in_the_rename_pop_over_only(facts: dict) -> None:
    from tersio import profile_edit

    where = facts["rename_note_in"]
    assert where["rename_pop_over"] == [profile_edit.RENAME_NOTE]
    assert where["copy_pop_over"] == []
    assert where["bar"] == []


def test_the_warnings_take_no_room_until_there_is_one_and_then_stand_across_the_top(
    facts: dict,
) -> None:
    assert facts["warnings_hidden_when_none"] is False
    assert facts["warnings"] == {
        "area_shown": True,
        "lines": [["Cleanup is off.", ["warning"]], ["config.json is broken.", ["warning"]]],
        "outside_the_parts": True,
    }
    assert facts["warnings_hidden_again"] is False


# ---------------------------------------------------------------------------
# A locked profile
# ---------------------------------------------------------------------------


def test_a_locked_profile_has_its_banner_copy_still_works_and_the_rest_is_off(
    facts: dict,
) -> None:
    from tersio import profile_edit

    locked = facts["locked"]
    assert locked["banner"] == [profile_edit.LOCKED_NOTE, True]
    assert locked["copy_sensitive"] is True
    assert locked["rename_sensitive"] is False
    assert locked["delete_sensitive"] is False
    assert locked["dials_sensitive"] == [False]
    assert locked["additions_sensitive"] == [False]
    assert locked["rename_note_shown"] == []


# ---------------------------------------------------------------------------
# One reading per redraw (#382)
# ---------------------------------------------------------------------------


def test_every_new_widget_is_filled_from_the_snapshot_and_nothing_outside_it(
    facts: dict,
) -> None:
    """Every state above was drawn, and no attribute a snapshot carries was read
    from the editor in any other way."""
    assert facts["stray_reads"] == []
