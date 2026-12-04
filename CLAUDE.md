# CLAUDE.md

What Tersio is: `README.md`. What is open: the GitHub issues (`gh issue list`). How a hotkey and text delivery work on KDE Plasma 6: `docs/wayland-input.md`. What counts as a good cleanup, and what the cleanup bench measures against: `docs/cleanup-bench.md`, the committed definition, never edited while chasing a number (#26). Vocabulary: `GLOSSARY.md`. Decisions: `docs/adr/`. Releasing into the public copy: `docs/releasing.md`. How Tersio looks: `docs/design/`, its design system. **Any change to the sign, the box, the tray icon, the profile window or the mirror page follows it**; the stylesheets and the code changes they need are in `docs/design/handoff.md`, and most of the look is designed but not yet in the code.

This file holds what changes what a session *does*: commands, rules, and the traps a reasonable person would "fix" on sight. **How a part works, and the measurements and issue history behind a rule, live in `docs/internals/`** (one file per topic, named in each section below). **This file describes the code as it is, and the ticket that makes a line untrue updates that line.**

Tersio dictates. Three dictation hotkeys: one cleans the text up, one gives it back exactly as Whisper heard it, and `tersio-translate` hears Swedish and delivers English (ADR-0011). A fourth hotkey dictates nothing: thumbs-down. The finished text appears in a **box** in the bottom-right corner, and **nothing Tersio produces lands in a window on its own**; pasting into the focused window is the setting `paste_into_focused_window`, off by default. `tersio/daemon.py` is the program and `tersio/pipeline.py` decides what happens to a dictation when something goes wrong — read that one first. Every dictation logs a line and keeps its audio under `~/.local/state/tersio/`. More: `docs/internals/overview.md`.

## The desktop layer

**Everything that differs between desktops lives in `tersio/desktop/`, and nothing outside it may name a desktop** (ADR-0003). One surface, `tersio/desktop/__init__.py`: claim the hotkeys, show the sign, the box and the profile window (`sign_surface()`, `box_surface()`, `profile_window_surface()`, each importing its drawing inside the function), say which window has focus, put text into it. `tests/test_desktop_layer.py` fails naming any module above the layer that mentions KWin, KDE, Plasma, KRunner, Hyprland, `hyprctl`, `kglobalshortcutsrc` or a portal interface (read as text), or that imports past the surface (read as a syntax tree): any `tersio.desktop.<submodule>`, as `from tersio.desktop.x import …`, `import tersio.desktop.x`, `from tersio.desktop import x`, the two `from` forms written relative (`from .desktop.x import …`, `from .desktop import x`), or `importlib.import_module("tersio.desktop.x")` / `__import__(…)` with a string constant. `tersio/identity.py` is its one exemption, and `org.kde.StatusNotifierItem`/`StatusNotifierWatcher` (the tray protocol's own names) are allowed above the layer.

**Which desktop runs is decided from the bus, never from config** (`tersio.desktop.detect`). Adding a desktop is a new package beside `kde/` with `LOOKS_FOR`, `offered(bus)` and `build(bus)`, and one line in `_implementations()`. The Traps below are measurements of KDE Plasma 6 (August 2026) and stay true there. **Hyprland** (`tersio/desktop/hyprland/`) needs one line per shortcut pasted into the user's config (Lua `hl.bind` or classic `bindd`; both printed), and **every Hyprland request goes through `tersio/desktop/hyprland/ipc.py`, which bounds it and closes the connection on every road out** (a connection left open freezes the whole desktop); its focus guard compares `stableId`, never `address`. In full: `docs/internals/desktop-and-input.md`.

**Tests that take `daemon.run()` far enough replace `daemon.detect` with `tests/desktops.py`'s `fake_detect`**, and set the collaborators on its `PARTS`.

## The Dikta boundary

Tersio reuses Dikta's Python — the Swedish cleanup and its tuned prompt, the corpus, the profiles, the config schema, the pipeline's delivery decisions.

**The reuse goes one way and only one way. Never change anything in Dikta for Tersio's benefit** — not a seam, not a hook, not a small generalisation. Dikta decided on 2026-08-19 that it stays a Windows program; a change made here-for-there reverses that. If something there is needed here, copy it and own the copy.

**Reuse means copying, and the copy is Tersio's own.** `tersio/cleanup.py`, `tersio/config.py` and the corpus in `tests/` are files, not imports, and each names Dikta and the date at the top. A change here is never carried back.

## Do not translate these

Three things arrive from Dikta as **data, not interface text**, and translating them changes behaviour: the Swedish cleanup prompt, the Swedish evaluation corpus, and any tuned prompt text. Everything else — identifiers, comments, docstrings, commits — is English.

**The English cleanup prompt is a second prompt beside the Swedish one, not a translation of it** (issue #40). Neither is ever rewritten into the other's language, and the Swedish one is not edited at all.

## Traps

Each trap is a rule; the evidence is in the `docs/internals/` file named at its end.

### Input and the desktop

**Never reach for `ydotool`, and never add anyone to the `input` group.** Group membership lets every program running as this user read every keystroke. The portal does the job (`docs/wayland-input.md`). The refusal stands on Omarchy too, and **never cite Omarchy's "open `input` door" as a reason for anything** (it did not hold). → `desktop-and-input.md`.

**Do not write global shortcuts into `~/.config/kglobalshortcutsrc`**; KWin does not re-read it. *Reading* it is allowed: `stored_bindings` in `tersio/desktop/kde/hotkeys.py` is kept and tested though uncalled.

**The GlobalShortcuts portal reports a success it did not deliver.** Ask for a key already held and it registers the shortcut, attaches no key and says it did. **Never rename a shortcut id** (it provokes this; `tersio-translate` is chosen once). **Never call `BindShortcuts` unconditionally** (it opens KDE's Shortcuts window each time) — `ListShortcuts` already sees earlier runs' shortcuts, so bind only when something is missing. **When you bind, bind every shortcut, never only the missing one**: `BindShortcuts` replaces the whole set, and the rest are deleted silently. → `desktop-and-input.md`, `docs/wayland-input.md`.

**Choosing a hotkey: every combination inside it must be free too** (`Ctrl+Alt+Space` contains KRunner's `Alt+Space`), and only pressing the key tells. **The Windows key is spelled `LOGO`**; `META`, `SUPER` and `WIN` are accepted and attached to nothing.

**Tersio's desktop identity is `io.github.nickdin.Tersio`, and there is only ever one.** `tersio/identity.py` starts Tersio in its own systemd scope so the desktop files shortcuts under that name whoever launched it. **Never introduce a second identity**; the autostart entry must keep the name `io.github.nickdin.Tersio.desktop` (`tests/test_autostart.py`). **Never name a scope or unit `app-…` for anything else**: `xdg-desktop-portal` reads an app id from that prefix. Started from a terminal Tersio is two processes; killing the parent leaves the child. Changing the identity means clearing the old component first (`qdbus6 org.kde.kglobalaccel /component/<name> org.kde.kglobalaccel.Component.cleanUp`, Tersio stopped, the section checked to hold only `tersio-*` ids); the first registration under a new identity is Nicklas's. **A dialog, the Shortcuts window and a keypress need a person.** → `desktop-and-input.md`.

**The bus name `org.tersio.FocusGuard` is also the single-instance lock — renaming it silently turns the refusal off** (`tersio/single_instance.py`). An unanswered bus means start, never refuse.

**A portal consent request can hang forever, and so can any wait on the desktop.** Anything that asks needs its own timeout and a visible failure — never an indefinite wait, never a silent one. **At an Omarchy login the tray watcher and the notification service do not exist yet**, so neither may be asked only once: `tersio/busname.py` hears a name gain an owner, and only a *no-owner* refusal waits (`run.sh`'s own card too, #330, #341). **A hotkey check that could not ask raises no card.** → `delivery-and-startup.md`.

### Delivering text

**Never guard on a missing fact.** The focus guard refuses to paste when the window changed — but *unknown* is not *changed*: every way a reading can fail means deliver normally. The guard is off on the default road (the box) and the log's window fields are then null; `_focus_guard_for` and `_what_the_user_sees` read the one setting, and two halves disagreeing is a bug. A stranded dictation is never pasted (`_ClipboardOnlyPresenter`), even with pasting on.

**Text is delivered as Ctrl+V, not as typed characters** — layout-blind.

**`wl-copy` is launched in its own scope, and the scope name must never begin with `app-`** (`tersio/desktop/clipboard.py`). `wl-paste` is deliberately not wrapped.

**A dictation the user already has is not lost**; `_DeliveryNotingPresenter` stamps it, and `report_lost_dictations` leaves stamped ones out. A presenter that raises is deliberately left unstamped. **Where the log goes** is decided from standard error in `tersio/logdestination.py`. → `delivery-and-startup.md`.

### Prompts, routing and the key

**The cleanup selects its prompt from the language in exactly one place**, `build_system_prompt` in `tersio/cleanup.py`; a language with no prompt is refused (`CleanerError` before anything is sent), and *unknown is not Swedish*. Do not put a language branch back in `tersio/pipeline.py`. Three prompts ship (Swedish, English, translation — the third unmeasured); `translation_target` is the one question that says whether a dictation is a translation, and a translation skips the output guards' token-overlap check.

**Do not widen the English prompt.** At Standard it does three things — punctuation, capitals, cutting repetition — and refuses to rewrite. **A dial sentence reaches a prompt only once the bench has measured it, and then only with Nicklas's yes** (ADR-0011); a dial at Standard has no sentence, and `tests/test_english_dials.py` pins the Standard text by SHA-256. The user's own addition goes under the shipped prompt and never replaces it.

**Only a model that can detect a language may go in `whisper_model_detecting`.** The KB Swedish fine-tunes answer `sv` at 1.00 for everything, so every dictation would route to Swedish with nothing saying so. **`allowed_languages` re-hears a dictation in the best allowed language and the box shows that language's own score, never a rescaled one**; substitution is decided before the Swedish branch in `tersio/route.py` (load-bearing order), and a dictation with no language is never substituted. → `prompts-and-routing.md`.

**The number-and-time guard marks and never refuses** (`numbers_changed`: `true` fired, `false` ran, `null` never ran — never fold `null` into `false`), and its table lives only in `tersio/quantities.py`; do not make a second copy.

**The cleanup key lives in the desktop secret store and never in a file in this repo** (ADR-0002). **A read that found a key is remembered for the process; a read that found nothing or failed is not**, and the daemon asks per dictation — holding the start-up answer would bring the morning restart back inside the process. **With no key, a cleaned dictation delivers nothing and says what to do; it never falls back to raw text.** The shape check has one home, `check_credential_shape` in `tersio/cleanup.py`. The running road's setup command (`./run.sh setup`, or `tersio setup` on the package road) is the only thing that stores a secret, `./install.sh --remove` the only thing that deletes one; the tray never offers to run it. → `api-key.md`.

### Recording

**Tersio records at the card's own rate and converts to 16 kHz itself.** Retry the rate on the same device before taking another; **a failed conversion loses the dictation loudly** as `RecorderError`, never hands over audio at the wrong rate; the ten-minute cap counts the card's own samples. **The cap ends the dictation** (`CapSignal`, `Dictation.end_at_cap`). **The start sound fires when the readiness gate passes, never at the press, and the speaker is woken with faint noise, never silence** (`tersio/sounds.py`; `tests/test_sounds_in_the_daemon.py` holds both). **Listening's bars follow `MicrophoneLevel`** (`tersio/microphone_level.py`): one object the daemon hands to the recorder (writer, audio thread) and to `GtkSign` (reader, GTK thread); **it takes no lock, because the audio callback may wait on nothing but `_frames_lock`**, and it is not a second copy anywhere. **The History's Play is `tersio/playback.py`'s one `Playback`, on a stream of its own through the tones' `_import_sounddevice` seam** (never module-level `play()`, never the tones' thread, never a desktop program); a dictation key's press stops it before `Sounds.wake`, the mark key does not. → `recording.md`.

### The sign, the box and the judgments

**The overlay needs five system packages and a venv that can see `gi` and `cairo`** (`python3-gi`, `python3-gi-cairo`, `gir1.2-gtk-4.0`, `gir1.2-gtk4layershell-1.0`, `libgtk4-layer-shell0`); without any one, it silently draws nothing (without `cairo` the sign's picture stays blank). The venv keeps `include-system-site-packages = false`; `./install.sh` makes the `gi` and `cairo` links. **The layer-shell library must be loaded before GTK** (`ctypes.CDLL` above `import gi` in `tersio/desktop/layershell.py`), or the sign quietly becomes an ordinary window.

**Any test that takes `daemon.run()` past the overlay replaces `daemon.overlay.wrap`, `daemon.box.build` and `daemon.profile_window.build`** (`tests/test_box.py` fails any that replaces the sign and not the box, `tests/test_profile_window.py` any that leaves out the window), or it may open a real window.

**The sign, the box and the profile window share one GTK thread** (`_GtkThread` in `tersio/desktop/layershell.py`), stored before anyone waits on it; a second thread breaks all three. Anchor the sign to the bottom edge only; any other edge moves it. **The box takes the keyboard while up (on Hyprland until a click elsewhere takes it) and gives it back before it closes; the sign never holds it**, and there is never an exclusive surface on two windows at once. **What the box asks for is the detected desktop's word** (`Desktop.box_keyboard_on_demand`, #444): `EXCLUSIVE` by default and on KDE, `ON_DEMAND` on Hyprland, where an exclusive surface blocks every click; an on-demand box shown on a still-mapped window is mapped again to take the keyboard. **A copy that failed never closes the box** (dismiss is the deliberate way out).

**The profile window's drawing reads the editor once per redraw, through `ProfileEditor.snapshot()`, never property by property**: a tray opening on another thread replaces the reading between two reads. `request_profile` refuses an index the current reading does not have, and the drawing then rebuilds its list (#382). → `profile-window.md`.

**Every dictation ends in exactly one of five judgments** — `copied`, `edited`, `wrong`, `unjudged`, `never_shown` — written as a **second line** pointing at the dictation's own line, never an edit of it (`tersio/emplog.py`, `tersio/verdict.py`). An empty dictation, a transcription error and a cleaned dictation with no key get none. **A judgment can come late, within sixty minutes of the dictation's own timestamp** (#474): a *further* line with `late: true`, never an edit, decided by `late_move` in `tersio/verdict.py` (the one home of the table and of `LATE_WINDOW`; `Marker.judge` stays once per dictation, `Marker.judge_late`, `Marker.judge_wrong_filing_waiting_note` (the History's *Wrong* on a row whose never-shown note is waiting) and the thumbs-down key take the late road). **There is no thumbs-up**; `edited` is not renamed `correction`; a partial copy is a field on the judgment's line. **The box and the mark hotkey share one `Marker`**. → `box-and-judgments.md`.

### The tray

**The tray icon holds no logic** (`tersio/tray.py` decides, `tersio/tray_sni.py` only carries): a `dbus_fast` `@method` body discards a return value and never awaits an `async` one, so nothing computed there is tested. Never paint from a value captured at start-up, never behind a timer, never on the event loop. **Pause has one home** (`tersio.tray.Pause`, the tray its only writer), a pause wins the picture, and it refuses only beginnings. **The menu names the running road's setup command (`./run.sh setup`, or `tersio setup` on the package road) and never offers to run it.** **Never keep two copies of shared state**: `MicrophoneFallback`, `CardFailure`, `CleanupState`, `RecordingState` each have one object handed to both writer and reader; a `(hw:…)` microphone name is refused, never opened. A recording whose key went silent is finished by either other dictation key or the tray's *Finish the dictation*, which is never a beginning and never pasted behind a held key; **the mark key never finishes a recording**. → `tray.md`.

## Tests

```bash
.venv/bin/python -m pytest
```

**Re-measure the count, never inherit it from this file.** As of 2026-12-03 a green run prints **Baseline: 4464 passed / 0 failed** — measured after the merge of wave 3 of the board run of 2026-12-03 (#512, #513, #517, #518, #526, #536, #520, #523, #532, #534 and the fix #551), in about a hundred and forty seconds.

**Nothing in `tests/` touches a microphone, the network, either Whisper model, a cleanup API or the desktop**; the sound card, both models and both cleanup providers are stubs, and the bus, portals, KWin and the notification service are faked at the bus. Three walls in `conftest.py`, and **never let a test past them**: the secret store is empty (the real one holds Nicklas's passwords), `emplog.log_path` and `audiostore.audio_dir()` point at each test's own `tmp_path` (`~/.local/state/tersio/` holds what Nicklas said out loud; the one opt-out is `@pytest.mark.real_log_path`, three tests that only read), and the sound card is walled off. Individual `path=`/`directory=` arguments stay, though the wall makes them look redundant. **About fourteen tests import `faster_whisper` on purpose** (the startup check runs against Whisper's real language list): do not stub it.

**A presenter and a notifier must answer their whole surface.** Every caller catches whatever they throw, so a class missing a method does not fail — it swallows one `AttributeError` and a sign or message silently never happens; a *fake* missing one reports success while checking nothing. Four guards say so (`tests/test_present.py`, `tests/test_notify.py`). **Adding a method to `Presenter` or `Notifier` means updating every fake and every wrapper**; the guards say which.

**A test proves a behaviour by calling the code.** A test that reads a module as text proves only that a name is there; that reading is for the guards built on it — `tests/test_desktop_layer.py`, `tests/surfaces.py` — and is never the evidence for a box about what the code does (#368, #375).

**A test is evidence for a box only if the break the box forbids turns it red; name that break in the test's docstring.** A stand-in that never reaches the case the box names — an order the daemon never produces, reads that never overlap, a placeholder checksum — passes whatever the code does (#482, #490, #492, #499, #501).

Hardware, a network, a key or a compositor is a hand-drive, not a test. Never edit a test to make it pass. More: `docs/internals/test-guards.md`.

## The API key

Cleaned mode on the two key roads (`anthropic`, `openrouter`) needs a key, which lives in the desktop's own secret store, `org.freedesktop.secrets` (ADR-0002); `ANTHROPIC_API_KEY` in the environment still wins. The `own-server` road needs no key, only `cleanup_address` and an optional password read fresh from the same store. **`pass-cli` and `~/.config/tersio/secrets.env` are gone**; do not bring them back. `tersio/secretstore.py` is the policy, `tersio/secretstore_dbus.py` the protocol. `build_cleaner` raises `CredentialError` with no key and `CleanupSource.current()` catches it; raw mode needs no key and no network. A full `./install.sh` is not for a session (it downloads about 2 GB and starts Tersio); `./install.sh --print` is safe. → `api-key.md`, `docs/secret-store.md`.

## What a session must not do here

The traps above are the full list; in short, never start Tersio where there is no desktop to run it on (no `./run.sh`, `python -m tersio`, `./install.sh` outside the suite's own sandboxes); change anything in Dikta, or edit the Swedish prompt, the corpus or any tuned prompt; use `ydotool` or the `input` group; write global shortcuts into `kglobalshortcutsrc`; call `BindShortcuts` unconditionally or for one shortcut; rename a shortcut id or `org.tersio.FocusGuard`; introduce a second desktop identity or an `app-…` scope; name a desktop outside `tersio/desktop/`; put a language branch back in `pipeline.py`, widen the English prompt, or ship a dial sentence without a measurement and Nicklas's yes; put a non-detecting (KB) model in `whisper_model_detecting`; copy the quantities table; edit `docs/cleanup-bench.md` while chasing a number; guard on a missing fact; fall back to raw text with no key, or cache an absent or failed read; read the key from a file; open a `(hw:…)` microphone name; rename `edited` to `correction` or add a thumbs-up; hold the keyboard from the sign or on two surfaces at once; add a second GTK thread; put logic in a decorated tray method or a second copy of shared tray state; let the mark key finish a recording; let a **test** reach the real log, secret store, bus, sound card or a real window, or write into `~/.local/state/tersio`; edit a test to make it pass.
