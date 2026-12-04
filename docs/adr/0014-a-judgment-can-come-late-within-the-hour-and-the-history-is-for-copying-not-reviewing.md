# ADR-0014 — A judgment can come late within the hour, and the history is for copying, not reviewing

- **Status:** accepted
- **Date:** 2026-12-02
- **Decided under:** the grilling of #146, *Judging after the fact*, parked from the map #116. Narrows one consequence of ADR-0006.

## The question

ADR-0006 said nothing is judged after the fact, because the trust-stretch ticket (#21) found that nobody can say what a dictation from three days ago should have been. Two gaps followed from that rule. A dictation copied, pasted and only then seen to be wrong could not be thumbed down — the mark key answered "That one is already judged" — so the **mirror** counted it as right. And a dictation whose box was replaced or dismissed stayed **unjudged** for good, even a minute later. Separately, Nicklas wants to see his past dictations and copy one again.

## The decision

**A judgment can be given or changed while the dictation is fresh — about an hour — and never after.** #21's objection is about days, not minutes: within the hour the user still knows what they meant. What can move: *copied* to *edited* or *thumbs-down*; *edited* to a newer edit, which replaces the older one, or *thumbs-down*; *unjudged* (dismissed included) to any of the three; *never shown* to *thumbs-down* only, since the user already had the text; a *thumbs-down* is final. A **late judgment** is a new line beside the first in the record, never an edit of it, so the in-the-moment judgment is never lost. The mirror counts late judgments with the rest and says how many came late, so a difference between the two would show.

Two places take a late judgment: the thumbs-down key, which now reaches the latest dictation after it was copied, and the **history**'s rows under an hour old.

**The history lists every past dictation whose text reached the user, for copying it again — not for reviewing it.** It is its own part of Tersio's **window**, opened from the tray menu, separate from the mirror: the mirror says how well Tersio is doing, the history gives a text back. It narrows by a period the user chooses and by a word, and plays the recording while it is kept. A row older than an hour can only be copied, and that copy judges nothing, so browsing old dictations never moves the mirror's numbers. Nothing is deleted by it; how long the text is kept does not change (until the user deletes it).

The late thumbs-down ships first, since it needs no window; the history follows. Deleting a dictation from the history is a ticket of its own, parked.

## What was rejected

- **The full review window** — browse any past dictation and judge it. #21's lesson stands for anything older than the hour.
- **Undoing a thumbs-down pressed by mistake.** Rare; a thumbs-down stays final.
- **Late judgments counted exactly like in-the-moment ones, unmarked.** The record keeps both lines either way; marking them costs nothing and lets the mirror show whether late ones look different.
- **A copy from the history always counting as *copied*.** It would let re-copying an old text months later move the mirror's numbers.
- **A chosen period meaning how long Tersio keeps the text.** The period narrows the list; it deletes nothing.
