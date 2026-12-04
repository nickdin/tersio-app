# ADR-0011 — Translation is a fourth hotkey through the engine, and a dial sentence reaches a prompt only once the bench has measured it

- **Status:** accepted
- **Date:** 2026-10-31
- **Decided under:** the grilling of *Translation and more languages* (#147), parked from the wayfinder map #116 and taken up once the engine was settled ([ADR-0007](0007-the-engine-is-the-users-choice-three-roads-one-measured.md)).

## The question

Nicklas's first wish for Tersio, in August 2026, was to speak Swedish and get English out, and he guessed then that translation "could probably just be a cleaning profile" (`docs/plans/2026-08-19-tersio-requirements-needs.md`). The v1 plan deferred it behind accuracy. By October the engine is the user's choice with their own key, the English cleanup prompt exists but is one fixed text the five dials never reach — because every dial sentence was tuned on 164 Swedish dictations and an English one would be Tersio's text claiming a measurement nobody made (`tersio/cleanup.py`, `CLAUDE.md` § Traps) — and the cleanup bench can run any prompt over 24 recorded clips in both languages (`docs/cleanup-bench.md`). Three things had to be decided: whether translation is a road of Tersio's own at all, how it is asked for and who does the translating, and whether the dials may reach English.

## The decision

**Translation is a third delivery mode with its own hotkey, `tersio-translate`.** Same hold-or-tap gesture as the other two dictation keys, always cleaned, never raw. It is a third dictation key: pressed while another key's recording runs it finishes that recording, exactly as the cleaned and raw keys do for each other since #279. Nicklas switches between English and Swedish several times in ten minutes, so a toggle flipped by place would be flipped all day; a per-dictation key is the shape of his use. The map's standing decision against re-deciding the gesture is superseded for this one key, by his decision of 2026-10-31.

**Swedish spoken comes out as English; nothing else is translated.** English spoken on the translate key is cleaned as English by the ordinary English prompt and not marked as a translation. Any other language, and a dictation Whisper could not name, is refused and delivered raw with a card, exactly as the cleaned key does today: *unknown is not Swedish*, and a dictation with no language is one Whisper barely heard. English is the only target at 0.x. Another source or target is a setting nobody has asked for, and a second target is a second prompt written in that language.

**The engine translates, never Whisper.** Whisper can translate into English itself, locally and without a key, but only with the detecting model, which hears Swedish with nearly twice the word errors of the Swedish model, and the Swedish fine-tune cannot be asked to translate. So a translated dictation is heard exactly as a Swedish one is today, and then a **third shipped prompt**, written in English, renders it in English, invents nothing, and does the English prompt's three narrow things. The two shipped prompts stay byte for byte as they are. Words leave the machine on this key as on the cleaned key, inside the boundary [ADR-0005](0005-tersio-connects-out-for-two-reasons-only.md) draws. The translation prompt ships unmeasured and said once, as the English prompt did; the mirror is its measurement until a bench can score a translation (below).

**The box says "Swedish → English", the record gains a field naming the target language, and the mirror gives translations a row of their own.** A translation judged wrong is a different kind of wrong from a Swedish cleanup judged wrong, and the mirror exists to tell them apart ([ADR-0006](0006-the-record-is-a-mirror-the-user-reads-not-a-learning-set.md)). The numbers guard already reads both languages' number words (`tersio/quantities.py`), so a translation that moves a time is marked like any cleanup. With no cleanup key the translate key delivers nothing and says why, as the cleaned key does.

**The dials reach English and translation, through one set of five dial sentences written in English — and a dial sentence reaches a prompt only once the bench has measured it.** This is the rule in `CLAUDE.md` restated rather than reversed: the objection was never to English dials but to shipping dial text with no measurement behind it, and the bench now exists to supply one. The English sentences are written fresh, never translated from the Swedish ones; the bench runs the new English prompt against today's on the English clips; Nicklas reads the report and says whether it ships, with no number set in advance to beat, for the same reason no trust threshold was ever set. The Standard profile reproduces today's English prompt byte for byte, held by a test, so no stranger's English changes on the day they update unless they turned a dial. The translation prompt reads the same five sentences and the English **addition** goes under it, since the text that comes out is English ([ADR-0010](0010-the-user-adds-to-the-cleanup-prompt-and-never-replaces-it.md)).

**Order of work: English dials first, translation second.** Translation reuses the dial sentences, so it is one prompt, one key, one box line and one record field on top of them.

**A third language is not wanted now, and is parked as a slot.** A language counts as supported when it has its own cleanup prompt. Raw dictation already hears every language Whisper knows when the user allows it, and the README says so from today; only the cleaned key is Swedish and English. The slot — one prompt file per language, one addition per language instead of two fixed fields, a stranger bringing the prompt for their language — is the same work for every language and waits for a user who asks.

## What was rejected

- **Translation as a profile.** Nicklas's own August guess. Profiles switch only by editing the settings file, so it is not live, and the Swedish prompt forbids rewriting Swedish into English (`tersio/cleanup.py`, *Behåll svenskan*), so an addition asking for translation would fight the shipped prompt rather than extend it.
- **A tray toggle, *English out*, beside Pause.** Cheap and visible, and wrong for someone who switches language several times in ten minutes.
- **A setting in the file only.** Needs a restart to change.
- **Whisper's own translation.** Local and free, and it costs the Swedish hearing that was measured; unmeasured itself.
- **Widening the English prompt with a conditional line about other languages.** The English prompt stays narrow and fixed.
- **Translating every allowed language.** The prompt would permit it, but Nicklas wants Swedish sent for translation and nothing else unless a setting says so.
- **Shipping English dial sentences unmeasured, as the translation prompt is.** The rule holds: dial text claims a measurement, so it gets one first.
- **Blocking the translate key on a translation bench.** Scoring a translation needs the English recording of the same Swedish sentence; six such clips exist and more need Nicklas at a microphone. A bench mode is parked rather than put in front of the key.

## Consequences

- `GLOSSARY.md` gains **Translated** and amends **Cleaned** and **Profile** on what the dials reach.
- `CLAUDE.md` § Traps' *Do not widen the English prompt* paragraph is rewritten by the dials ticket to say what the dials now do and under what rule.
- Milestone *12 — Swedish in, English out*: #297 English dials (first), #298 the translated mode from a recording to the record and the box text, #299 the translate hotkey, each blocked on the one before; parked, #300 the third-language slot and #301 a translation bench mode. The README line about raw hearing any language went in with this ADR.
- The shortcut id `tersio-translate` is chosen once: renaming a shortcut id provokes the portal's false success (`CLAUDE.md` § Traps), so the name is as hard to change as the other three.
