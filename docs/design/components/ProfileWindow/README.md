# ProfileWindow

The window where the user picks, copies and edits cleanup profiles. It is an ordinary desktop window that follows the user's GTK theme. Tersio styles it only lightly.

**Status:** in the app (issue #477). This layout was chosen on 2026-12-02 over the one first drawn here, which left out the addition boxes, the name field and the questions. **Designed here, not yet in the app (issue #697):** the profile's first tab is called *Dials and additions*, so that *Settings* names one thing, the window's third part (the Settings card); the code carries the tab's old name until issue #698 renames it. The switcher beside the logo gains that third name.

## Layout

```
┌ Tersio — Profiles ───────────────────────────────┐
│ ⚠ warning line, only when there is one           │
│ ılı– tersio  [Profiles] [History] [Settings]     │
├───────────────────┬──────────────────────────────┤
│ Standard [locked] │ ┌ Standard is locked. Copy ┐ │
│▌Formell  [active] │ └ makes a profile of your… ┘ │
│ Snabb             │ Formell                      │
│                   │[Dials and additions] [Prompt]│
│                   │  Polish        [Light     ▾] │
│                   │  Freedom       [Grammar   ▾] │
│                   │  …                           │
│                   │  Swedish addition            │
│                   │  [                         ] │
│                   │  English addition            │
│ [Copy] [Rename]   │  [                         ] │
│ [Delete…]         │                              │
├───────────────────┴──────────────────────────────┤
│ Saved. It applies from the next dictation. [Save]│
└──────────────────────────────────────────────────┘
```

The second tab is drawn shortened here (*Prompt*); its name is *The prompt as sent*.

Five areas, each with one job:

- **Warnings, across the top.** Only the lines that say something is wrong with cleanup or with the settings file. Nothing else goes here, and the area takes no room when there is nothing to say.
- **The logo, and the switcher beside it.** The `tersio-lockup`, 124 × 32, says whose window this is, since a desktop may draw no title bar (issue #608). It stands above the pages, so it is there on every page, and in a window without History too. The switcher is the HistoryList card's.
- **The list, down the left.** The profiles at `profile-list-width`, and under them the buttons that act on a whole profile: Copy, Rename and Delete…. They sit with the list because they change the list.
- **The profile, on the right.** The locked banner when there is one, the profile's name, then two tabs:
  - **Dials and additions:** the dials, then the Swedish addition and the English addition, each a text box with its heading above and its note below. Only this tab scrolls, and only when the window is too short for it.
  - **The prompt as sent:** the Swedish, English and Translation prompts on tabs of their own, read-only. While the revision key is on (`revision_key`), a fourth tab, **Revision**, stands after them with the revision's prompt as it is sent: the same under every profile, with no addition, nothing highlighted and no model note (issue #639). With the key off there is no such tab. The prompt fills the tab's height and scrolls inside itself; nothing around it scrolls.
- **The bar, across the bottom.** The last note on the left (saved, copied, renamed, deleted, not saved, changed on disk), Save on the right, and Reload just before Save when the note offers it. It is always in sight.

## Questions

A question takes the place of the note in the bottom bar, with its answers where Save stands. It is not a dialog: it stays in the window, and while it is there the list, the tabs and the list's buttons cannot be used.

- "{name} has unsaved edits. Stay, discard them, or save them?" with Stay, Discard and Save, Save last.
- "Delete {name}?" with Keep it and Delete, Delete last.

The main answer stands last, under the hand, as Copy does in the box.

## Naming a copy or a new name

There is no name field in the window. Copy and Rename each open a small pop-over under their button with a name field and one button (Copy or Rename). Enter confirms and Escape closes it. The Rename pop-over carries the rename note ("In How often Tersio gets it right…, dictations made before a rename stay under the old name."). A refusal that is about the name (empty, already taken) is said inside the pop-over, which stays open; every other note goes to the bottom bar.

## What Tersio styles

- **Hierarchy:**
  - The profile name uses the theme's `title-3` class.
  - Headings inside a tab (the addition headings) use `heading`.
  - Dial labels and notes use `dim-label`.
  - Status words in the list (`active`, `locked`) are small tags, not parentheses. Active is outlined in the text colour; locked is muted.
- **Locked state:** Standard shows a calm banner above its name with the existing note: "Standard is locked. Copy makes a profile of your own from it, which you can edit." Every control on the Dials and additions tab is insensitive, the theme's own greyed state, and Rename and Delete are too; Copy stays available. The banner is information, not a warning: no amber, no red.
- **The user's own addition:** in the prompt view it is highlighted with `caution` behind `caution-ink`. The line above the prompt says why. That is the one place amber appears outside a caution, and it predates this system.
- **The prompt:** monospace (`prompt` type style), shown exactly as sent, never translated or restyled as prose.
- **The logo:** ink `page-fg` when the theme's text is dark, white when it is light, and never the text's own colour. It changes with the theme while the window is open.
- **Spacing:**
  - `space-12` between areas and as the window margin.
  - `space-8` inside groups.
  - `profile-list-width` for the list.
  - `profile-window-width` × `profile-window-height` on open.
- **Save:** uses the theme's `suggested-action` class, so it is the theme's own primary button. Delete in the delete question uses `destructive-action`.

## What Tersio does not style

The window chrome, fonts, buttons, dropdowns, tabs, pop-overs and colours all belong to the user's theme, Breeze, Adwaita or an Omarchy theme. Don't override them. Plain GTK 4 widgets only: no libadwaita, whose banners and preference groups would bring Adwaita's look onto Breeze.
