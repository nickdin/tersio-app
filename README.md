# Tersio

**Tersio is dictation for Linux that cleans what you said to a profile of your own and shows you how often it gets it right.**

Press a key, talk, finish. The text appears in a small box in the corner of the screen, with a button that copies it.

Your voice never leaves the machine. The words do, only when you press the cleaned key or the translate key, and only to the cleanup service you set up. Raw mode never touches the network. Tersio keeps a record of every dictation on your disk, and nowhere else.

Tersio is at 0.x. Its author dictates with it every day on Hyprland; it is published so it can work for you too, with no promise of support. Issues and pull requests are open. Raw dictation hears any language Whisper knows, among those you allow; cleaning is Swedish and English for now, built so a third language is possible, and a translate key takes Swedish in and gives English out.

About that record: it holds each dictation's text and its audio. The audio is deleted by itself ([its limits](docs/record.md#where-it-is)); **the text is kept until you delete it**, and the mirror below makes a page that holds a second copy of some of it ([how to delete both](docs/record.md#deleting-it)). Tersio keeps your dictated words out of its log, except in the three cases that follow. The first: when the cleanup service answers with an error message of its own, Tersio logs the first 300 characters of that message as the service sent it. It leaves the message out only when it finds 12 characters of your dictation in a row in it, or the whole of a shorter dictation; capitals and spacing do not matter. A shorter echo is not caught, nor is one the service reworded or encoded another way. The second: lines that older versions wrote stay in the system log, and in `tersio-install-start.log` where the install script started that version. The third: if you set `ANTHROPIC_LOG=debug` yourself, Anthropic's library logs the requests it sends, your words included.

## Install

Tersio runs from its own source folder. Clone it and run one script:

```bash
git clone https://github.com/nickdin/tersio-app Tersio
cd Tersio
./install.sh
```

`./install.sh` checks that the system packages are there, builds Tersio's Python environment, registers Tersio with your desktop so it starts at login, downloads the speech models, asks which cleanup engine you want, prints the hotkey lines your desktop may need and starts Tersio. It never asks for your administrator password: if a system package is missing it stops and prints the command to install it, and you run the script again. Running it again is safe: it says what it found and changes nothing that is already right. The one exception is a login entry that differs from the one it would write; it refuses to overwrite that unless you run `./install.sh --force`.

The system packages, which the script prints and does not install:

- **Debian:** `python3-venv`, `wl-clipboard`, `libportaudio2`, `python3-gi`, `gir1.2-gtk-4.0`, `gir1.2-gtk4layershell-1.0`, `libgtk4-layer-shell0`.
- **Arch:** `wl-clipboard`, `portaudio`, `python-gobject`, `gtk4-layer-shell`.

Why each one is there, and what else Tersio expects of the machine: [`docs/requirements.md`](docs/requirements.md).

`./install.sh` also copies Tersio's app icon to `~/.local/share/icons/hicolor/scalable/apps/io.github.nickdin.Tersio.svg`, where the desktop looks icons up.

**To update**, pull and run the script again:

```bash
git pull
./install.sh
```

A Tersio that is already running keeps running the old code: choose **Quit** in its tray menu and start Tersio again, or log out and in. Tersio never checks for a new version by itself. The tray menu names the version that is running.

`./install.sh --remove` undoes the login entry, the registration, the app icon (`~/.local/share/icons/hicolor/scalable/apps/io.github.nickdin.Tersio.svg`) and the stored secrets, and leaves your record and your settings where they are. To change the cleanup engine later, run `./run.sh setup`, then restart Tersio if you changed an address or the languages.

## Using it

Tersio claims four keys across the whole desktop:

| Key | What it does |
|---|---|
| **Windows key + D** | Dictate, and clean the text up before it is delivered |
| **Ctrl + Space** | Dictate, and deliver exactly what Whisper heard |
| **Ctrl + Alt + D** | Dictate in Swedish and deliver it as English (the box says *Swedish → English*); English spoken on it is only cleaned |
| **Ctrl + Alt + B** | Say the dictation in the box was wrong; with no box up, the last dictation the record wrote |

Each of the three dictation keys works two ways. **Tap** it and the dictation stays open until you tap the same key again, so your hands are free while you talk. **Hold** it past a third of a second and the dictation ends the moment you let go, like a walkie-talkie. A small sign at the bottom of the screen shows that Tersio is listening and then working, and a short rising tone says the microphone is open, a falling one that the recording ended (`"sounds": false` in [the settings](docs/settings.md) turns them off).

