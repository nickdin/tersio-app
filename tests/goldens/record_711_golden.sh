#!/usr/bin/env bash
# Records tests/goldens/711-pasting-off-delivery.json on the code as it was
# before #711 read the window at every press (GitHub issue #729).
#
# The golden says what automatic delivery did with pasting off: which boxes were
# shown, nothing pasted, nothing copied.  It only proves "unchanged" if it is
# recorded on the OLD code, so this extracts that commit into a scratch folder
# (no git worktree, nothing in this checkout changes), puts today's
# tests/test_window_read_at_every_press.py beside it (its `_wired` leaves out
# what the old code lacks, `window_reader` and the dictation's focus), and runs
# the one test with TERSIO_WRITE_GOLDEN_711 set, which writes the file there.
#
# Usage, from the repository root:  tests/goldens/record_711_golden.sh [commit]
# The default commit is af0f003, the base #711 was built on.  The recording is
# copied over the golden here; review `git diff` before committing it.
set -euo pipefail

base="${1:-af0f003}"
repo="$(git rev-parse --show-toplevel)"
scratch="$(mktemp -d)"
trap 'rm -rf -- "$scratch"' EXIT

git -C "$repo" archive "$base" | tar -x -C "$scratch"
cp "$repo/tests/test_window_read_at_every_press.py" "$scratch/tests/"
ln -s "$repo/.venv" "$scratch/.venv"

(
    cd "$scratch"
    TERSIO_WRITE_GOLDEN_711=1 PYTHONDONTWRITEBYTECODE=1 \
        .venv/bin/python -m pytest -q -p no:cacheprovider \
        "tests/test_window_read_at_every_press.py::test_with_pasting_off_automatic_delivery_is_what_it_was"
)

cp "$scratch/tests/goldens/711-pasting-off-delivery.json" \
    "$repo/tests/goldens/711-pasting-off-delivery.json"
echo "recorded on $base ($(git -C "$repo" rev-parse --short "$base"))"
