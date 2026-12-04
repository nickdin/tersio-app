# What the cleanup bench means by a good cleanup

Written 2026-08-27 for GitHub issue #26. This is the committed definition the cleanup bench measures against. It is not edited while chasing a number: whatever proposes a change to the cleanup must not be able to move the standard it is judged by. A change to this file is a commit of its own, with its own reason, and the reason belongs here rather than in the commit message alone.

What runs the measurement is `scripts/bench_cleanup.py`; what renders it is `scripts/bench_cleanup_report.py`; what a *variant* is lives in `scripts/cleanup_variants.py`. This file is what those three are for.

## The short version

A good cleanup returns the same sentence, tidied. Every number means what it meant, every word was either in the speech or is a spelling of something that was, and nothing the speaker said has gone missing. A cleanup that reads better and says something else is the worst outcome available, because nobody rereads a sentence that looks fine.

So the bench never ranks on one number. It reports four, and a variant that lowers the first while raising any of the other three is not an improvement.

## What a run varies

A **variant** is one complete way of cleaning: a profile, a system prompt, a word list, a cleanup model, and which transcribing candidate's output it is fed. Change any of those five and it is a different variant, measured separately and paid for separately.

They are written in `bench/cleanup-variants.json`, which is gitignored because a candidate prompt is an experiment and the word lists are drawn from Nicklas's own speech. Any axis may be given a list, and the run expands the cross-product — writing five variants by hand to answer "does the word list help both prompts" is how a comparison ends up missing a cell.

```json
{
  "prompts": { "repair": "<a candidate Swedish system prompt>" },
  "word_lists": { "vocab": ["Anthropic", "Obsidian", "KWrite", "Konsole"] },
  "profiles": { "Fri": { "freedom": 2 } },
  "variants": [
    { "name": "prompts", "prompt": ["shipped", "repair"], "word_list": [null, "vocab"] },
    { "name": "models", "candidate": ["kb-small", "stock-small"] }
  ]
}
```

`"shipped"` means Tersio's own prompt, assembled from the profile — the baseline everything is compared against. With no file at all the run measures that baseline alone, so the first run measures something rather than explaining a format.

`"shipped-at-standard"` means the same prompt with every dial at Standard, whatever the variant's profile says; the profile's additions still go under it. It exists because a dial sentence reaches a prompt only once this bench has measured it (ADR-0011): `"prompt": ["shipped", "shipped-at-standard"]` under a profile with one dial moved measures what that dial's text does, and for English the second is, byte for byte, the prompt as it stood before the dials reached English (issue #297). Neither name may be given to a prompt in the file. `--language en` measures and reports only the clips heard in English; a clip with no language belongs to no run that names one.

**Prompts under test are Swedish and stay Swedish.** Tuned prompt text is data, not interface text (`CLAUDE.md` § Do not translate these).

**A case is the transcription Tersio would really produce for the variant's candidate** (issue #303, decided 2026-11-01). The language-detecting candidates — the `stock-*` models and `turbo` — are fed their detecting run, the model bench's `language_setting: auto`. The Swedish fine-tunes, the `kb-*` models, are fed their Swedish-locked run, `sv`, because Tersio loads its Swedish model locked to Swedish. Among the records of that setting the newest wins; a record with no `language_setting` counts as `sv`, the model bench's rule. A later run of the other setting never replaces the case, so a Swedish-forced re-run of `stock-small` can no longer hide the English clips. The rule is in `scripts/bench_cases.py` and which candidate detects is `Candidate.detects_language` in `scripts/bench_candidates.py`; the run and the report both ask them.

**A clip with no record of the setting its candidate needs is skipped, and the run says so.** Every variant's line in the announcement ends with how many clips were skipped for that reason. A candidate the line-up does not know is refused by name, because which setting it runs under cannot be guessed.

