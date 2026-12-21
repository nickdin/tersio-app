# Settings you edit by hand

Tersio has no window for changing settings. What `./run.sh setup` asks (the cleanup engine, its address, the key or password, and which languages you speak) it stores itself: the key or password in the secret store, the rest in `config.json`. Everything else that can be changed is a key in `~/.config/tersio/config.json`, edited by hand. Two keys, `profiles` and `active_profile`, are read again as each dictation begins, so **a change to a profile, or to which one is active, applies from the next dictation**; a dictation already under way keeps the profile it began with. Every other key is read when Tersio starts, so **restart Tersio after changing any other** ([ADR-0012](adr/0012-profiles-are-edited-in-a-window-of-tersios-own-over-config-json-and-standard-is-locked.md)). If the file is missing, cannot be read or does not parse as a dictation begins, that dictation uses the profiles last read and the log says the file was not read and why; Tersio does not write to the file then. If `config.json` is a symbolic link (a dotfiles setup), Tersio writes through it: the link stays and the file it points to holds the change. A key you leave out takes its default, so a file written before a key existed keeps its meaning. Some values are checked, and one of the wrong kind is replaced by the default with a warning in the log: the two numbers `cleanup_timeout` and `sample_rate`, the three yes/no keys `paste_into_focused_window`, `sounds` and `revision_key` (each must be `true` or `false`, never `"off"`), the list `allowed_languages` (never a bare `"sv"`) and, in each profile, the two prompt additions `addition_swedish` and `addition_english`, which must be text (one that is not is replaced by no addition at all). **The other keys are not checked**, so a wrong kind there is used as written.

The authority for every key, with the reasoning, is the comments in `tersio/config.py`.

## Languages

| Key | Default | What it does |
|---|---|---|
| `allowed_languages` | `[]` | The only languages that may reach you, as Whisper's two-letter codes, e.g. `["sv", "en"]`. Empty allows every language. A dictation heard as another language is heard again, locked to the best-scoring allowed one. A code Whisper does not know is refused at start-up by name. `./run.sh setup` asks for this list as its last question (`sv en`), checks it the same way, and an empty answer keeps what is there; it never clears the list, so going back to every language stays a hand edit (`"allowed_languages": []`). Restart Tersio after changing it. See [the models page](whisper-models.md). |

## Whisper models

| Key | What it does |
|---|---|
| `whisper_model_detecting` | The model that goes first and works out which language was spoken; it also produces the text for every language except Swedish. **Only a model that can detect a language may go here.** A Swedish fine-tune breaks English dictation and nothing says so. |
| `whisper_model_swedish` | The model that hears the dictation again when the first pass reports Swedish, and whose text is then delivered. Always locked to Swedish. |

Which models, and why, is [the models page](whisper-models.md). A config file from before 2026-08-23 may name the retired `whisper_model` key; Tersio warns about it at start-up and does not honour it.

## Microphone

| Key | Default | What it does |
|---|---|---|
| `input_device_name` | `""` | The input device by name. Empty follows the system default. A name no longer present falls back to the system default, with a warning. A name ending in `(hw:2,0)` or the like, a direct hardware device, is never opened — unplugging it mid-recording would crash Tersio — so it records from the system default and says so on a card and in the tray; pick a name without `(hw:…)` from `.venv/bin/python -m tersio.dictate_cli --list-devices`. |
| `sample_rate` | `16000` | The rate Whisper expects. Tersio asks the card for it and converts itself when the card refuses ([requirements](requirements.md)); you rarely need to touch this. |

## Cleanup and the dials

