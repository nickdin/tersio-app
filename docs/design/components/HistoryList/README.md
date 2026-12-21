# HistoryList

The window's second part, **History**: every past dictation whose text reached the user, newest first, to copy again or play. It sits beside Profiles in the same ordinary desktop window and follows the user's GTK theme, as the ProfileWindow card says. Tersio styles it only lightly.

**Status:** in the app (issue #475). Written after the drawing (89ab8fd, then this card in 1ae4867), because the design system had no list row, period chooser or search field.

## Layout

```
┌ Tersio — Profiles ───────────────────────────────┐
│ ⚠ warning line, only when there is one           │
│ ılı– tersio  [Profiles] [History]                │
│ [All ▾] [From YYYY-MM-DD] [To YYYY-MM-DD] [🔍 …] │
│ ⚠ a line about the record, only when there is one│
├──────────────────────────────────────────────────┤
│ ┌──────────────────────────────────────┐ [Copy]  │
│ │ Faktura från Telia, betalas senast…  │ [Wrong] │
│ └──────────────────────────────────────┘ [Play]  │
│ Heard: faktura från telia betalas senast…        │
│ 2026-12-02 14:59  [sv] [cleaned] Can be          │
│ changed until 15:59                              │
│──────────────────────────────────────────────────│
│ Please send me the file again.           [Copy]  │
│ Heard: skicka mig filen igen                     │
│ 2026-12-02 09:12  [sv → en] [translated] The     │
│                                    recording is gone │
│                                                  │
│ Showing the newest 200 of 3412 — narrow the …    │
│ Copied — it is on the clipboard                  │
└──────────────────────────────────────────────────┘
```

The same list in a wide window, where the text beside the buttons still has room for about forty characters (#572); the first row's recording could not be played:

```
├────────────────────────────────────────────────────────────────────┤
│ ┌──────────────────────────────────────┐  [Copy] [Wrong] [Play]    │
│ │ Faktura från Telia, betalas senast…  │    The recording could    │
│ └──────────────────────────────────────┘     not be played — no    │
│ Heard: faktura från telia betalas senast…            sound card    │
│ 2026-12-02 14:59  [sv] [cleaned] Can be                            │
│ changed until 15:59                                                │
│────────────────────────────────────────────────────────────────────│
│ Please send me the file again.        [Copy] The recording is gone │
│ Heard: skicka mig filen igen                                       │
│ 2026-12-02 09:12  [sv → en] [translated]                           │
└────────────────────────────────────────────────────────────────────┘
```

Areas, top to bottom:

- **The switcher.** The theme's own stack switcher turns between Profiles and History, to the right of the logo (the ProfileWindow card). It appears with History; the warnings across the top stay above both.
- **The controls, one line.**
  - **The period chooser** is the theme's drop-down with four words: *All*, *Today*, *Last seven days*, *Two dates*. All is where it opens.
  - **The two dates** are two plain entries, *From YYYY-MM-DD* and *To YYYY-MM-DD*, shown only while the period is *Two dates*. Enter applies them. Either may be left empty for an open end. A date that is not a date is said on the line below the controls and the list stays as it was.
  - **The search field** is the theme's own search entry, filling the rest of the line. It narrows as the user types, without regard to case, over the text the row shows and its heard line when it has one (#573). A word that is only in what Whisper heard, on a row that shows no heard line, finds nothing: every row the search keeps shows the word.
- **The problem line.** In the theme's `warning` class, only when the record could not be read, a date was not understood, or some dictations could not be listed. It takes no room otherwise.
- **The list.** It scrolls; nothing around it does. No row is selected: a row is not a thing to choose, it has buttons: Copy and Play, and on a row under an hour old that can still be judged also Wrong.
- **The two lines under the list.** *Showing the newest 200 of N — narrow the period or search for a word to see the others.* appears only when more rows match than are drawn. Under it, the note a press answers on (*Copied — it is on the clipboard*, *The clipboard refused the text — try copy again*, *The recording is gone*), in `dim-label`.
- **An empty list** says why in `dim-label`: *No dictation has reached you yet.* or *No dictation matches.*

## The row

One dictation, left to right:

- **The text** the user ended with (their edit when they made one), wrapped, never truncated. It is the row's weight: the theme's body text.
- **Under it, the heard line, when there is one** (#573, decided by Nicklas 2026-12-04): `Heard: ` and what Whisper heard, as a plain wrapped label in `dim-label`, never truncated and never editable. It shows whenever what was heard differs from the text the row shows, compared without the spaces and line breaks around them: a cleaned dictation the cleanup changed, a translation (the Swedish that was heard), a raw dictation the user edited. A cleaned dictation the cleanup left as it was, and a raw dictation nobody edited, show none, so they look as before. On an editable row it sits under the frame and follows the text as the list was drawn; editing the field does not redraw it.
- **Under that, one line of facts:** the time (`YYYY-MM-DD HH:MM`, `dim-label`), then two small tags. The first is the language heard (`sv`) or the direction of a translation (`sv → en`). The second is what the text is: `raw`, `cleaned` or `translated`. The tags are the ProfileWindow card's small outlined tags (`tersio-tag`, `tersio-tag-active`), not parentheses. **Each fact is one unbreakable piece** (#575): the time never breaks between its date and its clock, a tag never wraps, and every fact is centred on the line, so a tag keeps its own height beside a taller neighbour. When the text column is too narrow for the whole line, whole facts move to a second line under the first (a `Gtk.FlowBox`, `.tersio-facts`), so no row is ever wider than the list and no button is cut off. The flow box lines the two lines up in columns, so a fact can stand in a place wider than itself; it keeps its own width at the start of that place and never fills it.
- **On a row whose text can still be changed** (under an hour old, with a judgment line already pointing at it and not thumbed down or never shown, in a window with the shared marker), two more things (#553, decided by Nicklas 2026-12-04: *border + deadline*). **The text sits in the theme's own frame** (a `Gtk.Frame` round the editable field, never a scroller, which would bring the zero-height row back, #513), so it reads as a text field under any theme. **The facts line ends with `Can be changed until HH:MM`** in `dim-label`: the dictation's own time plus sixty minutes, in the offset the row's time is written in; a deadline after midnight shows only its `HH:MM`. Every other row is a plain label with neither. The words are not redrawn when the hour runs out with the window open; they then name a time already past, which is accurate.
- **On the right, the buttons, in a stack or in a line.** *Copy*, always; then *Wrong* on a row that can still be judged; then *Play* while the recording is kept, and *Stop* in its place on the one row whose recording is playing (see below); otherwise the words *The recording is gone* in `dim-label`, never a button that fails. In a narrow window they stand **stacked**, one under the other. In a wide window they stand **in one line**, in the same order, still to the right of the text, and the text column gets narrower (#572, decided by Nicklas 2026-12-04). *The recording is gone* stays on one line there, ending where the other rows' *Play* ends; in the stack it may wrap, so the text beside it gets no narrower (#609, decided by Nicklas 2026-12-07).
- **When it is a line.** Whenever the text column beside the line would still keep room for about **forty average characters of the theme's body font**: measured from the font, so a large font asks for a wider window, and never a fixed window width (the figure is tuned by hand on the laptop). **The column must also hold the widest facts line in one line** (#575): a fresh row's facts line (time, two tags, `Can be changed until HH:MM`) is longer than forty characters, so with one in the list the buttons stack at a wider window than without, and the facts line never wraps beside a line of buttons. In the stack it may still move whole facts to a second line, in the narrowest windows. The list chooses once for all its rows, against the widest line any of its rows has, so every row stands the same way at a given width. Narrowing across the threshold stacks every row again; widening brings the line back. An editable row's field is measured again at its new width on every switch, so it never draws 0 px high or one letter per line (#513, #551, #553).
- **Spacing:** `space-12` between the text and the buttons, 4 px between the text, its heard line and its facts line, and a `6px 4px` padding on the row (`tersio-history-row`).

**Play plays inside Tersio** (#514, decided by Nicklas 2026-12-03: a separate player window is not acceptable). While a row's recording plays, its button reads *Stop* and a second press stops it; every other row still reads *Play*, and pressing one of those stops the first and plays that one. When the recording ends on its own the button goes back to *Play*. A recording that cannot be played says why on its own row, in a `dim-label` under the buttons (a recording that is gone, one that cannot be read or is not a WAV Tersio wrote, no output device), and the button stays *Play*; the words go at the next *Play* press (#544). In the stack they sit under *Play*, as wide as they need. In the line they sit under the whole line, right-aligned, and wrap within the line's width rather than widening it (#572): the failed row's buttons stand where every other row's do, a word wider than the line breaks inside the word, and the row is tall enough for all the words (#607). **The reason is short.** A recording that cannot be read says *it could not be read (Permission denied)*, the system's own words without the error number or the file path, which are in the log (decided by Nicklas 2026-12-07, #607). *Play* pressed while a dictation records plays nothing and says on that row that a dictation is recording or beginning (#548, #550). A dictation key's press that stops a playing recording puts the button back to *Play* at once (#542). Nothing else changes: *Stop* is the same plain button in the same place, with no icon and no progress bar. Playback stops when the window closes or the page leaves History, and a dictation key's press stops it before recording starts.

Copy, Play and Stop are the theme's plain buttons. Neither is bright, so Copy does not take the box's bright Copy. On a row older than an hour Copy judges nothing; on a fresh row it is also a late judgment (*copied*, or *edited* when the text was changed in the row's field), and a *Wrong* button offers the thumbs-down, all through the shared marker (#476). The dictation whose *never shown* note is still waiting for the next dictation (pasted or put on the clipboard, by any road) is drawn as a never-shown row: Copy and *Wrong*, no editable text, and *Wrong* files the note and then the late judgment at once (#506).

## A revision's row

A revision whose revised text reached the user is a row like the others, newest first among them (#638). The text is the revised text, or the user's edit of it. Under it, where a dictation has its heard line, the same `dim-label` reads `Instruction: ` and the instruction. The facts line holds the time and one tag, `Revision`: no language tag. The picked-up text is not shown, and the search reads the text and the instruction. Copy, *Wrong*, the editable field, the deadline and *Play* are as on a dictation's row; a typed instruction never had a recording, so its row has neither *Play* nor *The recording is gone*. A revision pasted over the marking has a row, drawn as a never-shown row (*Copy* and, while fresh, *Wrong*). A refusal, a failure and a revision never shown have no row.

## What Tersio styles

Two rules beyond the ProfileWindow card's: `.tersio-history-row { padding: 6px 4px; }`, and `.tersio-facts > flowboxchild { padding: 0; }`, which takes the theme's padding off the facts line's flow-box wrappers so the line is as wide as the list measures it (#575). Everything else is the theme's, the editable field's frame included: it is the toolkit's own frame and names no colour and no rule.

## What the row carries

The row holds its current judgment and whether it is fresh (under an hour old). A dictation (pasted or put on the clipboard, by any road) with no judgment line yet but a note waiting in the marker holds *never shown* in the snapshot the drawing reads (#506); a dictation with neither is offered Copy only. A fresh row, in a window that was given the shared marker, draws its text as an editable field and offers *Wrong* beside Copy; whether a press writes a judgment is decided again at the press, by the late rule on the dictation's own timestamp.