**The finished text goes into the box in the bottom-right corner, and nothing is typed into a window for you.** The box shows the text, the language Tersio heard and how sure it was. The **Copy** button, or `Ctrl+C` with nothing selected, puts the text on the clipboard and closes the box, so the `Ctrl+V` that follows goes into the window you were in; `Ctrl+C` with text selected copies only the selection and leaves the box up. You can change the text in the box first, and the changed text is what is copied. The thumbs-down button, or `Ctrl+Alt+B`, says the dictation was wrong. The dismiss button closes the box and copies nothing. A dictation whose box was replaced by a newer one, or dismissed, counts as unjudged; the record writes the same `unjudged` for both.

**On Hyprland, the keys need one line each in your Hyprland config.** `./install.sh` prints the lines in both of Hyprland's config formats and never writes them; paste the set for yours. With a Lua config (Hyprland 0.55 and newer) they go in `~/.config/hypr/hyprland.lua` or a file it loads, which on Omarchy is `~/.config/hypr/bindings.lua`. With a classic config (Hyprland 0.56 and older, which reads it only when there is no `hyprland.lua`) they go in `~/.config/hypr/hyprland.conf`. Going by Hyprland's source, holding a key works with both formats; the classic lines have not been tried on a running Hyprland. Tersio tells you, in a card and in the tray, when one is still missing. Hyprland also loses the release of a held key with a modifier if the modifier comes up first, so let go of the key that is not a modifier (D or Space, with the default keys) first; tapping always works.

**The tray icon** is a microphone in the panel: it is there so you can tell a running Tersio from one that died at login. A plain microphone means ready, a crossed-out microphone means paused, and a warning triangle means cleaned dictation and the translate key have no key or address to send to (raw dictation still works). Its menu has **Pause** and **Resume**, which stop the keys beginning anything while Tersio stays loaded, **Finish the dictation**, which shows only while a recording runs (paused or not) and ends it the way tapping its own key would (with pasting on, it is pasted like any other dictation) — the way out when a key's release never reached Tersio and the recording would otherwise run on to the ten-minute limit; pressing either of the *other* dictation keys does the same, in the recording's own mode, and starts nothing new — but its text is never pasted, because that key may still be held, and goes to the box (or the clipboard when pasting is on), **How often Tersio gets it right…**, which is the mirror below, **Profiles…**, which opens a window on your profiles (see *Cleaning* below), *History…*, which opens the same window on its History page (see *History* in the glossary: past dictations to copy again or play), one line for each of your profiles with the active one marked, where choosing another makes it the active one from the next dictation, a greyed line naming the running version, and **Quit**, which is the way to stop Tersio. Three more greyed lines show only while they are true: **Cleaned dictation is off, and so is the translate key**, with what to do about it; on Hyprland, a line naming a shortcut that is still missing, or — when Hyprland could not be asked whether your keys are bound — a line saying so and telling you to print the bind lines if a key does nothing (it goes away at the next successful check, which the tray makes each time you open its menu); and a line saying the microphone you chose is not available and the system default microphone is in use — or, when its name is a hardware one (`(hw:…)`), that Tersio never opens such a name and you should pick another from `--list-devices`. Two more show the same way: a line beginning "Tersio could not show a message:" with the first words of a message card the desktop would not show (no notification service, or it refused), which goes away when a later card is shown; and, while pasting into the focused window is on and Tersio could not start the check of which window has focus, a line saying so, for the rest of the run. The same words are in the tooltip.

Where the log is: started by `./install.sh`, `~/.local/state/tersio-install-start.log`; started at login, `journalctl --user -u 'app-io.github.nickdin.Tersio@autostart.service'`; started from the app launcher, `journalctl --user -t tersio -b`; started from a terminal, in the terminal.

More detail on pages of their own:

- What the record holds, field by field, and how to read it back: [`docs/record.md`](docs/record.md).
- The two Whisper models, how a language is routed and how to restrict the languages that may reach you: [`docs/whisper-models.md`](docs/whisper-models.md). Recording clips and running the benches on your own voice: [`docs/benches.md`](docs/benches.md).
- Every setting you can edit by hand in `~/.config/tersio/config.json`: [`docs/settings.md`](docs/settings.md).

## Cleaning

Cleanup turns what Whisper heard into finished text: filler words out, sentences closed. It is the only thing that sends your words off your machine, and it sends the words, never the audio. **Tersio sends them to one of three places, and you choose which when you set it up:**

- **Anthropic**, the default. Your text goes to Anthropic.
- **OpenRouter.** Your text goes to OpenRouter and to whoever hosts the model OpenRouter routes it to.
- **Own server.** Your text goes to the address you set, a server of your own on this machine or another. With a plain `http://` address to another machine, your text, and the server's password if you set one, travel unencrypted; use `https://` there. `./run.sh setup` warns about such an address and still saves it, and for one you write into `config.json` yourself Tersio puts the warning in its log at start-up. `http://` to this same machine (`localhost`, `127.0.0.1`, `[::1]`) stays on it, and gets no warning.

