# ADR-0007 — The engine is the user's choice: three roads, one measured

- **Status:** accepted
- **Date:** 2026-09-19
- **Decided under:** the wayfinder map #116, ticket *Which cleanup engine, and whose key* (#122). Resolves the parked idea *BYOAgent* (#27) as far as the cleanup side goes.

## The question

Tersio is published for strangers ([ADR-0004](0004-tersio-is-published-under-mit-for-strangers.md)) who pick their own cleanup model and pay for it with their own key ([ADR-0002](0002-the-cleanup-key-leaves-proton-pass-for-the-desktop-secret-store.md)), and the boundary is drawn by which engine they set up ([ADR-0005](0005-tersio-connects-out-for-two-reasons-only.md)). The code on 2026-09-19 already has two roads — Anthropic through its SDK, and OpenRouter through an OpenAI-compatible endpoint at a fixed address (`tersio/cleanup.py`) — with everything but the call itself shared. The Swedish prompt and its guards were tuned against one model, Anthropic's Haiku; nothing else has ever been measured, and the bench (`docs/cleanup-bench.md`) treats the model as one of a variant's five parts. Three things had to be decided: which roads exist at 0.x, what Tersio does when a user picks a model nobody measured, and what an engine that needs no key does to a start-up check that used to be "is there a key?".

## The decision

**Three roads, and the user chooses:** Anthropic, OpenRouter, and **own server** — an address the user types, on this machine or another they run, speaking the same protocol as OpenRouter, with an optional password kept in the keyring like the other keys. One engine and one model serve every profile at 0.x. The default is Anthropic Haiku, the one measured model.

**Any other model is the user's experiment, said once and never refused.** The README and the mirror name the one model the prompts were tuned on; the mirror already breaks results down per cleanup model, so a user who chose differently sees their own numbers. The own-server road ships **unmeasured**, and the spec says so in those words; the bench can measure it, and nobody does on this map.

**An own server that cannot be reached is *cleanup off*, the same state as a missing key**, not a *Cleanup skipped* note with raw text. Tersio already asks "can I clean right now?" before every cleaned dictation; on the own-server road that ask is one bounded request to the address rather than a look in the keyring. A call that fails mid-dictation stays what it is today: raw text with the note.

**The road is named *own server*, never *local*.** The address may be another machine, and the README names the recipient as the address the user set; a label that said "local" would be false for exactly the users this road is for.

The hearing side stays as it is, recorded here so it is not reopened by accident: the two Whisper models are the user's to swap by setting; the library that runs them and the two-model routing are Tersio's.

## What was rejected

- **Anthropic only.** The one measured road, but it makes "your voice never leaves, the words go to the service you set up" a choice of one, and the field's privacy-minded users leave at the README.
- **Anthropic and OpenRouter, no own server.** What the code has. It leaves out the one road on which nothing leaves the machine, for the price of one changeable address.
- **Refusing unmeasured models.** Makes "pick your own model" a lie and turns the measured list into a gate someone has to maintain.
- **A model per profile.** Belongs to the settings window that is still fog, and would split the mirror's per-model figures while they are few.
- **A road fixed to this machine, called *local*.** Holds "nothing leaves" by construction and shuts out a home server. Nicklas runs one.
- **Measuring one local model before the spec is handed off.** This map decides and does not build (standing decision 1).
- **Treating an unreachable own server like a network hiccup.** Would hand back raw text with a note every time, and the tray icon would go on saying all is well about an engine that is not running.

## Consequences

- The start-up ask is no longer "is there a key?" but "can this engine clean now?", answered per road. `CleanupSource.current()` is already that shape; the own-server road answers it with a bounded request, and the remedy names the address rather than `set-key`.
- The README's boundary paragraph names three recipients: Anthropic, OpenRouter plus whoever hosts the routed model, and *the address you set*. *What is Tersio, in one sentence* (#125) writes it.
- How a stranger picks the engine and types an address — a file, a command like `set-key`, or a window — is *How Tersio gets onto a machine and set up* (#124)'s.
- The prompts stay tuned to one model; whether the user may see and edit them is *Is the cleanup prompt the user's to see and edit, per profile?* (#128)'s, and that ticket inherits that a prompt shown beside a model it was not tuned on is shown with that said.
- The keyring gains one optional item for the own-server password, under the same attribute scheme as the two keys.
- Nothing in this ADR is built by this map. It becomes lines in the spec and, later, tickets.
