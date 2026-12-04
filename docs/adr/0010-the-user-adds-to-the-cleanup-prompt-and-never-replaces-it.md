# ADR-0010 — The user adds to the cleanup prompt and never replaces it

- **Status:** accepted
- **Date:** 2026-09-28
- **Decided under:** the wayfinder map #116, ticket *Is the cleanup prompt the user's to see and edit, per profile?* (#128).

## The question

A **profile** is five dials, and Tersio assembles the Swedish cleanup prompt from them: an invariant base, one fragment per dial, and examples that never contradict an active dial, tuned against 164 dictations (`tersio/cleanup.py`). The English prompt is one fixed text the dials do not reach, because nothing has been measured for English. The user sees none of it, and nowhere in the product can they put a name to spell or a habit to keep — the bench's word list is an experiment file, not a setting. Tersio is published for strangers who pick their own engine and model ([ADR-0004](0004-tersio-is-published-under-mit-for-strangers.md), [ADR-0007](0007-the-engine-is-the-users-choice-three-roads-one-measured.md)) and the boundary promise says the words leave, to the service they set up ([ADR-0005](0005-tersio-connects-out-for-two-reasons-only.md)). Two things had to be decided: whether the user may read what travels with their words, and whether they may change it — and if so, how much of the one measured instrument Tersio has they may change.

## The decision

**The prompt is shown on request, exactly as sent.** One command prints the complete prompt for a profile and a language, addition included. Beside a model the prompts were not tuned on it is shown with that said, as ADR-0007 requires.

**The user adds to Tersio's prompt and never replaces it.** Each profile carries one **addition** per language — a text of the user's own, appended under Tersio's prompt: names to spell, a register, a habit. Tersio's base stays in force underneath, so the rules against inventing words and changing numbers still stand, and the output guards keep scaling with the freedom dial as they do today. An empty addition means nothing is added, and the profile then runs the shipped prompt, the one the bench measures.

**The addition reaches English too.** The reason the dials stop at Swedish — an English dial fragment would be Tersio's text claiming a measurement that was never made — does not apply to text that is the user's own. The English prompt itself stays fixed and narrow.

**One addition per profile and language, not one per profile.** Both prompts are written in the language of the dictation because the instruction language pulls the output language along (the reasoning at `_PROMPT_ENGLISH`, inferred and not measured). An addition follows the same rule, so what is written under Swedish goes only with Swedish dictations. The cost is a name typed twice.

**The bench rule covers Tersio's part only.** The baseline every variant is compared against stays the shipped prompt with no addition (`docs/cleanup-bench.md`). An addition is the user's experiment, said once and never refused, read off the **mirror** and never measured by Tersio; the bench can measure any one as a variant, the way it already takes a word list, and nobody does on this map.

**The record stores the addition as it was at that dictation, and the mirror shows results per profile, split where the addition changed.** An edited addition changes what the cleanup does, so numbers from before and after are two different things; storing the user's own text on the user's own disk costs nothing ([ADR-0006](0006-the-record-is-a-mirror-the-user-reads-not-a-learning-set.md)) and is what makes "did my change help" answerable. *Amended 2026-12-01: since #351 the mirror splits a profile where any part of it changed, the five dials as well as the two additions ([ADR-0012](0012-profiles-are-edited-in-a-window-of-tersios-own-over-config-json-and-standard-is-locked.md)).*

**At 0.x the addition is a field on the profile in `config.json`, edited by hand**, like every setting beyond engine and key ([ADR-0009](0009-tersio-installs-from-its-source-folder-with-one-script-and-never-reaches-past-it.md)); `./run.sh setup` does not ask for it. The window that is still fog shows and edits the same field.

Two consequences follow and are decided here so they are not rediscovered as bugs: the addition cannot switch Tersio's rules off — if it contradicts them, what the model does is the user's experiment and the mirror shows it; and an addition that makes a cleanup explode trips the guards and delivers the raw text with the note, as any guard failure does.

## What was rejected

- **Never shown.** Whoever pays for the call and chose the service should be able to read what Tersio says to it, and showing it changes nothing measured.
- **Dials only.** Leaves a user with no place for their own names, the thing a user actually reaches for first.
- **The user's own prompt, whole, per profile.** The same road as a foreign model — an experiment, never refused — but it throws away the only measured instrument Tersio has, makes the guards judge text that never read the dials, and belongs with the window. Fog on the map, not refused. *Amended 2026-12-02: its shape was settled in #145 as the **own prompt** — one per shipped prompt, never on Standard, built only when someone asks; the addition here is unchanged.*
- **Swedish only, like the dials.** A name that needs spelling needs it in both languages, and the dials' reason does not apply to the user's text.
- **One addition for both languages.** Invites the drift both prompts were written to prevent.
- **A shared list of names for the user plus a text per profile.** A third thing to explain; it can come when someone has two profiles and the same names in both.
- **Measuring shipped example additions on the bench.** This map decides and does not build (standing decision 1).
- **Asking for the addition in `./run.sh setup`.** Setup is engine and key and nothing else (ADR-0009). *Amended 2026-10-22: since #257 setup also asks which languages the user speaks, so this sentence now reads engine, key and languages; the addition is still not asked there, and this decision is unchanged.*

## Consequences

- `GLOSSARY.md` gains **Addition** and **Profile** is redefined as the five dials plus one addition per language.
- The README's cleanup paragraph says a profile is five dials plus your own addition, and that the prompt can be printed. *What is Tersio, in one sentence* (#125) writes it.
- The record gains the addition text beside the profile, and the mirror a per-profile breakdown that splits on it — lines in the spec, not built here. *Amended 2026-12-01: the breakdown splits on any change to a profile, dials too (#351).*
- The addition is the home of a user's own words at 0.x. Whether Tersio should itself hand the cleanup a list of words to expect, in a measured way, is a prompt change under the bench rule and stays accuracy work ordered by the mirror (#25, #2); *What happens to the old board* (#126) places them.
- Nothing in this ADR is built by this map. It becomes lines in the spec and, later, tickets.
