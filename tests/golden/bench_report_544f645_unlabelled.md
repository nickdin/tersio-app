# Whisper candidates, measured on this machine

3 clip(s), 12.0 s of speech in total. `transcribe` is the wall time one dictation waits; `load` is paid once at startup; `peak RAM` is the whole process at its high-water mark — interpreter, libraries and model together, which is what the machine has to find and then hold for as long as Tersio runs.

| candidate | model | load (s) | transcribe, total (s) | median per clip (s) | × realtime | peak RAM (MB) | word errors | language right |
|---|---|---|---|---|---|---|---|---|
| `kb-small` | `model/kb-small` | 3.0 | 3.0 | 1.00 | 5.0× | — | 0 of 6 (0.0%) | 3/3 |
| `stock-small` | `model/stock-small` | — | 3.0 | 1.00 | 5.0× | — | 0 of 6 (0.0%) | 3/3 |

`word errors` counts **words**, not characters: a word the model got wrong costs the same reread whether it is three letters or twelve. Capitals and punctuation are not errors — Whisper decides both for itself. **A number heard correctly but written as digits is**: `22 500` for *tjugotvåtusen femhundra* is scored wrong, because teaching the count otherwise means a number-word expander per language, which is its own place for a verdict to go quietly wrong. So the figure is an upper bound on the errors rather than the errors.

That penalty lands on the clips whose script spells a number out, and it does not land equally in each language, because the two scripts spell the same amount in different numbers of words. Measured on the number script of each set against the digit spelling every model produced: 5 errors of 20 words in Swedish, 6 of 27 in English — 25.0% against 22.2%, so it is worth about three points on that one clip and a fraction of a point over a whole language. Each model's line under *What each model heard* carries its own count, so the clip can be found and discounted rather than argued about.

## Hearing, by language

The verdict this stretch turns on is whether **one** model serves both languages, and an overall figure cannot answer it: a model can be excellent in one language and unusable in the other and still look middling added together.

| candidate | `sv` | `en` |
|---|---|---|
| `kb-small` | 0 of 4 (0.0%) | 0 of 2 (0.0%) |
| `stock-small` | 0 of 4 (0.0%) | 0 of 2 (0.0%) |

`—` means no clip in that language carried a script to score against.

## Language detection

How often the model's own guess at the language matched the label beside the clip. Split by language because detection can be sound in one and blind in the other, and split by length because short dictation is the suspected weak spot (spec #15) — a model that hears whole sentences correctly and misses every one-word command has to be visible as that.

| candidate | `sv` | `en` | under 3 s | 3 s and over | overall |
|---|---|---|---|---|---|
| `kb-small` | 2/2 | 1/1 | 1/1 | 2/2 | 3/3 |
| `stock-small` | 2/2 | 1/1 | 1/1 | 2/2 | 3/3 |

`—` means the question could not be asked of that group: no clip fell in it, or none of the ones that did was measured with detection on.

⚠ The clips under 3 s are `sv` only, so that column says nothing about the other language. Reading it as a comparison between them would be reading one language against nothing.

## What each model heard

### clip-01 — 5.0 s, read in sv

**Script he read:** hej då

- **`kb-small`** — heard **sv**, confidence 0.97 — 0 of 2 (0.0%) wrong — hej då
- **`stock-small`** — heard **sv**, confidence 0.97 — 0 of 2 (0.0%) wrong — hej då

### clip-02 — 2.0 s, read in sv

**Script he read:** god morgon

- **`kb-small`** — heard **sv**, confidence 0.97 — 0 of 2 (0.0%) wrong — god morgon
- **`stock-small`** — heard **sv**, confidence 0.97 — 0 of 2 (0.0%) wrong — god morgon

### clip-03 — 5.0 s, read in en

**Script he read:** hello there

- **`kb-small`** — heard **en**, confidence 0.97 — 0 of 2 (0.0%) wrong — hello there
- **`stock-small`** — heard **en**, confidence 0.97 — 0 of 2 (0.0%) wrong — hello there

## Not measured

These candidates produced no results — the run was interrupted, or the model would not load. Their absence is not a verdict on them.

- `kb-base` — KBLab/kb-whisper-base
- `kb-medium` — KBLab/kb-whisper-medium
- `kb-large` — KBLab/kb-whisper-large
- `stock-base` — Systran/faster-whisper-base
- `stock-medium` — Systran/faster-whisper-medium
- `turbo` — mobiuslabsgmbh/faster-whisper-large-v3-turbo
