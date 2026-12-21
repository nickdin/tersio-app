"""The profile window: what it shows, that there is one, and the wall around it.

GitHub issue #352, ADR-0012.  Everything the window says is decided in
:mod:`tersio.profile_window` as plain data, so it is read here without drawing
anything.  The drawing (``tersio/desktop/profile_window_gtk.py``, with
``history_page_gtk.py`` and ``window_widgets_gtk.py`` beside it) is never
imported: it is read as text, for the few things its text can promise, and the
rest of it is hand-driven.
"""
from __future__ import annotations

import ast
import asyncio
import json
import logging
import sys
from pathlib import Path

import pytest

from test_tray import FakeIcon
from test_tray_in_the_daemon import _run_until_the_icon_is_up
from tersio import profile_window, prompt_cli, tray
from tersio.cleanup import _DIAL_TOP, ENGLISH, SWEDISH, CleanupUnavailable
from tersio.config import Config, Profile, config_path, default_profile
from tersio.profile_window import ProfileWindow, view

ROOT = Path(__file__).resolve().parent.parent
DRAWING = ROOT / "tersio" / "desktop" / "profile_window_gtk.py"
#: Every module that draws a part of the window; what the drawing may not use,
#: none of them may.
WINDOW_MODULES = (
    DRAWING,
    DRAWING.with_name("history_page_gtk.py"),
    DRAWING.with_name("window_widgets_gtk.py"),
)

#: Remedy words nothing else in the suite uses, so finding them in the window
#: means they were carried from the state.
REMEDY = "start your own server, then open this menu again"


def _formell() -> Profile:
    return Profile(
        name="Formell",
        polish=3,
        written_language=3,
        freedom=2,
        structure=1,
        emoji=2,
        addition_swedish="Stava det Tersio.",
        addition_english="Spell it Tersio.\n\nKeep it short.",
    )


def _config(**changed) -> Config:  # noqa: ANN003
    """The revision key off: these tests are about the three cleanup prompts
    and the plain cleanup-off line.  With the key on (the default since #640),
    the fourth prompt and the longer line are
    ``tests/test_revision_prompt_in_the_window.py``'s."""
    cfg = Config(
        profiles=[default_profile(), _formell()],
        active_profile="Formell",
        revision_key=False,
    )
    for name, value in changed.items():
        setattr(cfg, name, value)
    return cfg


def _off() -> tray.CleanupState:
    state = tray.CleanupState()
    asyncio.run(state.record(CleanupUnavailable("no server answered", REMEDY)))
    return state


def _on() -> tray.CleanupState:
    return tray.CleanupState()


def _write(cfg: Config) -> None:
    """Save *cfg* where the window reads it, under this test's own folder."""
    cfg.save(config_path())


@pytest.fixture(autouse=True)
def _own_config_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No test here may read or write the user's real settings."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))


# ---------------------------------------------------------------------------
# What the window shows
# ---------------------------------------------------------------------------


def test_the_list_holds_every_profile_in_order_with_its_marks() -> None:
    shown = view(_config(), _on())

    assert [profile.name for profile in shown.profiles] == ["Standard", "Formell"]
    assert [profile.active for profile in shown.profiles] == [False, True]
    assert [profile.locked for profile in shown.profiles] == [True, False]
    assert [profile.tags for profile in shown.profiles] == [
        ("locked",),
        ("active",),
    ]


def test_standard_can_be_active_and_locked_at_once() -> None:
    shown = view(_config(active_profile="Standard"), _on())

    assert shown.profiles[0].tags == ("active", "locked")
    assert shown.profiles[1].tags == ()


