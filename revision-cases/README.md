# The revision bench's cases

Written, invented cases the revision's prompt is measured against: a text, an instruction, and what must hold in the reply, one TOML file per case. What a case's fields mean, what is counted and what the bar is: `docs/revision-bench.md`.

- `holdout/` holds the held-back cases. **Do not open them while tuning the revision prompt**; they are run only on a candidate prompt being put to Nicklas, and their report is his to read.
- `tune/` holds the open cases the prompt is tuned against.

Every case was approved by Nicklas before it was committed. Changing a case, or moving one between the two folders, is a commit of its own with its reason.
