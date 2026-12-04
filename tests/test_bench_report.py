"""The report a person reads to choose a model — no model is loaded here.

Every test hands :func:`scripts.bench_report.render_report` a list of records
and a list of clips and reads the markdown that comes back.  That is the whole
surface: the module never opens a file, loads a model or touches the audio, so
the records here are written by hand rather than measured.

The bookkeeping around the measurement — which candidates a resumed run still
has to do, what a corrupt results file does — is
:mod:`tests.test_bench_models`, beside the module that owns it.
"""

from __future__ import annotations

from benchrecords import clip, clip_record, heard

from scripts import bench_report


# ----------------------------------------------------------------------
# The table and the transcriptions
# ----------------------------------------------------------------------


def test_the_report_carries_the_numbers_and_every_transcription() -> None:
    clips = [clip("clip-01", said="hej på dig", seconds=5.0)]
    records = [
        {"kind": "load", "candidate": "kb-small", "model": "KBLab/kb-whisper-small",
         "load_seconds": 1.2},
        clip_record("kb-small", "clip-01", "hej på dej", seconds=2.5),
        {"kind": "memory", "candidate": "kb-small", "peak_rss_mb": 512.0},
    ]

    report = bench_report.render_report(records, clips)

    assert "KBLab/kb-whisper-small" in report
    assert "1.2" in report  # load
    assert "2.50" in report  # median per clip
    assert "2.0×" in report  # 5 s of speech in 2.5 s
    assert "512" in report  # peak RAM
    assert "hej på dej" in report  # what it heard
    assert "hej på dig" in report  # the script he read


def test_every_line_says_which_language_the_model_heard_and_how_sure_it_was() -> None:
    """Acceptance criterion 2 of #16: both fields on every benched clip's line."""
    report = bench_report.render_report(
        [heard("kb-small", "clip-01", "hej på dig", language="sv", confidence=0.97)],
        [clip("clip-01", said="hej på dig", language="sv")],
    )

    assert "**sv**" in report
    assert "0.97" in report


def test_a_locked_run_shows_the_language_without_inventing_a_confidence() -> None:
    """A fixed setting makes Whisper skip detection and answer 1.0 whatever was said.

    Passing that on as a confidence would be reporting a fabricated measurement,
    so the line says the language was locked and shows no number at all.
    """
    report = bench_report.render_report(
        [heard("kb-small", "clip-01", "hej", detected=False, confidence=1.0)],
        [clip("clip-01", said="hej", language="sv")],
    )

    line = next(ln for ln in report.splitlines() if ln.startswith("- **`kb-small`**"))
    assert "locked to **sv**" in line
    assert "confidence" not in line
    assert "1.0" not in line


def test_a_locked_run_says_detection_was_never_measured() -> None:
    """Otherwise a table of perfect language matches would read as a detection result."""
    report = bench_report.render_report(
        [heard("kb-small", "clip-01", "hej", detected=False, confidence=None)],
        [clip("clip-01", language="sv")],
    )

    assert "--language auto" in report


def test_the_clip_heading_says_which_language_he_read_it_in() -> None:
    """The detected language is only a measurement beside the language he spoke."""
    report = bench_report.render_report(
        [heard("kb-small", "clip-01", "hello", language="en")],
        [clip("clip-01", said="hello", language="en")],
    )

    assert "read in en" in report


def test_a_clip_with_no_language_label_says_so_rather_than_guessing_swedish() -> None:
    report = bench_report.render_report(
        [heard("kb-small", "clip-01", "hej")], [clip("clip-01", language=None)]
    )

    assert "language not recorded" in report


def test_the_table_scores_how_often_detection_got_the_language_right() -> None:
    clips = [clip("clip-01", language="sv"), clip("clip-02", language="en")]
    records = [
        heard("kb-small", "clip-01", "hej", language="sv"),
        heard("kb-small", "clip-02", "hello", language="sv"),
    ]

    report = bench_report.render_report(records, clips)

    assert "1/2" in report


def test_a_detection_that_missed_is_marked_on_the_line_it_happened_on() -> None:
    """A wrong language in a list of right ones has to be findable by eye."""
    report = bench_report.render_report(
        [heard("kb-small", "clip-01", "hello", language="sv")],
        [clip("clip-01", said="hello", language="en")],
    )

    assert "✗" in report