@pytest.mark.parametrize(
    "second",
    [Profile(name="A", polish=3), Profile(name="A", polish=0)],
    ids=["different-dials", "identical"],
)
def test_two_profiles_with_the_active_name_get_one_active_mark(
    second: Profile,
) -> None:
    """On the one a dictation is cleaned with, the first (issue #372)."""
    cfg = Config(
        profiles=[default_profile(), Profile(name="A", polish=0), second],
        active_profile="A",
    )

    shown = view(cfg, _on()).profiles

    assert cfg.get_active_profile() is cfg.profiles[1]
    assert [profile.active for profile in shown] == [False, True, False]
    assert [(profile.name, profile.tags) for profile in shown] == [
        ("Standard", ("locked",)),
        ("A", ("active",)),
        ("A", ()),
    ]


def test_the_window_opens_on_the_active_profile_and_keeps_a_chosen_one() -> None:
    shown = view(_config(), _on())

    assert shown.chosen() == 1
    assert shown.chosen("Standard") == 0
    assert shown.chosen("deleted since") == 1


def test_each_dial_is_a_word_and_never_a_number() -> None:
    standard, formell = view(_config(), _on()).profiles

    assert standard.dials == (
        ("Polish", "Light"),
        ("Written language", "Light"),
        ("Freedom", "Exact words"),
        ("Structure", "None"),
        ("Emoji", "Never"),
    )
    assert formell.dials == (
        ("Polish", "Hard"),
        ("Written language", "Formal"),
        ("Freedom", "Rephrase for flow"),
        ("Structure", "Paragraphs"),
        ("Emoji", "Add where they fit"),
    )


def test_every_level_of_every_dial_has_a_word_of_its_own() -> None:
    assert {dial: len(words) - 1 for dial, _, words in profile_window.DIAL_WORDS} == (
        _DIAL_TOP
    )
    for dial, _, words in profile_window.DIAL_WORDS:
        assert len(set(words)) == len(words), dial
        assert not any(char.isdigit() for word in words for char in word), dial


def test_a_level_outside_its_dial_reads_as_the_level_the_prompt_uses() -> None:
    profile = Profile(name="Hand", polish=9, emoji=-1)

    assert profile_window.dial_word(profile, "polish") == "Hard"
    assert profile_window.dial_word(profile, "emoji") == "Never"


@pytest.mark.parametrize(
    ("written", "used"),
    [(2.0, 2), (0.0, 0), (9.5, 3), (-0.5, 0)],
)
def test_a_level_written_with_a_decimal_point_reads_as_the_level_the_prompt_uses(
    written: float, used: int
) -> None:
    """Issue #373."""
    profile = Profile(name="Hand", polish=written)  # type: ignore[arg-type]
    as_used = Profile(name="Hand", polish=used)

    for language in (SWEDISH, ENGLISH):
        assert profile_window.build_system_prompt(
            profile, language
        ) == profile_window.build_system_prompt(as_used, language)
    assert profile_window.dial_word(profile, "polish") == (
        profile_window.dial_word(as_used, "polish")
    )


def test_a_level_between_two_levels_is_not_a_level() -> None:
    """The Swedish builder has no prompt for it, so no word may name one."""
    profile = Profile(name="Hand", polish=2.5)  # type: ignore[arg-type]

    assert profile_window.dial_word(profile, "polish") == profile_window.NOT_A_LEVEL


def test_a_level_that_is_not_a_number_is_said_and_the_rest_still_shows() -> None:
    profile = Profile(name="Hand", freedom="2", addition_swedish="Mina ord.")  # type: ignore[arg-type]
    cfg = Config(profiles=[profile], active_profile="Hand")

    shown = view(cfg, _on()).profiles[0]

    assert ("Freedom", profile_window.NOT_A_LEVEL) in shown.dials
    assert shown.additions[0].text == "Mina ord."
    assert shown.prompts[0].text.startswith("This prompt cannot be built: ")


def test_both_additions_are_shown_and_only_the_english_one_has_the_note() -> None:
    standard, formell = view(_config(), _on()).profiles

    assert [(a.title, a.text, a.note) for a in formell.additions] == [
        ("Swedish addition", "Stava det Tersio.", None),
        (
            "English addition",
            "Spell it Tersio.\n\nKeep it short.",
            profile_window.TRANSLATION_NOTE,
        ),
    ]
    assert [a.text for a in standard.additions] == [profile_window.NO_ADDITION] * 2


