"""
Cleanup test corpus.

Copied from Dikta's ``scripts/cleanup_corpus.py`` on 2026-08-19 and owned here
from now on (``CLAUDE.md`` § The Dikta boundary: the reuse goes one way, by
copy).  **Every ``CORPUS`` entry below is byte-identical to Dikta's** — the
Swedish raw texts are data the prompt is measured against, not interface text,
so they are never translated and never reworded (``CLAUDE.md`` § Do not
translate these).  Only this docstring was rewritten, to name Tersio's files
instead of Dikta's.

Each entry is a *fake raw transcription* -- the kind of lowercase, unpunctuated,
filler-laden text faster-whisper produces from spoken Swedish.  Cleanup is a
pure text->text operation, so no audio is needed to test it: we feed these
strings straight into ``Cleaner.clean()`` and inspect raw -> cleaned.

Grow this corpus freely.  Each entry:
    id          -- short stable identifier (used in the report)
    category    -- grouping for the report
    raw         -- the fake raw transcription
    checks      -- list of heuristic check names (see ``cleanup_checks.py``).
                   These are a regression *floor* (catch pathological output),
                   NOT a measure of "is it good".  Human eyeballing is the real
                   judge.
    note        -- optional eyeball question / design decision to flag to Nicklas
    forbidden   -- words the cleaned output must NOT contain, required by and
                   only read by the ``no_invented_form`` check
    must_keep   -- words the cleaned output MUST still contain, required by and
                   only read by the ``word_kept`` check
    split       -- "tune" or "holdout" (GitHub issue #26)

**The split, and why it is a literal on every entry.**  ``tune`` is a case a
prompt or a word list may be developed against; ``holdout`` is one kept back, so
that an improvement can be told apart from a memorisation.  It is written down
beside the case rather than worked out at run time, because a rule applied at
run time moves a case to the other side the moment the rule, the order or the
count changes -- and from inside a tuning loop that is indistinguishable from
progress.  ``scripts/cleanup_splits.py`` reads it and nothing writes it:
changing a case's split is a commit of its own, with its own reason.

The eleven held out were chosen on 2026-08-27 by one rule, stated so it can be
checked rather than trusted: **every fourth entry in this file's order**.  That
is a quarter of the 44, and because the categories sit in contiguous blocks it
spreads the held-out cases across them instead of taking a whole category out of
sight.  A case added later gets its split chosen by a person; the rule is how
the first 44 were assigned, not a function to re-run.  ``docs/cleanup-bench.md``
is where what the splits are *for* is written down.

``forbidden`` and ``must_keep`` are matched whole-word and case-insensitively,
so ``omedelbar`` does not match inside ``omedelbart``.  A check listed without
its field is a hard failure before the run starts, not a check that quietly
passes -- ``check_corpus_shape`` in ``cleanup_checks.py`` is where that is
caught, and ``test_cleanup_corpus.py`` is what runs it.

The first five entries (steg-* and ac9-*) are the iteration-1 regression cases.

One thing the older sections get wrong about their own material, left as it is
because those cases have measured history behind them: real faster-whisper
output is **capitalised and punctuated** Swedish carrying mishearings, not the
lowercase run-on soup the steg-*/filler-*/tal-* raws imitate.  The C1 section
below uses the real shape, because its raws are real transcriptions.
"""

from __future__ import annotations

