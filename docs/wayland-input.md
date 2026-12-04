# Getting a hotkey and delivering text, on KDE Wayland

The two things a dictation tool must do that an ordinary program is not allowed
to do: **claim a key combination system-wide**, and **put text into a window it
does not own.** On Windows both are a Win32 call away, which is why Dikta does
them in a few lines. Wayland refuses both by default, on purpose — a program
that can read every keystroke and type into any window is a keylogger with a
nicer description.

Everything below was measured on 2026-08-19. Nothing here is inherited from a
document or a memory; re-measure before trusting it, because the desktop is
what changes underneath it.

**The machine it was measured on:** Debian GNU/Linux 13 (trixie), KDE Plasma
6.3.6, Wayland session, Python 3.13.5, `dbus-fast` 5.0.22, `wl-clipboard`
2.2.1-2.

## The answer

**Both work, and neither needs root or any permanent permission.** They go
through *desktop portals* — a system where a program asks the desktop for
something, the desktop asks the user, and the desktop does it on the program's
behalf. The program never touches the keyboard hardware.

## Delivering text into the focused window

**Route: put the text on the clipboard, then send Ctrl+V through the
RemoteDesktop portal.** Proven end to end — the text appeared in the window
that had focus, Swedish characters and all.

The clipboard half needs no permission at all: `wl-copy` writes, `wl-paste`
reads back. The Ctrl+V half asks the portal for a keyboard, which raises a
consent dialog once, and then sends two keys.

**Sending Ctrl+V rather than typing the text out is the design, not a
shortcut.** The portal sends *keys*, not text, so typing a sentence would mean
turning every character into a key — and the Swedish å, ä and ö depend on the
keyboard layout to come out right. Ctrl and V exist in every layout. The text
itself travels through the clipboard, which is layout-blind. Dikta does the
same thing on Windows for the same reason.

### `wl-paste --no-newline` does not strip a newline the text already had

Measured twice, on 2026-08-19, because two separate reviews have now claimed the
opposite — that reading the clipboard back with `--no-newline` compares stripped
output against unstripped text, so any dictation ending in a newline could never
pass the read-back check and would never be delivered.

It does not happen. `--no-newline` suppresses the newline `wl-paste` would
otherwise **add** to its own output; it does not touch the data:

| written | read with `--no-newline` |
|---|---|
| `hej` | `hej` (3 bytes) |
| `hej\n` | `hej\n` (4 bytes) |

Driven through `Delivery._clipboard_set` itself as well as through the shell,
with `hej\n`, `hej\n\n`, a Swedish sentence ending in a newline, and `åäö\n` —
all four passed the read-back on the first attempt.

Written down here rather than left in a review note because the claim is
plausible from reading the flag's name, and each round of it costs a
verification pass. **The comparison in `tersio/desktop/kde/deliver.py` is sound.**

### What does not work

**`wtype` cannot be used.** It types through the Wayland virtual-keyboard
protocol, and KWin does not implement that protocol:

```
$ wtype ""
Compositor does not support the virtual keyboard protocol
```

This is settled, not a configuration problem.

**`ydotool` works but was rejected.** It creates a virtual keyboard inside the
kernel, which is compositor-blind and therefore reliable — but reaching
`/dev/uinput` means joining the `input` group, and membership lets *every*
program running as this user read every keystroke on the machine and fake
keypresses. The portal buys the same capability for one consent dialog. It is
installed here (1.0.4) and unused; nothing in Tersio should reach for it
without a reason this document does not know about.

