"""
What judges a cleanup provider's reply: the parsing and the output guards.

Copied from Dikta's ``dikta/cleanup.py`` on 2026-08-19 as part of
:mod:`tersio.cleanup`, and moved out of that module on its own.  Values go in,
text comes out or :class:`CleanerError` is raised: nothing here reaches a
network, a key or a prompt.

**This module never imports** :mod:`tersio.cleanup`.  That one imports from
here and re-exports what its callers use, so an import back would be a cycle.

It logs as ``tersio.cleanup``: a line about a reply reads in the log as part of
the cleanup.
"""

from __future__ import annotations

import logging
import re
from typing import Any

logger = logging.getLogger("tersio.cleanup")


class CleanerError(Exception):
    """Raised when the engine cannot complete a request.

    By :meth:`~tersio.cleanup.Cleaner.clean`, and by
    :meth:`~tersio.cleanup.Cleaner.revise` when the engine could not be
    reached or answered with an error.
    """


class UnusableReply(CleanerError):
    """The engine answered, but with nothing usable: no text, or a refusal of its own.

    A :class:`CleanerError` like every other, so a cleanup treats it as it
    always has.  Told apart for a revision (ticket #627): an engine that
    answered was reached, so its answer is told as *The engine's answer could
    not be used*, not as an unreachable engine.  Raised for a reply with no
    text, a 200 whose body cannot be read, and a provider's own safety stop
    (``stop_reason='refusal'``, ``content_filter``), which is not one of the
    revision's refusals.
    """


class ReplyCut(UnusableReply):
    """The reply stopped at the output-token ceiling: the front of an answer."""


# ---------------------------------------------------------------------------
# Guard thresholds (base values — tight, suitable for freedom 0-1)
# ---------------------------------------------------------------------------

# ALL CAPS guard: fraction of uppercase non-whitespace chars in output that
# triggers the guard.  0.70 -- normal Swedish text has ~10-20% uppercase
# (sentence starts, proper nouns); 70% means pathological ALL CAPS output.
# INVARIANT — not scaled by freedom level.
_GUARD_CAPS_FRACTION = 0.70

# Input caps ceiling: skip ALL CAPS guard if the input itself is mostly caps
# (e.g. abbreviation-heavy phrase) to avoid false positives.
_GUARD_CAPS_INPUT_CEILING = 0.50

# Length explosion guard base: output may not exceed this multiple of input.
# Freedom 0-1 uses this strict value; higher freedom levels loosen it
# (high freedom + structure dial can produce lists/paragraphs that grow text).
_GUARD_LENGTH_RATIO_BASE = 2.5

# Length guard floor for a translation (issues #319, #339): a translation's
# allowance is never less than ``floor x`` :data:`_GUARD_LENGTH_RATIO_BASE`
# (15 characters), and that minimum does not grow with the freedom dial.  English
# is often longer than Swedish, so ``tja`` -> ``Hi there.`` (3.0x) and
# ``sjukt`` -> ``That is crazy.`` (2.8x) would be refused by the 2.5x ratio and
# the translate key would hand back the Swedish.  6 gives a short phrase 15
# characters at every freedom: both of those pass, and a model that *answered*
# ("Hello! How can I help?", 22) is refused.  Longer input still follows the
# freedom's ratio.  Same-language cleanup has no floor.
_TRANSLATION_LENGTH_FLOOR_CHARS = 6

# Token overlap guard base: minimum fraction of input tokens found in output.
# Freedom 0-1 uses this strict value; higher freedom legitimately loses tokens
# when rephrasing, so the requirement is relaxed at freedom 2-3.
_GUARD_TOKEN_OVERLAP_BASE = 0.40

# Guard scaling per freedom level:
#   freedom 0-1 → base values (strict: max 2.5× length, min 40% overlap)
#   freedom 2   → looser: max 4.0× length, min 25% overlap
#   freedom 3   → very loose: max 6.0× length, min 15% overlap
#
# Rationale: freedom=3 explicitly permits "free rewrite — keep meaning".
# A rephrased sentence may share few surface tokens and may be structured
# into bullets/paragraphs (longer).  Pathological output (answered instead of
# cleaned, total non-sequitur) is still caught by the ALL CAPS guard and by
# the remaining threshold headroom.
_GUARD_SCALING: dict[int, tuple[float, float]] = {
    0: (_GUARD_LENGTH_RATIO_BASE, _GUARD_TOKEN_OVERLAP_BASE),  # 2.5 / 0.40
    1: (_GUARD_LENGTH_RATIO_BASE, _GUARD_TOKEN_OVERLAP_BASE),  # 2.5 / 0.40
    2: (4.0, 0.25),  # moderate rewriting allowed
    3: (6.0, 0.15),  # free rewrite — keep broad content overlap only
}


