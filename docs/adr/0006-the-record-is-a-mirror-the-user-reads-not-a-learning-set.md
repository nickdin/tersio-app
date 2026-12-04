# ADR-0006 — The record is a mirror the user reads, not a learning set

- **Status:** accepted
- **Date:** 2026-09-19
- **Decided under:** the wayfinder map #116, ticket *What is the correction record for?* (#121).

## The question

Since #42 (2026-08-27) every dictation ends in a judgment — copied, edited, wrong, unjudged, and *never shown* once #102 lands — written beside what was heard, what was cleaned, the models, the profile and the audio. The previous plan spent three milestones on that record: a review window to browse it, a bench that eats the corrections and reports four numbers, and an accuracy list ordered by those numbers. None of the three was built. The record has to be *for* something before any of them can be specified, and the size of that something runs from "evidence a person reads when something goes wrong" to "the training and evaluation set of a loop that improves the cleanup".

## The decision

**The record is a mirror.** Tersio shows the user how it is doing, from the judgments they made in the moment: counts of copied, edited and thumbed-down dictations per language, per mode and per cleanup model, with the edited and thumbed-down ones listed beside what was heard and what was cleaned. Nothing learns from it automatically. A bad number is something the user acts on by changing a profile or a model; Nicklas orders the accuracy work by reading his own.

Four consequences, each decided on the ticket:

- **The mirror interprets nothing.** An edit is counted as an edit; whether Tersio misheard or the user changed their mind is left to the reader's eye. A rule that sorted edits by how far they landed from the raw and cleaned text would be a rule nobody has checked against a single real edit.
- **The thumbs-down stays**, as *wrong, not worth fixing*. Copy-as-is says right and edit-then-copy says wrong, but the dictation so bad that the user redoes it would otherwise end *unjudged*, and those are exactly the worst cases.
- **There is no review window**, for this map. Nothing is judged after the fact, because the closed trust-stretch ticket (#21) found that nobody can say what a dictation from three days ago should have been. The report page lists past dictations; a recording is a file the user can open by hand. A window of Tersio's own for the mirror comes later, when a settings window exists for the profile anyway. *Narrowed 2026-12-02 by ADR-0014: a judgment may still come within about an hour, and a history of past dictations exists for copying, not reviewing.*
- **One door to the bench stays open, by hand.** The command already planned on #26 turns thumbed-down *and* edited dictations into proposed test cases for review, never committed on their own. The bench itself stays a developer's instrument that measures a prompt change against read scripts; it does not eat the record.

**The record is the user's.** It stays on their disk (ADR-0005). The project learns from a stranger's dictation only when they paste a case into an issue by hand, which the README will invite; Tersio moves nothing.

## What was rejected

- **Evidence only** — nothing built on the record. Throws away the one thing the field lacks, and leaves the stranger who picked their own cleanup model with no way to learn whether it is any good.
- **A learning set** — the old milestones 3, 4 and 5 kept: bench eats corrections, its numbers order all accuracy work. Specs a loop nobody has run; the bench as built scores against scripts the record does not have; and the review window it needs judges after the fact, which #21 showed does not work.
- **The mirror guessing an edit's cause** from edit distance. Unmeasured; revisit once real edits exist.
- **Dropping the thumbs-down** for a simpler box. Loses the worst dictations to *unjudged*.
- **Each user's record serving that user only**, the project's corpus growing from Nicklas's speech alone. A Swedish-only corpus from one speaker is a thin base for a published tool, and the invitation costs no code and changes no promise.
