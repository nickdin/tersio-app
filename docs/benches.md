# The benches

Two scripts measure the two choices Tersio makes for you: which Whisper models hear you best, and which cleanup is worth having. Both run on your own voice and your own dictation, and `clips/` and `bench/` are gitignored for that reason.

## Which Whisper models

Which Whisper models Tersio uses is decided on this machine, on your own
voice, rather than inherited. The recorder puts a short script on screen, you
read it out loud, and the script is stored beside the audio as the yardstick,
along with the language you read it in. Every candidate model then transcribes
the same clips:

```bash
.venv/bin/python -m scripts.record_clips                  # Swedish; clips land in clips/
.venv/bin/python -m scripts.record_clips --language en    # English, into the same directory
.venv/bin/python -m scripts.bench_models --language auto  # writes bench/report.md
```

The report puts load time, transcription latency and memory in one table, and
every model's transcription of every clip underneath it, next to the script
that was read. The numbers decide nothing on their own — the point is to see
which words each model got wrong.

Both languages share one clips directory, so one bench run produces one report
with both in it — which is what the table above was read off.

`--language auto` also measures the second thing the report carries: which
language each model thought it was hearing, and how sure it was. That is scored
against the language beside each clip and shown as `language right` in the
table. Leave the setting at a fixed language and Whisper skips detection
altogether, answering with the setting and a confidence of 1.0 whatever was
said; the report refuses to print that number and says the run was locked.

Changing `--language` re-measures every candidate rather than resuming, because
a locked run and a detecting one are different measurements. The results file
keeps both, and the report shows both: it has **one section per `--language`
setting** the file holds (`auto` first, then the locked ones), each headed with
what the setting means. Inside a section the newest record per candidate and
clip wins, and a record written before the setting was recorded counts as `sv`.
A candidate appears only in the sections it has records for, so a later locked
run never hides an earlier detecting one.

The recorder writes each clip's language beside it. A clip recorded before it
did — anything from before 2026-08-22 — carries no label, so no detection is
scored against it; the report names those clips and the one-line command that
labels one (`printf 'sv\n' > clips/clip-01.lang`).

The scripts are in `scripts/clip_corpus.py`. Editing one after clips have been
recorded from it invalidates those clips, because the stored script is what the
transcriptions are judged against; add a new script instead.

## Which cleanup

The same clips answer a second question: which **cleanup** to use. A cleanup
variant is a profile, a system prompt, a word list, a cleanup model, and which
model's transcription it is fed. `scripts/bench_cleanup.py` runs several of them
over transcriptions that already exist — no model is loaded and nothing is
re-recorded — and compares them:

```bash
.venv/bin/python -m scripts.bench_cleanup --dry-run   # says how many API calls, makes none
.venv/bin/python -m scripts.bench_cleanup             # makes them; writes bench/cleanup-report.md
```

**It costs money**, unlike the model bench: every variant sends every
transcription to the cleanup provider. So it always says how many calls it is
about to make before making any, and a run that is interrupted and restarted
does not pay again for what it finished.

The report never ranks on word errors alone. Beside them it counts, per variant,
**numbers whose value changed**, **words the cleanup invented** and **content it
dropped** — because a cleanup that turns obvious damage into plausible damage
scores better on words and is far worse to live with. What this bench means by a
good cleanup is written down in `docs/cleanup-bench.md`, and it is not edited
while chasing a number.

Every case carries a `split` of `tune` or `holdout`. Variants are developed
against the tuning cases and **confirmed** on the held-out ones; a variant that
improves on tuning and not on held-out is reported as *not confirmed*, in those
words. The bench cannot move a case between splits.

`clips/` and `bench/` are gitignored: they hold your voice and your dictation.
