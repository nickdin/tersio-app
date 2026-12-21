# MirrorTable

The mirror page, *How often Tersio got it right*: tables of judgments by language, mode, cleanup model and profile, and a list of what was edited or marked wrong.

It is a static HTML page Tersio writes and opens in the browser. It follows the system's light or dark mode. The paste-ready stylesheet is in the Handoff section.

## Layout

- One reading column `mirror-width` wide.
- `mirror-h1` title.
- A `mirror-h2` per period (last 30 days, the whole record), with `space-40` above each.
- A `mirror-h3` above each table.

## Tables

- **Cells:** the `mirror-cell` style with tabular figures. Numbers are right-aligned; the first column is left-aligned.
- **Column headings:** the `mirror-th` style in `page-muted`, lower case, as the code writes them: copied, edited, wrong, unjudged, never shown, too quiet, rate.
- **Rule:** one `page-line` hairline under each row. No zebra stripes, no boxes.
- **Rate:** written as the percentage, then "39 of 50" smaller in `page-muted`. With nothing judged it reads `no rate`, muted.
- **Notes:** a note beside a row label (e.g. "since 2026-11-20") is small and muted.
- **The listing** of edited and wrong dictations is left-aligned and wraps.

## The revisions' section

Only on a page whose record holds a revision (#638); without one the page is unchanged. It comes after *The whole record*, covers the whole record, and is never mixed into the dictation counts.

- A `mirror-h2` *Revisions* and one sentence with the number sent.
- *Judgments*: a row per cleanup model and way of instruction (spoken, typed): copied, edited, thumbs-down, unjudged, pasted, never shown, not judged yet.
- *Refusals*: a row per named case, *nothing to change* among them. *Failures*: a row per failure. Only cases that happened have a row, and a table with no row is left out.
- *Edited and thumbed down*: when, judgment, instruction by, picked up, instruction, revised, edited, recording, side by side. The text columns keep their line breaks (`white-space: pre-wrap`, in a style written with the section).
- Names of models and cases, and every text from the record, are escaped. Cells follow the tables above.

## Colour

- Links and focus use `page-accent`.
- `page-caution` and `page-failure` exist for a caution or a real failure written on the page. They are not used today; they never colour a whole row.
