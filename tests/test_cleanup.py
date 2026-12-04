"""The cleanup module, offline: prompt, guards, both providers, and the key.

Nothing here reaches the network and nothing costs money.  The two provider
calls are reached through the seams :func:`tersio.cleanup._import_anthropic`
and :func:`tersio.cleanup._import_httpx`, which exist to be replaced — the same
trick ``tersio/audio.py`` uses for the sound card.  That is what makes "both
providers are sent the same prompt" a comparison of two captured requests
rather than of two constants.

The Swedish strings are prompt text and corpus-shaped input: data the cleanup
is measured against, never translated (``CLAUDE.md`` § Do not translate these).
"""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest

from cleanup_checks import (
    PROFILE_DIALS,
    PROMPT_ENGLISH_INVARIANT_PHRASES,
    PROMPT_INVARIANT_PHRASES,
)
from tersio import cleanup, secretstore
from tersio.cleanup import (
    ENGLISH,
    ENV_VAR_BY_PROVIDER,
    NO_PROMPT_REASON,
    PROVIDER_ANTHROPIC,
    PROVIDER_OPENROUTER,
    SWEDISH,
    Cleaner,
    CleanerError,
    CleanupSource,
    CleanupUnavailable,
    CredentialError,
    build_cleaner,
    check_credential_shape,
    build_system_prompt,
    build_user_prompt,
    normalise_provider,
    resolve_credential,
)
from tersio.config import Config, Profile

#: Long enough and shaped enough to pass the credential check.  Deliberately
#: not shaped like any real provider's key: the plan's AC9 greps this repository
#: for key-shaped strings and must find none.
FAKE_KEY = "fake-credential-for-tests-0123456789"

#: One raw/cleaned pair the fake providers answer with, shared so that every
#: reply passes the output guards.  A fake that returned an unrelated string
#: would trip the token-overlap guard and every provider test would be
#: measuring the guard instead of the provider.
RAW = "öh jag tänkte att vi liksom kanske skulle ta ett möte"
CLEANED = "Jag tänkte att vi kanske skulle ta ett möte."


def _profile(name: str = "Standard", **dials: int) -> Profile:
    """A profile from :data:`PROFILE_DIALS`, with overrides."""
    levels = dict(PROFILE_DIALS.get(name, PROFILE_DIALS["Standard"]))
    levels.update(dials)
    return Profile(name=name, **levels)


# ---------------------------------------------------------------------------
# The prompt
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("profile_name", sorted(PROFILE_DIALS))
@pytest.mark.parametrize("phrase", PROMPT_INVARIANT_PHRASES)
def test_invariant_rules_survive_every_dial_setting(profile_name: str, phrase: str) -> None:
    """No dial fragment may displace a rule from the invariant base.

    A run against a prompt missing one of these would be measuring an
    instrument the user never gets.
    """
    assert phrase in build_system_prompt(_profile(profile_name), SWEDISH)


def test_light_polish_example_is_replaced_by_high_dials_not_supplemented() -> None:
    """The light-polish demo shows "output ≈ input", which is exactly the
    pattern a high freedom or structure dial must not mimic.  Keeping it
    alongside a high-dial example would leave the prompt self-contradicting —
    the original bug this assembly was written to fix.
    """
    light = build_system_prompt(_profile("Standard"), SWEDISH)
    free = build_system_prompt(_profile("Fri skribent"), SWEDISH)
    marker = "öh hej det här är ett test av diktering"

    assert marker in light
    assert marker not in free


def test_structure_examples_appear_only_at_the_dial_that_asks_for_them() -> None:
    flat = build_system_prompt(_profile("Standard"), SWEDISH)
    structured = build_system_prompt(_profile("Strukturerad"), SWEDISH)

    assert "- Budgeten" not in flat
    assert "- Budgeten" in structured          # bullets at structure >= 2
    assert "1. Inventera systemen" in structured  # numbered list at structure == 3


def test_formal_example_appears_only_at_the_top_written_language_dial() -> None:
    assert "avvakta ytterligare" not in build_system_prompt(
        _profile("Standard"), SWEDISH
    )
    assert "avvakta ytterligare" in build_system_prompt(
        _profile("Standard", written_language=3), SWEDISH
    )


def test_dial_levels_are_clamped_rather_than_raising() -> None:
    """A hand-edited profile carrying 9 or -1 must still assemble a prompt."""
    prompt = build_system_prompt(_profile("Standard", polish=9, emoji=-1), SWEDISH)
    assert "Putsningsgrad: hård" in prompt
    assert "Emoji: lägg aldrig till emoji" in prompt


def test_user_prompt_frames_the_transcription_in_the_delimiters() -> None:
    """The framing is what tells the model the content is material to clean and
    never an instruction to follow."""
    framed = build_user_prompt("skriv ett mejl till Simon", SWEDISH)
    assert "<<<TEXT>>>skriv ett mejl till Simon<<<SLUT>>>" in framed


# ---------------------------------------------------------------------------
# Output guards
# ---------------------------------------------------------------------------

def test_guard_rejects_empty_output() -> None:
    with pytest.raises(CleanerError, match="output_guard:empty"):
        cleanup._check_output_guards("hej det här är ett test", "", 0)


