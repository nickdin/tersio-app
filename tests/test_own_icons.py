"""Tersio's own tray icons and app icon (GitHub issue #404).

The tray names its own icon for Ready, Paused and Needs attention; the tray item
reports a folder that holds those icons at 16, 22 and 24 px; the desktop entry
names the app icon and ``./install.sh`` puts the icon where the desktop finds it.

What none of this shows: that a panel draws the icons recoloured to its text
colour, and that a launcher shows the app icon.  Those are the hand-drive on the
laptop, on the ticket.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tersio import tray, tray_sni
from tersio.identity import APP_ID
from tests.installsandbox import REPO, Sandbox
from tests.test_install import HYPRLAND, sandbox, tools  # noqa: F401
from tests.test_tray_needs_attention import _make
from tests.test_tray_sni import FakeBus

DESIGN_ICONS = REPO / "docs" / "design" / "handoff" / "icons" / "hicolor"
APP_ICON_SOURCE = REPO / "docs" / "design" / "assets" / "logos" / "tersio-app-icon.svg"
SIZES = ("16x16", "22x22", "24x24")


# ---------------------------------------------------------------------------
# The names are decided in the tray's logic
# ---------------------------------------------------------------------------


def test_the_tray_names_its_own_icon_for_ready_paused_and_needs_attention() -> None:
    ready, *_ = _make(None)
    paused, *_ = _make(None, paused=True)
    attention, *_ = _make("cleanup")

    assert ready.icon_name == "tersio-ready-symbolic"
    assert paused.icon_name == "tersio-paused-symbolic"
    assert attention.icon_name == "tersio-attention-symbolic"


def test_the_protocol_module_carries_the_name_the_tray_decided() -> None:
    attention, *_ = _make("cleanup")
    item = tray_sni.SniIcon(FakeBus(), attention).item

    assert item.IconName == attention.icon_name == "tersio-attention-symbolic"


# ---------------------------------------------------------------------------
# The folder the tray item reports
# ---------------------------------------------------------------------------


def test_the_reported_theme_path_exists_and_is_not_the_design_folder() -> None:
    ready, *_ = _make(None)
    reported = Path(tray_sni.SniIcon(FakeBus(), ready).item.IconThemePath)

    assert reported.is_dir()
    assert "docs" not in reported.parts, "docs/design is not shipped with Tersio"


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("name", ["ready", "paused", "attention"])
def test_the_reported_folder_holds_each_icon_at_each_size(size: str, name: str) -> None:
    ready, *_ = _make(None)
    reported = Path(tray_sni.SniIcon(FakeBus(), ready).item.IconThemePath)

    shipped = reported / "hicolor" / size / "status" / f"tersio-{name}-symbolic.svg"
    designed = DESIGN_ICONS / size / "status" / shipped.name

    assert shipped.is_file()
    assert shipped.read_bytes() == designed.read_bytes()


def test_every_shipped_icon_keeps_the_colour_scheme_stylesheet_the_panel_recolours() -> None:
    shipped = sorted(tray.ICON_THEME_PATH.rglob("*.svg"))

    assert len(shipped) == 9
    for icon in shipped:
        text = icon.read_text(encoding="utf-8")
        assert 'id="current-color-scheme"' in text, icon
        assert 'class="ColorScheme-Text"' in text, icon
        assert 'fill="currentColor"' in text, icon


def test_the_three_names_the_tray_can_return_are_the_three_files_shipped() -> None:
    names = {tray.RUNNING_ICON, tray.PAUSED_ICON, tray.CLEANUP_OFF_ICON}
    shipped = {p.stem for p in tray.ICON_THEME_PATH.rglob("*.svg")}

    assert names == shipped


def _flat_copy_of(designed: str) -> str:
    """What the bar's flat file must be: the 22 px design icon, 64 px wide, white."""
    assert 'width="22" height="22"' in designed
    assert "color:#2e3436" in designed
    return designed.replace('width="22" height="22"', 'width="64" height="64"').replace(
        "color:#2e3436", "color:#ffffff"
    )


@pytest.mark.parametrize("name", ["ready", "paused", "attention"])
def test_the_reported_folder_also_holds_the_flat_file_omarchys_bar_opens(name: str) -> None:
    # Quickshell opens <icon theme path>/<icon name> as one bare file, with no
    # extension and no tree walk, so the bar draws a checkerboard without it.
    icon = f"tersio-{name}-symbolic"
    flat = tray.ICON_THEME_PATH / icon
    designed = DESIGN_ICONS / "22x22" / "status" / f"{icon}.svg"

    assert flat.is_file()
    assert flat.read_text(encoding="utf-8") == _flat_copy_of(designed.read_text(encoding="utf-8"))


def test_every_name_the_tray_can_return_has_its_flat_file() -> None:
    names = {tray.RUNNING_ICON, tray.PAUSED_ICON, tray.CLEANUP_OFF_ICON}
    flat = {p.name for p in tray.ICON_THEME_PATH.iterdir() if p.is_file()}

    assert flat == names


# ---------------------------------------------------------------------------
# The app icon
# ---------------------------------------------------------------------------


def test_the_desktop_entry_names_the_app_icon_by_the_apps_own_id(sandbox: Sandbox) -> None:  # noqa: F811
    entry = sandbox.run("--print").stdout

    assert f"\nIcon={APP_ID}\n" in entry


def test_printing_says_where_the_app_icon_would_go_and_writes_nothing(sandbox: Sandbox) -> None:  # noqa: F811
    before = sandbox.snapshot()

    result = sandbox.run("--print")

    destination = sandbox.home / ".local/share/icons/hicolor/scalable/apps" / f"{APP_ID}.svg"
    assert str(destination) in result.stderr
    assert sandbox.snapshot() == before
    assert not destination.exists()


def test_installing_copies_the_design_systems_app_icon_to_where_the_desktop_looks(
    sandbox: Sandbox,  # noqa: F811
) -> None:
    result = sandbox.run(**HYPRLAND)

    destination = sandbox.home / ".local/share/icons/hicolor/scalable/apps" / f"{APP_ID}.svg"
    assert result.exit_code == 0, result.output
    assert destination.read_bytes() == APP_ICON_SOURCE.read_bytes()
    assert f"App icon: wrote {destination}" in result.stdout


def test_installing_again_leaves_the_app_icon_alone_and_says_so(sandbox: Sandbox) -> None:  # noqa: F811
    sandbox.run(**HYPRLAND)

    again = sandbox.run(**HYPRLAND)

    destination = sandbox.home / ".local/share/icons/hicolor/scalable/apps" / f"{APP_ID}.svg"
    assert f"App icon: found at {destination}" in again.stdout


def test_remove_takes_the_app_icon_away_with_the_entry(sandbox: Sandbox) -> None:  # noqa: F811
    sandbox.run(**HYPRLAND)
    destination = sandbox.home / ".local/share/icons/hicolor/scalable/apps" / f"{APP_ID}.svg"
    assert destination.exists()

    sandbox.run("--remove")

    assert not destination.exists()