def test_detection_is_not_scored_against_clips_that_carry_no_label() -> None:
    """Scoring an unlabelled clip would invent the answer it was scored against."""
    report = bench_report.render_report(
        [heard("kb-small", "clip-01", "hej")], [clip("clip-01", language=None)]
    )

    assert "1/1" not in report
    assert "0/1" not in report


def test_a_measurement_from_before_the_language_report_still_renders() -> None:
    """`bench/results.jsonl` predates #16; a re-render must not drop those models."""
    report = bench_report.render_report(
        [clip_record("kb-small", "clip-01", "hej på dig")],
        [clip("clip-01", said="hej på dig", language="sv")],
    )

    assert "hej på dig" in report
    assert "language not measured" in report


def test_a_score_narrower_than_the_labelled_clips_says_how_narrow() -> None:
    """`1/1` and `13/13` both read as perfect; only the denominator tells them apart."""
    clips = [clip("clip-01", language="sv"), clip("clip-02", language="sv")]
    records = [
        clip_record("kb-small", "clip-01", "a"),  # measured before detection existed
        heard("kb-small", "clip-02", "b"),
    ]

    report = bench_report.render_report(records, clips)

    assert "1 of 2" in report
    # #304: the narrow denominator is still named, but the advice no longer
    # says to delete the results file and measure everything again.
    assert "Delete the results file" not in report


def test_a_candidate_left_with_no_score_beside_scored_ones_says_why() -> None:
    """A lone `—` in a column of scores reads as a detection that failed.

    Re-measuring one candidate under `--language sv` after the set ran under
    `auto` wipes its score, and the note under the table cannot explain it:
    detection did happen, just not for this one.
    """
    clips = [clip("clip-01", language="sv"), clip("clip-02", language="sv")]
    records = [
        heard("kb-small", "clip-01", "a"),
        heard("kb-small", "clip-02", "b"),
        heard("kb-medium", "clip-01", "a", detected=False, confidence=None),
        heard("kb-medium", "clip-02", "b", detected=False, confidence=None),
    ]

    report = bench_report.render_report(records, clips)

    assert "`kb-medium` on 0 of 2" in report
    assert "`kb-small` on" not in report


def test_a_wholly_locked_run_is_explained_once_not_per_candidate() -> None:
    """The note under the table already covers it; repeating it per line is noise.

    Turns red when the per-candidate narrowness note (``` `<key>` on N of M ```,
    under "covers fewer clips than are labelled") is added for every candidate
    with labelled clips, so that a run with the language fixed throughout gets
    it too.
    """
    clips = [clip("clip-01", language="sv")]
    records = [heard("kb-small", "clip-01", "a", detected=False, confidence=None)]

    report = bench_report.render_report(records, clips)

    assert "Every measurement here ran with the language fixed" in report
    assert "`kb-small` on" not in report
    assert "covers fewer clips than are labelled" not in report


def test_an_unlabelled_clip_is_named_with_the_command_that_labels_it() -> None:
    """He has to be able to act on it, not just be told the score is empty."""
    report = bench_report.render_report(
        [heard("kb-small", "clip-01", "hej")], [clip("clip-01", language=None)]
    )

    assert "`clip-01`" in report
    assert "clip-01.lang" in report


def test_a_clip_measured_twice_is_reported_once_as_the_newer_measurement() -> None:
    """A results file holds both runs; a stale locked line must not shadow the fresh one."""
    records = [
        heard("kb-small", "clip-01", "locked text", detected=False),
        heard("kb-small", "clip-01", "detected text", detected=True),
    ]

    report = bench_report.render_report(records, [clip("clip-01", language="sv")])

    assert "detected text" in report
    assert "locked text" not in report


def test_a_clip_a_candidate_never_reached_says_so_rather_than_looking_empty() -> None:
    clips = [clip("clip-01"), clip("clip-02")]
    records = [clip_record("kb-small", "clip-01", "a")]

    report = bench_report.render_report(records, clips)

    assert "*(not measured)*" in report


