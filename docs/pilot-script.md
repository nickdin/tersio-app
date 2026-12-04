# The trust pilot — twenty dictations, scripted

> **The two dictation keys have swapped since this pilot was run, and the twenty lines below are deliberately left as they were.** This file is a record of what was said and which key said it in August 2026, not a script to run again — rewriting the keys would falsify the record. During the pilot, `Ctrl+Space` was cleaned and `Meta+Space` was raw. **Since 2026-08-24 (GitHub issue #5) it is the other way round: `Meta+Space` is cleaned and `Ctrl+Space` is raw.** So read every "cleaned (`Ctrl+Space`)" below as the cleaned hotkey and every "raw (`Meta+Space`)" as the raw one, and press the opposite key if you ever repeat a line.

This is Phase 6's evidence, run as a controlled script rather than a week of ordinary use — Nicklas's choice, 2026-08-21. It exists so that "this dictation came back wrong" can be checked against what was meant to be said, instead of remembered afterwards. The plan's own criterion is AC14; `docs/plans/2026-08-19-tersio-v1-plan.md` § Build notes, *Phase 6*, records what this method costs.

**The lines are Swedish and they are data, not interface text.** They are written to be read aloud exactly as printed, and the messy bits in them are deliberate — see below. They are not translated, for the same reason the cleanup prompt and the evaluation corpus are not (`CLAUDE.md § Do not translate these`).

## How to run it

1. Start Tersio the normal way: `./run.sh`.
2. Open this file somewhere you can read it that is **not** the window you are dictating into — a second window, or the other half of the screen. Tersio delivers into whatever window has the focus, so click into the target window before pressing the hotkey.
3. Work down the list **in order** and do all twenty. The order is what lets line 7 be matched against dictation 7 afterwards.
4. Each line says which hotkey and which window. `Ctrl+Space` is cleaned; `Meta+Space` is raw.
5. **Read each line aloud as it is written, including the `öh`, the repeated words and the sentences that break off.** They are the point. Ordinary careful speech comes out the same whether it was cleaned or left raw, so a pilot of tidy sentences would show the two modes performing identically and would have measured nothing.
6. If a dictation goes obviously wrong, just carry on. A failure is evidence, not a reason to redo the line — and redoing it puts an extra entry in the log that no script line matches.

When you have done all twenty:

```bash
.venv/bin/python -m scripts.read_empirics --since 2026-08-21 --list
```

Paste that output back to me. I compare it line by line against this script, and what we get is a count of misheard words and a count of cleanups that changed the meaning — separately, because those two have different fixes.

## Part one — into a Claude Code prompt

Ten lines. Use any Claude Code prompt; nothing here needs to be sent, and you can clear the prompt between lines.

**1 — cleaned (`Ctrl+Space`)**
> öh, kan du kolla varför testerna failar i pipelinen, jag tror det är nåt med, med tidszonen

*Expect:* one tidy question about why the tests fail in the pipeline, possibly about the timezone. The `öh` and the repeated `med` gone.

**2 — raw (`Meta+Space`)**
> kör om den på rad hundra fyrtiotre

*Expect:* exactly that, word for word. Watch what happens to the number.

**3 — cleaned (`Ctrl+Space`)**
> lägg till en flagga som heter, vad ska vi säga, dry run, så att den bara skriver ut vad den skulle göra istället för att göra det

*Expect:* a clean instruction to add a `dry run` flag that prints instead of acting. The *vad ska vi säga* should be gone; the English term `dry run` should survive.

**4 — raw (`Meta+Space`)**
> git rebase interactive head tilde tre

*Expect:* exactly what you said, in Swedish spelling of the English words if that is how it was heard. This one is here to see how badly the English command words come back — it is allowed to fail.

**5 — cleaned (`Ctrl+Space`)**
> skriv om den här funktionen så att den inte, alltså den ska inte kasta ett undantag när filen saknas, den ska returnera en tom lista istället

*Expect:* one sentence: rewrite the function to return an empty list rather than raising when the file is missing. The self-correction smoothed away, the meaning unchanged.

**6 — raw (`Meta+Space`)**
> öh, vänta, jag menade den andra filen

*Expect:* the `öh` and the `vänta` still there. Raw means verbatim, so if they are missing something is wrong.

**7 — cleaned (`Ctrl+Space`)**
> dom här två filerna ska slås ihop till en, och dom gamla ska tas bort

*Expect:* `dom` resolved — the first is `de`, the second `de`. This is what the Swedish cleanup prompt was tuned for.

**8 — raw (`Meta+Space`)**
> lägg den i mappen tersio snedstreck scripts

*Expect:* verbatim. Whether `snedstreck` stays a word or becomes a slash is a finding either way — say which it did.

**9 — cleaned (`Ctrl+Space`)**
> jag vill att den, öh, att den frågar en gång och sen kommer ihåg svaret, så man slipper klicka varje gång man startar

*Expect:* one sentence about asking once and remembering the answer. The `öh` and the restart gone.

**10 — raw (`Meta+Space`)**
> Anthropic, Obsidian, KWrite, Konsole

*Expect:* four product names, spelled as products rather than as Swedish words. Say which of the four came back wrong.

## Part two — into an Obsidian note

Ten lines, in a scratch note in whichever vault you prefer — the test vault is fine and is the safer one. Obsidian has never appeared in the dictation log, so this half is also the first evidence that delivery into it works at all.

**11 — cleaned (`Ctrl+Space`)**
> anteckning från mötet med, öh, Tilda i tisdags: hon vill ha rapporten före den femtonde

*Expect:* a tidy note line. Watch the name and the date.

**12 — raw (`Meta+Space`)**
> att göra: boka om tandläkaren, den var ju klockan kvart över nio på fredag

*Expect:* verbatim, including `ju`. The time is the thing to check.

**13 — cleaned (`Ctrl+Space`)**
> tanken är att, alltså, att man ska kunna diktera direkt in i vaulten utan att öppna nåt annat program överhuvudtaget

*Expect:* one sentence, the doubled `att` and the `alltså` gone, `vaulten` surviving as the word you use.

**14 — raw (`Meta+Space`)**
> på lördag åker vi över till Åse och äter räksmörgås

*Expect:* verbatim. This line is here for å, ä and ö specifically — every one of them has to survive the trip through the clipboard.

**15 — cleaned (`Ctrl+Space`)**
> jag måste komma ihåg att, att kolla om, om vi ens har någon backup av det där innan vi drar igång

*Expect:* one clean sentence; both stutters gone; `backup` kept.

**16 — raw (`Meta+Space`)**
> handla: mjölk, ägg, smör och, öh, kanske lite kaffe också

*Expect:* verbatim, `öh` included.

**17 — cleaned (`Ctrl+Space`)**
> det var, hur många var det, tjugotre stycken förra veckan och nu är det nere på fyra

*Expect:* the interjected question gone, both numbers intact. A cleanup that changes a number is the worst thing this pilot can find, so read those two carefully.

**18 — raw (`Meta+Space`)**
> han sa ordagrant: det här kommer aldrig att fungera

*Expect:* verbatim, and this is why raw mode exists — a quote must not be tidied.

**19 — cleaned (`Ctrl+Space`)**
> vi kunde ju, nej förresten, vi tar det på torsdag istället för onsdag, klockan halv tre

*Expect:* the abandoned start dropped, and **Thursday at 14.30** — not Wednesday. If the cleanup keeps the first, discarded plan, that is a meaning change and it is the most valuable defect in the whole script.

**20 — cleaned (`Ctrl+Space`)**
> sammanfattningsvis så tycker jag att, öh, att vi kör på det här upplägget men att vi tar en ny titt på det i, säg, november

*Expect:* one sentence, `november` intact, the hedging `säg` allowed to go.

## What to tell me afterwards

Three things, and the third is the one the whole plan is measured against:

- The output of the `read_empirics` command above.
- Anything you noticed while running it that the log cannot see — a delivery into the wrong window, a notification that did or did not appear, a wait that felt too long.
- **Do you still reread every dictation before you use it?**
