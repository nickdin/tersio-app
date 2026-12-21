# ADR-0015 — A revision sends the marked text to the one engine: a fourth reason to connect out

- **Status:** accepted; built and released on 2026-12-14 (#640). The README and [ADR-0005](0005-tersio-connects-out-for-two-reasons-only.md) name the fourth reason.
- **Date:** 2026-12-08
- **Decided under:** the wayfinder map #611, ticket *What leaves the machine for a revision?* (#614). Adds to ADR-0005.

## The question

ADR-0005 lets a dictation's words leave the machine for cleanup, and nothing else. A **revision** (`GLOSSARY.md`) sends something new: text the user marked in a window, which may be somebody else's words: a colleague's mail, a quoted passage, a page from a document. Is that text allowed to leave, to whom, and what is the user told?

## The decision

**Tersio connects out for a fourth reason: to revise a text the user marked and asked Tersio to change. The marked text is sent as it is, whoever wrote it, together with the words of the instruction and Tersio's own revision prompt, to the one engine the user configured.**

- **What leaves and what stays.** The marked text, the instruction's words and the prompt leave. The voice stays: a spoken instruction is heard on this machine exactly as a dictation is.
- **One engine.** A revision goes to the same engine as cleanup. There is no setting that sends revisions somewhere else, so ADR-0005's sentence "the recipient never changes without the user changing it" stays true with one recipient to keep track of.
- **All three roads, and the key press is the consent.** Anthropic, OpenRouter and the own server all carry a revision. The user marks the text and presses the revision key; that is the same consent the cleaned key rests on. No dialog, no question per revision.
- **One moment of sending.** Tersio reads the marked text only when the revision key is pressed, never ahead of it, and sends nothing until the instruction is finished. A revision abandoned before that has sent nothing.
- **The road where nothing leaves.** A dictation has the raw key, which never touches the network. A revision has no such road, because it cannot be made without an engine. Nothing leaves only when the engine is an own server on this machine. With no engine, a revision is refused and says what to do; it never does something else instead. What the refusal looks like is *What happens when a revision cannot be made?* (#619).
- **No inspection of the text.** Tersio does not look through the marked text for passwords or anything else sensitive.
- **What the user is told.** The README names the fourth reason in its own sentence, in substance: *to revise a text you marked and asked Tersio to change; the text is sent as it is, whoever wrote it.*

## What was rejected

- **Stretching the second reason** ("to clean a dictation the user asked to have cleaned") to cover a revision. The content is different (not necessarily the user's own words), so a reason of its own is the honest wording.
- **An engine of its own for revisions.** Two recipients, and a promise about the recipient that takes a paragraph to state.
- **A question or a warning per revision, or on the first one.** Marking text and pressing a key made for this is already a deliberate act; a dialog would also be one more wait on the desktop that can hang.
- **Scanning for sensitive content before sending.** It would guess, miss some of the time, and suggest a safety Tersio cannot give. ADR-0005's stance holds: Tersio tells the truth about where the line is and does not promise which side the user stands on.
- **Limiting revisions to the own-server road.** It would withhold the feature from the two measured-and-used roads to protect a user who has already chosen to send their dictations there.

## Consequences

- The build adds the fourth reason to the README and to ADR-0005, and `tests/test_readme_front_door.py` gains the sentence it pins.
- The own-server check (ADR-0005's third reason) is unchanged: it carries no words, marked or spoken.
- Whether the marked text is also kept on disk in the record was settled in spec #624 § The record: it is, on the user's own disk ([ADR-0006](0006-the-record-is-a-mirror-the-user-reads-not-a-learning-set.md)), with the instruction and what came back (`docs/record.md` § One line per revision).
- A spoken back-and-forth that sends earlier rounds again (the spec's later effort) amends this record first.