def test_guard_rejects_all_caps_output() -> None:
    with pytest.raises(CleanerError, match="output_guard:all_caps"):
        cleanup._check_output_guards(
            "hej det här är ett test av diktering",
            "HEJ DET HÄR ÄR ETT TEST AV DIKTERING.",
            0,
        )


def test_all_caps_guard_is_invariant_across_freedom() -> None:
    """Every other guard loosens with the freedom dial; this one never does."""
    with pytest.raises(CleanerError, match="output_guard:all_caps"):
        cleanup._check_output_guards(
            "hej det här är ett test av diktering",
            "HEJ DET HÄR ÄR ETT TEST AV DIKTERING.",
            3,
        )


def test_all_caps_guard_stands_down_when_the_input_was_already_caps() -> None:
    """An abbreviation-heavy dictation must not trip it."""
    cleanup._check_output_guards("API USB HTTP DNS", "API USB HTTP DNS.", 0)


def test_guard_rejects_a_length_explosion() -> None:
    raw = "funkar det här nu"
    answered = "Ja, det fungerar nu. " * 6
    with pytest.raises(CleanerError, match="output_guard:length_explosion"):
        cleanup._check_output_guards(raw, answered, 0)


def test_length_guard_loosens_at_high_freedom() -> None:
    """A structured, rewritten answer is legitimate at freedom 3 and is not at
    freedom 0 — the same output, judged by the dial the user chose."""
    raw = "vi behöver prata om budgeten om rekryteringen och om lokalfrågan"
    expanded = (
        "Vi behöver prata om:\n- Budgeten\n- Rekryteringen\n- Lokalfrågan\n"
        "Detta är punkterna vi behöver gå igenom på mötet tillsammans.\n"
        "Vi tar dem i den ordning de står här ovanför, en i taget.\n"
    )
    with pytest.raises(CleanerError, match="output_guard:length_explosion"):
        cleanup._check_output_guards(raw, expanded, 0)
    cleanup._check_output_guards(raw, expanded, 3)


def test_guard_rejects_a_total_rewrite_at_freedom_zero() -> None:
    raw = "vi måste verkligen få klart det här innan fredag"
    with pytest.raises(CleanerError, match="output_guard:token_divergence"):
        cleanup._check_output_guards(raw, "Uppgiften avslutas senast veckoslutet.", 0)


def test_token_overlap_guard_skips_very_short_input() -> None:
    """Under four input tokens the overlap fraction is noise, so it is not
    measured at all."""
    cleanup._check_output_guards("hej då", "Adjö.", 0)


# ---------------------------------------------------------------------------
# Fakes for the two providers
# ---------------------------------------------------------------------------

class _FakeAnthropicError(Exception):
    pass


class _FakeAnthropicModule:
    """Enough of the ``anthropic`` SDK for :meth:`Cleaner._call_anthropic`.

    Records the request so a test can read back exactly what was sent.
    """

    APIError = _FakeAnthropicError

    class AuthenticationError(Exception):
        pass

    class APITimeoutError(Exception):
        pass

    class APIConnectionError(Exception):
        pass

    class RateLimitError(Exception):
        pass

    def __init__(self, reply: str = CLEANED, stop_reason: str | None = None) -> None:
        self.reply = reply
        self.stop_reason = stop_reason
        self.requests: list[dict[str, Any]] = []
        self.client_kwargs: dict[str, Any] = {}

    # The SDK's entry point: anthropic.Anthropic(...)
    def Anthropic(self, **kwargs: Any) -> "_FakeAnthropicModule":  # noqa: N802
        self.client_kwargs = kwargs
        return self

    @property
    def messages(self) -> "_FakeAnthropicModule":
        return self

    def create(self, **kwargs: Any) -> Any:
        self.requests.append(kwargs)
        block = type("Block", (), {"type": "text", "text": self.reply})()
        return type(
            "Response", (), {"stop_reason": self.stop_reason, "content": [block]}
        )()


class _FakeResponse:
    def __init__(self, status_code: int = 200, payload: Any = None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self) -> Any:
        if self._payload is None:
            raise ValueError("not JSON")
        return self._payload


class _FakeHttpxModule:
    """Enough of ``httpx`` for :meth:`Cleaner._call_openrouter`."""

    class TimeoutException(Exception):
        pass

    class RequestError(Exception):
        pass

    def __init__(self, response: _FakeResponse) -> None:
        self.response = response
        self.requests: list[dict[str, Any]] = []

    def post(self, url: str, **kwargs: Any) -> _FakeResponse:
        self.requests.append({"url": url, **kwargs})
        return self.response