Two other connections leave the machine. One is the download of a speech model that is missing, from huggingface.co: `./install.sh` makes it, and Tersio makes it itself if a model is gone later. The other is a check. With the own server, Tersio asks it `GET <address>/models` at start-up, each time the tray menu opens and before each cleaned dictation, to show whether it answers; the request carries the stored password, if one is set, and never any words. Raw mode sends no words anywhere. `./run.sh setup` asks which engine to use, stores its key, or the own server's optional password, in your desktop's own secret store, once, and asks which languages you speak (`sv en`; an empty answer keeps what is there); Tersio reads the key or password there whenever a cleaned dictation needs it, so one stored while Tersio runs is used by the next dictation with no restart. The own server's address goes into `~/.config/tersio/config.json` and is read at start-up, so changing it needs a restart. The same goes for the languages. They too are read from `config.json` at start-up, never from the secret store. With no key, raw dictation works and the cleaned key delivers nothing and says why. How the secret store is used: [`docs/secret-store.md`](docs/secret-store.md).

**A profile is five dials plus an addition of your own for each language.** The dials (`polish`, `written_language`, `freedom`, `structure`, `emoji`) decide how far the cleanup may go, in Swedish and in English. The addition is text of yours, such as names to spell or a register to keep, added under Tersio's prompt and never replacing it. Both live in `~/.config/tersio/config.json` ([`docs/settings.md`](docs/settings.md)). The tray menu's **Profiles…** opens a window of Tersio's own that shows each profile, its dials as words, both additions and the three prompts as sent. In it you can edit and save the five dials and both additions of every profile but Standard, which is locked, rename or delete any of those, and copy any profile, Standard included, into a new one; editing the file by hand still works, and the tray menu can switch the active profile. It has been tried by hand on Omarchy only. To see exactly what is sent with your words, addition included:

```bash
./run.sh prompt                          # your active profile, Swedish
./run.sh prompt --language en            # the English prompt
./run.sh prompt --profile NAME           # a named profile
```

**Only one model has been measured.** The Swedish prompt was tuned on Anthropic's Haiku (`claude-haiku-4-5`). Every other model is unmeasured, and so is any addition of your own: that is your own experiment. Tersio does not refuse it and does not measure it for you, and the mirror below shows how it goes. The English prompt is narrow on purpose (punctuation, capitals, cutting the repetition speech has) and is unmeasured on every model. Cleanup can also get a fact wrong, as it once turned *halv tre* into *halv tio*. Tersio marks a dictation whose numbers changed.

`./run.sh clean "text"` runs the cleanup on a piece of text without the microphone.

## The mirror and how to help

Tersio keeps a record of every dictation and every judgment you give it, and **How often Tersio gets it right…** in the tray menu turns that record into a page you can read: how often dictations were copied as they were, how often you edited them and how often you marked them wrong, by language, mode, cleanup model and profile.

If a cleaned dictation came back wrong, thumb it down and paste what was heard and what it made of it into an issue; that is how the prompt gets better. The record holds both texts for each dictation ([`docs/record.md`](docs/record.md)).

Pull requests are open. To run the tests, `.venv/bin/python -m pytest`; nothing in the suite needs a microphone, a network, a model, a key or a desktop ([`docs/tests.md`](docs/tests.md)).

This repository is Tersio's public copy. Tersio is developed in a working repository that is private, and each release is copied here. So an issue number in the documents or the code comments, such as #116, names an issue in that private tracker, not one here. The files under `docs/plans/` that some comments cite stayed there too. Issues opened here start their own numbering.

## Desktops

Wayland only. **Hyprland** is supported: it is the desktop Tersio is driven on, on Omarchy. **KDE Plasma** should work: its code was hand-driven once, in August 2026, and nobody drives it now. **GNOME** is not supported: it offers no corner to draw the box in. **The wlroots family** (Sway, river, labwc, niri) is not supported: no portal there claims a hotkey. Why, what has been driven and the list a new desktop is walked through: [`docs/desktops.md`](docs/desktops.md).

## The name

From Latin *tersus* — wiped clean, polished, neat, used classically of writing style. That is what the tool does: speech comes back shaped rather than transcribed. *Tersio* is the same word bent out of its Latin ending, and was chosen over a dozen alternatives partly because nothing else is called it: no package, no project, and above all no other voice tool.

## Licence

MIT. See [`LICENSE`](LICENSE). The Python dependencies and the Whisper models Tersio downloads carry their own licences.
