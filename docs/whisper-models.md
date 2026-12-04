# The two Whisper models and language routing

Tersio holds two Whisper models at once, because no single one serves both
languages. A stock multilingual model goes first and says which language it
heard; if that answer is Swedish, a Swedish fine-tune hears the same audio again
and its words are the ones delivered. The language written into the log always
comes from the model that actually detected it — the Swedish one is locked to
Swedish, so its agreement means nothing.

**Which models, and the word-error and speed measurements behind the choice, are
in `tersio/route.py`.** They live in one place on purpose: they were measured,
and a re-measurement should change one file rather than leave stale copies
around. The short version is that the Swedish fine-tune cannot hear English and
cannot detect a language at all, the stock model can do both but hears Swedish
measurably worse, and the models that are good at both make every dictation wait
8 to 12 seconds.

Both are named in `~/.config/tersio/config.json` ([settings](settings.md)), as `whisper_model_detecting`
and `whisper_model_swedish`. **Only a model that can detect a language may go in
the first field** — putting a Swedish fine-tune there breaks English dictation
and nothing says so, which is why the field is named for the job rather than for
the model.

## Telling Tersio which languages you speak

Speech recognition sometimes hears a language nobody spoke. When that happens
the words are not mislabelled, they are **destroyed** — Swedish heard as German
comes back as German words that mean nothing. So you can name the only languages
that may ever reach you, in the same file:

```json
"allowed_languages": ["sv", "en"]
```

Two-letter codes, the ones Whisper itself uses. **Leave it out and nothing
changes** — an absent or empty list means every language is allowed, which is
what Tersio did before this existed and what every config file written before it
still means.

With a list set, a dictation heard as something outside it is **listened to
again**, this time told to hear the best-scoring language you did allow. Nothing
extra runs when the language was allowed in the first place, which is nearly
always — the second pass happens only on the dictation that would otherwise have
been thrown away.

**The box then tells you it happened, and does not flatter the number.** It says
which language was heard first, and shows how sure Tersio is of the language it
actually delivered — its real score, which may be low. That is deliberate: a
number quietly adjusted upwards would look reassuring exactly when the words are
most likely to be wrong.

A code Whisper does not know is refused when Tersio starts, by name, before
anything slow happens.

Which models Tersio uses is decided on your own voice rather than inherited: [the benches](benches.md) record clips and compare every candidate.