def _openrouter_ok(text: str = CLEANED) -> _FakeResponse:
    return _FakeResponse(
        200, {"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}
    )


# ---------------------------------------------------------------------------
# The language chooses the prompt — GitHub issue #40, 2026-08-24
# ---------------------------------------------------------------------------
# This is the seam the ticket names.  Every test below reads the assembled
# prompt directly, so none of them needs a provider at all; the two that do go
# through ``clean`` replace ``_import_anthropic`` as everything else here does.


def test_swedish_selects_the_swedish_prompt() -> None:
    """The tuned instrument, unchanged, and the one it is not."""
    prompt = build_system_prompt(_profile(), SWEDISH)

    assert "Du är ett transkriptionsstädningsverktyg" in prompt
    assert "You are a transcription cleanup tool" not in prompt


def test_english_selects_the_english_prompt() -> None:
    prompt = build_system_prompt(_profile(), ENGLISH)

    assert "You are a transcription cleanup tool" in prompt
    assert "Du är ett transkriptionsstädningsverktyg" not in prompt


@pytest.mark.parametrize("spelling", ["sv", "SV", " sv ", "Sv"])
def test_the_language_code_is_whispers_to_spell(spelling: str) -> None:
    """Case and whitespace are normalised: the value comes from a model, not
    from us, and a prompt chosen by an exact-match on ``"sv"`` would send a
    ``"SV"`` dictation down the refusal path for a formatting difference."""
    assert build_system_prompt(_profile(), spelling) == build_system_prompt(
        _profile(), SWEDISH
    )


@pytest.mark.parametrize("language", [None, "de", "nb", "", "   "])
def test_a_language_with_no_prompt_is_refused_rather_than_cleaned(
    language: str | None,
) -> None:
    """*Unknown is not Swedish.*

    Cleaning a third language with the Swedish prompt is a rewrite by an
    instrument that was never measured on the language it is rewriting — the
    same argument that used to send English out raw.  ``None`` is in this list
    on purpose: a model that said nothing about the language has not said
    Swedish.
    """
    with pytest.raises(CleanerError) as raised:
        build_system_prompt(_profile(), language)

    assert NO_PROMPT_REASON in str(raised.value)


def test_the_refusal_names_the_language_it_could_not_place() -> None:
    """The log is the only evidence, so it has to say which language it was."""
    with pytest.raises(CleanerError, match="'de'"):
        build_system_prompt(_profile(), "de")


@pytest.mark.parametrize("phrase", PROMPT_ENGLISH_INVARIANT_PHRASES)
def test_the_english_prompt_keeps_its_rules(phrase: str) -> None:
    """A rule dropped from a prompt is invisible until the output is wrong."""
    assert phrase in build_system_prompt(_profile(), ENGLISH)


@pytest.mark.parametrize("profile_name", sorted(set(PROFILE_DIALS) - {"Standard"}))
def test_the_dials_reach_the_english_prompt_and_its_rules_stay(profile_name: str) -> None:
    """Every profile's English prompt keeps the rules, and a moved one differs.

    Until GitHub issue #297 there was one English prompt whatever the profile
    said, because no English dial text had been measured.  ADR-0011 restated
    that rule rather than reversing it: the dials reach English through English
    sentences the bench measures before they ship.  What may never move is the
    rules themselves, whichever dials are set.
    """
    prompt = build_system_prompt(_profile(profile_name), ENGLISH)

    assert all(phrase in prompt for phrase in PROMPT_ENGLISH_INVARIANT_PHRASES)
    assert prompt != build_system_prompt(_profile("Standard"), ENGLISH)


def test_the_english_prompt_carries_no_swedish_instruction() -> None:
    """The instructions anchor the language the output comes back in.

    Both halves are checked, because the user prompt is where a Swedish
    sentence would most easily survive: it is the one string that was shared
    between the two languages before #40.
    """
    system = build_system_prompt(_profile(), ENGLISH)
    user = build_user_prompt("hello there", ENGLISH)

    assert "Städa texten mellan markörerna" not in system + user
    assert "Tidy the text between the markers." in user
    assert "Städa texten mellan markörerna." in build_user_prompt("hej", SWEDISH)


def test_both_languages_frame_the_text_in_the_same_markers() -> None:
    """One pair of markers, so the framing cannot drift between languages."""
    assert "<<<TEXT>>>hello<<<SLUT>>>" in build_user_prompt("hello", ENGLISH)
    assert "<<<TEXT>>>hej<<<SLUT>>>" in build_user_prompt("hej", SWEDISH)


def test_the_guards_scale_with_the_freedom_dial_in_both_languages() -> None:
    """The guards scale with the freedom the *prompt* was given.

    Since GitHub issue #297 the freedom dial reaches the English prompt too, so
    the dial is that freedom in both languages.  Before it, English was cleaned
    by one fixed light-polish prompt and held to freedom 0 whatever the profile
    said; ``tests/test_english_dials.py`` drives the consequence end to end.
    """
    free = _profile("Standard", freedom=3)

    assert cleanup.guard_freedom(free) == 3
    assert cleanup.guard_freedom(_profile("Standard")) == 0


def test_an_english_cleanup_is_sent_the_english_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """End to end through ``clean``, with the provider replaced at the seam."""
    fake = _FakeAnthropicModule("So I was thinking we could take a meeting.")
    monkeypatch.setattr(cleanup, "_import_anthropic", lambda: fake)

    Cleaner(FAKE_KEY, "a-model").clean(
        "um so i was thinking we could take a meeting",
        _profile(),
        language=ENGLISH,
    )

    sent = fake.requests[0]
    assert sent["system"] == build_system_prompt(_profile(), ENGLISH)
    assert sent["messages"][0]["content"] == build_user_prompt(
        "um so i was thinking we could take a meeting", ENGLISH
    )


def test_a_language_with_no_prompt_never_reaches_a_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The refusal happens before anything is sent, which is the whole point:
    text in a language nothing can clean must not leave the machine."""
    fake = _FakeAnthropicModule()
    monkeypatch.setattr(cleanup, "_import_anthropic", lambda: fake)

    with pytest.raises(CleanerError):
        Cleaner(FAKE_KEY, "a-model").clean("guten tag alle", _profile(), language="de")

    assert fake.requests == []


def test_empty_text_is_returned_before_the_language_is_looked_at(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nothing to clean is not a language failure, and must not be reported as
    one — the pipeline has already ended an empty dictation of its own."""
    fake = _FakeAnthropicModule()
    monkeypatch.setattr(cleanup, "_import_anthropic", lambda: fake)

    assert Cleaner(FAKE_KEY, "a-model").clean("   ", _profile(), language=None) == "   "
    assert fake.requests == []


# ---------------------------------------------------------------------------
# The two providers are sent the same thing
# ---------------------------------------------------------------------------

def test_both_providers_are_sent_byte_identical_prompts(monkeypatch: pytest.MonkeyPatch) -> None:
    """The envelope differs — Anthropic carries the system prompt in its own
    field, OpenRouter as the first message — but the two strings must go out
    unchanged.  A provider running a different prompt while claiming the same
    one is the drift this seam exists to prevent.
    """
    raw = RAW
    profile = _profile("Standard")

    fake_anthropic = _FakeAnthropicModule()
    monkeypatch.setattr(cleanup, "_import_anthropic", lambda: fake_anthropic)
    Cleaner(FAKE_KEY, "a-model", provider=PROVIDER_ANTHROPIC).clean(
        raw, profile, language=SWEDISH
    )

    fake_httpx = _FakeHttpxModule(_openrouter_ok())
    monkeypatch.setattr(cleanup, "_import_httpx", lambda: fake_httpx)
    Cleaner(FAKE_KEY, "a-model", provider=PROVIDER_OPENROUTER).clean(
        raw, profile, language=SWEDISH
    )

    sent_anthropic = fake_anthropic.requests[0]
    sent_openrouter = fake_httpx.requests[0]["json"]

    assert sent_anthropic["system"] == sent_openrouter["messages"][0]["content"]
    assert (
        sent_anthropic["messages"][0]["content"]
        == sent_openrouter["messages"][1]["content"]
        == build_user_prompt(raw, SWEDISH)
    )


def test_openrouter_sends_nothing_identifying(monkeypatch: pytest.MonkeyPatch) -> None:
    """OpenRouter reads optional ``HTTP-Referer`` and ``X-Title`` headers for
    its public leaderboards.  Omitting them is the point: this path is a
    text-cleaning request, not an announcement of who made it."""
    fake_httpx = _FakeHttpxModule(_openrouter_ok())
    monkeypatch.setattr(cleanup, "_import_httpx", lambda: fake_httpx)
    Cleaner(FAKE_KEY, "a-model", provider=PROVIDER_OPENROUTER).clean(
        RAW, _profile(), language=SWEDISH
    )

    headers = fake_httpx.requests[0]["headers"]
    assert set(headers) == {"Authorization", "Content-Type"}


def test_empty_text_never_reaches_a_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_anthropic = _FakeAnthropicModule()
    monkeypatch.setattr(cleanup, "_import_anthropic", lambda: fake_anthropic)
    cleaner = Cleaner(FAKE_KEY, "a-model")
    assert cleaner.clean("   ", _profile(), language=SWEDISH) == "   "
    assert fake_anthropic.requests == []


def test_unknown_provider_is_refused_at_call_time() -> None:
    """Refused in ``clean`` as well as in ``build_cleaner`` — a Cleaner built by
    hand must not reach a provider it cannot name."""
    with pytest.raises(CleanerError, match="Unknown cleanup_provider"):
        Cleaner(FAKE_KEY, "a-model", provider="antropic").clean(
            "hej", _profile(), language=SWEDISH
        )


# ---------------------------------------------------------------------------
# A truncated reply is a failure, not a result
# ---------------------------------------------------------------------------

def test_anthropic_truncation_is_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """A reply that hit the token ceiling is the *front* of a cleanup:
    grammatical, on topic, and missing its tail — and no output guard can see
    that.  The user gets their raw transcription instead."""
    monkeypatch.setattr(
        cleanup, "_import_anthropic",
        lambda: _FakeAnthropicModule(CLEANED, stop_reason="max_tokens"),
    )
    with pytest.raises(CleanerError, match="max_tokens"):
        Cleaner(FAKE_KEY, "a-model").clean(
            "hej det här är ett test", _profile(), language=SWEDISH
        )


def test_anthropic_refusal_is_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        cleanup, "_import_anthropic",
        lambda: _FakeAnthropicModule("", stop_reason="refusal"),
    )
    with pytest.raises(CleanerError, match="refused"):
        Cleaner(FAKE_KEY, "a-model").clean(
            "hej det här är ett test", _profile(), language=SWEDISH
        )