def _parse_openrouter_response(
    response: Any, who: str = "OpenRouter", dictation: str = ""
) -> str:
    """Pull the cleaned text out of an OpenAI-shaped HTTP response.

    *who* names the far end in every message: ``"OpenRouter"``, or
    ``"Own server"`` on that road.

    Split out of :meth:`~tersio.cleanup.Cleaner._call_openrouter` because it is
    the half with all the failure modes and none of the network: an OpenAI-compatible
    endpoint can fail by status code, by an ``error`` object inside a 200, by
    a body that is not JSON at all (a proxy's HTML error page), by a
    ``finish_reason`` of ``content_filter`` or ``length``, by returning text
    in a shape this parser does not read, and by simply returning nothing.
    Each is turned into a :class:`CleanerError` naming which one it was, so
    the log says what happened rather than "cleanup failed".

    These messages are logged, so none of them carries the reply's own text:
    a server may repeat the request, which holds the dictation.  What is kept
    is the HTTP status and the server's structured error message, and that is
    left out too when it repeats *dictation*.
    """
    status = getattr(response, "status_code", 0)
    if status in (401, 403):
        raise CleanerError(
            f"{who} authentication failed -- check the stored "
            f"{'password' if who == 'Own server' else 'key'} "
            f"(HTTP {status})"
        )
    if status == 429:
        raise CleanerError(f"{who} rate limit exceeded (HTTP 429)")
    if not 200 <= status < 300:
        raise CleanerError(
            f"{who} API error: HTTP {status}{_error_in_reply(response, dictation)}"
        )

    try:
        data = response.json()
    except Exception as exc:  # noqa: BLE001 -- httpx/json raise several types
        raise UnusableReply(
            f"{who} returned a body that is not JSON (HTTP {status})"
        ) from exc

    if not isinstance(data, dict):
        raise UnusableReply(
            f"{who} returned {type(data).__name__}, expected a JSON object"
        )

    # A 200 carrying an error object: OpenRouter reports some upstream
    # failures this way, so a status check alone would read it as success.
    #
    # Membership, not truthiness: `{"error": {}}` and `{"error": ""}` are both
    # falsy and both mean the request failed, and taking the success path on
    # them is the trap of a truthiness check on a field where an empty value is
    # meaningful.
    if "error" in data and data["error"] is not None:
        raise CleanerError(
            f"{who} API error: {_error_message(data['error'], dictation)}"
        )

    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise UnusableReply(f"{who} returned no choices")

    first = choices[0] if isinstance(choices[0], dict) else {}
    finish_reason = first.get("finish_reason")

    if finish_reason == "content_filter":
        raise UnusableReply(
            f"{who} refused to process the text "
            "(finish_reason='content_filter')"
        )

    # The OpenAI-compatible spelling of "I hit the max_tokens ceiling".  Same
    # decision as the Anthropic path -- see the note on truncated replies in
    # tersio/cleanup.py for why this is a failure rather than a short result.
    if finish_reason == "length":
        raise ReplyCut(
            f"{who} stopped at the output-token cap "
            "(finish_reason='length') -- the cleaned text would have been cut "
            "off, so the raw transcription is used instead"
        )

    message = first.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    result_text = _content_text(content)

    if not result_text:
        # Two different failures, told apart, because the log is the only
        # evidence the user has (CLAUDE.md § Judging a change).  "Nothing came
        # back" sends them to their key or their model; "text in a shape this
        # parser does not read" sends them here, which is where the fix is.
        if content is None or (isinstance(content, str) and not content.strip()):
            raise UnusableReply(f"{who} returned no text content")
        raise UnusableReply(
            f"{who} returned message.content as {type(content).__name__}, "
            f"and no text could be read out of it -- Tersio understands a "
            f"string or a list of content parts"
        )

    return result_text


def _content_text(content: Any) -> str:
    """Return the text of an OpenAI-compatible ``message.content``.

    Two shapes are in the wild on OpenRouter and both are well-formed:
    ``content`` is a plain string, or it is a **list of content parts**
    (``[{"type": "text", "text": "..."}, ...]``) — which is what several
    reasoning models return, with the reasoning in its own part.  Reading only
    the first shape turned every dictation on such a model into "returned no
    text content", a message that is not merely unhelpful but wrong.

    Parts that are not text are skipped rather than refused: a model that
    prefixes its answer with a reasoning part has still answered.
    """
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        pieces = [
            part["text"]
            for part in content
            if isinstance(part, dict)
            and part.get("type") == "text"
            and isinstance(part.get("text"), str)
        ]
        return "".join(pieces).strip()
    return ""


