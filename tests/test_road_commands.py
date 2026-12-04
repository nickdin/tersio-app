"""The command a message tells the user to run is the running road's own (#467).

Tersio reaches a machine by the script road (``./run.sh setup``, ``./install.sh``)
or the package road (``tersio setup``, ``tersio install``).  Each test builds the
road the way the package lays it out (``docs/package.md``): the code in
``<root>/app/tersio/``, a ``PACKAGE`` file in ``<root>/``; and points
``tersio.road``'s own idea of where it sits at it.  The road is then *decided* by
``tersio.road`` from the folders, never handed to the message.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tersio import box, cleanup, overlay, profile_window, road, setup_cli


def _package_road(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "package"
    (root / "app" / "tersio").mkdir(parents=True)
    (root / road.MARKER).write_text("")
    here = root / "app" / "tersio" / "road.py"
    here.write_text("")
    monkeypatch.setattr(road, "__file__", str(here))


def _script_road(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = tmp_path / "clone" / "tersio"
    folder.mkdir(parents=True)
    (tmp_path / "clone" / "run.sh").write_text("")
    here = folder / "road.py"
    here.write_text("")
    monkeypatch.setattr(road, "__file__", str(here))


def _unreadable_road(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(self: Path, *args: object, **kwargs: object) -> Path:
        raise OSError("cannot resolve")

    monkeypatch.setattr(Path, "resolve", refuse)


def _no_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


def _cannot_draw(monkeypatch: pytest.MonkeyPatch) -> None:
    from tersio import desktop

    def refuse() -> None:
        raise ImportError("no gi")

    for name in ("box_surface", "sign_surface", "profile_window_surface"):
        monkeypatch.setattr(desktop, name, refuse)


def _cleanup_off_remedy() -> str:
    with pytest.raises(cleanup.CredentialError) as raised:
        cleanup.resolve_credential("anthropic")
    return raised.value.remedy


def _all_cannot_draw() -> list[str]:
    out = []
    for build, error in (
        (box._import_box, box.BoxError),
        (overlay._import_sign, overlay.OverlayError),
        (profile_window._import_window, profile_window.ProfileWindowError),
    ):
        with pytest.raises(error) as raised:
            build()
        out.append(str(raised.value))
    return out


# --- the cleanup-off remedy, per road ---------------------------------------


def test_the_script_road_remedy_names_run_sh_setup(tmp_path, monkeypatch) -> None:
    _script_road(tmp_path, monkeypatch)
    _no_key(monkeypatch)
    assert _cleanup_off_remedy() == "Run './run.sh setup' and dictate again"


def test_the_package_road_remedy_names_tersio_setup(tmp_path, monkeypatch) -> None:
    _package_road(tmp_path, monkeypatch)
    _no_key(monkeypatch)
    assert _cleanup_off_remedy() == "Run 'tersio setup' and dictate again"


def test_the_package_road_names_tersio_setup_in_the_other_setup_messages(tmp_path, monkeypatch) -> None:
    _package_road(tmp_path, monkeypatch)
    _no_key(monkeypatch)
    with pytest.raises(cleanup.CredentialError) as raised:
        cleanup.resolve_credential("anthropic")
    assert "'tersio setup'" in str(raised.value)
    assert "run.sh" not in str(raised.value)
    assert "tersio setup" in cleanup.remedy_own_server_password()
    assert "run.sh" not in cleanup.remedy_own_server_password()
    assert "tersio setup" in setup_cli.retired_set_key()
    assert "run.sh" not in setup_cli.retired_set_key()


# --- the cannot-draw messages, per road -------------------------------------


@pytest.mark.real_window_builder
def test_the_script_road_cannot_draw_messages_name_install_sh(tmp_path, monkeypatch) -> None:
    _script_road(tmp_path, monkeypatch)
    _cannot_draw(monkeypatch)
    messages = _all_cannot_draw()
    assert len(messages) == 3
    for message in messages:
        assert "./install.sh" in message
        assert "tersio install" not in message


@pytest.mark.real_window_builder
def test_the_package_road_cannot_draw_messages_name_tersio_install(tmp_path, monkeypatch) -> None:
    _package_road(tmp_path, monkeypatch)
    _cannot_draw(monkeypatch)
    messages = _all_cannot_draw()
    assert len(messages) == 3
    for message in messages:
        assert "tersio install" in message
        assert "install.sh" not in message


# --- a road that cannot be read ---------------------------------------------


@pytest.mark.real_window_builder
def test_a_road_that_cannot_be_read_names_the_script_roads_commands(monkeypatch) -> None:
    _unreadable_road(monkeypatch)
    _no_key(monkeypatch)
    _cannot_draw(monkeypatch)
    assert _cleanup_off_remedy() == "Run './run.sh setup' and dictate again"
    for message in _all_cannot_draw():
        assert "./install.sh" in message
        assert "tersio install" not in message


def test_a_package_marker_without_the_app_folder_is_the_script_road(tmp_path, monkeypatch) -> None:
    root = tmp_path / "package"
    (root / "tersio").mkdir(parents=True)
    (root / road.MARKER).write_text("")
    here = root / "tersio" / "road.py"
    here.write_text("")
    monkeypatch.setattr(road, "__file__", str(here))
    assert road.setup_command() == "./run.sh setup"
    assert road.install_command() == "./install.sh"


# --- one place decides ------------------------------------------------------


def test_the_road_is_not_read_from_config_json(tmp_path, monkeypatch) -> None:
    """A ``config.json`` saying anything changes nothing: the road is where the code sits."""
    _script_road(tmp_path, monkeypatch)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    (tmp_path / "cfg" / "tersio").mkdir(parents=True)
    (tmp_path / "cfg" / "tersio" / "config.json").write_text('{"road": "package"}')
    assert road.setup_command() == "./run.sh setup"


# --- the package road's own cannot-draw remedy (#503) -----------------------


@pytest.mark.real_window_builder
def test_the_package_road_cannot_draw_messages_do_not_promise_that_install_links_anything(
    tmp_path, monkeypatch
) -> None:
    """``docs/package.md``: the package carries the GTK links; ``tersio install`` only checks."""
    _package_road(tmp_path, monkeypatch)
    _cannot_draw(monkeypatch)
    messages = _all_cannot_draw()
    assert len(messages) == 3
    for message in messages:
        assert "yay -S tersio" in message
        assert "links them" not in message
        assert "apt install" not in message
        assert "pacman" not in message


@pytest.mark.real_window_builder
def test_the_script_road_cannot_draw_messages_keep_the_install_sentence(tmp_path, monkeypatch) -> None:
    _script_road(tmp_path, monkeypatch)
    _cannot_draw(monkeypatch)
    for message in _all_cannot_draw():
        assert "sudo apt install" in message
        assert "yay -S tersio" not in message


# --- the road's spelling of running a Tersio module (#504) ------------------


def test_the_script_road_runs_a_module_from_the_clones_venv(tmp_path, monkeypatch) -> None:
    _script_road(tmp_path, monkeypatch)
    assert road.module_command("tersio.dictate_cli") == ".venv/bin/python -m tersio.dictate_cli"


def test_the_package_road_runs_a_module_from_the_sealed_copy(tmp_path, monkeypatch) -> None:
    _package_road(tmp_path, monkeypatch)
    root = tmp_path / "package"
    assert road.module_command("tersio.dictate_cli") == (
        f"cd {root.resolve()}/app && {root.resolve()}/venv/bin/python -m tersio.dictate_cli"
    )


def test_an_unreadable_road_runs_a_module_the_script_roads_way(monkeypatch) -> None:
    _unreadable_road(monkeypatch)
    assert road.module_command("tersio.dictate_cli") == ".venv/bin/python -m tersio.dictate_cli"


def test_the_microphone_message_names_the_roads_command(tmp_path, monkeypatch) -> None:
    from tersio.microphone_fallback import fallback_words

    _package_road(tmp_path, monkeypatch)
    words = fallback_words("USB Mic (hw:1,0)")
    assert "tersio.dictate_cli --list-devices" in words
    assert ".venv/bin/python" not in words.replace(str((tmp_path / "package").resolve()) + "/venv/bin/python", "")
    assert "cd " in words
    _script_road(tmp_path, monkeypatch)
    assert ".venv/bin/python -m tersio.dictate_cli --list-devices" in fallback_words("USB Mic (hw:1,0)")


def test_the_hyprland_remedies_name_the_roads_command(tmp_path, monkeypatch) -> None:
    from tersio.desktop.hyprland import hotkeys as hk

    _package_road(tmp_path, monkeypatch)
    root = str((tmp_path / "package").resolve())
    for text in (hk.remedy_for(hk.APP_ID), hk.remedy_for("other.id"), hk.cannot_check_remedy()):
        assert f"{root}/venv/bin/python -m tersio.desktop.hyprland" in text
        assert f"cd {root}/app" in text
    assert "--app-id other.id" in hk.remedy_for("other.id")
    _script_road(tmp_path, monkeypatch)
    assert hk.remedy_for(hk.APP_ID) == hk.PRINT_LINES_REMEDY
    assert hk.cannot_check_remedy() == hk.CANNOT_CHECK_REMEDY
    assert "cd " not in hk.remedy_for(hk.APP_ID)


# --- the road is not read from config.json, whatever the key (#505) ---------


@pytest.mark.parametrize("key", ["road", "install_road", "mode", "install", "kind", "package", "layout", "source"])
@pytest.mark.parametrize("value", ["script", "clone", "source", False, "run.sh"])
def test_the_package_layout_names_tersio_setup_whatever_config_json_says(
    tmp_path, monkeypatch, key, value
) -> None:
    import json

    _package_road(tmp_path, monkeypatch)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    (tmp_path / "cfg" / "tersio").mkdir(parents=True)
    (tmp_path / "cfg" / "tersio" / "config.json").write_text(json.dumps({key: value}))
    assert road.setup_command() == "tersio setup"
    assert road.install_command() == "tersio install"


def test_the_road_module_imports_nothing_from_the_config() -> None:
    import ast

    tree = ast.parse(Path(road.__file__).read_text() if Path(road.__file__).is_file() else Path("tersio/road.py").read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert not (node.module or "").startswith("tersio.config"), node.module
            assert not (node.module == "tersio" and any(a.name == "config" for a in node.names))
        elif isinstance(node, ast.Import):
            assert not any(a.name.startswith("tersio.config") for a in node.names)