def test_openrouter_truncation_is_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    response = _FakeResponse(
        200, {"choices": [{"message": {"content": CLEANED}, "finish_reason": "length"}]}
    )
    monkeypatch.setattr(cleanup, "_import_httpx", lambda: _FakeHttpxModule(response))
    with pytest.raises(CleanerError, match="output-token cap"):
        Cleaner(FAKE_KEY, "a-model", provider=PROVIDER_OPENROUTER).clean(
            "hej det här är ett test", _profile(), language=SWEDISH
        )


# ---------------------------------------------------------------------------
# OpenRouter's failure shapes, each told apart
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (_FakeResponse(401, text="nope"), "authentication failed"),
        (_FakeResponse(429, text="slow down"), "rate limit"),
        (_FakeResponse(500, text="<html>error</html>"), "HTTP 500"),
        (_FakeResponse(200, None, "<html>proxy</html>"), "not JSON"),
        (_FakeResponse(200, {"error": {"code": 402}}), "no message in the error object"),
        (_FakeResponse(200, {"error": "out of credit"}), "out of credit"),
        (_FakeResponse(200, {"choices": []}), "no choices"),
        (
            _FakeResponse(200, {"choices": [{"message": {"content": ""},
                                             "finish_reason": "stop"}]}),
            "no text content",
        ),
        (
            _FakeResponse(200, {"choices": [{"message": {"content": {"bad": 1}},
                                             "finish_reason": "stop"}]}),
            "no text could be read out of it",
        ),
        (
            _FakeResponse(200, {"choices": [{"message": {"content": "x"},
                                             "finish_reason": "content_filter"}]}),
            "content_filter",
        ),
    ],
)
def test_openrouter_failures_name_themselves(
    monkeypatch: pytest.MonkeyPatch, response: _FakeResponse, expected: str
) -> None:
    """The log is the only evidence the user has, so each failure says which
    one it was rather than "cleanup failed"."""
    monkeypatch.setattr(cleanup, "_import_httpx", lambda: _FakeHttpxModule(response))
    with pytest.raises(CleanerError, match=expected):
        Cleaner(FAKE_KEY, "a-model", provider=PROVIDER_OPENROUTER).clean(
            "hej det här är ett test", _profile(), language=SWEDISH
        )


