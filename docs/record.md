# The record

Everything Tersio writes down about your dictations, where it sits, and what each field means. Nothing depends on any of it: delete it whenever you like.

## Where it is

- **The record file:** `~/.local/state/tersio/empirics.jsonl`, one JSON line per dictation. It holds the text: what Whisper heard, what the cleanup returned and what you changed it to in the box. **It has no limit: Tersio never deletes a line of it, so the text is kept until you delete it** (*Deleting it*, below). The file is mode 600 in a directory that is mode 700, and it is nowhere near the repository.
- **The audio:** `~/.local/state/tersio/audio/`, one ordinary WAV per dictation in both modes, named after the timestamp of the record line it belongs to (`20260823T190341.994+0200.wav`). It is what makes a bad dictation something you can listen to rather than remember. Same permissions as the record file. It is bounded: nothing older than 90 days and never more than 1 GiB (about 30 days of heavy use), oldest deleted first. Both bounds are enforced when Tersio starts as well as after every dictation. `tersio/audiostore.py` has the arithmetic.
- **The mirror page:** `~/.local/state/tersio/mirror.html`, the page that *How often Tersio gets it right…* in the tray menu writes. Besides its counts it holds **the text of every edited and thumbed-down dictation** in the record: what was heard, what the cleanup made of it and, for an edited one, what you changed it to. It holds the same for every edited and thumbed-down revision: the picked-up text, the instruction and the revised text. It is a second copy of that text, mode 600 like the record file. It is rewritten when you open the mirror again and stays on disk in between, so deleting the record file does not remove it.

Tersio's own log lines, in the terminal or the system journal, are a different thing from this record. They keep your dictated words out, with exceptions: [the README](../README.md) says where they can still appear.

The record exists to answer one question with counts instead of impressions: how often does a dictation come back wrong, and in which way ([ADR-0006](adr/0006-the-record-is-a-mirror-the-user-reads-not-a-learning-set.md)). `./install.sh --remove` leaves the record alone ([ADR-0009](adr/0009-tersio-installs-from-its-source-folder-with-one-script-and-never-reaches-past-it.md)).

## Deleting it

Choose **Quit** in the tray menu first: a running Tersio can still have a judgment to write, which would start a new record file. Then delete the text, both copies of it:

```bash
rm -f ~/.local/state/tersio/empirics.jsonl ~/.local/state/tersio/mirror.html
```

The recordings are in `~/.local/state/tersio/audio/`; delete that folder too if you want the voice gone before its limits remove it. The next dictation starts a new record.

## One line per dictation

The authority for every field is `tersio/emplog.py`'s `write_entry`, whose docstring says why each one is there. In short:

