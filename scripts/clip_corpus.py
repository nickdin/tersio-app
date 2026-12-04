"""The scripts Nicklas reads aloud into the microphone, one list per language.

Its own module rather than a section of :mod:`scripts.record_clips`, because the
two change for different reasons: a script is added when a model is caught
getting a kind of speech wrong, and the recording session changes when the way
he records changes.  Nothing here does anything — it is the corpus, and
:mod:`scripts.record_clips` is what puts it on screen.

**The stored script is a yardstick.**  It is written beside the clip and every
model's transcription is scored against it word by word — the rule for what
counts as a misheard word is :mod:`scripts.wordscore`'s, not this module's — so
**editing a script after clips have been recorded from it silently invalidates
those clips.**  Add a new one instead.  That rule holds for both lists.

**The one exception, 2026-11-30 (GitHub issue #358):** before Tersio was
published, the real people and organisations named in six scripts were swapped
for invented ones (two first names, two full names, a government agency, a
region and an authority).  This is the invalidation the rule above warns of,
done knowingly: these six scripts no longer describe the clips recorded from
them, word for word.  Those clips are still scored correctly, because each is
scored against its own ``.txt`` beside the audio, never against this list; for a
clip recorded before that date, its ``.txt`` is what was said.  What changed is
what the sentences test: an invented name is one no speech model has heard
before, so it measures a different thing from the real name it replaced.

The Swedish list is spoken content, not interface text, so it stays Swedish —
the same class as Dikta's Swedish evaluation corpus (`CLAUDE.md` § Do not
translate these): Swedish that is data, such as a test corpus, is never
translated, because translating it changes what is being tested.
"""

from __future__ import annotations

