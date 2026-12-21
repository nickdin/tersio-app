"""Proofs for the instruction field's graphic (GitHub issues #683 and #684).

The code was right when these were written; each test is here so that the mistake
it names turns the suite red.  The approved *Revising* times are written out
below from Nicklas's approval on #633 (comment of 2026-12-11), never read back
from the code.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_revision_messages_in_the_box import ToolkitEntry
from test_revision_progress import LISTENING, Picture, _opening
from test_revision_result_in_the_box import _layershell
from tersio import box
from tersio.desktop import signgeometry
from tersio.microphone_level import MicrophoneLevel

ROOT = Path(__file__).resolve().parent.parent


# --- #683: the level reaches the field's bars -----------------------------------


def test_box_build_hands_the_drawing_class_the_level(monkeypatch) -> None:
    """Breaks if ``box.build`` leaves ``level=`` out of the call that makes the
    drawing, so the field's bars would never see the microphone."""
    given: list = []

    class Drawing:
        def __init__(self, **kwargs) -> None:  # noqa: ANN003
            given.append(kwargs)

    monkeypatch.setattr(box, "_import_box", lambda: Drawing)
    level = MicrophoneLevel()

    box.build(delivery=None, notifier=None, level=level)

    assert len(given) == 1 and given[0].get("level") is level


def test_box_build_without_a_level_builds_the_drawing_with_none(monkeypatch) -> None:
    """Breaks if ``box.build`` passes a made-up level when it was given none."""
    given: list = []

    class Drawing:
        def __init__(self, **kwargs) -> None:  # noqa: ANN003
            given.append(kwargs)

    monkeypatch.setattr(box, "_import_box", lambda: Drawing)

    box.build(delivery=None, notifier=None)

    assert given == [{}]


def test_a_gtk_box_built_with_a_level_has_its_bars_follow_that_level(
    monkeypatch,
) -> None:
    """Breaks if ``GtkBox`` drops the level it is built with, hands the field a
    copy, or the field's bars play a fixed loop that ignores the voice.  The
    field's level is never set by hand here."""
    module = _layershell(monkeypatch)
    module.Gtk.Entry = ToolkitEntry
    module_globals = module.GtkBox.__init__.__globals__
    monkeypatch.setitem(module_globals, "_animations_on", lambda: True)
    level = MicrophoneLevel()
    the_box = module.GtkBox(level=level)
    the_box._motion = SimpleNamespace(
        arriving=lambda animate: None,
        leave=lambda animate, finish: finish(),
        end_the_other_leaves=lambda: None,
    )
    field = the_box._field
    picture = Picture()
    field.progress.graphic = picture
    clock = [100.0]
    progress_globals = type(field.progress).__init__.__globals__
    monkeypatch.setitem(
        progress_globals, "time", SimpleNamespace(monotonic=lambda: clock[0])
    )
    _opening(the_box)
    the_box._show_progress_now(*LISTENING)
    [tick] = picture.ticks.values()

    def middle_half_after(value: float) -> float:
        level._value = value
        clock[0] += 1.0
        tick(None, None)
        middle = field.progress.strokes()[2]
        return (middle.y2 - middle.y1) / 2

    assert field.progress.level is level
    assert middle_half_after(0.0) == pytest.approx(1.0)
    assert middle_half_after(1.0) == pytest.approx(7.0)


# --- #684: the approved times ---------------------------------------------------

#: Written from Nicklas's approval on #633, 2026-12-11.  One loop is 2.2 s.
LOOP = 2.2
LIFT = 5
OLD_LIFTS = (0.18, 0.36)
OLD_BACK_IN_PLACE = 0.91
OLD_FADES_IN = (0.90, 1.0)
NEW_X = 17
NEW_LENGTH = 10
NEW_WRITTEN = (0.40, 0.66)
NEW_STANDS_UNTIL = 0.86
NEW_GONE_BY = 0.95


def _at(phase: float) -> tuple:
    return signgeometry.shapes("revising", phase * LOOP)


def _old(phase: float):  # noqa: ANN202
    pieces = [s for s in _at(phase) if s.x1 == 18]
    assert len(pieces) <= 1
    return pieces[0] if pieces else None


