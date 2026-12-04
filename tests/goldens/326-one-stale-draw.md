# Cleanup variants, measured on his own clips

## The splits

`clips/`: 1 tuning, 0 held out, 0 with no split recorded.

A variant is developed against the tuning cases and **confirmed** on the held-out ones. A case with no split is scored in neither column — it is listed so somebody assigns it, not absorbed into the set that flatters the variant. Nothing in the bench can move a case between splits; that is a commit of its own, with its own reason.

## The comparison

`word errors` is what the model got wrong against the script Nicklas read — an **upper bound**, because a number heard right and written as digits is counted wrong (`scripts/wordscore.py`). The other three are **lower bounds**: they count what this bench can see, and a quantity or an invention it cannot read is missing rather than absent (`docs/cleanup-bench.md`).

⚠ 1 score(s) were cleaned from a transcription the bench would not pick now, marked *fed an older transcription* under *What each variant returned*. They are counted in the table as they were measured, not measured again (`docs/cleanup-bench.md`).

| variant | prompt | words | tune: word errors | tune: numbers changed | tune: invented | tune: dropped clauses | holdout: word errors | holdout: numbers changed | holdout: invented | holdout: dropped clauses | failed | verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `baseline` | `shipped` | `none` | 0 of 4 (0.0%) | 1 | 0 | 0 | — | — | — | — | 0 | *baseline* |

**More damage beats fewer errors.** A variant whose verdict says *more damage* changed more numbers, invented more words or dropped more clauses than the baseline. That is worse even when its word errors fell: obvious damage a reader catches has become plausible damage a reader does not.

**Not confirmed** means the tuning clips improved and the held-out ones did not. Do not ship it on the tuning number.

**A verdict naming two case counts was measured on two different sets.** A variant whose cleanups failed on some clips has fewer chances to change a number, invent a word or drop a clause — so its damage counts are lower for a reason that is not an improvement, and the `more damage` sentence goes quiet for it. The `failed` column says how many; the verdict says on how few the comparison rests. An improvement measured on a smaller held-out set is **not confirmed**.

## What each variant returned

### clip-01 — tune

**Script he read:** vi ses halv tre
**Raw:** vi ses halv tio

- **`baseline`** — 0 word error(s) — **1 number(s) changed** (10 → 3) — ⚠ *fed an older transcription* — Vi ses halv tre.