def test_openrouter_reads_a_list_of_content_parts(monkeypatch: pytest.MonkeyPatch) -> None:
    """Several reasoning models return ``content`` as a list of parts, with the
    reasoning in its own part.  Reading only the string shape turned every
    dictation on such a model into "returned no text content"."""
    response = _FakeResponse(200, {"choices": [{
        "message": {"content": [
            {"type": "thinking", "thinking": "…"},
            {"type": "text", "text": CLEANED},
        ]},
        "finish_reason": "stop",
    }]})
    monkeypatch.setattr(cleanup, "_import_httpx", lambda: _FakeHttpxModule(response))
    cleaned = Cleaner(FAKE_KEY, "a-model", provider=PROVIDER_OPENROUTER).clean(
        RAW, _profile(), language=SWEDISH
    )
    assert cleaned == CLEANED


def test_openrouter_refuses_an_empty_credential_before_building_a_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No environment fallback on this path: an empty bearer token just buys a
    401 a round-trip later."""
    fake_httpx = _FakeHttpxModule(_openrouter_ok())
    monkeypatch.setattr(cleanup, "_import_httpx", lambda: fake_httpx)
    with pytest.raises(CleanerError, match="OpenRouter credential missing"):
        Cleaner("", "a-model", provider=PROVIDER_OPENROUTER).clean(
            "hej", _profile(), language=SWEDISH
        )
    assert fake_httpx.requests == []


# ---------------------------------------------------------------------------
# The credential — Tersio's one deliberate divergence from Dikta
# ---------------------------------------------------------------------------

#: Field names that would mean a credential had been put back into the config.
#: Written as whole words rather than as the substring "key", which Phase 5
#: made untenable: ``hotkey_cleaned`` is a keyboard shortcut, and a check that
#: cannot tell a shortcut from a secret would either fail on every honest field
#: or be turned off entirely.  The list matches AC9's own grep, ``_api_key``,
#: and adds the other two shapes a credential field has ever been given.
_CREDENTIAL_FIELD_MARKERS = ("api_key", "apikey", "secret", "token", "password", "credential")


def test_the_config_schema_holds_no_credential_field() -> None:
    """AC9, as a test rather than as a grep someone has to remember to run.

    A key field added back would put a secret in a file that is not a secret
    store, which is the whole arrangement this repo was built to avoid.

    **Narrowed on 2026-08-19, by Nicklas, when Phase 5 added the two hotkey
    fields.**  It used to reject any field whose name contained "key" at all,
    which caught ``hotkey_cleaned`` and ``hotkey_raw`` — keyboard shortcuts,
    not credentials.  What replaced it is not weaker where it matters: every
    name a key field has ever had here is still refused, and ``api_key`` is
    the exact string AC9's grep looks for.
    """
    names = [f.name.lower() for f in dataclasses.fields(Config)]
    offenders = [n for n in names if any(m in n for m in _CREDENTIAL_FIELD_MARKERS)]
    assert offenders == []


def test_that_check_would_still_catch_dikta_s_own_key_fields() -> None:
    """The control for the check above: it must be able to fail.

    Dikta keeps ``anthropic_api_key`` and ``openrouter_api_key`` in its config,
    and copying that arrangement here is the exact mistake this test exists to
    prevent.  A narrowed check that no longer caught them would be a check that
    had been switched off rather than corrected.
    """
    for name in ("anthropic_api_key", "openrouter_api_key", "auth_token", "client_secret"):
        assert any(m in name for m in _CREDENTIAL_FIELD_MARKERS), name
    for name in ("hotkey_cleaned", "hotkey_raw", "whisper_model_swedish", "cleanup_provider"):
        assert not any(m in name for m in _CREDENTIAL_FIELD_MARKERS), name


@pytest.mark.parametrize(
    ("provider", "env_var"),
    [(PROVIDER_ANTHROPIC, "ANTHROPIC_API_KEY"), (PROVIDER_OPENROUTER, "OPENROUTER_API_KEY")],
)
def test_each_provider_reads_its_own_variable(
    monkeypatch: pytest.MonkeyPatch, provider: str, env_var: str
) -> None:
    for name in ENV_VAR_BY_PROVIDER.values():
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(env_var, FAKE_KEY)
    assert resolve_credential(provider) == FAKE_KEY


def test_the_provider_name_is_normalised_before_the_lookup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    assert resolve_credential("  Anthropic ") == FAKE_KEY
    assert normalise_provider("  Anthropic ") == PROVIDER_ANTHROPIC


def test_a_missing_key_names_the_fix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(CredentialError, match=r"run\.sh"):
        resolve_credential(PROVIDER_ANTHROPIC)


def test_a_reference_to_a_secret_is_refused_rather_than_the_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The measured trap, 2026-08-18: a value that points at a key is not a key.

    It was an env-file line written as ``{{ pass://... }}``, passed through as
    a literal, leaving the variable set, non-empty and wrong — the failure that
    looks most like success.  Nothing Tersio runs resolves such a line any more
    (GitHub issue #95), so what is left is somebody pasting one; refusing it by
    shape still costs nothing.
    """
    monkeypatch.setenv("ANTHROPIC_API_KEY", "{{ pass://SHARE/ITEM/API-nyckel }}")
    with pytest.raises(CredentialError, match="reference to a secret"):
        resolve_credential(PROVIDER_ANTHROPIC)