**A run refuses when nothing can be measured, and skips a variant only because of `--language`.** Decided by Nicklas on triage of GitHub issue #307, 2026-11-01, on top of #303; it is the rule, not a tweak made to chase a number. A variant whose candidate has no record of the setting it needs has no case, and the run exits with failure before any call, `--dry-run` included. A variant that has cases but whose cases `--language` removed is different: a `kb-*` candidate is fed its `sv` run, so under `--language en` it always has none. It is skipped, and the announcement names it as skipped for that language with its candidate and the setting looked for, while the other variants are measured. When **no** variant has a case, the run refuses over every variant, whatever the reason. The refusal message names each variant, its candidate, the `language_setting` it looked for and the `--language` given. One function decides which is which, so `--dry-run`, the real run and the announcement agree. `nothing left to measure` is kept for a variant whose cases all exist and are all measured; it used to be printed for both, and a finished job and a job that measured nothing read the same. `--report` measures nothing, so it is not refused.

**A score made on another transcription is marked, never re-measured.** A cleanup record whose `raw` differs from the text the rule picks today for its candidate and clip is marked *fed an older transcription* under *What each variant returned*, and the report counts them above the table. The table still counts them as they were measured; paying again for them is a decision of its own. A score with no record of the right setting to differ from, or no candidate to compare by, is not marked.

**The resume is by fingerprint, not by name.** A candidate prompt edited by one word is a different variant and is measured again; a variant that was only renamed is not. A resume that keyed on the name would report yesterday's prompt's numbers under today's prompt — the exact failure this bench exists to catch in the cleanup. The report follows the same rule: every record of one fingerprint is one row, under the name its newest record carries, so a variant renamed between draws is not split across two names.

**A cleanup that failed is recorded, not retried.** The call was made and the guard fired, or the provider refused after taking the request; it was paid for either way. `--retry-failures` is there for the case where the failure was the network rather than the variant, and it pays for those cases a second time.

## The four measures

### 1. Word errors — an upper bound

How many words the cleaned text got wrong against the script Nicklas read from, counted by `scripts/wordscore.py`: Levenshtein distance over words, capitals and punctuation ignored.

It is deliberately pessimistic. A number heard correctly and written as digits — `22 500` for *tjugotvåtusen femhundra* — is counted wrong, because teaching the scorer otherwise means a number-word expander per language and that expander is a new place for a verdict to go quietly wrong in the direction of flattering a model. So the figure is an **upper bound on the errors, not the errors**. Every variant reads the same scripts, so the comparison survives.

A clip with no script scores nothing rather than scoring zero. An invented denominator reads as a measurement.

### 2. Changed quantities — a lower bound

A number, time, date or amount whose **value** differs between the raw transcription and the cleaned text. Counted by `scripts/cleanup_changes.py`, which reads the quantities themselves with `tersio/quantities.py`.

**The reading moved out of the bench on 2026-08-27, and that is on purpose.** GitHub issue #24 put the same comparison on the live dictation path: a dictation whose numbers moved is delivered as normal and marked in the box. The guard and this column are one question asked twice, and a number word the table cannot read blinds both of them for the same reason — so there is one table, and it sits on the app's side where the guard can reach it. Nothing else about what this column counts changed.

This is the most dangerous thing a cleanup does and it is why the bench exists. GitHub issue #24 is the recorded case: *halv tre* came back as *halv tio*. The sentence still reads perfectly. Nothing about it invites a second look.

It is a **lower bound**, and in the opposite direction from the word count. The comparison covers the quantities it can read, and its number-word table is small — Swedish and English numerals to twenty, the tens, hundred, thousand, million. A quantity spelled in a way the table does not know is invisible. **A count of zero means none was seen, not that none happened.**

Two deliberate decisions inside it:

- `ett`, `en` and `one` are read as quantities only next to a unit or a clock word. They are also articles, and rewriting an article is the one edit the cleanup is explicitly allowed to make.
- A value lost *and* a value gained is one change, not two. *halv tre* → *halv tio* is one wrong time.