| Key | Default | What it does |
|---|---|---|
| `cleanup_provider` | `"anthropic"` | Who receives your text in cleaned mode: `anthropic`, `openrouter` or `own-server`. Anything but `anthropic` adds a recipient. The audio never leaves the machine either way. |
| `cleanup_model` | `"claude-haiku-4-5"` | The model, in the provider's own id namespace. Change it together with the provider. |
| `cleanup_address` | `""` | Where `own-server` sends the text. Empty there means cleaned dictation is off and says so. |
| `cleanup_timeout` | `15.0` | Seconds before a cleanup call gives up. A revision writes a whole text back and waits 45 s, or this when it is set longer. |
| `profiles`, `active_profile` | Standard | Named cleanup profiles and the one in force. A profile holds five dials: `polish`, `written_language`, `freedom`, `structure` (each 0 to 3) and `emoji` (0 to 2), plus two texts of your own, `addition_swedish` and `addition_english`, appended under Tersio's prompt and never replacing it ([ADR-0010](adr/0010-the-user-adds-to-the-cleanup-prompt-and-never-replaces-it.md)). Applies from the next dictation, without a restart. An `active_profile` that is a list or an object is read as an unknown name: Standard is in force, the log says so, the tray and the window still list the profiles, and choosing one writes a valid name over it (choosing Standard for a file that spells out no Standard also writes the shipped Standard entry, so the next start has nothing to repair). A profile whose `name` is a list or an object is skipped on every road, at start-up and at every dictation, in the tray and in the window: the other profiles load, the log says the entry is skipped, and the entry's value stays in the file through every action the window offers on the other profiles (fix it by hand when you want it back). The tray menu lists the profiles, and choosing one there writes `active_profile`. The tray menu's **Profiles…** opens a window that shows them as the file has them when it is opened, where every profile but Standard can be edited, renamed and deleted, and any profile copied ([README](../README.md#cleaning)). Tersio writes a profile's `id` itself: Copy writes a fresh one, Rename gives a profile with none a fresh one, Save and a Rename of a profile that has one keep it, and a profile copied by hand keeps its source's `id` and so shares its history in the mirror. |

The dials reach both prompts. Swedish has its tuned text for every level; English has one sentence per level, added by issue #297, and a dial left at its Standard level adds nothing, so the Standard English prompt is the narrow one it always was. Neither key stores a credential: no key in `config.json` ever holds one ([the secret store](secret-store.md)).

## Pasting

| Key | Default | What it does |
|---|---|---|
| `paste_into_focused_window` | `false` | `true` turns the box off for dictations. Tersio then pastes into the window you dictated into, with the focus guard: if you moved to another window, the text goes to the clipboard instead. A revision still uses the box for what it has to say, and pastes the revised text over what you marked (a revision of the box's own text is never pasted); if the window changed, the text stays in the box. If Tersio could not start that check, it says so: one card that stays at start-up, the same words as a greyed line in the tray menu and its hover text for the rest of the run, and each paste it could not check carries the note "Pasted without checking the window." Nothing is held back on a missing reading, so the text is still pasted. With the setting off none of this appears. It is an extra item on [the desktops page](desktops.md)'s hand-drive list. |

## Sounds

| Key | Default | What it does |
|---|---|---|
| `revision_key` | `true` | Whether Tersio claims the revision key (`hotkey_revise`) at all. On, a Tersio that held only the four older keys finds the revision key missing at its next start: on KDE the Shortcuts window opens once, and on Hyprland `./install.sh` prints its line. `false` claims only the four keys Tersio claimed before the revision existed, asks the desktop for nothing new, and leaves out the revision's words in the tray and its prompt in the profile window. |
| `sounds` | `true` | A short rising tone when the microphone is open and delivering, and a falling one when the recording ends. The start tone plays only once the microphone has really delivered sound, so silence after a press means the hotkey or the microphone is dead, and a card says which. On a machine whose microphone hears its speakers the start tone is inside the recording; nothing is trimmed. From the press until the stop tone, Tersio feeds the speaker a signal far below hearing, because a speaker that has gone idle swallows the start of whatever it is sent next: on the laptop that was nearly all of the start tone. `false` turns both off, and the signal with them. A tone that cannot be played never delays or costs a dictation: one warning in the log names the reason, once per reason per run. Item 9 on [the desktops page](desktops.md)'s hand-drive list. |

## Hotkey names

| Key | Default | What it does |
|---|---|---|
| `hotkey_cleaned`, `hotkey_raw`, `hotkey_mark_wrong`, `hotkey_translate`, `hotkey_revise` | `LOGO+D`, `CTRL+SPACE`, `CTRL+ALT+B`, `CTRL+ALT+D`, `CTRL+ALT+R` | The key each shortcut **asks for the first time it is registered**, and nothing more. Once the desktop holds a shortcut, the desktop owns its key: editing the value rebinds nothing. Change a key where the desktop keeps its shortcuts (on Hyprland, your Hyprland config in either format: `./install.sh` prints a Lua set of lines and a classic set). The format is the portal's own: modifiers and the key joined by `+`, e.g. `CTRL+SPACE`. **The Windows key is spelled `LOGO`**: `META`, `SUPER` and `WIN` are accepted and then attached to nothing. |

Do not rename a shortcut id: the desktop files the shortcuts under it, and a renamed one registers successfully and never fires.