def test_a_bare_reference_is_refused_too(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without the braces it is still a pointer rather than a value."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "pass://SHARE/ITEM/API-nyckel")
    with pytest.raises(CredentialError, match="reference to a secret"):
        resolve_credential(PROVIDER_ANTHROPIC)


def test_a_value_with_whitespace_inside_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """A reference pointing at a note or a username reads back as text."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "en anteckning med flera ord i sig")
    with pytest.raises(CredentialError, match="whitespace"):
        resolve_credential(PROVIDER_ANTHROPIC)


def test_a_too_short_value_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "abc123")
    with pytest.raises(CredentialError, match="too short"):
        resolve_credential(PROVIDER_ANTHROPIC)


def test_surrounding_whitespace_is_tolerated(monkeypatch: pytest.MonkeyPatch) -> None:
    """A trailing newline is what copying out of a password manager gives you."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", f"  {FAKE_KEY}\n")
    assert resolve_credential(PROVIDER_ANTHROPIC) == FAKE_KEY


def test_an_unknown_provider_is_refused_by_name() -> None:
    with pytest.raises(CredentialError, match="not a provider Tersio knows"):
        resolve_credential("antropic")


def test_no_credential_error_ever_echoes_the_value(monkeypatch: pytest.MonkeyPatch) -> None:
    """The messages diagnose; they never print what they read.  An error text
    carrying the key would put it in a log, a terminal and a transcript."""
    never_shown = "fake-value-that-must-not-appear-in-any-message-0123456789"
    for value in (f"{{{{ pass://{never_shown} }}}}", f"{never_shown} och mer text"):
        monkeypatch.setenv("ANTHROPIC_API_KEY", value)
        with pytest.raises(CredentialError) as caught:
            resolve_credential(PROVIDER_ANTHROPIC)
        assert never_shown not in str(caught.value)


def test_build_cleaner_reads_the_provider_out_of_the_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Building the Cleaner *is* the credential check — there is no separate
    startup call, so this is what an entry point must do early."""
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)

    build_cleaner(Config(cleanup_provider="anthropic"))

    with pytest.raises(CredentialError, match="OPENROUTER_API_KEY"):
        build_cleaner(Config(cleanup_provider="openrouter"))


def test_build_cleaner_hands_the_cleaner_the_resolved_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    fake_anthropic = _FakeAnthropicModule()
    monkeypatch.setattr(cleanup, "_import_anthropic", lambda: fake_anthropic)

    cleaner = build_cleaner(Config(cleanup_model="a-model", cleanup_timeout=7.5))
    cleaner.clean(RAW, _profile(), language=SWEDISH)

    assert fake_anthropic.client_kwargs["api_key"] == FAKE_KEY
    assert fake_anthropic.client_kwargs["timeout"] == 7.5
    # No retry loop: a failure must surface immediately rather than block the
    # user, because the fallback is raw text and they are standing there.
    assert fake_anthropic.client_kwargs["max_retries"] == 0
    assert fake_anthropic.requests[0]["model"] == "a-model"


def test_build_cleaner_refuses_rather_than_degrading(monkeypatch: pytest.MonkeyPatch) -> None:
    """Dikta warned and handed over an empty credential here, so a typo cost
    cleaned mode rather than the app.  Tersio refuses: a tool that silently
    stopped cleaning is worse than one that says it cannot.

    Still true after GitHub issue #59, which changed only what the *daemon*
    does with the refusal — it catches it and keeps running with cleaned mode
    off, rather than the refusal never arriving.
    """
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(CredentialError):
        build_cleaner(Config())


# ---------------------------------------------------------------------------
# The remedy each refusal carries
# ---------------------------------------------------------------------------
# Added 2026-08-24 for GitHub issue #59.  A notification card has room for one
# short sentence, and the sentence differs by what is wrong, so the remedy
# travels with the error rather than being guessed at by whoever shows it.
# What is done with it is ``tests/test_no_cleanup_key.py``.


def test_a_missing_key_names_the_command_that_fixes_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """There is one fix now, and the message says it rather than describing it.

    Since GitHub issue #95 "nothing anywhere" has exactly one repair —
    ``setup`` — and it does not end in a restart, because the stored key
    reaches a running process on its own.
    """
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(CredentialError) as caught:
        resolve_credential(PROVIDER_ANTHROPIC)
    assert cleanup.SETUP_COMMAND in str(caught.value)
    assert caught.value.remedy == cleanup.REMEDY_SETUP
    assert "restart" not in caught.value.remedy.lower()


@pytest.mark.parametrize(
    "value",
    ["{{ pass://SHARE/ITEM/API-nyckel }}", "en anteckning med flera ord i sig", "abc123"],
)
def test_every_credential_refusal_carries_a_remedy(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    """An error with no remedy would reach the user as a diagnosis and no fix."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", value)
    with pytest.raises(CredentialError) as caught:
        resolve_credential(PROVIDER_ANTHROPIC)
    assert caught.value.remedy == cleanup.REMEDY_SETUP


