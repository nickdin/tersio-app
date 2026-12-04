"""The things a cleanup bench run may vary, and how one line of a file becomes many.

A **variant** is one complete way of cleaning: a profile, a system prompt, a
word list, a cleanup model, and which transcribing candidate's output it is fed.
Change any of those five and you have a different variant, which is measured
separately and paid for separately.  :mod:`scripts.bench_cleanup` runs them and
:mod:`scripts.bench_cleanup_report` renders them; this module is the one place
that knows what a variant *is*, so neither of the other two can drift into a
different idea of it (the shape GitHub issue #22 left behind for the model
bench).

**A spec expands into a cross-product.**  Writing five variants by hand to
answer "does the word list help both prompts" is how a comparison ends up
missing a cell.  So any axis of a spec may be given a list, and
:func:`expand` produces one variant per combination, named after the values
that actually vary::

    {"name": "repair", "prompt": ["shipped", "repair"], "word_list": [null, "vocab"]}

becomes four variants — ``repair · prompt=shipped · words=none``,
``repair · prompt=shipped · words=vocab``, and the two with the repair prompt.

**A candidate prompt is text in the file, not an edit to Tersio.**  That is the
point of the prompt axis: a prompt can be measured before anybody decides it is
the prompt.  ``"shipped"`` means :func:`tersio.cleanup.build_system_prompt` —
the tuned instrument itself — and it is the baseline every candidate is
compared against.  **Prompts under test are Swedish and stay Swedish**
(``CLAUDE.md`` § Do not translate these); so is the header this module puts
above a word list, which is why there is one per language rather than one
shared.

**Nothing here calls an API.**  It builds strings and dataclasses.  What a
variant costs is counted in :mod:`scripts.bench_cleanup`.
"""

from __future__ import annotations

import hashlib
import itertools
import json
from dataclasses import dataclass, replace
from pathlib import Path

from tersio import cleanup
from tersio.config import Profile, default_profile

#: The prompt name meaning "the one Tersio ships" — assembled from the profile
#: by :func:`tersio.cleanup.build_system_prompt`, tuned against 164 real
#: dictations, and the baseline any candidate has to beat.
SHIPPED = "shipped"

#: The prompt name meaning "the one Tersio ships, with every dial at Standard"
#: — whatever the variant's profile says about the five dials.  The profile's
#: additions still go under it, so the only difference from :data:`SHIPPED`
#: under the same profile is the dial text.  For English that is, byte for
#: byte, the English prompt as it stood before the dials reached it (GitHub
#: issue #297), so ``"prompt": ["shipped", "shipped-at-standard"]`` under a
#: profile with a moved dial measures what that dial's sentence does.  For
#: Swedish it is the Standard assembly, and the same pair measures what the
#: Swedish fragments do.
SHIPPED_AT_STANDARD = "shipped-at-standard"

#: The prompt names the bench defines itself.  A variants file may not define a
#: prompt under one of them: the file's text would be silently ignored, and the
#: report would show the bench's prompt under a name the file believed it owned.
RESERVED_PROMPTS = (SHIPPED, SHIPPED_AT_STANDARD)

#: The word-list name meaning "no word list".  A name rather than a blank, so
#: the report column reads *none* instead of empty and a variant that meant to
#: name a list but misspelled the field is visible as one that named none.
NO_WORDS = "none"

#: The transcribing candidate a spec that names none consumes.  ``stock-small``
#: is the model Tersio actually hears every dictation with
#: (:data:`tersio.transcribe.DEFAULT_DETECTING_MODEL`), so it is what a cleanup
#: measured without further thought was measured on top of.  Any candidate in
#: ``bench/results.jsonl`` can be named instead, which is how "does repair help
#: a good model too" gets asked.
DEFAULT_CANDIDATE = "stock-small"

#: Where the variants under test are written.  In ``bench/``, which is
#: gitignored: a candidate prompt is Nicklas's experiment and the word lists are
#: drawn from his own speech.
VARIANTS_NAME = "cleanup-variants.json"