def test_a_candidate_with_no_results_is_listed_as_not_measured() -> None:
    """Absence must not read as "this model was tried and said nothing"."""
    records = [clip_record("kb-small", "clip-01", "a")]

    report = bench_report.render_report(records, [clip("clip-01")])

    assert "## Not measured" in report
    assert "KBLab/kb-whisper-large" in report


def test_a_clip_with_no_script_says_so_rather_than_showing_a_blank() -> None:
    report = bench_report.render_report(
        [clip_record("kb-small", "clip-01", "a")], [clip("clip-01", said=None)]
    )

    assert "*(no script stored with this clip)*" in report


def test_a_model_that_heard_nothing_is_visibly_empty() -> None:
    report = bench_report.render_report(
        [clip_record("kb-small", "clip-01", "")], [clip("clip-01")]
    )

    assert "*(nothing was heard)*" in report


def test_an_empty_report_says_so_instead_of_rendering_a_bare_table() -> None:
    assert "Nothing has been measured yet." in bench_report.render_report([], [])


def test_candidates_appear_in_the_declared_order_smallest_first() -> None:
    clips = [clip("clip-01")]
    records = [
        clip_record("turbo", "clip-01", "a"),
        clip_record("kb-base", "clip-01", "b"),
    ]

    report = bench_report.render_report(records, clips)

    assert report.index("`kb-base`") < report.index("`turbo`")


def test_a_first_load_is_marked_because_it_includes_the_download() -> None:
    """273 s in a startup-cost column would rule out a model on the wrong number."""
    records = [
        {"kind": "load", "candidate": "kb-large", "model": "KBLab/kb-whisper-large",
         "load_seconds": 272.6},
        clip_record("kb-large", "clip-01", "a"),
    ]

    report = bench_report.render_report(records, [clip("clip-01")])

    assert "first load" in report
    assert "download speed, not what a Tersio start costs" in report


def test_a_cached_load_carries_no_warning() -> None:
    records = [
        {"kind": "load", "candidate": "kb-small", "model": "KBLab/kb-whisper-small",
         "load_seconds": 0.9},
        clip_record("kb-small", "clip-01", "a"),
    ]

    report = bench_report.render_report(records, [clip("clip-01")])

    assert "first load" not in report


# ----------------------------------------------------------------------
# Word errors, and the two breakdowns the model verdict is read from
# ----------------------------------------------------------------------


def test_the_table_counts_the_words_a_model_got_wrong() -> None:
    clips = [clip("clip-01", said="open the terminal", language="en")]
    records = [heard("kb-small", "clip-01", "open the term", language="en")]

    report = bench_report.render_report(records, clips)

    assert "word errors" in report
    assert "1 of 3" in report


def test_a_clip_with_no_script_is_left_out_of_the_word_count() -> None:
    """No script is no yardstick.  Counting it as three perfect words would
    flatter every candidate by exactly as much as the clip is long."""
    clips = [
        clip("clip-01", said="open the terminal", language="en"),
        clip("clip-02", said=None, language="en"),
    ]
    records = [
        heard("kb-small", "clip-01", "open the terminal", language="en"),
        heard("kb-small", "clip-02", "anything at all", language="en"),
    ]

    report = bench_report.render_report(records, clips)

    assert "0 of 3" in report


def test_word_errors_are_broken_down_by_language() -> None:
    """The verdict this stretch needs is *one model for both languages*, which
    an overall figure cannot answer: a model can be excellent in Swedish and
    unusable in English and still look middling added together."""
    clips = [
        clip("clip-01", said="hej på dig", language="sv"),
        clip("clip-02", said="open the terminal", language="en"),
    ]
    records = [
        heard("kb-small", "clip-01", "hej på dig", language="sv"),
        heard("kb-small", "clip-02", "open the term", language="en"),
    ]

    report = bench_report.render_report(records, clips)

    assert "Hearing, by language" in report
    assert "0 of 3" in report
    assert "1 of 3" in report


def test_one_language_alone_gets_no_by_language_table() -> None:
    clips = [clip("clip-01", said="hej på dig", language="sv")]
    records = [heard("kb-small", "clip-01", "hej på dig", language="sv")]

    report = bench_report.render_report(records, clips)

    assert "Hearing, by language" not in report


