# ADR-0004 — Tersio is published under MIT, for strangers

- **Status:** accepted
- **Date:** 2026-09-18
- **Decided under:** the wayfinder map #116, ticket *Who is Tersio for?* (#119). Reverses the README's "a personal tool and not a product", written 2026-08-19.

## The question

Tersio began as a commercial idea: dictation for lawyers and health workers, with raw text, cleaned text and profiles kept on the machine. It was built as a personal tool once its author's machine became Debian. The map had to say which it is now, because every later decision — which cleanup engine, which desktops, how it installs, what the README says — reads differently for one user on two known machines than for a stranger with an unknown desktop, keyboard layout and no Anthropic key.

Research into the field (#118) found twenty Linux dictation tools, local-only hearing everywhere, and Omarchy shipping one of them with a single click. As a way to press a key and get text, Tersio fills no gap. Two things nothing found does: cleanup **profiles** a user chooses, and a **record** of every dictation with a judgment beside it.

## The decision

**Tersio is published for strangers: public source under MIT, issues and pull requests open, no support promise, from 0.x — the same shape as Effortless.** The user is *a Linux user who dictates in Swedish or English, wants the text cleaned to a profile of their own choosing, and wants to see whether it is getting it right.*

Privacy is a choice that user makes, not a promise Tersio makes for them: the voice never leaves the machine, the text goes to whichever cleanup engine they pick, and a local engine is an option beside the cloud one until one has measured numbers.

## What was rejected

- **Nicklas alone, published-quality code** — the research's own reading of the field. Rejected because he wants it published, and because the parts a stranger cannot get elsewhere (profiles, the record) are the parts worth publishing.
- **Public with no promise** — that is this decision at 0.x, with the promise left unsaid rather than written.
- **A source-available licence that forbids others selling it**, keeping the commercial road. Rejected: an odd citizen in a field where every tool is MIT or GPL, for an option a one-person 0.x tool would not exercise.
- **Private until there is a product.** Rejected: there is no product without users, and a closed repo gets none.

## Consequences

- MIT lets anyone, including a company, sell the code. Selling Tersio as a code business is closed and is recorded out of scope on the map; a business, if one comes, is support, hosting or a service.
- Every later ticket must survive a stranger: the cleanup engine cannot assume an Anthropic key, the desktops ticket has to say what is promised beyond Omarchy, the install ticket has to work from a fresh clone.
- The record becomes load-bearing for a stranger who picks a model nobody measured — handed to *What is the correction record for?* (#121), not decided here.
- The text-editing tool from the original idea (marked text plus a spoken instruction, edited in a profile) is out of scope for this map.
- The README's "not a product" paragraph is withdrawn; *What is Tersio, in one sentence* (#125) writes what replaces it.