#: The axes of a variant, in the order they appear in a generated name.  Kept as
#: data so :func:`expand` and the name it builds cannot disagree about what an
#: axis is.
AXES = ("candidate", "profile", "prompt", "word_list", "model")


class VariantError(Exception):
    """A variants file could not be read, or asked for something that is not there."""


@dataclass(frozen=True)
class Variant:
    """One complete way of cleaning, and everything that makes it that way.

    Attributes
    ----------
    name:
        What the report calls it.  Not part of the fingerprint: renaming a
        variant must not re-pay for measurements already made.
    candidate:
        Which transcribing candidate's output in ``bench/results.jsonl`` this
        variant is fed.
    profile:
        The five dials and the two additions.  The dials drive the shipped
        prompt in both languages; a candidate prompt is fixed text and does not
        read them, and :data:`SHIPPED_AT_STANDARD` sets them aside.  The
        additions go under every prompt.
    prompt_name:
        :data:`SHIPPED`, :data:`SHIPPED_AT_STANDARD`, or the name the variants
        file gave a candidate prompt.
    prompt:
        The candidate prompt's text, or ``None`` for the bench's own two.
    word_list_name:
        :data:`NO_WORDS`, or the name the variants file gave the list.
    words:
        The words handed to the prompt, in the order the list gave them.
    model:
        The cleanup model, in the provider's own namespace.
    """

    name: str
    candidate: str
    profile: Profile
    prompt_name: str
    prompt: str | None
    word_list_name: str
    words: tuple[str, ...]
    model: str

    def fingerprint(self) -> str:
        """A short stable id for everything that decides what is sent.

        The resume in :mod:`scripts.bench_cleanup` matches on this rather than
        on the name, so editing a candidate prompt by one word produces a new
        variant and is measured again — and renaming a variant does not.  A
        resume that keyed on the name would silently report yesterday's prompt's
        numbers under today's prompt, which is the failure the whole bench
        exists to catch in the cleanup and would be inexcusable in the bench.
        """
        material = {
            "candidate": self.candidate,
            "profile": [
                self.profile.polish,
                self.profile.written_language,
                self.profile.freedom,
                self.profile.structure,
                self.profile.emoji,
                # The additions are text appended to the shipped prompt, so
                # an edited one is a different prompt (finding #154).
                self.profile.addition_swedish,
                self.profile.addition_english,
            ],
            "prompt": self.prompt,
            "prompt_name": self.prompt_name,
            "words": list(self.words),
            "model": self.model,
        }
        # Until GitHub issue #25 a candidate prompt was sent without the
        # addition, so a result stored under the old fingerprint was measured
        # without it.  Marked only for a candidate whose addition changes what
        # is sent, so every other result already paid for still resumes.  The
        # mark is per variant, not per language: a candidate with only a
        # Swedish addition is measured again on English clips as well.
        if self.prompt is not None and any(
            cleanup.with_addition(self.prompt, self.profile, code) != self.prompt
            for code in (cleanup.SWEDISH, cleanup.ENGLISH)
        ):
            material["addition_under_candidate"] = True
        # Until GitHub issue #297 the dials did not reach the English prompt,
        # so a shipped result measured under a moved dial on an English clip
        # was measured with the fixed text — the prompt this ticket now calls
        # shipped-at-standard.  Marked only when the dials change today's
        # English prompt, so every Standard result already paid for still
        # resumes.  Per variant, not per language, as the mark above is: such a
        # variant's Swedish clips are measured again too.
        if self.prompt_name == SHIPPED and cleanup.build_system_prompt(
            self.profile, cleanup.ENGLISH
        ) != cleanup.build_system_prompt(_at_standard(self.profile), cleanup.ENGLISH):
            material["english_dials"] = True
        return hashlib.sha256(
            json.dumps(material, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()[:12]


# ---------------------------------------------------------------------------
# The prompt a variant sends
# ---------------------------------------------------------------------------

#: The line above a word list, per language.  It is an instruction the model
#: reads, so it is written in the language the dictation was in — the same rule
#: :data:`tersio.cleanup._USER_PROMPT_LEAD` follows, and for the same reason: a
#: Swedish instruction over English speech is a third prompt nobody wrote.
_WORD_LIST_LEAD: dict[str, str] = {
    cleanup.SWEDISH: (
        "\n\nORDLISTA — namn och termer som förekommer i talarens dikteringar. "
        "Om ett ord i texten uppenbart är en felhörning av ett ord i listan, "
        "skriv listans stavning. Lägg aldrig till ett ord ur listan som inte "
        "redan finns i texten.\n"
    ),
    cleanup.ENGLISH: (
        "\n\nWORD LIST — names and terms that occur in this speaker's dictation. "
        "Where a word in the text is obviously a mishearing of a word in the "
        "list, write the list's spelling. Never add a word from the list that "
        "is not already in the text.\n"
    ),
}


def system_prompt(variant: Variant, language: str | None) -> str:
    """The system prompt *variant* sends for a dictation heard in *language*.

    The shipped prompt goes through :func:`tersio.cleanup.build_system_prompt`,
    so the baseline in this bench is the instrument itself and not a copy of it
    that could drift.  That call is also what refuses a language with no prompt,
    and the refusal is left to propagate: a variant measured on a language
    Tersio will not clean is a result about the run, not about the variant.

    A candidate prompt's own text is the same for every language.  It is a
    piece of text somebody is trying out, and silently mixing it with the
    shipped prompt for one language would make the comparison mean nothing.
    The profile's addition for the language goes under it, by the same
    :func:`tersio.cleanup.with_addition` the shipped prompt goes through: the
    addition is the user's text, not Tersio's, and a user who carries names
    there would carry them under whichever prompt Tersio shipped (GitHub issue
    #25).  Without it, a candidate measured with and without an addition would
    be one prompt sent twice under two fingerprints.

    The word list, if there is one, is appended last, under the header for the
    language.  Appended rather than woven in, so the difference between a
    variant with a list and the same variant without one is exactly the list.
    """
    if variant.prompt_name == SHIPPED:
        base = cleanup.build_system_prompt(variant.profile, language)
    elif variant.prompt_name == SHIPPED_AT_STANDARD:
        base = cleanup.build_system_prompt(_at_standard(variant.profile), language)
    elif variant.prompt is None:
        # expand() never builds this; a variant made by hand could, and an
        # empty system prompt sent in a candidate's name would be measured and
        # reported as that candidate.
        raise VariantError(f"candidate prompt {variant.prompt_name!r} has no text")
    else:
        base = cleanup.with_addition(variant.prompt, variant.profile, language)
    if not variant.words:
        return base
    code = (language or "").strip().lower()
    lead = _WORD_LIST_LEAD.get(code, _WORD_LIST_LEAD[cleanup.SWEDISH])
    return base + lead + "\n".join(f"- {word}" for word in variant.words)


def guard_freedom(variant: Variant) -> int:
    """The freedom level the output guards judge *variant*'s answer by.

    For the shipped prompt this is :func:`tersio.cleanup.guard_freedom` — the
    same call a real dictation makes, so the baseline in this bench is judged
    exactly as Tersio judges it, in either language.

    A **candidate** prompt is fixed text that never read the dials, so there is
    nothing to derive from: it is judged at the profile's own freedom, which is
    what the variant says its latitude is.  :data:`SHIPPED_AT_STANDARD` is
    judged the same way, so that beside :data:`SHIPPED` under one profile the
    guards are the same and the prompt is the only difference.  That is a decision with a
    consequence worth stating — a candidate prompt measured under a profile with
    ``freedom: 3`` is judged by the loosest thresholds there are, and a variant
    that only passes because of that is a variant whose profile was doing the
    work.  ``docs/cleanup-bench.md`` § The guards says so where a reader of the
    report will meet it.
    """
    if variant.prompt_name == SHIPPED:
        return cleanup.guard_freedom(variant.profile)
    return variant.profile.freedom


def _at_standard(profile: Profile) -> Profile:
    """*profile* with its five dials at Standard's levels and its additions kept."""
    standard = default_profile()
    return replace(
        profile,
        polish=standard.polish,
        written_language=standard.written_language,
        freedom=standard.freedom,
        structure=standard.structure,
        emoji=standard.emoji,
    )


# ---------------------------------------------------------------------------
# Turning a file into variants
# ---------------------------------------------------------------------------


def _profile(value: object, named: dict[str, Profile]) -> Profile:
    """One spec's ``profile`` value as a :class:`tersio.config.Profile`.

    A string names one — either a profile the variants file defined or
    ``Standard``, which is always available because it is what Tersio ships
    with.  A dict is dial overrides on top of Standard, so a spec can say
    ``{"freedom": 2}`` without restating the four dials it is not changing.
    """
    if isinstance(value, str):
        if value in named:
            return named[value]
        if value == default_profile().name:
            return default_profile()
        raise VariantError(
            f"no profile named {value!r} — known: "
            f"{', '.join(sorted({*named, default_profile().name}))}"
        )
    if isinstance(value, dict):
        dials = {f.name for f in Profile.__dataclass_fields__.values()} - {"name"}  # type: ignore[attr-defined]
        unknown = sorted(set(value) - dials - {"name"})
        if unknown:
            raise VariantError(f"profile overrides name no such dial: {', '.join(unknown)}")
        overrides = {key: value[key] for key in value if key in dials}
        name = value.get("name") or "+".join(f"{k}{v}" for k, v in sorted(overrides.items()))
        return replace(default_profile(), name=name or default_profile().name, **overrides)
    raise VariantError(f"profile must be a name or a dict of dial overrides, got {value!r}")


def _as_list(value: object) -> list:
    """One axis value as the list of values to expand over.

    A bare value is a list of one, so a spec that varies nothing and a spec that
    varies everything go down the same path and there is no second code path to
    keep in step.  ``None`` is a value here, not an absence: it is how a spec
    says *no word list* in a list beside one that names a list.
    """
    return list(value) if isinstance(value, list) else [value]


def expand(
    spec: dict,
    *,
    prompts: dict[str, str] | None = None,
    word_lists: dict[str, list[str]] | None = None,
    profiles: dict[str, Profile] | None = None,
    model: str,
) -> list[Variant]:
    """Every variant *spec* describes, in a stable order.

    Parameters
    ----------
    spec:
        One entry from the variants file.  ``name`` is the base name; every key
        in :data:`AXES` may hold a single value or a list of them.
    prompts, word_lists, profiles:
        The named resources the file defined, which the spec's axes refer to.
    model:
        The cleanup model to use where the spec names none — the config's, so a
        run measures what Tersio would actually send.

    Raises
    ------
    VariantError
        If an axis names a prompt, word list or profile that is not defined.
        Refused rather than skipped: a missing prompt silently falling back to
        the shipped one would put two identical columns in the report under two
        different names, which reads as a candidate prompt that changed nothing.
    """
    prompts = prompts or {}
    word_lists = word_lists or {}
    profiles = profiles or {}
    base_name = str(spec.get("name") or "variant")

    unknown_keys = sorted(set(spec) - set(AXES) - {"name"})
    if unknown_keys:
        raise VariantError(
            f"{base_name}: unknown key(s) {', '.join(unknown_keys)} — "
            f"a variant may vary {', '.join(AXES)}"
        )

    axis_values = {
        "candidate": _as_list(spec.get("candidate", DEFAULT_CANDIDATE)),
        "profile": _as_list(spec.get("profile", default_profile().name)),
        "prompt": _as_list(spec.get("prompt", SHIPPED)),
        "word_list": _as_list(spec.get("word_list", None)),
        "model": _as_list(spec.get("model", model)),
    }
    varying = [axis for axis in AXES if len(axis_values[axis]) > 1]

    variants: list[Variant] = []
    for combination in itertools.product(*(axis_values[axis] for axis in AXES)):
        chosen = dict(zip(AXES, combination, strict=True))

        prompt_name = str(chosen["prompt"] or SHIPPED)
        if prompt_name not in RESERVED_PROMPTS and prompt_name not in prompts:
            raise VariantError(
                f"{base_name}: no prompt named {prompt_name!r} — known: "
                f"{', '.join(sorted({*prompts, *RESERVED_PROMPTS}))}"
            )
        prompt_text = None if prompt_name in RESERVED_PROMPTS else prompts[prompt_name]

        list_name = chosen["word_list"]
        if list_name in (None, "", NO_WORDS):
            word_list_name, words = NO_WORDS, ()
        else:
            if list_name not in word_lists:
                raise VariantError(
                    f"{base_name}: no word list named {list_name!r} — known: "
                    f"{', '.join(sorted(word_lists)) or 'none'}"
                )
            word_list_name = str(list_name)
            words = tuple(word_lists[list_name])

        profile = _profile(chosen["profile"], profiles)
        suffixes = {
            "candidate": str(chosen["candidate"]),
            "profile": profile.name,
            "prompt": prompt_name,
            "word_list": word_list_name,
            "model": str(chosen["model"]),
        }
        name = " · ".join(
            [base_name] + [f"{axis}={suffixes[axis]}" for axis in varying]
        )
        variants.append(
            Variant(
                name=name,
                candidate=str(chosen["candidate"]),
                profile=profile,
                prompt_name=prompt_name,
                prompt=prompt_text,
                word_list_name=word_list_name,
                words=words,
                model=str(chosen["model"]),
            )
        )
    return variants


def load_variants(path: Path, *, model: str) -> list[Variant]:
    """Every variant the file at *path* describes.

    A missing file is one variant: the shipped prompt, the Standard profile, no
    word list, on :data:`DEFAULT_CANDIDATE`.  That is the baseline, and having
    it available with no file at all means the first run of the bench measures
    *something* rather than explaining a format.

    Raises
    ------
    VariantError
        If the file is not valid JSON, is not an object, or asks for a
        resource it did not define.  A bench whose input is half-read is worse
        than one that will not start: the report would look complete.
    """
    if not path.exists():
        return expand({"name": "baseline"}, model=model)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise VariantError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise VariantError(f"{path} must hold an object, got {type(data).__name__}")

    prompts = {str(k): str(v) for k, v in (data.get("prompts") or {}).items()}
    taken = sorted(set(prompts) & set(RESERVED_PROMPTS))
    if taken:
        raise VariantError(
            f"{path}: {', '.join(taken)} is the bench's own prompt and cannot be "
            "defined in the file — give the candidate another name"
        )
    word_lists = {
        str(k): [str(word) for word in v] for k, v in (data.get("word_lists") or {}).items()
    }
    profiles = {
        str(k): _profile({**v, "name": str(k)}, {})
        for k, v in (data.get("profiles") or {}).items()
    }
    specs = data.get("variants")
    if not isinstance(specs, list) or not specs:
        raise VariantError(f"{path} has no 'variants' list")

    variants: list[Variant] = []
    for spec in specs:
        if not isinstance(spec, dict):
            raise VariantError(f"{path}: each variant must be an object, got {spec!r}")
        variants += expand(
            spec, prompts=prompts, word_lists=word_lists, profiles=profiles, model=model
        )

    seen: dict[str, str] = {}
    for variant in variants:
        if variant.name in seen:
            raise VariantError(
                f"{path}: two variants are both called {variant.name!r} — "
                "one would overwrite the other in the report"
            )
        seen[variant.name] = variant.fingerprint()
    return variants


__all__ = [
    "AXES",
    "DEFAULT_CANDIDATE",
    "NO_WORDS",
    "RESERVED_PROMPTS",
    "SHIPPED",
    "SHIPPED_AT_STANDARD",
    "VARIANTS_NAME",
    "Variant",
    "VariantError",
    "expand",
    "guard_freedom",
    "load_variants",
    "system_prompt",
]
