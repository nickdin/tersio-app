# HistoryList

The window's second part, **History**: every past dictation whose text reached the user, newest first, to copy again or play. It sits beside Profiles in the same ordinary desktop window and follows the user's GTK theme, as the ProfileWindow card says. Tersio styles it only lightly.

**Status:** in the app (issue #475). Written after the drawing (89ab8fd, then this card in 1ae4867), because the design system had no list row, period chooser or search field.

## Layout

```
┌ Tersio — Profiles ───────────────────────────────┐
│ ⚠ warning line, only when there is one           │
│ [Profiles] [History]                             │
│ [All ▾] [From YYYY-MM-DD] [To YYYY-MM-DD] [🔍 …] │
│ ⚠ a line about the record, only when there is one│
├──────────────────────────────────────────────────┤
│ Faktura från Telia, betalas senast…      [Copy]  │
│ 2026-12-02 14:59  [sv] [cleaned]         [Play]  │
│──────────────────────────────────────────────────│
│ Please send me the file again.           [Copy]  │
│ 2026-12-02 09:12  [sv → en] [translated] The     │
│                                    recording is gone │
│                                                  │
│ Showing the newest 200 of 3412 — narrow the …    │
│ Copied — it is on the clipboard                  │
└──────────────────────────────────────────────────┘
```

Areas, top to bottom:

- **The switcher.** The theme's own stack switcher turns between Profiles and History. It appears with History; the warnings across the top stay above both.
- **The controls, one line.**
  - **The period chooser** is the theme's drop-down with four words: *All*, *Today*, *Last seven days*, *Two dates*. All is where it opens.
  - **The two dates** are two plain entries, *From YYYY-MM-DD* and *To YYYY-MM-DD*, shown only while the period is *Two dates*. Enter applies them. Either may be left empty for an open end. A date that is not a date is said on the line below the controls and the list stays as it was.
  - **The search field** is the theme's own search entry, filling the rest of the line. It narrows as the user types, without regard to case, over the text the row shows.
- **The problem line.** In the theme's `warning` class, only when the record could not be read, a date was not understood, or some dictations could not be listed. It takes no room otherwise.
- **The list.** It scrolls; nothing around it does. No row is selected: a row is not a thing to choose, it has buttons: Copy and Play, and on a row under an hour old that can still be judged also Wrong.
- **The two lines under the list.** *Showing the newest 200 of N — narrow the period or search for a word to see the others.* appears only when more rows match than are drawn. Under it, the note a press answers on (*Copied — it is on the clipboard*, *The clipboard refused the text — try copy again*, *The recording is gone*), in `dim-label`.
- **An empty list** says why in `dim-label`: *No dictation has reached you yet.* or *No dictation matches.*

## The row

One dictation, left to right:

- **The text** the user ended with (their edit when they made one), wrapped, never truncated. It is the row's weight: the theme's body text.
- **Under it, one line of facts:** the time (`YYYY-MM-DD HH:MM`, `dim-label`), then two small tags. The first is the language heard (`sv`) or the direction of a translation (`sv → en`). The second is what the text is: `raw`, `cleaned` or `translated`. The tags are the ProfileWindow card's small outlined tags (`tersio-tag`, `tersio-tag-active`), not parentheses.
- **On the right, two things stacked.** *Copy*, always. Under it *Play* while the recording is kept, and *Stop* in its place on the one row whose recording is playing (see below); otherwise the words *The recording is gone* in `dim-label`, never a button that fails.
- **Spacing:** `space-12` between the text and the buttons, 4 px between the text and its facts line, and a `6px 4px` padding on the row (`tersio-history-row`).

**Play plays inside Tersio** (#514, decided by Nicklas 2026-12-03: a separate player window is not acceptable). While a row's recording plays, its button reads *Stop* and a second press stops it; every other row still reads *Play*, and pressing one of those stops the first and plays that one. When the recording ends on its own the button goes back to *Play*. A recording that cannot be played says why on its own row, in a `dim-label` under the button (a recording that is gone, one that cannot be read or is not a WAV Tersio wrote, no output device), and the button stays *Play*; the words go at the next *Play* press (#544). *Play* pressed while a dictation records plays nothing and says on that row that a dictation is recording (#548). A dictation key's press that stops a playing recording puts the button back to *Play* at once (#542). Nothing else changes: *Stop* is the same plain button in the same place, with no icon and no progress bar. Playback stops when the window closes or the page leaves History, and a dictation key's press stops it before recording starts.

Copy, Play and Stop are the theme's plain buttons. Neither is bright, so Copy does not take the box's bright Copy. On a row older than an hour Copy judges nothing; on a fresh row it is also a late judgment (*copied*, or *edited* when the text was changed in the row's field), and a *Wrong* button offers the thumbs-down, all through the shared marker (#476). The dictation whose *never shown* note is still waiting for the next dictation (pasted or put on the clipboard, by any road) is drawn as a never-shown row: Copy and *Wrong*, no editable text, and *Wrong* files the note and then the late judgment at once (#506).

## What Tersio styles

One rule beyond the ProfileWindow card's: `.tersio-history-row { padding: 6px 4px; }`. Everything else is the theme's.

## What the row carries

The row holds its current judgment and whether it is fresh (under an hour old). A dictation (pasted or put on the clipboard, by any road) with no judgment line yet but a note waiting in the marker holds *never shown* in the snapshot the drawing reads (#506); a dictation with neither is offered Copy only. A fresh row, in a window that was given the shared marker, draws its text as an editable field and offers *Wrong* beside Copy; whether a press writes a judgment is decided again at the press, by the late rule on the dictation's own timestamp.