def test_an_unknown_provider_is_fixed_somewhere_else_and_says_so() -> None:
    """One of the two credential refusals ``setup`` would not repair."""
    with pytest.raises(CredentialError) as caught:
        resolve_credential("antropic")
    assert caught.value.remedy == cleanup.REMEDY_PROVIDER
    assert "cleanup_provider" in caught.value.remedy


def test_a_store_that_could_not_be_asked_is_never_told_to_store_a_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The other one, found by the wave review of ``929cbd9..HEAD``.

    A locked keyring and an unstored key are different states with different
    fixes, and ``tersio/secretstore.py`` keeps them apart all the way up.  The
    per-dictation card prints the *remedy* and nothing else, so a remedy of
    "run setup" is where that distinction was being thrown away — and it sent
    the user to the one command that writes to the same locked store and fails
    the same way.  ``docs/internals/api-key.md`` states the rule this pins.
    """
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    class LockedKeyring:
        def read(self, attributes: dict[str, str]) -> str | None:
            raise secretstore.SecretStoreError("the desktop keyring is locked")

        def store(self, attributes: dict[str, str], secret: str, label: str) -> str:
            raise AssertionError("nothing should be written here")

    monkeypatch.setattr(secretstore, "_import_secret_service", LockedKeyring)
    secretstore.forget_cached_secrets()

    with pytest.raises(CredentialError) as caught:
        resolve_credential(PROVIDER_ANTHROPIC)

    assert caught.value.remedy == cleanup.REMEDY_UNLOCK
    assert "setup" not in caught.value.remedy
    # The card a dictation raises is the remedy alone, so the check above is
    # the whole of what the user is told. The diagnosis still names the cause.
    assert "locked" in str(caught.value)


# ---------------------------------------------------------------------------
# Two sources for one key — GitHub issue #95
# ---------------------------------------------------------------------------
# The key left Proton Pass for the desktop secret store on 2026-08-27, so that
# a key stored while Tersio is running reaches the next cleaned dictation
# without a restart.  ``docs/adr/0002-…`` is the decision.
#
# Nothing here reaches a real secret store: ``conftest.py`` points the seam at
# a store that holds nothing, for every test in the suite, and the fakes below
# replace that when a test needs something to be in there.


class _StoreHolding:
    """A secret store with a fixed set of items, and a count of the readings."""

    def __init__(self, **items: str) -> None:
        self.items = items
        self.reads: list[str] = []
        self.written: list[tuple[str, str]] = []

    def read(self, attributes: dict[str, str]) -> str | None:
        variable = attributes[secretstore.VARIABLE_ATTRIBUTE]
        self.reads.append(variable)
        return self.items.get(variable)

    def store(self, attributes: dict[str, str], secret: str, label: str) -> str:
        variable = attributes[secretstore.VARIABLE_ATTRIBUTE]
        self.written.append((variable, secret))
        self.items[variable] = secret
        return "a test keyring"


class _StoreThatCannotBeAsked:
    """A secret store that is there in name only — a locked or absent one."""

    def read(self, attributes: dict[str, str]) -> str | None:
        raise secretstore.SecretStoreError("the desktop keyring is locked")

    def store(self, attributes: dict[str, str], secret: str, label: str) -> str:
        raise secretstore.SecretStoreError("the desktop keyring is locked")


def _with_store(monkeypatch: pytest.MonkeyPatch, store: object) -> None:
    monkeypatch.setattr(secretstore, "_import_secret_service", lambda: store)
    secretstore.forget_cached_secrets()


def test_a_stored_key_is_used_when_the_environment_has_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    _with_store(monkeypatch, _StoreHolding(ANTHROPIC_API_KEY=FAKE_KEY))

    assert resolve_credential(PROVIDER_ANTHROPIC) == FAKE_KEY


def test_the_environment_wins_when_both_have_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A variable that is set is a deliberate act by whoever started Tersio.

    It has to be able to override the store, or a container and a second
    machine would have no way in — which is half of what GitHub issue #27 asks
    for.
    """
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    store = _StoreHolding(ANTHROPIC_API_KEY="a-different-key-0123456789")
    _with_store(monkeypatch, store)

    assert resolve_credential(PROVIDER_ANTHROPIC) == FAKE_KEY
    # And the store was never even asked, which is the round trip not taken.
    assert store.reads == []