*Omarchy, 2026-09-17 (issue #100):* the refusal carries over. Omarchy does not
install `ydotool`, and no road Tersio takes there needs the `input` group.
Earlier research said Omarchy puts the login user in that group anyway; on the
laptop `id -nG` showed it does not (measured 2026-09-17). `docs/internals/desktop-and-input.md`
has what that means for `docs/adr/0002-…`.

### One unexplained failure, worth remembering

The first two attempts at the consent step (`Start`) **never answered** — one
waited 180 seconds, one 45, and no dialog was acted on. The third attempt was
approved immediately and worked, and every attempt after that inherited the
granted permission. All three logged the same line and nothing else:

```
xdg-desktop-portal-kde[1849]: xdp-kde-remotedesktop: MegaAuth:
    Failed to lookup permissions: "No entry for remote-desktop"
```

The likely explanation is simply that the dialog appeared and was not acted on
in time — Nicklas was not watching for it on the first two. **That is a guess,
not a measurement**, and the thing that would settle it is revoking the
permission and watching the screen deliberately. It matters because a real tool
must not hang forever on a dialog nobody answered: whatever Tersio does here
needs its own timeout and a visible failure.

## Claiming a hotkey system-wide

**Route: the GlobalShortcuts portal.** Proven — Ctrl+Space was bound and
delivered seven presses out of seven from other windows.

Three things it did better than expected:

1. **No dialog at all.** The binding was accepted silently and reported back as
   `Ctrl+Mellanslag`.
2. **Press *and* release both arrive**, as separate signals. This is the one
   that matters: Dikta's whole gesture is decided at release — tap the key for
   toggle mode, hold it for hold mode, split at 300 ms — and that gesture is
   therefore reproducible here rather than something to give up. (VoxType's
   documentation says KDE gives no key-release events. True of the mechanism it
   uses, not of this one.)
3. **The key is swallowed.** Ctrl+Space in a text editor typed no space. The
   focused application never sees it, which is what Dikta arranges deliberately
   on Windows.

### The portal reports a success it did not deliver

**Measured 2026-08-19, and it is the one thing here that can waste a whole day.**
When a shortcut asks for a key combination that some *other* shortcut already
holds, the desktop does not refuse. It registers the shortcut, attaches no key
to it, and reports the key you asked for as though it had been granted. Nothing
in the reply says anything went wrong. The program starts, announces it is
ready, and then does nothing for the rest of the day.

Both portal calls lie, so neither can be used to check the other:

| What was asked | `BindShortcuts` replied | `ListShortcuts` replied | What KDE actually stored |
|---|---|---|---|
| a free key | `Ctrl+Mellanslag` | `Ctrl+Mellanslag` | `Ctrl+Space,Ctrl+Space` — live |
| a key another shortcut holds | `Ctrl+Mellanslag` | `Ctrl+Mellanslag` | `,Ctrl+Space` — **dead** |
| the same, registered a second time | *(empty)* | — | `,,` — **dead** |

**The only place the truth appears is `~/.config/kglobalshortcutsrc`**, in the
first of the three comma-separated fields: `id=active,default,friendly name`.
An empty first field means no key is attached. `tersio/desktop/kde/hotkeys.py` reads that
file for exactly this reason and says so loudly when the field is empty — it is
read, never written, which the trap in `CLAUDE.md` is about. KDE writes the file
a moment *after* the call returns, so reading it immediately finds nothing; wait
for the entry to appear.

**Read every section, not the first match.** The same shortcut id can appear
under more than one component — see the next section — and sections are written
in alphabetical order, so the first match is whichever component sorts earliest
rather than whichever one is live. Taking it can report a dead hotkey as live,
which inverts the check. Treat *any* entry with an empty key as the answer: a
warning that is occasionally unnecessary beats a silence that is occasionally
wrong.

What the check is worth, stated honestly: an empty field means the hotkey is
certainly dead. A filled one means it is probably live, but could be the
previous run's record if KDE has not rewritten the file yet. So the check can
only add a warning, never remove a real problem, and the last word belongs to
pressing the key.

**How it is provoked, and therefore how it is avoided: renaming a shortcut id.**
The old name keeps the key, the new name asks for it, and the desktop hands back
a success. KDE keeps only the ids from the *most recent* registration for a
component, so the stale name disappears from the file at the same moment — which
is why the wreckage is hard to read afterwards. Pick a shortcut id once and do
not rename it.

### `BindShortcuts` opens System Settings — so call it once, not every start

**Measured 2026-08-19: `BindShortcuts` at 14:49:56, System Settings launched at
14:49:57.** Every single time. KDE opens its Shortcuts page to show the user
what a program just claimed, which is reasonable the first time and unbearable
on every start — a background tool that throws a settings window in your face
whenever it starts is not one you leave running.

**The way out is that the call is not needed after the first time.** Three
things were measured, in this order, and all three have to hold for skipping to
be safe:

1. `ListShortcuts` on a **brand-new session** returns shortcuts bound by earlier
   runs — `['tersio-dictate']`, with no `BindShortcuts` in that session.
2. It does **not** open System Settings.
3. The shortcut still **delivers its presses** to that new session. Verified by
   synthesising Ctrl+Space through the RemoteDesktop portal and watching
   `Activated` and `Deactivated` arrive on a session that had only called
   `CreateSession` and `ListShortcuts`.

So the startup sequence is: create the session, list, and bind only if something
is missing. `tersio/desktop/kde/hotkeys.py` does exactly that. The trigger names that
`ListShortcuts` reports are ignored — they are the same optimistic fiction
`BindShortcuts` tells, above; only the ids are used.

**What "bind if something is missing" must not mean is "bind the missing one",** which is the next section.

### `BindShortcuts` replaces the whole set — binding one shortcut deletes the others

**Measured 2026-08-20, and it costs a working hotkey rather than a cosmetic wrinkle.** A `BindShortcuts` call does not *add* the shortcuts it names to what this component already holds. It **replaces** the set with exactly those shortcuts, and every id left out is deleted — from the portal's own `ListShortcuts` and from `kglobalshortcutsrc` alike. Nothing is returned, logged, or signalled to say so.

The measurement, with `tersio-dictate` present and holding Ctrl+Space:

| Bound in this call | Portal listed afterwards | The file held afterwards |
|---|---|---|
| `[tersio-dictate-raw]` | `['tersio-dictate-raw']` | raw only — **`tersio-dictate` gone** |
| `[tersio-dictate, tersio-dictate-raw]` | both | both |
| `[tersio-scratch]` | scratch only | **neither Tersio shortcut left** |

How it showed up: Tersio bound only the id that was missing, which is the obvious reading of the section above. On the run that first registered the raw hotkey, that call deleted the cleaned one; the next start then found the cleaned one missing, registered it, and deleted the raw one. Each start looked entirely healthy in its own log — one hotkey reported live, the other reported absent — and the two took turns wiping each other out. **This is the third thing this portal reports success for while doing something else**, alongside granting a key it never attached and reporting that key back as though it had been.

So the rule is: **if any shortcut is missing, bind every shortcut, always in one call.** That keeps Phase 1's reason for the check intact — the settings window still opens only when something genuinely needs registering — while making the call itself safe.

Two smaller facts from the same measurements:

- **A shortcut's friendly name is fixed at first registration.** Re-binding the same id with a different `description` changes nothing; the portal has no `UnbindShortcuts` at all. The only way to rename one is to delete it — by binding a set that leaves it out — and then bind it again, which is what put "Dictate with Tersio" back after a probe had written its own name there.
- **KDE escapes a comma in the description** when it writes the file (`Dictate with Tersio\, no cleanup`). Harmless here, because `stored_bindings` reads only the first comma-separated field, which is the key.

### Choosing a key: a free combination is not enough, and the file cannot tell you

**Two separate traps, both met on 2026-08-20, both silent.**

**A combination that contains another shortcut misfires on release.** Tersio's raw hotkey was `Ctrl+Alt+Space`, picked because `kglobalshortcutsrc` had no such line. It was the worst available choice: drop Ctrl and it is `Alt+Space`, which opens KRunner; drop Alt and it is `Ctrl+Space`, Tersio's *other* hotkey. Nicklas found it in ordinary use — releasing the keys in a particular order raised KRunner, which took the focus, so the focus guard correctly refused to paste and the dictation went to the clipboard instead of the field. So a candidate key has to be checked together with every combination *inside* it, not on its own.

**And that file is not an inventory of what the desktop has taken.** KRunner holds `Alt+Space` without appearing in `kglobalshortcutsrc` anywhere, nor in `krunnerrc`, `kwinrc` or `plasmashellrc` — it registers its own default at runtime. The file is the honest record of what the desktop stored *for a given id*, which is what `stored_bindings` uses it for; it cannot answer "is this key free". Only pressing it can.

### The Windows key is spelled `LOGO`, and every other spelling fails silently

Six probe shortcuts bound in one `BindShortcuts` call, 2026-08-20:

| Asked for | KDE stored |
|---|---|
| `LOGO+F8` | `Meta+F8` — **live** |
| `CTRL+F8` | `Ctrl+F8` — live (the control) |
| `META+F8` | `none` |
| `SUPER+F8` | `none` |
| `Meta+F8` | `none` |
| `WIN+F8` | `none` |

`LOGO` is the XDG shortcuts spec's own name for that key — not Qt's `Meta`, not X11's `Super`, not the vernacular `Win`. Every rejected spelling was **accepted by the portal without complaint** and then attached to nothing, which is the fourth time this portal has reported success for something it did not do.

**It also spells "no key" a second way.** Phase 1 measured the empty field (`,Ctrl+Space`); this is the literal string `none`. That matters because `none` is a perfectly truthy string, so the check written to catch a silently dead hotkey read it as live and printed `hotkey live: tersio-dictate-raw is none`. `stored_bindings` now normalises both spellings to the empty string.

### The app id comes from the systemd unit, so a program can claim its own

**Measured 2026-08-24, and it is what makes the shortcut identity fixable at all.**
Everything above files Tersio's shortcuts under the launching program's name.
That name is not read from the process tree, from the executable, or from a
window: `xdg-desktop-portal` asks systemd which **user unit** the calling process
is in, and pulls an app id out of that unit's name.

Both halves were read straight out of the installed binary,
`/usr/libexec/xdg-desktop-portal` (Debian `xdg-desktop-portal` 1.20.3+ds-1) —
`sd_pid_get_user_unit` next to a function named
`_xdp_app_info_host_parse_app_id_from_unit_name`, and these two expressions:

```
^app-(?:[[:alnum:]]+\-)?(.+?)(?:\-[[:alnum:]]*)(?:\.scope|\.slice)$
^app-(?:[[:alnum:]]+\-)?(.+?)(?:@[[:alnum:]]*|\-autostart)?\.service$
```

| systemd unit | app id it yields |
|---|---|
| `app-org.kde.konsole@aecc….service` | `org.kde.konsole` |
| `app-t3code-1234.scope` | `t3code` |
| `app-io.github.nickdin.Tersio-2997423.scope` | `io.github.nickdin.Tersio` |
| `app-io.github.nickdin.Tersio@autostart.service` | `io.github.nickdin.Tersio` |
| `session-2.scope` | *(none)* |

**The agreement that proves it.** A shell in this session runs in
`app-org.kde.konsole@aecc7e436f0a43b79dc32e96ae23770f.service`; the first
expression turns that into `org.kde.konsole`; and `[org.kde.konsole]` is exactly
the section `~/.config/kglobalshortcutsrc` files Tersio's three shortcuts under (`tersio-dictate`, `tersio-dictate-raw` and `tersio-mark-wrong`; a fourth, `tersio-translate`, was added on 2026-11-01, #299).
It also explains the 2026-08-23 failure that no launcher trick escaped: a child
process stays in its parent's unit, so a Konsole spawned from another program is
still that program as far as the portal is concerned.

**So a program leaves the launcher's identity by leaving the launcher's unit**,
which one command does:

```
systemd-run --user --scope --quiet --collect --unit=app-<appid>-<pid> -- <command>
```

Measured the same day, systemd 257: the scope is created under `app.slice` as a
**sibling** of the caller's unit rather than nested inside it, and the
environment, the working directory and the standard streams are all inherited —
so anything in the caller's environment survives the move. `tersio/identity.py`
does this before anything else runs. (The measurement was made in August 2026
with a secret handed down by `pass-cli run`; issue #95 moved the cleanup key to
the desktop secret store, so nothing hands a secret this way now. The
inheritance is what was measured and it still holds.)

**Two things to get right in the app id.** It must contain no `-`: the optional
`(?:[[:alnum:]]+\-)?` at the front of each expression is a *launcher* segment, so
`app-my-app-123.scope` reads as the app id `app`. And it must be the same string
for every way the program is ever started — an autostart `.desktop` file is
turned by systemd's XDG autostart generator into `app-<name>@autostart.service`,
which the second expression reads back as `<name>`, so the desktop entry's name
and the scope's app id have to match or the program has two identities and the
second one collides with the first.

**None of this is measured against a running Tersio yet.** The expressions, the
unit names and the scope's behaviour are measured; what a start under the new
identity actually writes into `kglobalshortcutsrc` is a hand-drive, because no
agent session can start Tersio without filing everything under its own name.

### The program can press its own hotkey, which makes it testable alone

Falling out of the measurement above: a keystroke synthesised through the
RemoteDesktop portal **does** trigger a global shortcut. Tersio can therefore
press its own hotkey and check that the gesture arrives, with nobody at the
keyboard. A single quick tap is the safe form — it starts a dictation and
delivers nothing, so it proves the hotkey is live without pasting text into
whatever window happens to have focus.

While the synthesised key was held for 600 ms, **`Activated` arrived twice** for
the one press. So KDE does autorepeat a portal shortcut, and the flank guard in
`Gesture.pressed` that treats a repeat as nothing is load-bearing rather than
precautionary — without it a held key would start and stop a dictation over and
over. Written as a guess on 2026-08-19 and measured the same day.

### Taking the keyboard raises a notification, once per start

KDE announces it: *"Started Remote Desktop — An application gained control over
your input and displays"*, from `[Event/remotedesktopstarted]` in
`/usr/share/knotifications6/xdg-desktop-portal-kde.notifyrc`, `Action=Popup`,
`Urgency=High`.

It fires when the RemoteDesktop session starts — **once per program start, not
once per dictation.** It is not a fault and Tersio does not try to suppress it:
that notification is the desktop telling the user something can now type on
their machine, which is exactly the safeguard that made the portal preferable to
`ydotool`. Turning it off is a deliberate choice for the user to make in System
Settings → Notifications → *Integrating applications into the KDE Plasma
desktop*, and what it costs is the one visible sign that input control is
active.

The portal identifies the calling process, and Tersio is not sandboxed, so the
app id it is filed under is the launcher's: `org.kde.konsole` when started from
Konsole. That is the component name to look for in System Settings → Shortcuts,
and it means starting Tersio a different way later — an autostart entry, a
`.desktop` file — files the shortcut under a different component and meets the
collision above. Measured 2026-08-19. **How that app id is worked out, and how a
program claims its own instead, is § The app id comes from the systemd unit** —
which is what Tersio now does, so the component to look for is
`io.github.nickdin.Tersio`.

### What does not work

**KDE's own custom-shortcut mechanism was tried first and abandoned.** A
shortcut written into `~/.config/kglobalshortcutsrc` cannot be made to take
effect without ending the session: global shortcuts here are served by KWin
itself (`org.kde.kglobalaccel` is owned by `kwin_wayland`), `kglobalacceld` is
not running, and its systemd unit refuses to start. The portal needs no config
file and no restart, which makes it better on its own merits and not merely a
workaround.

## Reading which window has focus

**The hazard.** Text is delivered by clipboard plus Ctrl+V, and Ctrl+V goes to whatever window has focus *at that moment*. Between the hotkey and the finished text there is a transcription and, in cleaned mode, a network call — several seconds in which the user can move to another window and have their dictation pasted into someone else's document. Dikta guards this on Windows with a foreground-window handle; nothing on Wayland offers one, by design.

**KWin knows and will not say.** Its one D-Bus method for it, `org.kde.KWin.queryWindowInfo`, asks the *user* to click a window — a crosshair cursor, not an answer. `org.kde.KWin.getWindowInfo` takes a window uuid, which is the thing there is no way to obtain. `/WindowsRunner` matches windows by name for KRunner and never reports focus.

**KWin will, however, run a script of ours inside itself, and inside a script `workspace.activeWindow` is simply there.** `org.kde.kwin.Scripting.loadScript(path, name)` then `start()` runs it; the script calls `callDBus(...)` straight back into the process that loaded it, and `unloadScript(name)` removes it. That is what `tersio/desktop/kde/kwin_focus.js` and `tersio/desktop/kde/focus.py` are: the question asked from the only place that can answer it.

**Measured 2026-08-19: 8–9 ms for a complete reading**, three in a row, load and unload included. Cheap enough to do twice per dictation, which is why Tersio asks on demand rather than leaving a script loaded watching `workspace.windowActivated`. A watcher works too — measured, both the initial state and every switch arrive — but a script left in KWin outlives the process that loaded it and spends the rest of the session calling a D-Bus name nobody answers. Leftover desktop state is what cost Phase 1 a silently dead hotkey; the unload is not optional.

The script reports the window's `internalId` (a uuid), `resourceClass` and `caption`. **Only the uuid is compared.** A caption changes every time the user types in the window, so a guard that compared titles would refuse to paste into the very window the dictation was spoken into. The other two are for the log, so a human reading `empirics.jsonl` can tell where a dictation went without decoding a uuid.

**During a window switch there is a moment with no window focused at all** — `workspace.activeWindow` is null and the report comes back empty. That is a real state, not a failure, and it means *unknown*, never *a different window*.

**Never guard on a missing fact.** Every failure — the guard is off, KWin refused the script, the reply never came, nothing is focused — means paste normally. Pasting into the wrong window can destroy someone's work; an unnecessary clipboard-only delivery costs one keystroke.

## The permission is asked for once, not every time

**Measured 2026-08-19, and it is the answer that makes the whole thing usable
daily.** Ask for the keyboard with `persist_mode` set to *until explicitly
revoked*, and the grant comes back with a **restore token** — a short string,
36 characters here. Save it; pass it back on the next run; the desktop grants
the keyboard again without showing anything.

- **First run:** dialog, approved, token returned and written to a file.
- **Second run:** token replayed, **granted in one second with no dialog.** One
  second is short enough to prove a human was not asked.

This is a program restart, which is the case that matters — it is what happens
every time the tool is started. **Whether the grant also survives a logout or a
reboot is not measured**: *until explicitly revoked* is what the setting claims,
but nothing here has tested it. Rebooting and re-running `spikes/persist_test.py`
would settle it.

### The token is closer to a key than to a setting

Anything holding that string can silently take control of the keyboard — that
is its entire purpose. It belongs wherever the API keys go: a file that is
gitignored, not world-readable, and never printed or logged. **Losing it costs
one dialog; leaking it costs the machine.**