### 3. Invented words

A word in the cleaned text that is in neither the raw transcription nor the script. Reported as a count and as the words themselves.

This is the failure the tuned prompt's invariant rules already forbid, and it was found on roughly one dictation in ten in the 164-dictation pass those rules came from. A candidate prompt that loosens them brings it straight back. The corpus cases `c1-*` in `tests/cleanup_corpus.py` are that failure turned into fixtures.

Where a clip has a script, a word the cleanup put back that the speaker genuinely said counts as a **repair**, not an invention — only the script can tell those apart. Where a clip has no script, every word the raw did not have is counted as invented. That is the pessimistic reading, and the report says which one it made.

### 4. Dropped content

A word that was in the raw transcription and is in the cleaned text **not at all**. Fillers and repetitions are both excluded: removing them is the cleanup's job. Fillers by a list in `scripts/cleanup_changes.py`; repetitions by asking whether *any* copy of the word survived rather than whether every copy did.

A run of **three or more** dropped words in a row is reported separately as a **dropped clause**. Three because one or two words gone is nearly always the tidying that was asked for, and three consecutive content words is the shortest thing that reads as a statement the speaker made. That threshold is part of this definition; moving it is a commit with a reason.

The filler list is short on purpose, and it is safe in one direction only. A filler missing from it is reported as dropped content — a false alarm a reader dismisses. A real word added to it would hide a real loss, so nothing goes in it that can carry meaning on its own.

## Ranking

The report's verdict column compares each variant against a baseline: the shipped prompt with no word list, which is the instrument Tersio has today. When that plain shipped prompt was asked for and nothing measured holds it, the report says so in one line above the table and names the variant standing in as the baseline.

- **more damage** — this variant changed more numbers, invented more words or dropped more clauses than the baseline. Said **whatever the word errors did**. Obvious damage traded for plausible damage is the finding this bench was built for, and it is not a win.
- **better** / **worse** / **same** — the word errors moved and the damage did not go up.
- **—** — the comparison could not be made, because one side had no scored case on that split. Never printed as "no change": an unmade comparison and a comparison that found nothing look identical in a table and mean opposite things.

**A verdict says how many cases each side scored, when the two differ.** Three of the four measures are absolute counts — changed numbers, invented words, dropped clauses — and none of them is divided by anything. A variant whose cleanups failed on half its clips therefore had half the opportunity to do damage, so its damage counts are lower for a reason that is not an improvement and the **more damage** sentence goes quiet for it. The error rate is divided, but by the reference words of the cases that came back, so it too describes a different set. The `failed` column already says how many failed; the verdict says how few the comparison rests on, because the verdict is the sentence a reader acts on.

The verdict **qualifies** and the confirmation **refuses**, and the two are different jobs. Refusing in the verdict cell would throw away the only evidence a half-failed run produced, and a half-failed run is worth looking at. "Confirmed" is a promise that the improvement survived cases the variant was not developed against; a variant that scored fewer of them has shown a smaller experiment rather than a survival, so it is reported as **not confirmed**. Added 2026-08-27 for GitHub issue #88.

## Repeats and the spread

Added 2026-10-30 for GitHub issue #295. A new rule Nicklas decided at triage, not a number being chased; the sections above are unchanged by it.

A **draw** is one cleanup of one clip by one variant. A cleanup model does not answer the same way twice, so with one draw per clip a difference of one or two invented words between two variants cannot be told from the spread of a single variant across runs — issue #25's two near-identical runs disagreed on `clip-36`, *teknisk skuld* against *tekniskull*. `--repeats N` asks for N draws of every variant on every clip, and pays only for the draws still missing: asking for 5 after a run of 3 makes 2 more per clip, asking for 3 after 5 makes none. Each record carries its draw number; a record written before repeats existed has none and is draw 1, so earlier results are the first draw of their cell and are not paid for again. **The draw is not part of the fingerprint**: the fingerprint says whether two records came from the same prompt, and a draw that changed it would hide every draw but the newest. A failed draw is that draw's result, as a failed cleanup always was, and `--retry-failures` measures failed draws again.