#: The Swedish scripts, one per clip.  Each is chosen for a failure a Swedish
#: model actually has.  Numbers 2 and 6 carry the words Dikta measured
#: KB-Whisper getting wrong on this kind of speech — buffé, dessert, a name — so
#: a model that fixes those is visibly better rather than arguably better.  The
#: measured name was a real person's; since 2026-11-30 (GitHub issue #358) an
#: invented one stands in its place, and nobody has measured a model on it.
_SWEDISH_SCRIPTS = [
    # Everyday message: a time of day, a name, ordinary phrasing.
    "Hej! Jag hinner inte till mötet klockan halv tre, men jag kan ringa dig "
    "efteråt istället. Säg till om det funkar för dig.",
    # Loanwords and compounds — Dikta's measured problem words.
    "Vi behöver boka en lokal till bröllopet, och jag tänker att en buffé blir "
    "enklare än en sittande middag. Kolla också om de har någon dessert som "
    "funkar för Tilda.",
    # His real working pattern: Swedish sentence, English technical vocabulary.
    "Kan du kolla varför testerna failar i pipelinen? Jag tror det är en race "
    "condition i deployen, men jag har inte hunnit läsa loggarna än.",
    # Numbers, amounts and dates, written out so they are read as speech.
    "Fakturan på tjugotvåtusen femhundra kronor förfaller den tredje "
    "september, och påminnelsen ska gå ut redan på måndag den tjugosjätte "
    "augusti.",
    # A longer flowing thought — the shape most of his dictation really has.
    "Jag har funderat på om vi ska göra om hela strukturen istället för att "
    "lappa på den. Det känns som att vi drar på oss en massa teknisk skuld "
    "varje gång vi tar genvägen, och förr eller senare måste någon ändå städa "
    "upp efter oss.",
    # Proper nouns, an English product name, and two Swedish institution names
    # (invented since 2026-11-30, GitHub issue #358, so no model knows them).
    "Lägg till en rad i Obsidian-anteckningen om att jag ska höra av mig till "
    "Trygghetskassan, och kolla om Region Sydmark har svarat på mejlet.",
    # ---------------------------------------------------------------
    # Added 2026-08-22 from Phase 6's pilot.  The six above were written
    # before anyone had dictated with Tersio; these six are the sentences
    # the incumbent model actually got wrong in real use, so a candidate
    # that fixes them fixes something that has already cost him a reread.
    # The plan's § Build notes, *The pilot ran*, has each failure.
    # ---------------------------------------------------------------
    # Product names.  The pilot got `andthropic obsidium keyright consol`
    # for four of four — but with the names bare, in a list.  Here they sit
    # in a sentence, which is how they really turn up, so this measures the
    # names rather than the absence of context.
    "Anthropic, Obsidian, KWrite och Konsole är de program jag använder mest "
    "när jag jobbar.",
    # A time and a count, both of which the pilot changed: kvart över nio
    # became 21:15, twelve hours out, and tjugotre became tre.
    "Vi ses kvart över nio på fredag, och det var tjugotre stycken förra "
    "veckan, men nu är det nere på fyra.",
    # Two words the pilot heard as other words: vaulten became volten and
    # backup became bökapp.
    "Tanken är att man ska kunna diktera direkt in i vaulten, och jag måste "
    "kolla om vi ens har någon backup innan vi drar igång.",
    # A plan discarded mid-sentence and replaced.  The pilot turned
    # "istället för onsdag" into "i telefonsamtal" — a phrase he never said.
    "Vi kunde ju, nej förresten, vi tar det på torsdag istället för onsdag, "
    "klockan halv tre.",
    # A weekday that vanished (på lördag became Då), and every Swedish vowel
    # that has to survive the trip.
    "På lördag åker vi över till Åse och äter räksmörgås, och på söndag ska "
    "vi handla mjölk, ägg och smör.",
    # An English term used as a name for a setting: dry run became Try Run.
    "Lägg till en flagga som heter dry run, så att den bara skriver ut vad "
    "den skulle göra istället för att göra det.",
    # ---------------------------------------------------------------
    # Added 2026-10-29 for GitHub issue #242: six scripts never recorded
    # before, held back for the repair-prompt experiment (#25), because every
    # earlier Swedish clip was heard by its 2026-08-23 run.  Each carries what
    # #25 is about — names, product names and jargon a speech model mishears —
    # and a number or a time, so the damage measures have something to catch.
    # Written without reading that run's vocabulary list, so the list is not
    # an answer key for them.
    # ---------------------------------------------------------------
    # Two network products in one sentence, and a time.
    "Kan du kolla varför Tailscale tappar anslutningen till Proxmox ungefär "
    "var tjugonde minut? Det började efter uppdateringen i tisdags.",
    # A backup tool's name and a time of night that is easy to get twelve
    # hours wrong.
    "Jag har flyttat säkerhetskopiorna från Borg till den nya disken, så den "
    "nattliga körningen klockan kvart över två skriver dit istället.",
    # A Swedish person, a Swedish authority and a date.
    "Mejla Göran Ekfors på Avgiftsverket och fråga om deklarationen kan "
    "skjutas fram till den tolfte maj.",
    # Jargon spoken as words: a product with a hyphen and a command name.
    "Pi-hole blockerar fortfarande Netflix på teven, så lägg till ett undantag "
    "och starta om tjänsten med systemctl.",
    # Desktop jargon and a key combination said out loud.
    "I Hyprland ska Super och D starta dikteringen, men PipeWire byter "
    "mikrofon varje gång headsetet kopplas in.",
    # A name, an English technical word, a weekday, a time and an amount.
    "Mötet med Birgitta Lönnqvist om Kubernetes-klustret flyttas till torsdag "
    "klockan nio, och budgeten är fyrtiotvåtusen kronor.",
    # ---------------------------------------------------------------
    # Added 2026-10-29 for GitHub issue #34: short Swedish commands, the
    # same shape as the three English ones below.  Short Swedish had never
    # been measured, and on 2026-08-23 "Stäng fönstret." was heard as
    # English and delivered as "Sting from Stutt" — so that one is here.
    # ---------------------------------------------------------------
    "Stäng fönstret.",
    "Ångra det.",
    "Committa och pusha.",
    "Öppna terminalen.",
]

