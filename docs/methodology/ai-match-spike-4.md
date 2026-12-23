# Spike 4: ticks the app makes and the writer can overrule

Refs [#206](https://github.com/OpenOptimize/openoptimize/issues/206). Follows [spike 3](ai-match-spike-3.md), whose
results stand as they are. Code and data are in `packages/ai-match-spike/`. This is a test: nothing here is in the app.

## What changed, and why

Spike 3 asked for 90% precision, and nothing passed. **The mark below is lower because of a product decision made after
those results were known,** not because of anything new in the evidence. The maintainer's view is that a writer would
mind ticking every fact by hand more than unticking the odd wrong one. So the design tested here is automatic ticks that
the writer can overrule, made by a small, cheap model that an ordinary self-hosted install can use.

## The pass mark, set before testing

This section, the [labelling rule](ai-match-labels-2.md) and the five new keywords were committed before any model was
run for this spike and before any new fact or page was fetched.

A model passes only if all of these hold on the new keywords, **on all drafts and on published pages alone**:

1. **"Covered" is right at least 80% of the time (precision), and finds at least 80% of the covered facts (recall).**
2. **The share of facts covered is within 10 points of the truth on an average draft.** This is the size of the miss on
   each draft, up or down, averaged over the drafts.
3. **No more than 1 in 10 contradicted facts is counted as covered.** The count is given beside it.

A pass is on the figure itself. Counts are given so a narrow pass can be seen for what it is.

Also reported for each model, without a mark: cost and time for a full check, cost when only changed passages are
checked again, and how often the same text gets the same answer twice.

## The test

- **Practice:** all 17 keywords from spike 3. They have been looked at, so they choose the prompt, the number of
  sentences shown and which models go forward. They prove nothing on their own.
- **Final check:** five new keywords, picked because sources tend to disagree on them: how often should you wash your
  hair; how much water should you drink a day; how to get rid of ants in the kitchen; how long to boil eggs; how much does
  a bathroom renovation cost in australia. Each has its first three readable organic results, by the same limits as spike
  3, and one planted draft written before any model is run on them. They are checked once, after everything is frozen.
- **Facts:** at most 16 a keyword, chosen as in spike 3, after the ones too vague to check are dropped.
- **Labels:** by the new rule. Codex and Claude label every case without seeing each other's labels, and differences are
  settled before any model's answers are seen.

## Frozen before the final check

Chosen on the practice keywords and committed before any model saw the new ones.

- **How a check works.** For each fact, the draft's 10 closest sentences are found by shared words and amounts, with no
  model. Four facts at a time go to the model with their sentences. It answers covered, contradicted or missing for each,
  with sentence numbers. A fact it skips is asked about once more, alone. Everything after that is counting, in
  TypeScript (`packages/ai-match-spike/src/m4/`).
- **Wording:** the third version in `src/m4/pack.ts`. Three were tried on practice keywords. It is the same for every
  model.
- **Models:** GPT-5.4 nano, GPT-6 Luna and Gemini 3.5 Flash-Lite through DataForSEO; Gemma 4 E4B (four facts at a time)
  and Qwen 3.5 4B (one at a time) on our own hardware. Spike 3's trained mix, unchanged, for comparison. Claude Sonnet,
  reading whole drafts as in spike 3, as a reference only.
- **Dropped on practice:** Claude Haiku 5.5 (78% precision, 16 of 74 contradicted facts ticked) and Gemini 3.1
  Flash-Lite (80% precision, 11 of 74), both on the second wording and half the practice keywords.
- **The score's two structure parts:** the rules in `src/m4/structure.ts`.
