# ADR-0012 — Profiles are edited in a window of Tersio's own, over `config.json`, and Standard is locked

- **Status:** accepted
- **Date:** 2026-11-30
- **Decided under:** #144, *A window of Tersio's own*, grilled with Nicklas (grill-with-docs).

## The question

Until now every **profile** — five dials and one **addition** per language — has been a hand edit in `~/.config/tersio/config.json`, read once at start, so a change needs a restart ([ADR-0010](0010-the-user-adds-to-the-cleanup-prompt-and-never-replaces-it.md) left the editing to "the window that is still fog"). Nicklas's first want for the window, stated 2026-10-31, is to create, edit and pick the active profile without touching that file. Three things had to be decided that a later reader could reasonably undo: what kind of surface the window is, where what it edits is stored, and whether the profile every install starts with may be edited.

## The decision

**The window is a real window, drawn with the same toolkit as the box, not a page in a browser.** The **mirror** is a page, and that works because it only shows. A page that edits needs something to send the edits to, which means Tersio running a small server that listens on a port of the user's machine — something Tersio has never done and that every user's firewall and every reader of the **boundary** would have to account for. The cost is that the window, like the box, can be checked only by a person on a desktop: the server where Tersio is developed has no screen.

**`config.json` stays the one place a profile lives.** The window reads and writes the same file, a hand edit keeps working, and a change to a profile — from the window, the tray or the file — takes effect at the next dictation without a restart. A dictation already under way finishes with the profile it began with. Only profiles apply live at first; the other hand-edited settings still need a restart until the window covers them.

**Standard is locked.** Standard is the profile every install starts with and the only one the cleanup bench measures ([`docs/cleanup-bench.md`](../cleanup-bench.md), ADR-0011's byte-for-byte rule for English). The window offers no way to edit, rename or delete it; a user changes things by copying it into a profile of their own. Every other profile can be edited, renamed and deleted, and deleting the **active profile** asks first and falls back to Standard, which always exists.

## What was rejected

- **A page in the browser, like the mirror.** Needs a listening server; see above.
- **A second settings file for the window.** Two homes for one fact drift, and a stranger who edits by hand would edit the one that is not read.
- **Changes applied as they are typed.** A half-typed addition would reach a dictation started meanwhile; the window has a Save button and asks about unsaved edits on closing.
- **Standard editable like any other.** Then the measured instrument is whatever a user last left it as, and "Standard" in a bug report stops naming one thing.

## Consequences

- Any saved change to a profile starts a new row in the mirror, as a changed addition already does (ADR-0010); the record already stores the dials at every dictation. A renamed profile keeps its old dictations under the old name.
- 2026-12-01 (#385): a profile has an identity that survives a rename, and a name used again by a different profile starts its own history. Copy writes a fresh `id` into the profile's entry in `config.json`, Rename and Save keep it, and no existing profile is given one; the record carries it, and the mirror's history is the pair of name and `id`. The `id` only splits rows under one name and never joins rows across names, so the rule above stands.
- 2026-12-02 (#408), amending the line above: Rename now writes a fresh `id` into a profile that has none (no key, or `null`), because two profiles from before #385 under one name were one history. An `id` the profile has is kept; Save writes none; Standard never gets one; renaming to the same name writes nothing. Accepted cost (Nicklas, 2026-12-02): a profile with no `id` renamed away and back shows as two rows.
- The window shows the prompt as sent, read-only, for Swedish, English and translation, beside the additions; the English addition says it also goes under translation (ADR-0011).
- The window works with cleanup off and says so at the top, in the tray's words for the remedy.
- 2026-12-02 (#477), amending the line on the prompt as sent: the additions and the prompt as sent stand on two tabs of the window, Settings and The prompt as sent, so that nothing in the window scrolls inside something else that scrolls; the prompt view still highlights the addition (`docs/design/components/ProfileWindow/README.md`). Accepted cost (Nicklas, 2026-12-02): while typing an addition, the prompt it lands in is not on screen.