def _error_message(error: Any, dictation: str = "") -> str:
    """Describe an OpenRouter ``error`` field without ever answering ``None``.

    A gateway reporting insufficient credit as ``{"error": {"code": 402}}``
    used to produce ``OpenRouter API error: None`` — the "cleanup failed with
    no reason" outcome this module exists to prevent.  A dict without a usable
    ``message`` is therefore reported as that, with its numeric ``code`` if it
    has one.  The object itself is never printed: any other field of it may
    repeat the request, and this message is logged.
    """
    if isinstance(error, dict):
        message = error.get("message")
        if isinstance(message, str) and message.strip():
            return _without_echo(message.strip(), dictation)
        code = error.get("code")
        numbered = f" (code {code})" if type(code) is int else ""
        return f"no message in the error object{numbered}"
    if isinstance(error, str) and error.strip():
        return _without_echo(error.strip(), dictation)
    return f"unreadable error field of type {type(error).__name__}"


#: A run of this many characters shared between a server's error message and
#: the dictation counts as the message repeating it.  A shorter dictation has
#: to appear whole.  An echo cut shorter than this is not caught.
_ECHO_RUN_CHARS = 12

#: The most of a server's error message that is kept.
_ERROR_MESSAGE_LIMIT = 300


def _comparable(text: str) -> str:
    """*text* for the echo check: JSON ``\\uXXXX`` read, case and spacing gone."""
    text = re.sub(
        r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), text
    )
    text = re.sub(r"\\[nrt]", " ", text)
    return " ".join(text.casefold().split())


def _without_echo(message: str, dictation: str) -> str:
    """The server's *message*, unless it repeats part of *dictation*."""
    said = _comparable(dictation)
    if said:
        answered = _comparable(message)
        run = min(_ECHO_RUN_CHARS, len(said))
        if any(said[i : i + run] in answered for i in range(len(said) - run + 1)):
            return "the server's error message repeats the dictation, so it is left out"
    return message[:_ERROR_MESSAGE_LIMIT]


def _error_in_reply(response: Any, dictation: str) -> str:
    """``": <message>"`` for a failed reply's structured error, else why there is none.

    The reply's free text is never quoted: it may repeat the request.
    """
    try:
        data = response.json()
    except Exception:  # noqa: BLE001 -- the status is reported either way
        data = None
    if isinstance(data, dict) and data.get("error") is not None:
        return f": {_error_message(data['error'], dictation)}"
    return " (no structured error message in the reply)"


def _sdk_error_detail(exc: Exception, dictation: str) -> str:
    """The status and structured message of an Anthropic SDK error, never its text."""
    status = getattr(exc, "status_code", None)
    said = f"HTTP {status}" if status is not None else type(exc).__name__
    body = getattr(exc, "body", None)
    if isinstance(body, dict) and body.get("error") is not None:
        return f"{said}: {_error_message(body['error'], dictation)}"
    return f"{said} (no structured error message in the reply)"


# ---------------------------------------------------------------------------
# Output guard implementation (module-level for readability and testability)
# ---------------------------------------------------------------------------


