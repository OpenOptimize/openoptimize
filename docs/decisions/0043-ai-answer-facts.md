# 0043: Facts from AI answers, split locally

**Status:** accepted (2026-12-19)

## Context

The AI search score will check a draft against the facts that AI engines give
for its keyword. The facts are taken once, when the brief is built, so the live
score never calls an AI service. Five things had to be settled: which answers
to collect, how to pay for them, how to turn answers into facts, which facts to
keep, and where they live.

Answers to the same question vary from one ask to the next. A test of a few
answers showed a stable core of claims and a noisy edge that changed every
time, so one answer per engine is not enough to tell the two apart.

## Decision

- **Answers.** Each of ChatGPT, Perplexity, Gemini and Claude is asked the
  main keyword 3 times through DataForSEO's LLM responses endpoint, using the
  DataForSEO account that already pays for searches, so nobody needs a key for
  an AI service. Small models keep each answer near a tenth of a US cent:
  `gpt-4o-mini`, `sonar`, `gemini-2.5-flash` and `claude-haiku-4-5`. Web search
  is asked for wherever DataForSEO offers it (Perplexity always searches), and
  pointed at the brief's country where the engine allows it. Google's AI
  Overview comes from the main keyword's search, which now asks DataForSEO to
  wait for an overview that loads late ($0.002 more, refunded when there is
  none). AI Mode is not in that search, so it is one more DataForSEO request
  (about $0.004). "Also cover" keywords get no answers.
- **Cost and cache.** Every answer is cached under `.cache/` and written to
  the spend tally, like a search. A brief built again reads the cache and pays
  nothing. The brief records what its answers cost (`ai.cost`, US dollars),
  about 2 US cents in all. A failed request is listed in the brief and not
  cached, so the next build asks again. Without DataForSEO keys, only answers
  already in the cache are used and the brief is built without the rest.
- **Facts are split locally, not by a model.** The other option was to send
  the answers back to an engine with an extraction prompt, which gives cleaner
  single claims. DataForSEO caps every prompt and message at 500 characters,
  and 13 answers run to several thousand, so the answers cannot be sent
  together. One call per answer could not see which claims the answers share,
  and would add a model's own variation to every brief. Instead, each answer is
  split into its sentences and list items. Headings, questions, lead-ins
  ending in a colon, table rows, chat filler ("I hope this helps"), and
  sentences under 4 or over 40 words are left out.
- **A fact is something two answers say.** Two sentences say the same thing
  when their content words, less stop words, a few words found in nearly any
  advice ("need", "use") and the keyword's own words, overlap by at least half
  (Dice coefficient). One word in common counts only when a sentence has only
  one to give. Sentences that give different quantities ("twice a year" and
  "three or four times a year") never match. A sentence is kept as a fact when
  sentences like it come from at least 2 of the answers. The fact's text is
  the sentence most like the others in its group. Answers are read in a fixed
  order, so the same answers always give the same facts.
- **Stored in the brief.** The brief's `ai` section holds the facts (each with
  the answers that gave it and their engines), every answer with its model,
  citations, cost and whether the engine says it searched the web, and any
  requests that failed. It is evidence only: nothing scores against it yet.
  Builder version `0.8.0`.

## Consequences

- Facts cost about 2 US cents a brief and never cost more on a rebuild.
- Splitting is free, fast and repeatable, but rougher than a model's
  extraction: a long sentence holding two claims stays one fact, and two
  answers that say the same thing in very different words count as two
  sentences, each seen once. The matcher (#206) labels each fact against a
  draft with its own models, so a fact worded loosely here can still be found.
- The models, the number of answers per engine, and the rules for matching
  sentences are constants in `backend/engine/answers.py`. Changing any of them
  changes the facts a keyword gets, so it bumps the builder version.
- The overview wait adds the overview surcharge to the main keyword's search
  only, not to "also cover" or deeper searches.