def _new(phase: float):  # noqa: ANN202
    pieces = [s for s in _at(phase) if s.x1 == NEW_X]
    assert len(pieces) <= 1
    return pieces[0] if pieces else None


def test_the_loop_is_two_point_two_seconds() -> None:
    """Breaks if the loop's length changes: the frame a whole loop later is the
    first frame again, and a loop of another length is not."""
    assert signgeometry.LOOP_SECONDS["revising"] == LOOP
    assert signgeometry.shapes("revising", LOOP) == signgeometry.still("revising")
    assert _at(0.5) != _at(0.5 + 1 / LOOP / 2)


@pytest.mark.parametrize("phase", [0.0, 0.17, 0.5, 0.89, 0.999])
def test_the_two_pieces_that_stay_never_move(phase: float) -> None:
    """Breaks if either fixed piece moves, fades or changes length."""
    stays = [(s.x1, s.y1, s.x2, s.y2, s.opacity) for s in _at(phase)[:2]]
    assert stays == [(4, 10, 11, 10, 1), (34, 10, 40, 10, 1)]


def test_the_old_piece_lifts_five_and_fades_between_018_and_036() -> None:
    """Breaks if the old piece lifts or fades outside 0.18 to 0.36, or lifts
    another distance."""
    before, start = _old(0.17), _old(0.18)
    assert (before.y1, before.opacity) == (10, 1)
    assert (start.y1, start.opacity) == pytest.approx((10, 1))
    inside = _old(0.19)
    assert 10 - LIFT < inside.y1 < 10 and 0 < inside.opacity < 1
    halfway = _old(sum(OLD_LIFTS) / 2)
    assert (halfway.y1, halfway.y2, halfway.opacity) == pytest.approx(
        (10 - LIFT / 2, 10 - LIFT / 2, 0.5), abs=1e-3
    )
    nearly = _old(0.35)
    assert 10 - LIFT < nearly.y1 < 10 - LIFT / 2 and 0 < nearly.opacity < 0.25
    assert _old(OLD_LIFTS[1]) is None
    assert _old(0.37) is None


def test_the_old_piece_is_invisible_until_090_and_back_from_091() -> None:
    """Breaks if the old piece comes back before 0.90, is not in place at
    0.91, or has not finished fading in by the end of the loop."""
    assert _old(0.5) is None
    assert _old(0.89) is None
    assert _old(OLD_FADES_IN[0]) is None
    back = _old(OLD_BACK_IN_PLACE)
    assert (back.y1, back.y2) == (10, 10) and 0 < back.opacity < 0.5
    assert _old(0.95).opacity < _old(0.99).opacity <= 1
    assert _old(0.99).opacity > 0.9


def test_the_new_piece_starts_at_17_and_is_written_between_040_and_066() -> None:
    """Breaks if the new piece starts writing earlier or later than 0.40,
    finishes writing before or after 0.66, starts elsewhere than x = 17, or
    ends at another length than 10."""
    assert _new(0.39) is None
    assert _new(NEW_WRITTEN[0]) is None
    begun = _new(0.41)
    assert begun.x1 == NEW_X and NEW_X < begun.x2 < NEW_X + 2
    middle = _new(0.53)
    assert NEW_X + 3 < middle.x2 < NEW_X + 7
    nearly = _new(0.65)
    assert NEW_X + 9 < nearly.x2 < NEW_X + NEW_LENGTH
    done = _new(0.67)
    assert (done.x1, done.x2) == (NEW_X, NEW_X + NEW_LENGTH)


def test_the_new_piece_stands_until_086_and_has_faded_out_by_095() -> None:
    """Breaks if the new piece starts fading before 0.86, is still there at
    0.95, or fades by changing its length instead of its opacity."""
    assert _new(0.85).opacity == 1
    assert _new(NEW_STANDS_UNTIL).opacity == pytest.approx(1)
    fading = _new(0.87)
    assert 0.5 < fading.opacity < 1
    late = _new(0.94)
    assert 0 < late.opacity < 0.5
    for phase in (NEW_GONE_BY, 0.96, 0.99):
        assert _new(phase) is None
    for phase in (0.67, 0.80, 0.94):
        assert _new(phase).x2 == NEW_X + NEW_LENGTH