def _check_output_guards(
    raw: str, cleaned: str, freedom_level: int = 0, *, translating: bool = False
) -> None:
    """Check *cleaned* against quality guards, scaled by *freedom_level*.

    Guard thresholds are tuned to the profile's freedom dial:
      - freedom 0-1: strict (base values — suitable for light cleanup).
      - freedom 2-3: relaxed (higher length-ratio, lower overlap requirement)
        because a legitimate high-freedom rewrite may diverge significantly
        from the surface form of the raw transcription.

    The ALL CAPS guard is invariant regardless of freedom level — pathological
    ALL CAPS output is never acceptable.

    **A translation skips the token-overlap guard, and its length allowance is
    the larger of the freedom's ratio times the input length and**
    :data:`_TRANSLATION_LENGTH_FLOOR_CHARS` **times the base ratio 2.5 (15
    characters), whatever the freedom** (GitHub issues #298, #319 and #339): the output is in another
    language, so it shares almost no tokens with the input and the overlap guard
    would refuse every one; and English is often longer than Swedish, so the
    plain ratio would refuse a correct rendering of a one- or two-word
    utterance.  The empty and ALL CAPS guards run on it unchanged.  A model
    that answered a short utterance with more than that allowance (``hej`` ->
    ``Hello! How can I help?``, 22 characters) is refused; an answer within
    the allowance is not told from a translation by length alone.

    Raises :class:`CleanerError` if any guard fires.  All logging uses the
    module logger (headless-safe under pythonw).

    Parameters
    ----------
    raw:
        The original transcription sent to the model.
    cleaned:
        The model output, already stripped of leading/trailing whitespace.
    freedom_level:
        The ``freedom`` dial value from the active profile (0–3).  Used to
        look up scaled thresholds from :data:`_GUARD_SCALING`.

    Raises
    ------
    CleanerError
        If any guard condition is met.
    """
    if not cleaned:
        logger.warning("output_guard: model returned empty string -- falling back")
        raise CleanerError("output_guard:empty -- model returned empty output")

    # Resolve scaled thresholds for this freedom level.
    clamped_freedom = max(0, min(3, freedom_level))
    length_ratio_threshold, token_overlap_threshold = _GUARD_SCALING[clamped_freedom]

    # ------------------------------------------------------------------
    # Guard 1: ALL CAPS detection (invariant — not scaled by freedom)
    # ------------------------------------------------------------------
    non_ws_raw = [c for c in raw if not c.isspace()]
    non_ws_out = [c for c in cleaned if not c.isspace()]

    if non_ws_raw and non_ws_out:
        input_caps_frac = sum(1 for c in non_ws_raw if c.isupper()) / len(non_ws_raw)
        output_caps_frac = sum(1 for c in non_ws_out if c.isupper()) / len(non_ws_out)

        if (
            input_caps_frac < _GUARD_CAPS_INPUT_CEILING
            and output_caps_frac >= _GUARD_CAPS_FRACTION
        ):
            logger.warning(
                "output_guard:all_caps -- output caps fraction %.2f >= %.2f "
                "(input caps fraction %.2f, input %d chars, output %d chars)",
                output_caps_frac,
                _GUARD_CAPS_FRACTION,
                input_caps_frac,
                len(raw),
                len(cleaned),
            )
            raise CleanerError(
                f"output_guard:all_caps -- model produced ALL CAPS output "
                f"(output {output_caps_frac:.0%} uppercase, threshold {_GUARD_CAPS_FRACTION:.0%})"
            )

    # ------------------------------------------------------------------
    # Guard 2: Length explosion (model answered instead of cleaned)
    # Threshold scales up with freedom to allow high-freedom rewrites and
    # structured output (bullet lists, paragraphs) that expand text length.
    # ------------------------------------------------------------------
    raw_len = len(raw.strip())
    cleaned_len = len(cleaned)
    # A translation's allowance is the freedom's ratio times the input, but never
    # less than the floor times the *base* ratio, so a short phrase has the same
    # room at every freedom.  The message still reports the real input length.
    allowance = raw_len * length_ratio_threshold
    if translating:
        allowance = max(
            allowance, _TRANSLATION_LENGTH_FLOOR_CHARS * _GUARD_LENGTH_RATIO_BASE
        )

    if raw_len > 0 and cleaned_len > allowance:
        if translating:
            limit = (
                f"allowance {allowance:.0f} chars for a translation, "
                f"ratio {length_ratio_threshold:.1f}x, "
                f"floor {_TRANSLATION_LENGTH_FLOOR_CHARS} input chars, "
                f"freedom={clamped_freedom}"
            )
        else:
            limit = f"threshold {length_ratio_threshold:.1f}x, freedom={clamped_freedom}"
        logger.warning(
            "output_guard:length_explosion -- output %d chars is %.1fx input %d chars "
            "(%s)",
            cleaned_len,
            cleaned_len / raw_len,
            raw_len,
            limit,
        )
        raise CleanerError(
            f"output_guard:length_explosion -- output {cleaned_len} chars is "
            f"{cleaned_len / raw_len:.1f}x input {raw_len} chars ({limit})"
        )

    # ------------------------------------------------------------------
    input_tokens = set(raw.lower().split())
    output_tokens = set(cleaned.lower().split())

    if len(input_tokens) >= 4 and not translating:
        overlap = len(input_tokens & output_tokens) / len(input_tokens)
        if overlap < token_overlap_threshold:
            logger.warning(
                "output_guard:token_divergence -- token overlap %.2f < %.2f "
                "(freedom=%d, input %d chars, output %d chars)",
                overlap,
                token_overlap_threshold,
                clamped_freedom,
                len(raw),
                len(cleaned),
            )
            raise CleanerError(
                f"output_guard:token_divergence -- only {overlap:.0%} of input tokens "
                f"found in output (threshold {token_overlap_threshold:.0%}, "
                f"freedom={clamped_freedom})"
            )