@pytest.mark.parametrize(
    ("provider", "model"),
    [
        ("anthropic", "claude-haiku-4-5"),
        ("anthropic", "some-other-model"),
        ("openrouter", "anthropic/claude-haiku-4.5"),
        ("openrouter", "claude-haiku-4-5"),
    ],
)
def test_the_three_prompts_are_what_the_prompt_command_prints(
    capsys: pytest.CaptureFixture[str], provider: str, model: str
) -> None:
    cfg = _config(cleanup_provider=provider, cleanup_model=model)
    _write(cfg)
    printed = []
    for arguments in (
        ["--language", SWEDISH],
        ["--language", ENGLISH],
        ["--language", SWEDISH, "--translated"],
    ):
        assert prompt_cli.main(["--profile", "Formell", *arguments]) == 0
        printed.append(capsys.readouterr().out)

    prompts = view(cfg, _on()).profiles[1].prompts

    assert [prompt.title for prompt in prompts] == ["Swedish", "English", "Translation"]
    assert [prompt.text for prompt in prompts] == printed


@pytest.mark.parametrize("model", ["claude-haiku-4-5", "some-other-model"])
def test_the_highlight_covers_the_users_words_and_nothing_else(model: str) -> None:
    """Translation carries the English addition (ADR-0011)."""
    prompts = view(_config(cleanup_model=model), _on()).profiles[1].prompts

    marked = [prompt.text[prompt.mine[0] : prompt.mine[1]] for prompt in prompts]

    assert marked == [
        "Stava det Tersio.",
        "Spell it Tersio.\n\nKeep it short.",
        "Spell it Tersio.\n\nKeep it short.",
    ]


def test_a_prompt_with_no_addition_has_no_highlight() -> None:
    standard = view(_config(), _on()).profiles[0]

    assert [prompt.mine for prompt in standard.prompts] == [None, None, None]


def test_the_cleanup_off_line_is_the_trays_own_words() -> None:
    assert view(_config(), _off()).cleanup_off == tray.cleanup_off_label(REMEDY)


def test_there_is_no_cleanup_off_line_while_cleanup_works() -> None:
    assert view(_config(), _on()).cleanup_off is None


# ---------------------------------------------------------------------------
# Opening it: one window, read anew every time
# ---------------------------------------------------------------------------


class _Drawings:
    """Stands in for the drawing class, counting what gets built and shown."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.built = 0
        self.shown: list = []
        monkeypatch.setattr(profile_window, "_import_window", lambda: self._make)

    def _make(self, editor):  # noqa: ANN001, ANN202
        self.editor = editor
        self.built += 1
        return self

    def show(self, content) -> None:  # noqa: ANN001
        self.shown.append(content)


def test_opening_it_twice_builds_one_window_and_shows_it_twice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    drawings = _Drawings(monkeypatch)
    window = profile_window.build(cleanup=_on())
    _write(_config())

    assert drawings.built == 0, "nothing is drawn until it is opened"
    window.open()
    window.open()

    assert drawings.built == 1
    assert len(drawings.shown) == 2


def test_every_opening_reads_the_file_as_it_is_now(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    drawings = _Drawings(monkeypatch)
    _write(_config())
    window = profile_window.build(cleanup=_on())
    window.open()

    changed = _config(active_profile="Standard")
    changed.profiles = [*changed.profiles, Profile(name="Ny")]
    _write(changed)
    window.open()

    assert [(p.name, p.tags) for p in drawings.shown[-1].profiles] == [
        ("Standard", ("active", "locked")),
        ("Formell", ()),
        ("Ny", ()),
    ]


def test_the_model_note_names_the_model_the_running_daemon_cleans_with(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only the profiles are re-read: the engine and the model stay the ones
    read at start-up until a restart, whatever the file says since."""
    drawings = _Drawings(monkeypatch)
    running = _config(cleanup_model="model-at-start-up")
    _write(_config(cleanup_model="model-written-since"))

    profile_window.build(cleanup=_on(), running=running).open()

    for prompt in drawings.shown[0].profiles[0].prompts:
        assert "the configured model is model-at-start-up." in prompt.text
        assert "model-written-since" not in prompt.text


