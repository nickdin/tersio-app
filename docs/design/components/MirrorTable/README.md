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

## Colour

- Links and focus use `page-accent`.
- `page-caution` and `page-failure` exist for a caution or a real failure written on the page. They are not used today; they never colour a whole row.