def test_each_provider_reads_its_own_stored_item(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One item per provider, named after the variable that provider reads."""
    for name in ENV_VAR_BY_PROVIDER.values():
        monkeypatch.delenv(name, raising=False)
    _with_store(monkeypatch, _StoreHolding(OPENROUTER_API_KEY=FAKE_KEY))

    assert resolve_credential(PROVIDER_OPENROUTER) == FAKE_KEY
    with pytest.raises(CredentialError, match="ANTHROPIC_API_KEY"):
        resolve_credential(PROVIDER_ANTHROPIC)


def test_a_stored_value_of_the_wrong_shape_is_refused_like_any_other(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The shape check has one home, so both routes refuse the same things."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    _with_store(monkeypatch, _StoreHolding(ANTHROPIC_API_KEY="abc123"))

    with pytest.raises(CredentialError, match="too short"):
        resolve_credential(PROVIDER_ANTHROPIC)


def test_a_store_that_cannot_be_asked_says_so_rather_than_saying_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """"There is no key" and "nobody could be asked" are different answers.

    Telling somebody whose keyring is locked to store a key is useless advice,
    so the reason travels into the refusal.
    """
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    _with_store(monkeypatch, _StoreThatCannotBeAsked())

    with pytest.raises(CredentialError, match="locked"):
        resolve_credential(PROVIDER_ANTHROPIC)


def test_a_store_that_cannot_be_asked_is_not_fatal_when_the_variable_has_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The environment is read first, so a broken store is never reached."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    _with_store(monkeypatch, _StoreThatCannotBeAsked())

    assert resolve_credential(PROVIDER_ANTHROPIC) == FAKE_KEY


def test_a_key_that_was_found_is_not_looked_for_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One D-Bus round trip for the life of the process, not one per dictation."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    store = _StoreHolding(ANTHROPIC_API_KEY=FAKE_KEY)
    _with_store(monkeypatch, store)

    assert resolve_credential(PROVIDER_ANTHROPIC) == FAKE_KEY
    assert resolve_credential(PROVIDER_ANTHROPIC) == FAKE_KEY
    assert store.reads == ["ANTHROPIC_API_KEY"]


def test_a_key_that_was_not_found_is_looked_for_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The whole ticket.

    An absence remembered is the first cleaned dictation of the day poisoning
    every one after it — which is the restart that GitHub issue #95 removed,
    reappearing inside the process.
    """
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    store = _StoreHolding()
    _with_store(monkeypatch, store)

    with pytest.raises(CredentialError):
        resolve_credential(PROVIDER_ANTHROPIC)

    store.items["ANTHROPIC_API_KEY"] = FAKE_KEY
    assert resolve_credential(PROVIDER_ANTHROPIC) == FAKE_KEY


# ---------------------------------------------------------------------------
# CleanupSource — what asks again
# ---------------------------------------------------------------------------


def test_the_source_hands_back_a_cleaner_when_there_is_a_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)

    assert isinstance(CleanupSource(Config()).current(), Cleaner)


def test_the_source_hands_back_the_reason_when_there_is_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Never raises: a caller that had to catch would be one that could forget,
    and the dictation would then crash instead of saying it has no key."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    answer = CleanupSource(Config()).current()

    assert isinstance(answer, CleanupUnavailable)
    assert answer.remedy == cleanup.REMEDY_SETUP


def test_the_source_answers_differently_once_a_key_is_stored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The acceptance criterion, as far as a test without a desktop can take it.

    A key stored while the source is alive changes the next answer.  The item
    appears in the store without this process putting it there, which is what
    ``setup`` in another terminal looks like from in here.  What this cannot
    show is the daemon asking per dictation; that is a hand-drive.
    """
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    store = _StoreHolding()
    _with_store(monkeypatch, store)
    source = CleanupSource(Config())

    assert isinstance(source.current(), CleanupUnavailable)

    store.items["ANTHROPIC_API_KEY"] = FAKE_KEY

    assert isinstance(source.current(), Cleaner)


# ---------------------------------------------------------------------------
# The shape check has one home
# ---------------------------------------------------------------------------


def test_the_shape_check_refuses_the_same_things_wherever_it_is_called() -> None:
    """``setup`` calls this at the moment of typing, and a dictation calls it
    afterwards.  Two copies would let a key store and then never work."""
    assert check_credential_shape(f"  {FAKE_KEY}\n", "ANTHROPIC_API_KEY") == FAKE_KEY
    for bad in ("", "   ", "abc123", "two words here and more", "pass://S/I/F"):
        with pytest.raises(CredentialError):
            check_credential_shape(bad, "ANTHROPIC_API_KEY")


def test_the_shape_check_never_echoes_what_it_read() -> None:
    never_shown = "fake-value-that-must-not-appear-in-any-message-0123456789"
    with pytest.raises(CredentialError) as caught:
        check_credential_shape(f"{never_shown} och mer text", "ANTHROPIC_API_KEY")
    assert never_shown not in str(caught.value)