| Field | What it holds |
|---|---|
| `timestamp` | When the line was written. |
| `mode` | The delivery mode the dictation ran in (no hotkey chooses `translated` until issue #299, and a command-line run presses none): `cleaned`, `raw` or, since issue #298, `translated`. The *intended* mode: a cleaned dictation that fell back to raw is still `cleaned`, and `outcome` says it fell back. A translated dictation keeps the cleaned outcome names (`boxed_cleaned` and the rest); `mode` and `target_language` are what tell it apart. |
| `outcome` | What happened. The vocabulary is `tersio.pipeline.OUTCOMES`: `boxed_cleaned`, `boxed_raw`, `boxed_fallback_raw`, the `pasted_*` and `clipboard_*` ones, `fallback_raw`, `undelivered`, `empty`, `transcription_error` and `no_cleanup_key`. |
| `raw_text` | What Whisper heard. `null` when transcription failed. |
| `cleaned_text` | What the cleanup returned. `null` in raw mode and whenever cleanup produced nothing usable. |
| `profile` | The cleanup profile in force: its name, five dials, both additions and its `id` (the profile's identity, text or `null`) as they were at this dictation. `null` in raw mode. It says which profile was active, not always which dials shaped the text: until the English dial sentences of issue #297 reached Tersio, English was cleaned by a fixed prompt the dials did not reach, so an English line from before that was shaped by none of them. The line itself does not say which side it falls on; the dictation's time against the day that change was pulled does. |
| `cleanup_provider`, `cleanup_model` | Who the text would have gone to, and which model. `null` in raw mode. They say who it *would* have gone to, not who saw it: `cleanup_s` is what separates the two. |
| `whisper_model` | The model that produced the **delivered** text. A Swedish dictation is heard twice and recorded once. |
| `language`, `confidence`, `detected` | The language Whisper reported, how sure it was, and whether it was worked out from the audio at all. `detected` is recorded rather than inferred from a missing confidence. |
| `audio_duration_s`, `transcribe_s`, `cleanup_s` | Seconds of speech and how long each step took. `null` for a step that did not run. |
| `audio_peak` | The loudest sample, 0.0 to 1.0. A quiet microphone and a misheard word look the same without it. |
| `target_window`, `delivered_window` | The window spoken into and the window focused at delivery. `target_window` is filled on both roads, since the window is read at every key press. `delivered_window` is filled only when `paste_into_focused_window` is on; on the default road (the box) nothing compares the windows, so it is `null`. They differ exactly when the focus guard fired, for pasted dictations only. |
| `fallback_reason` | Why cleanup was skipped, when it was. A language with no cleanup prompt carries `tersio.cleanup.NO_PROMPT_REASON`, which is a decision rather than a failure. |
| `numbers_changed` | The number-and-time guard. `true` fired, `false` ran and found nothing, `null` never ran. The three are not interchangeable. |
| `target_language` | The language the delivered text is a **translation into**: `en` for a Swedish dictation spoken on the translate key whose translation the cleanup returned (set before delivery, so an `undelivered` line, where the clipboard refused the text, still says `en` beside the translation in `cleaned_text`), `null` on every other line (issue #298). `null` for raw and cleaned lines; for English spoken on the translate key, which is cleaned and not translated; and for a translated-mode dictation that delivered the raw Swedish because the cleanup failed or the language had no prompt. It says what the delivered text *is*, where `mode` says what was asked for. `language` still holds the language heard (`sv`). A line written before the field existed has no such key, and reads as `null`. |
| `microphone_lost_after_s` | Seconds of audio the recorder kept when the microphone went silent mid-dictation (issue #245); `null` when it stayed, and on a line from the code before issue #398, which has no such key at all. A kept tail too short to show (under half a millisecond) is written as `0.001`, never rounded to `0.0` (issue #436). **`0.0` means the microphone sent only exact zeros from its first sample, at any length** (muted, or not yet connected; issue #437): the dictation is `empty` with `audio_peak` and `audio_duration_s` `null`, like one where nobody spoke, and this field is what tells the two apart. The user saw "The microphone sent no sound at all" instead of "Nothing was heard". |
| `allowed_languages`, `substituted_from`, `substituted_from_confidence` | The language rule and what it did: the set in force, the language first heard when it was outside the set, and how sure the refused guess was. |

## One judgment per dictation

Every dictation ends in one judgment, written as a **second line** that points at the dictation's own line; the dictation's line is never rewritten. A judgment given later is a further line (see *A judgment can come late* below), so the last line says what it ended as. Its fields are `kind` (always `verdict`), `dictation`, `verdict`, `reason`, `edited_text`, `took_part` and `timestamp`, and, on a late judgment only, `late`, and, on the `never_shown` line of a revision that was pasted over the marking only, `pasted` (`true`). The verdicts:

| Verdict | Meaning |
|---|---|
| `copied` | Taken out of the box unchanged. |
| `edited` | Changed in the box and then copied. Deliberately not called a correction: Tersio may have misheard or you may have changed your mind, and the record cannot tell which. |
| `wrong` | Thumbs-down, from the box's button or `Ctrl+Alt+B`. |
| `unjudged` | A newer dictation replaced its box, or you dismissed it. |
| `never_shown` | Never put in front of you to judge: pasted, or put on the clipboard by any road. It is filed late, when the next dictation is recorded or Tersio quits, so that `Ctrl+Alt+B` on a pasted dictation still judges it first. |

An empty dictation, a transcription error and a cleaned dictation with no key get no judgment: no text reached you to judge. A partial copy (a copy key with something selected) copies the selection, leaves the box up and sets `took_part` on whichever judgment is written later.

There is no thumbs-up. Copying an unedited sentence already says it was right.

### A judgment can come late

A judgment can be given or changed while the dictation is fresh, and never after. A **late judgment** is a further verdict line for the same dictation, with the extra field `"late": true`; the first line is never edited, and both stay in the record. **A line with no `late` field is not late**, so every line written before the field existed reads as it always did and nothing was migrated. The field is written only when it is true, never as `false`.

The hour is counted from the dictation's own `timestamp`, not from when its first judgment was written or its box closed. What may move, by the judgment the dictation holds now:

| Holds now | May move late to |
|---|---|
| `copied` | `edited`, `wrong` |
| `edited` | `edited` (a newer edit), `wrong` |
| `unjudged` (a dismiss included) | `copied`, `edited`, `wrong` |
| `never_shown` | `wrong` |
| `wrong` | nothing: a thumbs-down is final |

A reader takes the last verdict line for a dictation as its judgment, as it always did. The mirror counts the dictation once, under that judgment, says how many of the counted judgments came late, and marks a late *edited* or *thumbs-down* row in its list. The rule is `tersio/verdict.py`'s `late_move`, with the sixty minutes as `LATE_WINDOW`; nothing else holds a copy of either.

## Reading it back

```bash
.venv/bin/python -m scripts.read_empirics                     # counts, whole record
.venv/bin/python -m scripts.read_empirics --since 2026-08-21  # from a date on
.venv/bin/python -m scripts.read_empirics --list              # each one, with its text
```

It counts dictations by mode, by outcome and by the application they went into, and how often the focus guard refused to paste. The by-application counts are filled on both roads, since a box dictation also records the window it was spoken into (`target_window`). The guard counts are blank unless `paste_into_focused_window` is on: with pasting off nothing compares the windows, so the guard never fires. It cannot count whether a dictation *broke sense*: the record holds what Whisper heard and what the cleanup returned, never what was said. The kept recording is the one place that answer survives. `--list` numbers every dictation and prints its text, which is what that reading is done against.

The mirror, the tray menu's *How often Tersio gets it right…*, reads the same file.

## One line per revision

A **revision** that reached the engine leaves one line with `kind` `revision`, a refusal or a failure after sending included (`tersio/emplog.py`'s `write_revision` says each field). It holds the picked-up text whoever wrote it, the instruction, the revised text, and `source` and `points_at`, which say where the text came from and which line it was. A judgment points at it as at a dictation's line, late ones included.

The History lists a revision whose revised text reached you as a row marked *Revision*, without the picked-up text. A refusal, a failure and a revision never shown have no row. A revision pasted over your marking has one: it is judged `never_shown`, its judgment line says `pasted`, and the mirror counts it as pasted. So has one whose box could not be drawn and whose text went to the clipboard: its line says `clipboard`, and the mirror counts it as clipboard. The mirror counts revisions in a section of its own, never among the dictations, and its list of edited and thumbed-down ones holds their picked-up text, instruction and revised text, so `mirror.html` holds that text too.

## Kinds of line

A line's `kind` says what it is. A dictation's line has no `kind` at all (the first lines were written before judgments existed); a judgment's is `verdict`; a revision's is `revision` (above). **The mirror and the History read a line with any other `kind` as a line of another kind: never a dictation, never counted, and not damage.** The mirror's *Notes on the record* says how many it left out and of which kinds, and a judgment pointing at one is not reported as pointing at nothing. A `kind` that is not text marks a damaged line. The rule is `tersio/mirror.py`'s `read_record` (#625). `scripts/read_empirics.py` follows it with a reader of its own, `read_log_with_kinds`, and says on standard error how many lines of which kinds it left out, counting them whatever `--since` says (#641).
