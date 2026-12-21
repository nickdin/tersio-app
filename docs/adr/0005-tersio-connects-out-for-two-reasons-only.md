# ADR-0005 — Tersio connects out for two reasons only

- **Status:** accepted; amended 2026-11-30 and 2026-12-14 (see the two *Amendments* at the end).
- **Date:** 2026-09-18
- **Decided under:** the wayfinder map #116, ticket *What leaves the machine, and what the privacy promise says* (#120). Generalises the rule already in `tersio/cleanup.py` that OpenRouter is opt-in and never a fallback.

## The question

The README opened with "Your voice never leaves the machine." True, and misleading to a stranger: the voice stays, but the text of every cleaned dictation goes to a cloud service. Once Tersio is published for strangers ([ADR-0004](0004-tersio-is-published-under-mit-for-strangers.md)), what leaves has to be stated so that it stays true as the program grows, and a reader used to programs that phone home will ask why Tersio does not.

What actually leaves today, read from the code on 2026-09-18: the Whisper model, downloaded from huggingface.co once at first start and announced in the log (`tersio/transcribe.py`); and the raw transcription, wrapped in the profile-shaped prompt, sent to the one cleanup provider the config names when the cleaned key is pressed (`tersio/cleanup.py`). The raw key makes no network call. The record and the audio in `~/.local/state/tersio/` are written to disk and sent nowhere. There is no telemetry and no update check.

## The decision

**Tersio connects out for two reasons only: to fetch a Whisper model once, announced, and to clean a dictation the user asked to have cleaned, to the one service they configured. The recipient never changes without the user changing it. No telemetry, no update check, no fallback to a second service.** Any new outbound connection is a change to the spec, decided in writing, not a line in a commit. *(Amended 2026-11-30, #357: with the own-server engine, a third reason — the check that the server answers. Amended 2026-12-14, #640: a fourth reason, the revision. See the* Amendments *at the end.)*

The **boundary** — the line between what stays and what leaves — is drawn by the user's two choices: which key they press, and which cleanup engine they set up. Tersio tells the truth about the line; it does not promise which side the user is on. The raw key is the one road that never touches the network, and the README names it as such. A local cleanup engine is one option beside the cloud ones once one has measured numbers (*Which cleanup engine, and whose key* (#122)); the promise does not wait for it, and the README names the recipients rather than saying "where you choose" in the abstract.

## What was rejected

- **Keeping the one-sentence promise** and explaining the fork lower down. That sentence is what made a stranger's reading wrong.
- **Leading with a warning** — *cleaned mode sends your text to a cloud service.* Leads with the risk and buries the thing that is rare in the field: a program that tells you exactly what leaves.
- **Requiring a local cleanup engine at 0.x** so that "the service you set up" is not a choice between two clouds. Rejected as a bet on a model nobody has measured, the same ground ADR-0004 refused it on.
- **Promising local cleaned text by 1.0.** A promise about a future measurement.
- **A README statement with no ADR.** No auto-update is the kind of choice the next contributor "fixes"; it needs the reason beside it.

## Consequences

- No auto-update means a user pulls new versions themselves. *How Tersio gets onto a machine and set up* (#124) has to say how, without a connection Tersio makes on its own.
- A model download is the one connection made without a key press, so it stays announced (a log line today) and stays a first-start event; a check on every start was already refused in `tersio/transcribe.py`. *(Amended 2026-11-30: with the own-server engine, the check that the server answers is made without a key press too.)*
- The cleanup engine ticket inherits: recipients are named in the README by name, there is no fallback between providers, and a local engine is an option, not a requirement.
- The README's opening becomes two sentences — the promise and the fork — and one line naming the record on disk. *What is Tersio, in one sentence* (#125) writes them; the wording decided is on ticket #120. Whether the record can be turned off is *What is the correction record for?* (#121)'s.

## Amendment, 2026-11-30: a third reason, the own-server check

Decided by Nicklas on ticket #357, after the pre-publication review in #329 found the README and this record both untrue for the own-server engine.

**Tersio connects out for a third reason: with the own-server engine ([ADR-0007](0007-the-engine-is-the-users-choice-three-roads-one-measured.md)) set up, it asks the configured address `GET <address>/models` to learn whether the server answers.** It asks at start-up, each time the tray menu opens and before each cleaned dictation (`check_own_server` in `tersio/cleanup.py`, called from `CleanupSource.current`). The request carries the stored password as a bearer token when one is set, and never any dictated words. It goes only to the address the user configured, so the recipient still never changes without the user changing it.

**Why it stays:** the tray then shows, before anyone dictates, whether the own server is reachable. The alternative weighed was to ask the server only when a cleaned dictation needs it; the tray would then know nothing in advance.

**What this changes above:** the Consequences line "a model download is the one connection made without a key press" no longer holds alone. With the own-server engine, the check is made without a key press too. On the Anthropic and OpenRouter engines nothing changes: the same moments send nothing, and only look for the key (`ANTHROPIC_API_KEY`, a key already found, or the secret store). The README's *Cleaning* section names the check, and `tests/test_readme_front_door.py` pins that sentence.

## Amendment, 2026-12-14: a fourth reason, the revision

Decided in [ADR-0015](0015-a-revision-sends-the-marked-text-to-the-one-engine-a-fourth-reason-to-connect-out.md) on 2026-12-08, and added here when the revision was released (#640).

**Tersio connects out for a fourth reason: to revise a text the user marked and asked Tersio to change.** The marked text is sent as it is, whoever wrote it, with the words of the instruction and Tersio's revision prompt, to the one engine the user configured for cleanup. The voice stays. The press of the revision key is the consent, Tersio reads the marked text only at that press, and nothing is sent until the instruction is finished. Tersio does not look through the text for anything sensitive. Why, and what was rejected: ADR-0015.

**What this changes above:** the recipient is still the one engine, so "the recipient never changes without the user changing it" holds unchanged. The raw key is still the one road that never touches the network; a revision has no such road. The README's *Cleaning* section names the fourth reason, and `tests/test_readme_front_door.py` pins that sentence.