**The table, its verdict and the confirmation are draw 1's.** A report over single-draw results is what it was before repeats existed, and a report with repeats stays comparable with earlier ones. The texts under the table are draw 1's too.

**When any variant has more than one draw, the report adds the spread**: per variant and split, each draw's damage — changed numbers, invented words and dropped clauses added together, the same measures as the verdict's — with the lowest and highest, and the lowest and highest word-error rate. Beside each variant other than the baseline it gives a **spread verdict** on damage:

- **more damage, beyond the spread** — the variant's *lowest* draw did more damage than the baseline's *highest*;
- **less damage, beyond the spread** — the variant's *highest* draw did less damage than the baseline's *lowest*;
- **within the spread** — the two ranges overlap, so the difference is no larger than what one variant does from one run to the next;
- **—** — one side has no scored draw on that split.

**The spread verdict sits beside the verdict above, never in place of it.** It says how many draws each side rests on, and adds the case counts when one draw scored fewer cases than another, for the reason a verdict names differing case counts: a draw whose cleanups failed had fewer chances to do damage. A draw whose every case failed is shown as `—` and counted in no range. Only the lowest and highest are reported — no mean, no interval, no test of significance.

## The splits

Every case carries a **split**: `tune` for cases a variant may be developed against, `holdout` for cases kept back to confirm it. The report prints the two columns side by side and never blends them.

A variant that improves on the tuning cases and not on the held-out ones is reported as **not confirmed**, in those words. Reporting it as a smaller win is how a memorised improvement gets shipped. Holding cases back is also what catches the three ways a bar quietly moves while the score climbs — a threshold lowered, an expected output edited, a case dropped — because all three look identical to progress from inside the loop.

**Where a split is stored, and why there:**

| cases | where the split lives | committed? |
|---|---|---|
| the clips Nicklas recorded | `clips/<clip-id>.split`, beside the audio | no — `clips/` is gitignored, it is his voice |
| the cleanup corpus | a `"split"` key on each entry in `tests/cleanup_corpus.py` | yes — the entry's text is already committed there |

Beside the case, never computed at run time. A rule applied at run time moves a case to the other side the moment the rule, the case order or the case count changes.

**The bench cannot move a case between splits.** `scripts/cleanup_splits.py` has no write path, and `tests/test_cleanup_splits.py` reads every bench module as text and fails if one grows one. Changing a split is a commit of its own with its own reason.

**How the corpus's 44 were assigned, 2026-08-27:** every fourth entry in file order, giving eleven held out — a quarter. Stated as a rule so it can be checked rather than trusted, and because the categories sit in contiguous blocks it spreads the held-out cases across them rather than taking a whole category out of sight. It is how the first 44 were assigned, not a function to re-run: a case added later gets its split chosen by a person.

