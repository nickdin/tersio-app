# ADR-0002 — The cleanup key leaves Proton Pass for the desktop secret store

- **Status:** accepted
- **Date:** 2026-08-27
- **Decided under:** a `/grill-with-docs` session, 2026-08-27. Reverses the arrangement `run.sh` and `tersio/cleanup.py` § Credentials describe at length, and the one GitHub issues #59 and #60 spent two rounds repairing.

## The question

`run.sh` fetches the Anthropic API key from a Proton Pass vault with `pass-cli run` and hands it to one process as an environment variable. Nothing can add an environment variable to a running process, so the key is fixed for the life of that process — which is why every message about a missing key ends in "restart Tersio".

That was tolerable while Tersio was started by hand from a terminal. GitHub issue #39 removed the terminal: Tersio now starts at login from `~/.config/autostart/io.github.nickdin.Tersio.desktop`. And a Proton Pass session does not survive a boot (measured 2026-08-24, and the reason #59 reversed the startup refusal).

So the login sequence is: the desktop starts Tersio, Tersio finds no session, Tersio starts with cleaned dictation off — and stays that way until Nicklas opens a terminal, runs `pass-cli login`, and **restarts Tersio by hand**. The autostart entry, whose whole purpose was to stop him having to remember to start Tersio, had made him remember to restart it instead.

## The decision

**The key moves to the desktop's Secret Service (`org.freedesktop.secrets`), and Tersio reads it there at need. `pass-cli` leaves Tersio's code entirely.**

Three parts:

- **Storing it** is a one-time act, `./tersio set-key`, which reads the key without echoing it and writes it to the Secret Service under Tersio's own name. Once per machine, never again.
- **Reading it** happens whenever Tersio wants it, because the Secret Service answers a running process at any time. A key that appears after Tersio started is therefore picked up on the next cleaned dictation, with no restart.
- **`ANTHROPIC_API_KEY` in the environment stays a second route**, checked first. `./run.sh clean` in a terminal keeps working, nothing is trapped inside one storage mechanism, and a container or a different machine has an obvious way in.

Proton Pass is not abandoned as a **product** — it stays where Nicklas keeps his own copy of the key, the way he keeps every other credential. It stops being something Tersio's startup script knows about.

**This is the first half of #27 (BYOAgent) rather than a private convenience.** "The user brings their own key" needs an honest way in that does not assume the user has Proton Pass, and #27 records that as open. This closes it.

## What was rejected

- **Tersio fetching from `pass-cli` itself, on demand.** It removes the restart and keeps the strong storage — but it leaves `pass-cli login` as a daily chore, which is the larger half of the annoyance and the half that a stranger cannot perform at all. Kept as the named fallback if the consequence below turns out to be unacceptable.
- **Restoring the password lock on the keyring.** On Omarchy (see below) the keyring is deliberately passwordless. Putting the lock back means undoing a choice the distribution made on purpose, and re-breaking whatever it broke that for.
- **Tersio restarting itself** when it notices a session came back. It turns a missing key into a process lifecycle event, and Tersio has two-process/one-process shapes already (`tersio/identity.py`) that a self-restart would have to reason about.
- **A settings window to type the key into.** Deferred rather than rejected: it is the right long-term answer and it belongs with the settings work (#12), not with this. A command is ten lines and is used once.

## Consequences

- **The four ways the key can be missing collapse to one.** `run.sh`'s checks for `pass-cli` on `PATH`, for the env file, for a session, and for a `pass://` reference that still resolves all stop having a subject. **GitHub issue #60's entire failure class ceases to exist** rather than being fixed. `~/.config/tersio/secrets.env` is no longer read.
- **`run.sh` shrinks to almost nothing** — check the virtual environment, `cd`, exec. It must survive as a file, because `~/.config/autostart/io.github.nickdin.Tersio.desktop`'s `Exec` line names it and that entry's **name** is load-bearing for global shortcut registration (`tersio/identity.py`, issue #5).
- **`tersio/cleanup.py` § Credentials' central claim is reversed.** It says a key that appears later is not picked up, and that every message must therefore end in "restart Tersio". Neither is true after this. The `CleanupUnavailable` path (#59) survives for the case where there is genuinely no key anywhere, but it stops being a state that lasts the whole run.
- **On Omarchy the key is stored unencrypted on disk, and that is accepted.** Omarchy strips `pam_gnome_keyring` out of its login stack and writes a passwordless default keyring on purpose, so nothing ever prompts (verified 2026-08-27 in `basecamp/omarchy` v4.0.1, `install/login/sddm.sh` and `install/user/default-keyring.sh`). The protection at rest that Proton Pass gave is not what that store offers.

  **Accepted because the threat model already moved.** Omarchy adds the login user to the `input` group by default, so its own dictation tool works — and `CLAUDE.md` § Traps refuses that group precisely because membership lets every program running as the user read every keystroke. On that machine, anything that could read the key file could already watch Nicklas type. A stronger lock on the key would be a lock on a door in a wall that is not there. On a desktop that *does* lock its keyring, this arrangement is simply better than it needs to be.

  **Amended 2026-09-17 (issue #100): that premise was false on the laptop, and the trade stands without it.** `id -nG` there printed `nickdin wheel` — the login user is not in `input` (measured). Asked again with that known, Nicklas kept the arrangement over a password-locked keyring and over going back to Proton Pass. What carries it now is the next bullet alone: the key can only spend money, and a spending cap on the Anthropic account bounds the worst case.
- **What is protected is now the account's blast radius, not the key's storage.** An Anthropic API key spends money; it does not read mail or unlock a machine. That is the whole of what is being risked, and it is why the trade is acceptable here and would not be for, say, an SSH key.