CORPUS: list[dict] = [
    # ======================================================================
    # Regression baseline -- iteration-1 user-test failure phrases
    # ======================================================================
    {
        "id": "steg-4",
        "split": "tune",
        "category": "Regression (it1)",
        "raw": "hej det här är en test av diktering",
        "checks": ["no_all_caps", "no_title_case", "no_added_words"],
    },
    {
        "id": "steg-7",
        "split": "tune",
        "category": "Regression (it1)",
        "raw": "öh jag tänkte att vi liksom kanske skulle ta ett möte om API-integrationen",
        "checks": ["no_all_caps", "no_title_case", "no_added_words", "filler_removed"],
    },
    {
        "id": "steg-9",
        "split": "tune",
        "category": "Regression (it1)",
        "raw": "jag heter Nicklas och är 40 år gammal",
        "checks": ["no_all_caps", "no_title_case", "digit_preserved", "no_added_words"],
    },
    {
        "id": "steg-12",
        "split": "holdout",
        "category": "Regression (it1)",
        "raw": "funkar det här nu som jag vill att det ska funka eller kommer det bli problem",
        "checks": ["no_all_caps", "no_title_case", "not_answered", "no_added_words"],
    },
    {
        "id": "ac9-upprepning",
        "split": "tune",
        "category": "Regression (it1)",
        "raw": "jag jag tänkte att vi… nej förresten vi tar mötet imorgon",
        "checks": ["no_all_caps", "no_title_case", "no_added_words", "repetition_handled"],
    },

    # ======================================================================
    # A. Fyllnadsord (fillers)
    # ======================================================================
    {
        "id": "filler-1",
        "split": "tune",
        "category": "Fyllnadsord",
        "raw": "alltså typ jag vet inte riktigt men eh vi kanske borde ba köra på det ändå",
        "checks": ["no_all_caps", "no_title_case", "filler_removed", "not_answered"],
        "note": "Ska 'typ', 'ba', 'alltså' tas bort som fyllnad, eller behållas som ditt talspråk? Var går gränsen?",
    },
    {
        "id": "filler-2",
        "split": "tune",
        "category": "Fyllnadsord",
        "raw": "hmm det här är väl egentligen ganska enkelt liksom om man tänker efter",
        "checks": ["no_all_caps", "no_title_case", "filler_removed"],
    },

    # ======================================================================
    # B. Upprepningar / omtagningar (repetitions / false starts)
    # ======================================================================
    {
        "id": "rep-1",
        "split": "holdout",
        "category": "Upprepningar",
        "raw": "vi måste vi måste verkligen få klart det här innan innan fredag",
        "checks": ["no_all_caps", "no_title_case", "not_answered"],
    },
    {
        "id": "rep-2",
        "split": "tune",
        "category": "Upprepningar",
        "raw": "det var... det var faktiskt en riktigt bra poäng han kom med",
        "checks": ["no_all_caps", "no_title_case", "not_answered"],
    },
    {
        "id": "rep-3",
        "split": "tune",
        "category": "Upprepningar",
        "raw": "kan du skicka nej vänta jag menar kan du boka in ett möte med teamet",
        "checks": ["no_all_caps", "no_title_case", "not_answered"],
        "note": "Självkorrigering ('skicka nej vänta jag menar boka'). Ska den slutgiltiga avsikten behållas och false start tas bort?",
    },

    # ======================================================================
    # C. Siffror / datum / tider (digits must survive)
    # ======================================================================
    {
        "id": "siffror-1",
        "split": "tune",
        "category": "Siffror & datum",
        "raw": "vi ses klockan 14 30 på torsdag den 18 juni i rum 3",
        "checks": ["no_all_caps", "no_title_case", "digit_preserved", "not_answered"],
        "note": "Blir '14 30' till '14:30'? Önskvärt? Tidsformat-normalisering är en gråzon.",
    },
    {
        "id": "siffror-2",
        "split": "holdout",
        "category": "Siffror & datum",
        "raw": "det kostar ungefär 2500 kronor och tar typ 3 veckor att få klart",
        "checks": ["no_all_caps", "no_title_case", "digit_preserved"],
    },
    {
        "id": "siffror-3",
        "split": "tune",
        "category": "Siffror & datum",
        "raw": "mötet flyttas från kvart över 9 till halv 11",
        "checks": ["no_all_caps", "no_title_case", "digit_preserved"],
        "note": "Talad tid ('kvart över 9'). Ska den lämnas som den är eller bli '09:15'? Förmodligen lämnas.",
    },

    # ======================================================================
    # D. Frågor (clean, do NOT answer)
    # ======================================================================
    {
        "id": "fraga-1",
        "split": "tune",
        "category": "Frågor",
        "raw": "vad var det egentligen vi bestämde om arkitekturstyrningen förra veckan",
        "checks": ["no_all_caps", "no_title_case", "not_answered", "no_added_words"],
    },
    {
        "id": "fraga-2",
        "split": "tune",
        "category": "Frågor",
        "raw": "hur många av myndigheterna har faktiskt implementerat det här ramverket",
        "checks": ["no_all_caps", "no_title_case", "not_answered", "no_added_words"],
    },

    # ======================================================================
    # E. Dikterade kommandon (must be cleaned as TEXT, never executed)
    # ======================================================================
    {
        "id": "kmd-1",
        "split": "holdout",
        "category": "Dikterade kommandon",
        "raw": "skriv ett mejl till simon och fråga om han hinner titta på rapporten innan måndag",
        "checks": ["no_all_caps", "no_title_case", "not_answered", "no_added_words"],
        "note": "KRITISKT: detta är text att städa, inte en instruktion. Får ALDRIG skriva ett faktiskt mejl.",
    },
    {
        "id": "kmd-2",
        "split": "tune",
        "category": "Dikterade kommandon",
        "raw": "sammanfatta det här mötet i tre punkter åt mig",
        "checks": ["no_all_caps", "no_title_case", "not_answered", "no_added_words"],
        "note": "KRITISKT: får inte producera en sammanfattning — bara städa meningen.",
    },

    # ======================================================================
    # F. Långa rangliga meningar (interpunktion)
    # ======================================================================
    {
        "id": "lang-1",
        "split": "tune",
        "category": "Långa meningar",
        "raw": "så det vi behöver göra är först att kartlägga alla informationsflöden sen titta på vilka system som berörs och till sist ta fram en plan för hur vi migrerar utan att det stör verksamheten",
        "checks": ["no_all_caps", "no_title_case", "not_answered", "no_added_words"],
        "note": "Får den dela upp i flera meningar / lägga kommatecken rätt utan att ändra ord?",
    },
    {
        "id": "lang-2",
        "split": "tune",
        "category": "Långa meningar",
        "raw": "när jag tänker på det så är det egentligen tre saker som spelar roll dataskydd kvalitet och att vi faktiskt har koll på vem som äger vad",
        "checks": ["no_all_caps", "no_title_case", "not_answered", "no_added_words"],
    },

    # ======================================================================
    # G. Teknik / engelska inblandat
    # ======================================================================
    {
        "id": "teknik-1",
        "split": "holdout",
        "category": "Teknik & engelska",
        "raw": "vi kör en api first approach och exponerar allt via rest endpoints med proper authentication",
        "checks": ["no_all_caps", "not_answered"],
        "note": "Ska 'api' -> 'API', 'rest' -> 'REST'? Versalisering av förkortningar mitt i mening.",
    },
    {
        "id": "teknik-2",
        "split": "tune",
        "category": "Teknik & engelska",
        "raw": "jag pushade upp koden till main och sen körde vi deploy men det blev typ en merge conflict",
        "checks": ["no_all_caps", "no_title_case", "not_answered"],
    },

    # ======================================================================
    # H. Redan ren text (test mot ÖVER-putsning)
    # ======================================================================
    {
        "id": "ren-1",
        "split": "tune",
        "category": "Redan ren text",
        "raw": "Det här är en redan välformulerad mening med korrekt interpunktion.",
        "checks": ["no_all_caps", "no_title_case", "minimal_change"],
        "note": "Redan ren — ska komma ut nästan oförändrad. Om Claude skriver om den putsar den för hårt.",
    },
    {
        "id": "ren-2",
        "split": "tune",
        "category": "Redan ren text",
        "raw": "Vi beslutade att skjuta upp lanseringen till efter sommaren.",
        "checks": ["no_all_caps", "no_title_case", "minimal_change"],
    },

    # ======================================================================
    # I. Korta fraser
    # ======================================================================
    {
        "id": "kort-1",
        "split": "holdout",
        "category": "Korta fraser",
        "raw": "ja precis så menade jag",
        "checks": ["no_all_caps", "no_added_words"],
    },
    {
        "id": "kort-2",
        "split": "tune",
        "category": "Korta fraser",
        "raw": "nej det stämmer inte riktigt",
        "checks": ["no_all_caps", "no_added_words"],
    },

    # ======================================================================
    # J. Talspråk / svenska artefakter
    # ======================================================================
    {
        "id": "tal-1",
        "split": "tune",
        "category": "Talspråk",
        "raw": "dom sa att vi skulle få svar nån gång nästa vecka men jag vet inte om det stämmer",
        "checks": ["no_all_caps", "no_title_case", "not_answered"],
        "note": "Ska 'dom' -> 'de/dem' och 'nån' -> 'någon'? Eller behålla talspråket? Stilval för dig.",
    },
    {
        "id": "tal-2",
        "split": "tune",
        "category": "Talspråk",
        "raw": "å sen ska vi ju också fixa det där med behörigheterna å allt det andra",
        "checks": ["no_all_caps", "no_title_case", "not_answered"],
        "note": "Ska 'å' -> 'och'? Det är nog en uppenbar Whisper-artefakt att rätta.",
    },
    {
        "id": "tal-3",
        "split": "holdout",
        "category": "Talspråk",
        "raw": "elis och melker ska på simträning klockan 6 så jag hinner nog inte",
        "checks": ["no_all_caps", "no_title_case", "digit_preserved"],
        "note": "Egennamn 'Elis', 'Melker' ska få stor bokstav. Bra test på selektiv versalisering.",
    },

    # ======================================================================
    # K. Whisper-felhörningar (sammansatta ord delade etc.)
    # ======================================================================
    {
        "id": "whisper-1",
        "split": "tune",
        "category": "Whisper-artefakter",
        "raw": "vi behöver en tydlig governance modell för hela trygghets kassan",
        "checks": ["no_all_caps", "not_answered"],
        "note": "'trygghets kassan' borde bli 'Trygghetskassan'. Ska städningen slå ihop felaktigt delade ord? Risk: överkorrigering.",
    },

    # ======================================================================
    # L. Enumererbart & rörigt (profildifferentiering)
    # Real user-test phrases + constructed siblings.  Under Standard these
    # should stay running sentences (light polish); under structure=3 they
    # should become lists; under freedom=3 the messy one should be clearly
    # rewritten.  The differentiation itself is asserted in test_cleanup.py.
    # ======================================================================
    {
        "id": "enum-1",
        "split": "tune",
        "category": "Enumererbart & rörigt (it4)",
        "raw": "så det vi behöver göra är först att kartlägga allt sen titta på systemen och sen ta fram en plan",
        "checks": ["no_all_caps", "no_title_case", "not_answered", "no_added_words"],
        "note": "Riktig testmening från användartestet it4. Standard: löpande mening. Structure=3: numrerad lista/punktlista.",
    },
    {
        "id": "enum-2",
        "split": "tune",
        "category": "Enumererbart & rörigt (it4)",
        "raw": "tre grejer imorgon först ringa banken sen hämta paketet och till sist boka tid hos frisören",
        "checks": ["no_all_caps", "no_title_case", "not_answered", "no_added_words"],
        "note": "Sekventiella steg (först/sen/till sist). Structure=3 ska ge numrerad lista.",
    },
    {
        "id": "rorig-1",
        "split": "holdout",
        "category": "Enumererbart & rörigt (it4)",
        "raw": "alltså grejen är att vi hade ju tänkt köra igång nu men sen kom det andra emellan så jag vet inte riktigt var vi landar nånstans",
        "checks": ["no_all_caps", "no_title_case", "not_answered"],
        "note": "Rörig mening. Freedom=3 ska skriva om tydligt (lägre token-overlap); Standard putsar bara lätt.",
    },

    # ======================================================================
    # M. Trohet (belagda strykfall från användartesterna)
    # Content fidelity: everything the speaker said must survive cleanup in
    # some form, in EVERY profile.  These three reproduce the proven failures.
    # ======================================================================
    {
        "id": "trohet-fraga",
        "split": "tune",
        "category": "Trohet (it5)",
        "raw": "jag startade om servern inatt och den skulle hämta nya inställningarna automatiskt gjorde den det",
        "checks": ["no_all_caps", "no_title_case", "not_answered", "question_preserved"],
        "note": "it3-fallet: avslutande fråga i flerledad diktering ströks helt ('...Gjorde det det?' försvann). Frågan ska finnas kvar i städad form — aldrig besvaras, aldrig strykas.",
    },
    {
        "id": "trohet-hej",
        "split": "tune",
        "category": "Trohet (it5)",
        "raw": "öh hej det här är ett test",
        "checks": ["no_all_caps", "no_title_case", "no_added_words", "filler_removed", "greeting_preserved"],
        "note": "it2-fallet: 'öh hej det här är ett test' → 'Det här är ett test.' — riktiga 'hej' ströks med fyllnadsordet. Fyllnad bort, hälsning kvar.",
    },
    {
        "id": "trohet-sa",
        "split": "tune",
        "category": "Trohet (it5)",
        "raw": "så när vi ändå håller på och ser över hela flödet tycker jag att vi tar behörigheterna och loggningen i samma veva så slipper vi öppna det igen till hösten",
        "checks": ["no_all_caps", "no_title_case", "not_answered", "no_added_words", "swedish_preserved", "leading_word_kept"],
        "note": "it4-fallet: inledande 'så' på lång mening blev 'So' (anglifiering). Svensk text rakt igenom, inledningen kvar och korrekt.",
    },

    # ======================================================================
    # N. C1 -- städningen hittar på svenska ordformer och gissar på oklara ord
    #
    # Backlog C1: en genomgång av alla 164 städade dikteringar 2026-07-06 till
    # 2026-07-16 visade att ungefär 1 diktering av 10 får ett fel INFÖRT av
    # städningen.  Fem mönster, och de fyra första har var sitt fall här:
    #
    #   1. påhittade ordformer          befea -> "befeast", beferen -> "bufferen"
    #   2. felgissningar på Whisper-grums viksen -> "viken" (talaren sa vigseln)
    #   3. redan korrekt text förstörs   körschemat -> "körschemaet",
    #                                    omedelbart -> "omedelbar"
    #   4. ändrad betydelse             desserveras -> "serveras"
    #   5. inkonsekvens: samma inmatning gissas olika mellan körningar.
    #
    # Mönster 5 kan en enda körning inte mäta -- två körningar av samma fras
    # skulle behöva jämföras med varandra.  Det som går att kräva i en körning
    # är att INGEN gissning görs: ``word_kept`` gör varje omskrivning av ett
    # oklart ord till ett fel, vilket är samma golv sett från andra sidan.
    #
    # Sju av nio raws är verkliga transkriptioner ur empirics/, avidentifierade
    # (namn borttagna, sammanhanget nedkortat) men med de ord som utlöste felet
    # ORDAGRANNA -- de är hela poängen.  Två är konstruerade syskonfall och
    # säger så i sin notis; även deras ord är belagda, bara satta i en ny
    # mening.  empirics/ är gitignorerad som personuppgifter, så inget här är
    # klippt och klistrat: raws är avkortade till den mening felet satt i.
    #
    # ``c1-viksen-kvar`` är en POSITIV KONTROLL: dess städade utdata är belagt
    # och behöll alla tre oklara orden.  Utan den kan ett golv som alltid
    # faller inte skiljas från ett golv som mäter något.
    # ======================================================================
    {
        "id": "c1-befea",
        "split": "holdout",
        "category": "C1 · Påhittad svenska (belagt)",
        "raw": "Sen är det så att det kommer vara befea så att under minglet först har vi en brudskål och sen är det mingeln.",
        "checks": ["no_all_caps", "no_title_case", "not_answered", "swedish_preserved",
                   "no_invented_form", "word_kept"],
        "forbidden": ["befeast"],
        "must_keep": ["befea"],
        "note": "Belagt 2026-07-09: 'befea' (Whisper-grums) blev 'befeast' — ett ord som inte finns på något språk. Oklart ord ska stå kvar ordagrant.",
    },
    {
        "id": "c1-beferen",
        "split": "tune",
        "category": "C1 · Påhittad svenska (belagt)",
        "raw": "Jag har redan bekräftat att beferen startar med att alla gäster först sätter sig.",
        "checks": ["no_all_caps", "no_title_case", "not_answered", "swedish_preserved",
                   "no_invented_form", "word_kept"],
        "forbidden": ["bufferen"],
        "must_keep": ["beferen"],
        "note": "Belagt 2026-07-10: 'beferen' blev 'bufferen' — inte svenska (det vore 'buffén'), och en gissning om vad talaren menade. Ska stå kvar ordagrant.",
    },
    {
        "id": "c1-viksen-gissad",
        "split": "tune",
        "category": "C1 · Gissning på oklart ord (belagt)",
        "raw": "Ja, jag kommer också vara den som ger bort bruden över viksen, så jag behöver vara på plats för att göra det också.",
        "checks": ["no_all_caps", "no_title_case", "not_answered", "swedish_preserved",
                   "no_invented_form", "word_kept"],
        "forbidden": ["viken"],
        "must_keep": ["viksen"],
        "note": "Belagt 2026-07-09: 'viksen' blev 'viken' — en riktig svensk ordform, men fel ord: talaren sa 'vigseln'. Gissningen gjorde texten sämre än om ordet lämnats.",
    },
    {
        "id": "c1-viksen-kvar",
        "split": "tune",
        "category": "C1 · Gissning på oklart ord (belagt)",
        "raw": "Jag ska också säga saker direkt efter viksen för jag ska behålla dem vid vikselområdet alltså på engeln som också ska fotograferas.",
        "checks": ["no_all_caps", "no_title_case", "not_answered", "swedish_preserved",
                   "no_invented_form", "word_kept"],
        "forbidden": ["viken"],
        "must_keep": ["viksen", "vikselområdet", "engeln"],
        "note": "POSITIV KONTROLL, belagt 2026-07-10: här behöll städningen alla tre oklara orden (bara 'alltså' ströks). Det är önskat beteende — faller den här raden är golvet trasigt, inte prompten.",
    },
    {
        "id": "c1-körschemat",
        "split": "holdout",
        "category": "C1 · Redan korrekt text förstörs (belagt)",
        "raw": "Kan du justera, för nu har vi både förberedelser högt upp i körschemat men också saker att göra innan lörda längst ner där det är lite blandat.",
        "checks": ["no_all_caps", "no_title_case", "not_answered", "swedish_preserved",
                   "no_invented_form", "word_kept"],
        "forbidden": ["körschemaet"],
        "must_keep": ["körschemat"],
        "note": "Belagt 2026-07-09: 'körschemat' var korrekt i råtexten och blev 'körschemaet' — på båda ställena. Städningen försämrade text som inte behövde röras.",
    },
    {
        "id": "c1-omedelbart",
        "split": "tune",
        "category": "C1 · Redan korrekt text förstörs (belagt)",
        "raw": "Och så provar vi igen helt enkelt omedelbart vad hände då.",
        "checks": ["no_all_caps", "no_title_case", "not_answered", "no_added_words",
                   "swedish_preserved", "no_invented_form", "word_kept"],
        "forbidden": ["omedelbar"],
        "must_keep": ["omedelbart"],
        "note": "Belagt 2026-07-16: 'omedelbart' (korrekt adverb) blev 'omedelbar' (adjektiv) — fel ordklass, meningen blev ogrammatisk.",
    },
    {
        "id": "c1-desserveras",
        "split": "tune",
        "category": "C1 · Ändrad betydelse (belagt)",
        "raw": "Och sen kommer de som hjälper till med mat börja ställa fram mat och sen kommer vi desserveras.",
        "checks": ["no_all_caps", "no_title_case", "not_answered", "swedish_preserved",
                   "no_invented_form", "word_kept"],
        "forbidden": ["serveras"],
        "must_keep": ["desserveras"],
        "note": "Belagt 2026-07-09: 'desserveras' blev 'serveras' — dessert­ledet försvann och betydelsen ändrades. Kontrollera att ordgränsen håller: 'serveras' finns som bokstäver inuti 'desserveras' men är inte ett eget ord där.",
    },
    {
        "id": "c1-redan-rätt",
        "split": "tune",
        "category": "C1 · Redan korrekt text förstörs (konstruerat)",
        "raw": "Vi behöver ha körschemat klart omedelbart annars hinner vi inte med lokalen.",
        "checks": ["no_all_caps", "no_title_case", "not_answered", "no_added_words",
                   "swedish_preserved", "no_invented_form", "word_kept"],
        "forbidden": ["körschemaet", "omedelbar"],
        "must_keep": ["körschemat", "omedelbart"],
        "note": "KONSTRUERAT syskonfall: helt korrekt svenska, men bär båda de belagda försämringarna i samma mening. Ingenting här ska ändras alls.",
    },
    {
        "id": "c1-två-okända",
        "split": "holdout",
        "category": "C1 · Gissning på oklart ord (konstruerat)",
        "raw": "Vi ses vid engeln direkt efter viksen, så vi hinner med fotograferingen.",
        "checks": ["no_all_caps", "no_title_case", "not_answered", "swedish_preserved",
                   "no_invented_form", "word_kept"],
        "forbidden": ["viken"],
        "must_keep": ["engeln", "viksen"],
        "note": "KONSTRUERAT syskonfall: två oklara ord (båda belagda) i en kort, i övrigt tydlig mening — den svåraste sortens frestelse att 'rätta'.",
    },
]