#: The English scripts, written 2026-08-22 for GitHub issue #16.  They mirror the
#: Swedish set class for class — an everyday message, product names, his working
#: jargon, numbers and dates, a long flowing thought, a plan discarded
#: mid-sentence — so that a model's two languages are compared on the same kinds
#: of speech rather than on whatever each list happened to contain.
#:
#: Three of them are one-or-two-word commands, which the Swedish set had none of
#: until four were added for issue #34 on 2026-10-29.
#: They are here because the spec names short dictation as the suspected weak
#: spot for language detection: a second of speech is the least Whisper can be
#: asked to decide a language from, and if detection fails anywhere it fails
#: there.  See :data:`SHORT_SCRIPT_WORDS` for what they cost the recorder.
#:
#: Ticket #17 is where they get read aloud, and adding to the list is what to do
#: if a class turns out to be missing.
_ENGLISH_SCRIPTS = [
    # Everyday message: a time of day, ordinary phrasing.
    "Hi! I can't make the meeting at half past two, but I can call you "
    "afterwards instead. Let me know whether that works for you.",
    # Product names, in a sentence rather than a bare list — which is how they
    # really turn up. The pilot got `andthropic obsidium keyright consol` for
    # four of four; the Swedish list carries the same names for the same reason.
    "Anthropic, Obsidian, KWrite and Konsole are the programs I use most while "
    "I am working.",
    # His real working pattern in English: an ordinary sentence carrying the
    # technical vocabulary he actually dictates to Claude.
    "Can you check why the tests are failing in the pipeline? I think it is a "
    "race condition in the deploy, but I have not read the logs yet.",
    # Numbers, amounts and dates, written out so they are read as speech.
    "The invoice for twenty-two thousand five hundred kronor falls due on the "
    "third of September, and the reminder should go out on Monday the "
    "twenty-sixth of August.",
    # A longer flowing thought — the shape most of his dictation really has.
    "I have been wondering whether we should rebuild the whole structure "
    "instead of patching it. It feels like we take on a pile of technical debt "
    "every time we take the shortcut, and sooner or later somebody has to clean "
    "up after us anyway.",
    # Swedish proper nouns inside English speech. This is his real mix, and it
    # is the clip most likely to pull the detected language the wrong way —
    # which is a thing worth knowing before auto-detection becomes the default.
    "Add a line to the Obsidian note saying I need to get in touch with "
    "Trygghetskassan, and check whether Region Sydmark has answered the email.",
    # A plan discarded mid-sentence and replaced. The pilot turned
    # "istället för onsdag" into "i telefonsamtal" — a phrase he never said.
    "We could just, no, actually, let us do it on Thursday instead of "
    "Wednesday, at half past two.",
    # A term used as the name of a setting: the pilot heard `dry run` as
    # `Try Run`.
    "Add a flag called dry run, so that it only prints what it would do instead "
    "of doing it.",
    # Spelling-sensitive words in an otherwise plain sentence. These arrive
    # mangled far more often than ordinary prose does.
    "Send it to the shared inbox, and put the word receipt in the subject line "
    "so that I can find it again.",
    # ---------------------------------------------------------------
    # The short commands. Under a second of speech each, which is the point.
    # ---------------------------------------------------------------
    "Undo that.",
    "Commit and push.",
    "Open the terminal.",
]

#: The scripts by the language they are read in.  A language absent from here
#: cannot be recorded, and :func:`main` says so rather than running an empty
#: session that would look like a finished measurement.
SCRIPTS_BY_LANGUAGE: dict[str, list[str]] = {
    "sv": _SWEDISH_SCRIPTS,
    "en": _ENGLISH_SCRIPTS,
}


__all__ = ["SCRIPTS_BY_LANGUAGE"]