def test_every_opening_reads_the_trays_own_cleanup_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    drawings = _Drawings(monkeypatch)
    state = _on()
    window = profile_window.build(cleanup=state)

    window.open()
    asyncio.run(state.record(CleanupUnavailable("no server answered", REMEDY)))
    window.open()
    asyncio.run(state.record(object()))  # type: ignore[arg-type]  — a cleaner again
    window.open()

    assert [content.cleanup_off for content in drawings.shown] == [
        None,
        tray.cleanup_off_label(REMEDY),
        None,
    ]


def test_an_unreadable_file_is_said_in_the_window_and_left_where_it_is(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    drawings = _Drawings(monkeypatch)
    path = config_path()
    path.parent.mkdir(parents=True)
    path.write_text('{"profiles": [', encoding="utf-8")

    with caplog.at_level(logging.ERROR):
        ProfileWindow(cleanup=_off()).open()

    shown = drawings.shown[0]
    assert shown.profiles == ()
    assert shown.chosen() is None
    assert shown.problem.startswith("The profiles cannot be shown: ")
    assert str(path) in shown.problem
    assert shown.cleanup_off == tray.cleanup_off_label(REMEDY)
    assert path.read_text(encoding="utf-8") == '{"profiles": ['
    assert sorted(p.name for p in path.parent.iterdir()) == ["config.json"]
    assert "cannot show the profiles" in caplog.text


def test_opening_writes_nothing_when_there_is_no_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    drawings = _Drawings(monkeypatch)

    ProfileWindow(cleanup=_on()).open()

    assert not config_path().exists()
    assert not config_path().parent.exists()


def test_a_missing_file_is_said_in_the_window_and_no_profile_is_marked_active(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The running daemon keeps the profiles last read, so the window cannot
    tell which is active and must not name one (issue #366)."""
    drawings = _Drawings(monkeypatch)
    _write(_config())
    running = Config.load(config_path())
    config_path().unlink()
    running.reread_profiles()

    with caplog.at_level(logging.ERROR):
        ProfileWindow(cleanup=_on()).open()

    shown = drawings.shown[0]
    assert running.get_active_profile().name == "Formell"
    assert shown.profiles == ()
    assert shown.problem == (
        f"The profiles cannot be shown: {config_path()} is missing. "
        "Until it is back, a running Tersio keeps the profiles it last read."
    )
    assert "cannot show the profiles" in caplog.text
    assert not config_path().exists()


def test_a_file_that_changes_while_the_window_reads_it_is_not_moved_or_written(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An editor saving in place: the file is whole when first read, and half
    written from then on (issue #371)."""
    drawings = _Drawings(monkeypatch)
    _write(_config())
    path = config_path()
    half_written = '{"profiles": [{"name": "Stan'
    read_text = Path.read_text
    reads: list = []

    def read_then_change(self: Path, *args, **kwargs):  # noqa: ANN002, ANN003, ANN202
        text = read_text(self, *args, **kwargs)
        if self == path and not reads:
            reads.append(self)
            path.write_text(half_written, encoding="utf-8")
        return text

    monkeypatch.setattr(Path, "read_text", read_then_change)

    ProfileWindow(cleanup=_on()).open()
    monkeypatch.setattr(Path, "read_text", read_text)

    assert sorted(p.name for p in path.parent.iterdir()) == ["config.json"]
    assert path.read_text(encoding="utf-8") == half_written
    assert [p.name for p in drawings.shown[0].profiles] == ["Standard", "Formell"]


@pytest.mark.parametrize(
    ("written", "why"),
    [
        # A list for the active name used to be a case here; since #393 the
        # window shows the profiles with Standard active
        # (tests/test_active_profile_not_a_name.py).
        # A list for a profile's name used to be a case here
        # ("a-list-for-a-profile-name"); since #422 the window skips that
        # entry as start-up does and lists the others
        # (test_the_window_opens_on_a_list_or_an_object_for_a_profile_name_with_no_problem
        # below, and tests/test_list_named_profile_every_road.py).
        pytest.param(
            b"[" * 10_000 + b"]" * 10_000,
            "nested too deeply",
            id="nested-too-deep",
        ),
        pytest.param(b"\xff\xfe\x00", "utf-8", id="not-utf-8"),
    ],
)
def test_the_window_opens_on_a_file_it_cannot_use_and_says_why(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    written: bytes,
    why: str,
) -> None:
    drawings = _Drawings(monkeypatch)
    path = config_path()
    path.parent.mkdir(parents=True)
    path.write_bytes(written)

    with caplog.at_level(logging.ERROR):
        ProfileWindow(cleanup=_on()).open()

    shown = drawings.shown[0]
    assert shown.profiles == ()
    assert shown.problem.startswith("The profiles cannot be shown: ")
    assert str(path) in shown.problem
    assert why in shown.problem
    assert "cannot show the profiles" in caplog.text
    assert path.read_bytes() == written
    assert sorted(p.name for p in path.parent.iterdir()) == ["config.json"]


@pytest.mark.parametrize(
    "active", [["Formell"], {"x": 1}], ids=["a-list-for-the-active-name", "an-object"]
)
def test_the_window_opens_on_a_list_or_an_object_for_the_active_name_with_no_problem(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, active: object
) -> None:
    """Issue #393: ``a-list-for-the-active-name`` was a refusal case above."""
    drawings = _Drawings(monkeypatch)
    path = config_path()
    path.parent.mkdir(parents=True)
    written = json.dumps(
        {"profiles": [{"name": "Formell"}], "active_profile": active}
    ).encode()
    path.write_bytes(written)

    with caplog.at_level(logging.ERROR):
        ProfileWindow(cleanup=_on()).open()

    shown = drawings.shown[0]
    assert [(p.name, p.active) for p in shown.profiles] == [
        ("Standard", True),
        ("Formell", False),
    ]
    assert not shown.problem
    assert "cannot show the profiles" not in caplog.text
    assert path.read_bytes() == written


@pytest.mark.parametrize("not_a_name", [[], {}], ids=["a-list", "an-object"])
def test_the_window_opens_on_a_list_or_an_object_for_a_profile_name_with_no_problem(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, not_a_name: object
) -> None:
    """Issue #422: ``a-list-for-a-profile-name`` was a refusal case above.  The
    entry is skipped as start-up skips it, so no profile is left and Standard is
    shown, and the file is not touched."""
    drawings = _Drawings(monkeypatch)
    path = config_path()
    path.parent.mkdir(parents=True)
    written = json.dumps({"profiles": [{"name": not_a_name}]}).encode()
    path.write_bytes(written)

    with caplog.at_level(logging.ERROR):
        ProfileWindow(cleanup=_on()).open()

    shown = drawings.shown[0]
    assert [(p.name, p.active) for p in shown.profiles] == [("Standard", True)]
    assert not shown.problem
    assert "cannot show the profiles" not in caplog.text
    assert path.read_bytes() == written


def test_reading_a_readable_file_leaves_it_byte_for_byte(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _Drawings(monkeypatch)
    path = config_path()
    path.parent.mkdir(parents=True)
    written = json.dumps({"active_profile": "Gone", "unknown": 1})
    path.write_text(written, encoding="utf-8")

    ProfileWindow(cleanup=_on()).open()

    assert path.read_text(encoding="utf-8") == written


# ---------------------------------------------------------------------------
# The tray's entry
# ---------------------------------------------------------------------------


def _tray(**given) -> tray.Tray:  # noqa: ANN003
    return tray.Tray(pause=tray.Pause(), stop=lambda: None, **given)


def test_profiles_sits_under_the_mirror_and_has_a_number_of_its_own() -> None:
    menu = _tray(open_mirror=lambda: None, open_profiles=lambda: None).menu()

    assert [entry.label for entry in menu] == [
        tray.PAUSE_LABEL,
        tray.MIRROR_LABEL,
        "Profiles…",
        tray.QUIT_LABEL,
    ]
    entry = menu[2]
    assert entry.id == tray.PROFILES_ITEM
    assert entry.enabled
    numbers = [
        getattr(tray, name) for name in dir(tray) if name.endswith("_ITEM")
    ]
    assert numbers.count(tray.PROFILES_ITEM) == 1
    assert tray.PROFILES_ITEM != 0


def test_a_tray_with_no_window_to_open_has_no_profiles_entry() -> None:
    menu = _tray(open_mirror=lambda: None).menu()

    assert [entry.label for entry in menu] == [
        tray.PAUSE_LABEL,
        tray.MIRROR_LABEL,
        tray.QUIT_LABEL,
    ]


def test_choosing_the_entry_opens_the_window_off_the_event_loop() -> None:
    on_the_loop: list[bool] = []

    def opener() -> None:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            on_the_loop.append(False)
        else:
            on_the_loop.append(True)

    made = _tray(open_profiles=opener)
    asyncio.run(made.clicked(tray.PROFILES_ITEM))

    assert on_the_loop == [False]


def test_a_window_that_cannot_be_opened_is_said_in_the_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def opener() -> None:
        raise profile_window.ProfileWindowError("no display here")

    with caplog.at_level(logging.ERROR):
        asyncio.run(_tray(open_profiles=opener).clicked(tray.PROFILES_ITEM))

    assert (
        "the profile window could not be opened: ProfileWindowError: no display here"
        in caplog.text
    )


def test_the_builder_hands_the_opener_on_to_the_menu() -> None:
    async def go() -> tray.Tray:
        return await tray.build(
            None,
            pause=tray.Pause(),
            stop=lambda: None,
            open_profiles=lambda: None,
            icon=FakeIcon(),
        )

    made = asyncio.run(go())

    assert tray.PROFILES_ITEM in [entry.id for entry in made.menu()]


def test_the_running_daemon_offers_the_window_with_the_trays_own_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    windows: list = []

    async def choose_profiles(started) -> None:  # noqa: ANN001
        made = started.trays[0]
        assert tray.PROFILES_ITEM in [entry.id for entry in made.menu()]
        await made.clicked(tray.PROFILES_ITEM)
        windows.extend(started.windows)
        assert windows[0][1]["cleanup"] is made._cleanup  # noqa: SLF001

    _run_until_the_icon_is_up(monkeypatch, choose_profiles)

    assert len(windows) == 1
    assert windows[0][0].opened == 1


def test_the_running_daemon_hands_the_window_the_config_it_runs_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The model note names the model dictations use, which is the one the
    running daemon read at start-up, not the file's at opening (#371)."""
    from tersio.config import Config

    windows: list = []

    async def choose_profiles(started) -> None:  # noqa: ANN001
        await started.trays[0].clicked(tray.PROFILES_ITEM)
        windows.extend(started.windows)

    _run_until_the_icon_is_up(monkeypatch, choose_profiles)

    assert isinstance(windows[0][1].get("running"), Config)


# ---------------------------------------------------------------------------
# The drawing, as far as its text can say
# ---------------------------------------------------------------------------


def _names_used(path: Path) -> "set[str]":
    """Every name and attribute the module's code uses, comments left out."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {
        node.id if isinstance(node, ast.Name) else node.attr
        for node in ast.walk(tree)
        if isinstance(node, (ast.Name, ast.Attribute))
    }


def test_the_window_is_drawn_on_the_one_gtk_thread_and_starts_none() -> None:
    """Only the names the drawing uses; the proof it is drawn on the one GTK thread is
    ``tests/test_profile_window_drawing_stubbed.py``, which runs the drawing."""
    assert "gtk_thread" in _names_used(DRAWING)
    for module in WINDOW_MODULES:
        used = _names_used(module)
        assert not used & {"Thread", "_GtkThread", "MainLoop", "Application", "threading"}, module.name


def test_the_window_is_ordinary_and_asks_for_no_keyboard() -> None:
    for module in WINDOW_MODULES:
        used = _names_used(module)
        assert not used & {"Gtk4LayerShell", "KeyboardMode", "set_keyboard_mode", "EXCLUSIVE"}, module.name


def test_closing_hides_the_window_and_every_show_presents_it() -> None:
    used = _names_used(DRAWING)

    assert {"set_hide_on_close", "present"} <= used


def test_nothing_in_the_suite_has_imported_the_drawing() -> None:
    for module in WINDOW_MODULES:
        assert f"tersio.desktop.{module.stem}" not in sys.modules


def _imported(node: ast.AST) -> "list[str]":
    """The module names an import statement names; none for any other node."""
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if isinstance(node, ast.ImportFrom):
        return [node.module or ""]
    return []


def test_every_window_module_loads_the_layer_shell_before_the_toolkit() -> None:
    """The layer-shell library has to be in the process before GTK, whichever
    of the three modules is imported first (#595).  Red if any of them imports
    ``gi`` above ``tersio.desktop.layershell``, or imports the layer shell only
    inside a function."""
    for module in WINDOW_MODULES:
        tree = ast.parse(module.read_text(encoding="utf-8"))
        layer_shell = [
            node.lineno
            for node in tree.body
            if "tersio.desktop.layershell" in _imported(node)
        ]
        toolkit = [
            node.lineno
            for node in ast.walk(tree)
            if any(name.split(".")[0] == "gi" for name in _imported(node))
        ]

        assert layer_shell, f"{module.name} does not import the layer shell"
        assert toolkit, f"{module.name} does not import gi"
        assert min(layer_shell) < min(toolkit), module.name


# ---------------------------------------------------------------------------
# The guard that keeps the window out of the suite
# ---------------------------------------------------------------------------

#: The shapes ``tests/test_box.py`` reads as a test taking the daemon past
#: start-up, and the same two shapes for this window's builder.
_REPLACES_THE_OVERLAY = ('daemon.overlay', 'daemon, "overlay"')
_REPLACES_THE_WINDOW = ('daemon.profile_window', 'daemon, "profile_window"')

#: This file and the box's name both shapes as constants.
_HOLD_A_GUARD = ("test_profile_window.py", "test_box.py")


def _starting_the_daemon_with_the_window_in(folder: Path) -> "list[str]":
    missing = []
    for path in sorted(folder.glob("test_*.py")):
        if path.name in _HOLD_A_GUARD:
            continue
        source = path.read_text(encoding="utf-8")
        if not any(shape in source for shape in _REPLACES_THE_OVERLAY):
            continue
        if not any(shape in source for shape in _REPLACES_THE_WINDOW):
            missing.append(path.name)
    return missing


def test_every_test_that_starts_the_daemon_replaces_the_window_too() -> None:
    """The same wall as the box's: a run that builds the real window builder
    could open a window on a machine that can draw one."""
    assert _starting_the_daemon_with_the_window_in(Path(__file__).parent) == []


def test_the_guard_flags_a_file_that_replaces_only_the_sign_and_the_box(
    tmp_path: Path,
) -> None:
    (tmp_path / "test_sign_and_box.py").write_text(
        'monkeypatch.setattr(daemon, "overlay", x)\n'
        'monkeypatch.setattr(daemon, "box", y)\n'
    )
    (tmp_path / "test_all_three.py").write_text(
        'monkeypatch.setattr(daemon.overlay, "wrap", x)\n'
        'monkeypatch.setattr(daemon.profile_window, "build", y)\n'
    )

    assert _starting_the_daemon_with_the_window_in(tmp_path) == ["test_sign_and_box.py"]