**Two corpus cases were changed on 2026-11-30, before publication** (GitHub issue #358, with Nicklas's yes): real people's and a real government agency's names were swapped for invented ones of the same shape, and nothing else in either case moved — not its split, its checks or its other words — except the note that names the name.

| case | still tests | what replaced the real name |
|---|---|---|
| `tal-3` (holdout) | two short first names, lower-cased by Whisper, that the cleanup should capitalise and nothing else | `elis`, `melker` |
| `whisper-1` (tune) | a compound agency name split in two, which the cleanup may join. Weaker than before: the real agency was a split Whisper actually made, and a name the model knows pulls harder toward joining than an invented one does. The case's checks never tested the join, so its scores are not affected | `trygghets kassan` |

A result measured before that date was measured on the old text, so a comparison across the date compares two different sentences for these two cases. The clip scripts in `scripts/clip_corpus.py` had the same swap, and **those scripts no longer match the clips already recorded from them**: the audio still says the real names. Each clip is scored against its own `.txt` beside the audio, which still holds what was said, so clip scores stay correct. The word-list bench (`scripts/bench_vocab.py`) is affected, though: its list now names the invented words, which the old clips do not contain; that module says what this does to a result.

**How the 24 clips were assigned, 2026-10-02:** by Nicklas, six held out as three sentences recorded in both languages — the invoice (`clip-17`, `clip-35`), the dry-run flag (`clip-21`, `clip-31`) and the government agency (`clip-19`, `clip-37`) — and the other 18 `tune`. Whole sentences rather than single clips, so a word list or prompt tuned on one language's recording of a sentence is never judged on the other's. Every Swedish clip had already been seen by the repair-prompt experiment of 2026-08-23 (GitHub issue #25), so for that one variant the Swedish held-out clips are not unseen. A clip recorded later gets its split chosen by a person; the report names any clip without one.

**A clip is scored by its `.split` file as it is when the report renders** (decided by Nicklas, 2026-10-30, GitHub issue #292). Each result record also stores the split the clip had when it was measured, and keeps it as history. A split written after measuring therefore counts at the next `--report` without paying to measure again, and every variant is scored on the same split for the same clip. Moving a clip after seeing results moves its past verdicts with it, so the report names every clip whose split changed since it was measured, with both splits. A mistyped `.split` file stops `--report` with a message naming it, as it stops a measuring run.

**A case with no split is scored in neither column.** Putting it in `tune` by default would grow the tuning set silently; putting it in `holdout` would let a case nobody chose decide a verdict.

**Where new cases come from.** `.venv/bin/python -m scripts.propose_cases <record>` reads a dictation record and prints a candidate corpus entry for every dictation judged `edited` or `wrong`, to standard output or to a file under `bench/`. A candidate carries no `split` — assigning one is a person's commit — and it is never written into `tests/` or committed by the command. An edited dictation's `expected` is the sentence the user typed, a candidate for the right answer; a thumbs-down has none, and the reviewer writes it.

## The guards

Every variant's output goes through `tersio/cleanup.py`'s `_check_output_guards`, exactly as a real dictation does — ALL CAPS, length explosion, token divergence. **A guard that fires is a result about the variant**, recorded as a failure on that case and counted in the report's `failed` column. It is never loosened to let a candidate prompt through: a candidate that trips a guard would trip it for Nicklas too, and measuring it with the guard off measures something Tersio would never deliver.

The guards' thresholds scale with how much freedom the prompt was given. For the shipped prompt that is `tersio.cleanup.guard_freedom` — the same call a real dictation makes, which since issue #297 is the profile's freedom dial in both languages; until then English was held to freedom 0, because the dials did not reach its prompt, and this sentence said so. A **candidate** prompt is fixed text that never read the dials, so there is nothing to derive from: it is judged at the profile's own `freedom`, and so is `shipped-at-standard`, so that beside `shipped` under one profile the guards are equal and the prompt is the only difference. The consequence is worth stating — a candidate prompt measured under a profile with `freedom: 3` is judged by the loosest thresholds there are, and a variant that only passes because of that is a variant whose profile was doing the work.

## What this bench does not measure

- **Cost in money.** The report counts API *calls*, because what a call costs depends on the model and the length of the dictation. A figure in kronor would be a number nobody measured.
- **Latency.** The seconds each call took are recorded, but a bench run is not a dictation and the number says more about the network that afternoon than about the variant.
- **Whether Nicklas likes the result.** The four counts narrow the field. The report prints every cleaned text beside its raw and its script underneath the table, because the last comparison is his and a number cannot make it.
- **The corpus cases.** The bench cleans recorded clips, not `tests/cleanup_corpus.py`. The corpus carries splits because the corpus harness and the word-list work in GitHub issue #25 need them; the report counts them so an entry that lost its marker is visible.
