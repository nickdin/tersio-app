# ADR-0001 — A tightening never clears setuid, setgid or sticky

- **Status:** accepted
- **Date:** 2026-08-27
- **Decided under:** GitHub issue #72, which asked the question. GitHub issue #63 made the change this rule generalises.

## The question

`tersio/emplog.py` and `tersio/audiostore.py` each hold a `_tighten` that takes group and other off a state directory that was already there. Until issue #63 both did it with `mode & 0o700` — keep the owner's three bits, drop everything else — which also cleared setuid, setgid and sticky. #63 changed both to `mode & ~0o077`, which takes away exactly the nine bits the function is about.

`tersio/deliver.py` had a third site of a different shape: `os.chmod(directory, 0o700)` on `~/.config/tersio`, the directory the keyboard-permission token lives in. Same effect on the same three bits, and #63 never named it. So: was #63 a fix to two functions, or the statement of a rule?

## The decision

**It is a rule, and it covers every directory in this repository.**

> A tightening narrows who can reach a **directory**. It clears the group and other bits and leaves setuid, setgid and sticky exactly where it found them. In code that is `mode & ~0o077`, read first, never `0o700` set absolutely.

**Files are outside it, deliberately.** A mode set on a file Tersio itself writes is still set absolutely — `os.fchmod(fd, 0o600)` in `tersio/emplog.py` and `tersio/audiostore.py`, and `os.chmod(self._token_path, 0o600)` in `tersio/deliver.py`. That is not an oversight and not an exemption waiting to be tidied away.

## Why the bits survive on a directory and not on a file

The three bits mean different things in the two places, and the argument that protects them on a directory reverses on a file.

- **On a directory**, sticky *restricts* who may delete what is inside it, so clearing it makes the directory less safe rather than more. Setgid decides which group new files land in — a choice the owner made about their own disk, and none of Tersio's business. Neither bit lets anyone read anything, and reading is this function's whole subject.
- **On a file**, setuid and setgid are a privilege hole. Nothing Tersio writes ever needs either, so clearing them is part of the point of setting the mode at all. Sticky on a file does nothing on Linux.

## What was rejected

- **"A property of `_tighten` only."** The argument #63 made is about what the bits mean, not about which function is running. `deliver.py`'s site was the same shape on the same kind of object; leaving it as it was would have meant two answers to one question, and a later reader would have had to guess which was current.
- **Extending the rule to files.** See above — it would leave setuid on a file Tersio wrote, which is the one case worth clearing.
- **One shared `_tighten` in a new module.** #63 re-affirmed two copies over a third module: `tersio/audiostore.py` imports `tersio/emplog.py`, so the reverse import would be a cycle. There is now a third copy, in `tersio/deliver.py`, and the three announce differently — the two state-directory ones take a `notify` callback with a once-per-run budget, and `Delivery` has no notifier to reach. Revisit if a fourth site appears.

## Consequences

- Three near-identical eight-line tighteners. `tests/test_deliver_token.py::test_the_three_tighteners_agree_about_which_bits_go` drives all three over the same starting modes and fails if any two disagree, which is what keeps them one answer. `tests/test_audiostore.py::test_the_log_and_the_audio_store_tighten_a_directory_identically` is the pair guard #63 left; this one supersedes its coverage without replacing it.
- A directory the owner has deliberately made unreachable stays that way. The write that follows then fails and announces itself, which is the same trade `_tighten` already made.