def test_the_still_frame_is_time_zero_with_the_old_piece_in_place() -> None:
    """Breaks if the still frame for animations off is another moment."""
    assert [(s.x1, s.y1, s.x2, s.y2, s.opacity) for s in signgeometry.still("revising")] == [
        (4, 10, 11, 10, 1), (34, 10, 40, 10, 1), (18, 10, 24, 10, 1),
    ]


# --- #684: the two picture files ------------------------------------------------

MOVING = ROOT / "docs/design/components/Sign/motion/revising.svg"
STILL = ROOT / "docs/design/assets/sign/revising.svg"
SVG = "{http://www.w3.org/2000/svg}"


def _lines(path: Path) -> list:
    root = ET.parse(path).getroot()
    assert root.get("viewBox") == "0 0 44 20"
    group = root.find(f"{SVG}g")
    assert group.get("stroke-width") == "3"
    assert group.get("stroke-linecap") == "round"
    return group.findall(f"{SVG}line")


def _ends_of(line) -> tuple:  # noqa: ANN001
    return tuple(int(line.get(name)) for name in ("x1", "y1", "x2", "y2"))


def _animation(line, attribute: str):  # noqa: ANN001, ANN202
    found = [a for a in line.findall(f"{SVG}animate") if a.get("attributeName") == attribute]
    assert len(found) == 1, f"{attribute}: {len(found)} animations"
    return found[0]


def _numbers(animation, name: str) -> list:  # noqa: ANN001
    return [float(v) for v in animation.get(name).split(";")]


def test_the_still_picture_is_the_approved_still_frame() -> None:
    """Breaks if the still picture's pieces move, or are another width."""
    lines = _lines(STILL)
    assert [_ends_of(line) for line in lines] == [
        (4, 10, 11, 10), (34, 10, 40, 10), (18, 10, 24, 10),
    ]
    assert not [a for line in lines for a in line.findall(f"{SVG}animate")]


def test_the_moving_picture_loops_in_the_approved_two_point_two_seconds() -> None:
    """Breaks if any animation in the moving picture has another length or
    stops looping, so the picture and the sign drift apart."""
    animations = ET.parse(MOVING).getroot().iter(f"{SVG}animate")
    found = [(a.get("dur"), a.get("repeatCount")) for a in animations]
    assert len(found) == 5
    assert set(found) == {("2.2s", "indefinite")}


def test_the_moving_picture_has_the_approved_pieces_and_times() -> None:
    """Breaks if the moving picture's pieces, lift, or any of the approved
    times differ from the approval on #633."""
    first, second, old, new = _lines(MOVING)
    assert _ends_of(first) == (4, 10, 11, 10)
    assert _ends_of(second) == (34, 10, 40, 10)
    assert not first.findall(f"{SVG}animate") + second.findall(f"{SVG}animate")

    assert _ends_of(old) == (18, 10, 24, 10)
    for attribute in ("y1", "y2"):
        lift = _animation(old, attribute)
        assert _numbers(lift, "keyTimes") == [0, 0.18, 0.36, 0.9, 0.91, 1]
        assert _numbers(lift, "values") == [10, 10, 10 - LIFT, 10 - LIFT, 10, 10]
    fade = _animation(old, "opacity")
    assert _numbers(fade, "keyTimes") == [0, 0.18, 0.36, 0.9, 1]
    assert _numbers(fade, "values") == [1, 1, 0, 0, 1]

    assert _ends_of(new) == (17, 10, 17, 10)
    write = _animation(new, "x2")
    assert _numbers(write, "keyTimes") == [0, 0.4, 0.66, 1]
    assert _numbers(write, "values") == [17, 17, 17 + NEW_LENGTH, 17 + NEW_LENGTH]
    appear = _animation(new, "opacity")
    times, values = _numbers(appear, "keyTimes"), _numbers(appear, "values")
    # Invisible until 0.40, full from just after it, standing until 0.86, gone
    # at 0.95 and for the rest of the loop.
    assert (times[0], times[1], times[3], times[4], times[5]) == (0, 0.4, 0.86, 0.95, 1)
    assert values == [0, 0, 1, 1, 0, 0]
    assert 0.4 < times[2] < 0.41
