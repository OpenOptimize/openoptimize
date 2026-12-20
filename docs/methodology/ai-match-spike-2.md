# Spike 2: can a fact matcher be accurate enough?

Refs [#206](https://github.com/OpenOptimize/openoptimize/issues/206). Follows
[the first spike](ai-match-spike.md) (#203, #230). Code and results are in
`packages/ai-match-spike/`.

## The bar, set before testing

This section was written and committed before any method was run.

A method passes only if, on the real-page set from #230 (10 keywords, 354
fact-and-draft cases):

1. **"This draft covers this fact": at least 90% precision and at least 80%
   recall.** Precision: when it says covered, it is right at least 9 times in
   10. Recall: it finds at least 8 in 10 of the facts a person marked covered.
   Contradicted and missing both count as "not covered" here.
2. **Contradictions: at least 80% precision, or no contradiction flags at
   all.** A method that never flags a contradiction passes this part.
3. **Both hold on the published pages alone (236 cases), not only on all
   drafts together.** The planted drafts were written for the test and are
   easier. Published pages are the closest thing we have to a real writer's
   draft.
4. **Both hold on keywords the method was not tuned on.** The ten keywords are
   split into two halves of five. Any threshold or rule is tuned on the first
   half only, then checked once on the second. A method that passes on the
   tuning half and fails on the other half does not pass.

Why these numbers:

- **Precision first.** A "covered" label that is wrong tells a writer a gap
  is filled when it is not, and #208's score would reward it. One wrong in ten
  is about the most a writer will tolerate before they stop trusting the
  ticks.
- **80% recall.** A missed fact shows as a gap the writer can check and tick
  by hand (decision 0049 keeps their ticks). Missing one in five is annoying
  but not misleading. Below that, the score would mostly measure the matcher.
- **Contradictions.** A wrong contradiction flag says a correct page is wrong.
  That is worse than saying nothing, so no flags at all is acceptable.
- **The split.** Ten keywords is a small set. Tuning thresholds on all of it
  and reporting the same numbers would flatter any method.

What the bar does not cover:

- **Labels are not perfect.** They were made by model agents and reviewed by
  one person (#230). Some facts are fragments or contradict each other. No
  method can score far above the labels' own agreement with a careful reader.
  Where a miss looks like a label problem, the results say so, but the numbers
  are reported against the labels as they are.
- **Only 6 true contradictions sit on published pages.** Contradiction
  precision on pages rests on very few cases.

## Verdict

**No-go for now.** No method passed the bar, including an LLM judge. Every
method that looked good on the five keywords it was tuned on fell apart on the
other five. The LLM judge comes closest: it finds 95% of covered facts on the
other five, but is right only 69% of the time it says "covered" on their
published pages. The next blocker is the test set itself, not only the matcher: its
facts include page titles and fragments, and its labels treat partial matches
differently from keyword to keyword. Fix those first, then re-run this harness
(one command).

If you want something before then, the best deterministic method (words,
amounts and opposites, method 3 below) could **suggest** ticks in the
checklist for the writer to confirm, without feeding any number. It is fast
(36 ms for a 2,000-word page against 30 facts), has no model, and can say
exactly which words and amounts matched. On the keywords it was not tuned on,
it is wrong about 4 times in 10 when it says "covered" on published pages, so
it must not tick anything on its own. That is a product decision, and outside this spike.

## Results

Each cell is **precision / recall** for "covered". Precision: of the facts it
called covered, how many a person had marked covered. Recall: of the facts a
person marked covered, how many it found. The bar is 90% / 80% in every column
that the bar names: real all and pages, and each half, all and pages. The
"tune half, all" column is left out of this table for width; it is in
`npm run m2`'s output. "Real, planted" is shown but not judged on its own.

| method | kind | real, all | real, pages | real, planted | tune half, pages | check half, all | check half, pages | hand-written | passes |
|---|---|---|---|---|---|---|---|---|---|
| 0. Spike 1 as run in #230 | local models | 85% / 54% | 82% / 44% | 90% / 76% | 95% / 47% | 70% / 49% | 61% / 38% | – | no |
| 1. Spike 1 models, wider search for passages | local models | 79% / 59% | 78% / 50% | 81% / 80% | 91% / 53% | 63% / 54% | 59% / 46% | 98% / 92% | no |
| 2. Words, normalised | deterministic | 64% / 65% | 68% / 73% | 53% / 49% | 81% / 79% | 50% / 59% | 47% / 59% | 83% / 86% | no |
| 3. Words + amounts + opposites | deterministic | 73% / 69% | 81% / 78% | 55% / 49% | 93% / 86% | 56% / 57% | 59% / 62% | 88% / 81% | no |
| 4. Embedding similarity only | local model | 68% / 70% | 73% / 79% | 56% / 51% | 81% / 83% | 58% / 66% | 59% / 70% | 80% / 93% | no |
| 5. Words or base entailment model | local models | 78% / 65% | 75% / 61% | 84% / 76% | 93% / 66% | 58% / 56% | 50% / 51% | 96% / 92% | no |
| 6. Words or large entailment model | local models | 79% / 69% | 76% / 67% | 88% / 73% | 91% / 70% | 63% / 64% | 55% / 62% | 98% / 98% | no |
| 7. LLM judge | advice only | 87% / 97% | 84% / 97% | 94% / 96% | 94% / 99% | 75% / 95% | 69% / 95% | – | no |

"Real" is the #230 set: 10 keywords, 236 cases on 20 published pages and 118
on 10 planted drafts. "Hand-written" is the original #209 set, which is easy
and was not used to choose anything.

Contradiction flags (right / raised) on the real set:

| method | all drafts | published pages |
|---|---|---|
| 0. Spike 1 as run in #230 | 38 / 96 | 0 / 53 |
| 1. Spike 1 models, wider search | 39 / 123 | 2 / 79 |
| 2 to 6 | none raised | none raised |
| 7. LLM judge | 54 / 68 (79%) | 5 / 16 |

Methods 2 to 6 were set never to flag a contradiction, which meets the bar's
second part. No method that did flag reached 80%; the LLM judge comes closest
overall, but is right on only 5 of the 16 it raises on published pages.

**Even with unfair tuning, no local method gets there.** Scored on all ten
keywords at once (so the settings have seen every answer), no setting searched
reaches 90% precision and 80% recall together. Within the settings searched,
method 3's highest precision is 83% on all drafts, and then it finds 27% of
covered facts. Method 5 reaches 91% on all drafts but 87% on pages. Method 6
reaches 90% on pages only by finding 40% of covered facts there; method 4
reaches it only by finding 3% (4% on pages). That is `src/m2/ceiling.ts`.

## The methods

All run on the same cases with the same harness. Settings were chosen on the
tuning half only: every setting in `src/m2/grid.ts`, ranked by F0.5 for
"covered" on the tuning half's drafts (precision counts twice as much as
recall), top one per method frozen. `m2-tune.txt` is the saved run. After the
first review, fixes to the amount reader (spaced dashes, "1 hour and 30
minutes", "in" no longer read as inches) meant re-tuning on the tuning half
and running the check half a second time. The check half has therefore been
looked at twice, not once. A second round of fixes (minus signs, ranges like
"1 hour to 1 day", exact matching for plain numbers) changed no setting and no
number in the tables.

1. **Spike 1's models with a wider search** (`bge-small-en-v1.5` and
   `nli-deberta-v3-base`): the five closest passages by words plus the five
   closest by meaning, passages of one or two sentences, instead of three
   passages. Finds more, but makes more wrong calls. Methods 1, 4, 5 and 6 all
   use this shortlist of passages.
2. **Words, normalised.** Australian and US spellings are folded ("mould"
   and "mold", "tyre" and "tire", "-ise" and "-ize") and words are stemmed.
   Numbers are left out of the word count and not checked at all, so "two
   hours" and "two minutes" look alike here; method 3 adds the amount check. A fact is covered when one to three adjacent sentences
   hold at least 35% of its words, each word weighted by how rare it is in the
   draft (40% in the frozen setting). No model. Pure TypeScript.
3. **Words + amounts + opposites.** Numbers in words become digits ("seven to
   nine hours" is 420–540 minutes) and units are converted. Then method 2 at
   35%, lowered to 20% when the
   fact has an amount with a unit (a bare number such as a score of 661 keeps
   35%), plus: every amount in the fact, with or without a unit, must agree
   with one in the passage ("4 to 6 hours" does not cover "6 to 8
   hours"); a passage that has the opposite of a fact word and not
   the word ("faster" for "more slowly") cannot cover it; a fact that says
   "not" needs a "not" in the passage. The opposites are a general list, not
   chosen for any keyword.
4. **Embedding similarity only.** The fact is covered when a passage's
   `bge-small` similarity is 0.75 or more and its amounts with units agree
   (bare numbers are not checked, here or in methods 5 and 6). Tests the "small
   local embedding model" idea on its own.
5. **Words or base entailment.** A shortlisted passage covers the fact when its
   amounts with units agree and either the entailment model is at least 0.9
   sure, or the passage holds 60% of the fact's words (25% with an amount), has
   no opposite, and the entailment model gives it under 0.1 for contradiction.
   The amount check applies to both routes, so a confident entailment cannot
   cover "2 hours" with a passage that says 3. The word check runs on the
   shortlist (one or two sentences), not on every window of up to three, and
   has no "not" check: the contradiction veto stands in for it.
6. **Words or large entailment.** Method 5 with a larger and more robust
   entailment model (`MoritzLaurer/DeBERTa-v3-large-mnli-fever-anli-ling-wanli`,
   MIT), with its own settings from the tuning half: entailment at 0.5, the
   same word rule.
7. **LLM judge (advice only, can't feed the score).** Claude Haiku (the small
   model this session offers) given the
   numbered sentences of each draft and the facts, with a fixed prompt
   (`packages/ai-match-spike/m2-judge/PROMPT.md`), asked for a label and
   sentence numbers per fact. It ran as agents in this session, not as plain
   API calls, so treat it as an estimate of what a small model does. The first
   run's answers for four drafts were misfiled (one agent mixed up two drafts);
   review caught it, those four were run again, and the harness now refuses an
   answer that does not fit its draft.

The brief's own term families (#206's suggestion) were not used: the test set
has no briefs, and a brief's term variants are mostly word endings, which the
stemming in method 2 already covers more widely. Real synonyms ("emulsion" and
"latex", "recoat" and "second coat") are not in a brief's term list either.

## Why they fail

**The two halves are different problems.** The tuning keywords' pages cover
most facts (paint, tyre, kettle: 18 to 21 of 24). The check keywords' pages
cover few (chicken 5, cast iron 6, mould 6, credit score 7 of 24). When few
facts are covered, the near misses outnumber the hits, and every method's
precision drops. A writer's draft can look like either, so a matcher has to
work on both.

Error types for method 3, with short examples:

- **Shared topic words, different claim.** "Store it in a dry place" is
  matched by a sentence about drying the pan. Short facts have few words, so a
  few topic words reach the 35%.
- **Numbers the reader gets wrong.** Method 3 now requires every number in a
  fact to agree, which stops a page that names Equifax "covering" every
  Equifax score band. But fractions ("1 1/4 hours") and a range written as two
  compound times ("1 hour and 15 minutes to 1 hour and 30 minutes") are not
  read as one range, so true matches are missed and a few wrong ones agree by
  chance.
- **Paraphrase.** A fact about emulsion paint against a page that says latex,
  or "recoat" against a page that says second coat: no shared words, so
  missed.
- **Same words, opposite claim.** Planted drafts say "humidity has little
  effect" against "high humidity can slow drying". Opposites catch "faster"
  and "slower", not "little effect".
- **Page titles as facts.** "!How to Clean a Cast Iron Skillet to Maintain
  Seasoning..." is matched by the page's own title and labelled missing.

The entailment models add the opposite failure: they miss plain restatements
with a different frame (#230 found the same). The large model finds a little
more than the base model (69% of covered facts against 65%) and is a little
more precise on the keywords it was not tuned on (55% against 50% on their
pages), but both are far below the bar there.

The LLM judge makes fewer of these mistakes, but not few enough. Of its 16
wrong "covered" calls on check-half pages, on my reading 2 are right and the
label is too strict, 2 are page-title facts, 6 are partial matches (the page
states part of the fact) and 6 are plainly wrong, some citing unrelated
sentences.

## What the test set needs

These are the blockers before any method can be judged against a 90% bar:

1. **Clean facts.** Drop page titles ("Water and Humidity | Indoor Plants And
   Balcony Gardens | Gardening Australia."), fragments ("Scrub (if needed):
   Pour the solution out."), and pairs that contradict each other ("Touch Dry:
   1–2 hours." and "Touch Dry: 6–8 hours."). This is a fact-extraction fix in
   the brief builder (decision 0043), and it helps writers whatever the matcher.
2. **One rule for partial matches.** The labels call a fact with several parts
   "covered" when the page states most of it on some keywords, and "missing"
   on others (a fact listing gloves, eye protection and a P2 mask, against a
   page that names only a mask and gloves). Write the rule down, and have a person label at
   least 100 cases with it, or two labellers with their agreement measured.
   The current labels are from model agents with one person's review (#230).
3. **More keywords where pages cover few facts.** That is where every method
   went wrong.

Then re-run `npm run m2`. Method 3 is the cheapest candidate to try first; the
LLM judge shows how far a model-based check could go.

## Cost and speed

| method | per draft (2,000 words, 30 facts) | size to ship | can feed the score |
|---|---|---|---|
| 2, 3: words | 36 ms | 18 KB of code plus a 32 KB stemmer (MIT) | yes |
| 4: embedding | about 1 s (not timed on its own) | 129 MB model, 287 MB runtime | yes, if pinned local models are allowed (#206 asks to write that down) |
| 5: base entailment | about 6 s, about 31 ms a pair | 129 MB + 713 MB models, 287 MB runtime | as above |
| 6: large entailment | about 25 s, about 120 ms a pair | 129 MB + 1.6 GB models, 287 MB runtime | as above |
| 7: LLM judge | a few seconds, about US$0.001 a check | none | no: advice only |

Model timings are from a shared, busy machine (Apple M1 Pro, load average 30
to 40 on 10 cores), so treat them as upper bounds. A draft makes about 7
passage pairs per fact. The LLM cost is worked out from Claude Haiku 5.5's
published price (US$0.10 per million input tokens, US$0.50 per million output
tokens): a 2,000-word draft, 30 facts and the instructions are about 4,000
tokens in and 1,500 out. Re-checking on every save multiplies that. No paid
call was made for this spike.

## Not checked

- The LLM judge ran as Claude agents, and the labels were also made by Claude
  agents in #230, so the two may agree more than an independent judge would.
  No other model family was tried.
- Only 6 true contradictions sit on published pages.
- The planted drafts, keywords and labels are the same as #230's; nothing was
  relabelled here.
- No brief was built, so the brief's own term variants were not tried.

## How to run

```bash
cd packages/ai-match-spike
npm install
npm test                       # spike 1 and spike 2 unit tests
export OPENOPTIMIZE_CACHE_DIR=/path/to/main/checkout/.cache   # the pinned pages
npm run m2                     # deterministic methods, plus any saved model and judge results
```

To add the model rows, run spike 1 with
`JSON_OUT=$OPENOPTIMIZE_CACHE_DIR/ai-match-spike/spike1.json npm run real`, then
`npm run m2:pairs -- Xenova/nli-deberta-v3-base` and
`npm run m2:pairs -- MoritzLaurer/DeBERTa-v3-large-mnli-fever-anli-ling-wanli`
(downloads 2.4 GB of models into `.cache/models/` the first time; no search or
AI service is called). Scores are cached by hash, so a second run takes
seconds. `src/m2/tune.ts` is the tuning run,
`src/m2/ceiling.ts` the unfair best case, and `src/m2/errors.ts` lists one
method's mistakes on one half. The tests use `node:test`, as spike 1's do.

The LLM judge's inputs (numbered page sentences) hold page text, so they are
never committed: `src/m2/judge-prep.ts <folder outside the repo>` writes them,
and refuses a folder inside the repository unless it is under `.cache/`.
`m2-judge/index.json` ties each saved answer to its draft by id, sentence count
and the hash of its input (stamped by file name after the judge ran, so it
catches a file moved later, not one misnamed at the time), and `npm run m2` refuses an answer that leaves out a
fact or cites a sentence the draft does not have.