def test_detection_is_broken_down_by_language() -> None:
    """Detection can be perfect in one language and blind in the other, and
    which way round it fails decides whether the toggle-hotkey fallback is
    needed at all."""
    clips = [
        clip("clip-01", language="sv"),
        clip("clip-02", language="en"),
    ]
    records = [
        heard("kb-small", "clip-01", "hej", language="sv"),
        heard("kb-small", "clip-02", "hello", language="sv"),
    ]

    report = bench_report.render_report(records, clips)

    assert "Language detection" in report
    assert "| 1/1 | 0/1 |" in report


def test_detection_is_broken_down_by_clip_length() -> None:
    """Short dictation is the spec's suspected weak spot, so the report has to
    be able to show a model that hears whole sentences and misses commands."""
    clips = [
        clip("clip-01", seconds=12.0, language="en"),
        clip("clip-02", seconds=0.8, language="en"),
    ]
    records = [
        heard("kb-small", "clip-01", "a whole sentence", language="en"),
        heard("kb-small", "clip-02", "undo that", language="sv"),
    ]

    report = bench_report.render_report(records, clips)

    assert f"under {bench_report.SHORT_CLIP_SECONDS:.0f} s" in report


def test_a_locked_run_renders_no_detection_breakdown() -> None:
    """Nothing was detected, so there is nothing to break down — and a table of
    dashes reads as a detection that failed everywhere."""
    clips = [clip("clip-01", language="sv"), clip("clip-02", language="en")]
    records = [
        heard("kb-small", "clip-01", "hej", language="sv", detected=False, confidence=None),
        heard("kb-small", "clip-02", "hello", language="en", detected=False, confidence=None),
    ]

    report = bench_report.render_report(records, clips)

    assert "Language detection" not in report


def test_the_report_says_digits_are_counted_as_errors() -> None:
    """The one way the word count misleads, stated where the number is read."""
    clips = [clip("clip-01", said="tjugotvåtusen femhundra kronor", language="sv")]
    records = [heard("kb-small", "clip-01", "22 500 kronor", language="sv")]

    report = bench_report.render_report(records, clips)

    assert "digits" in report


def test_one_language_alone_gets_no_per_language_detection_columns() -> None:
    """With a single language the column would repeat `overall` exactly, and a
    column that is always a copy of another invites a hunt for the difference."""
    clips = [clip("clip-01", language="sv"), clip("clip-02", language="sv")]
    records = [
        heard("kb-small", "clip-01", "hej", language="sv"),
        heard("kb-small", "clip-02", "hej igen", language="sv"),
    ]

    report = bench_report.render_report(records, clips)

    assert "Language detection" in report
    assert "| candidate | under" in report


def test_each_transcription_carries_its_own_word_count() -> None:
    """The per-model totals say which model, not which clip.

    Without a per-clip figure the only way to find where a model's errors came
    from is to reread every transcription — which is the reading the count was
    added to replace.
    """
    clips = [clip("clip-01", said="open the terminal", language="en")]
    records = [heard("kb-small", "clip-01", "open the term", language="en")]

    report = bench_report.render_report(records, clips)

    assert "1 of 3" in report.split("## What each model heard")[1]


def test_a_clip_with_no_script_carries_no_word_count() -> None:
    clips = [clip("clip-01", said=None, language="en")]
    records = [heard("kb-small", "clip-01", "anything", language="en")]

    heard_section = bench_report.render_report(records, clips).split(
        "## What each model heard"
    )[1]

    assert "of 0" not in heard_section


def test_the_short_group_names_the_languages_it_actually_holds() -> None:
    """Only the English set has one-or-two-word commands, so `under 3 s` is an
    English column wearing a length label — and a reader comparing the two
    languages down that column would be comparing English with nothing."""
    clips = [
        clip("clip-01", seconds=12.0, language="sv"),
        clip("clip-02", seconds=0.8, language="en"),
    ]
    records = [
        heard("kb-small", "clip-01", "hej", language="sv"),
        heard("kb-small", "clip-02", "undo that", language="en"),
    ]

    report = bench_report.render_report(records, clips)

    assert "`en`" in report.split("## Language detection")[1].split("## What each")[0]
    assert "only" in report.split("## Language detection")[1].split("## What each")[0]
