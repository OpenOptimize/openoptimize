# AI match spike (throwaway)

Spike for [#203](https://github.com/OpenOptimize/openoptimize/issues/203). Not shipped,
and not a workspace of the root package (the root `package.json` excludes it), so
it has its own `package-lock.json` and does not affect CI or the root install.
The write-up is in [`docs/methodology/ai-match-spike.md`](../../docs/methodology/ai-match-spike.md).

```bash
cd packages/ai-match-spike
npm install
npm test        # fixture shape, sentence and passage splitting, the decision rule
npm run spike   # loads the models, prints the cost and accuracy tables
npm run real    # hand-written and real-page sets side by side, with and without a similarity floor
```

The first `spike` run downloads the two public model files (about 0.81 GiB) into
`.cache/models/` at the repository root, which is git-ignored. No search or AI
service is called.

- `RUNS=5` repeats per timing measurement.
- `BATCH=8` is the NLI batch size.
- `TIMING_ONLY=1` skips the accuracy pass.
- `JSON_OUT=path` also writes the timing and accuracy numbers as JSON (not memory or load time; skipped with `TIMING_ONLY=1`).

`fixtures/` is the labelled test set: one file per keyword, ten facts each, and
two drafts (`page`, `planted`) with a label for every fact.

`real/` is the real-page set: ten keywords, facts sampled from real AI answers
by the brief builder, two ranking pages each and one planted draft, with a label
and sentence numbers for every fact. Pages are other people's text, so only the
address, fetch date, a SHA-256 hash and the sentence count are committed.
`npm run real` reads each page once through the backend's fetch and extractor
(`src/page_text.py`, run with `uv`; a plain fetch first, Firecrawl only if that
fails), pins the text under `.cache/ai-match-spike/`, and leaves out and lists
any page whose text no longer matches its hash.

- `FLOOR=0.65` is the similarity floor a contradiction must clear.
- `JSON_OUT=path` also writes every case with its scores; a page's passages are given by sentence number, never as text.

## Spike 2 (#206)

`src/m2/` tries more matchers on the same real-page set, against an accuracy bar
set before testing. The write-up, results and recommendation are in
[`docs/methodology/ai-match-spike-2.md`](../../docs/methodology/ai-match-spike-2.md).

```bash
npm test                 # also runs src/m2/m2.test.ts
npm run m2               # every method's precision and recall, both keyword halves
npm run m2:pairs -- <NLI model id>   # runs a local model once and caches its scores
```

- `src/m2/text.ts`: numbers, units, ranges, spelling and stems. `src/m2/lexical.ts`:
  the deterministic matchers. `src/m2/rules.ts`: rules over model scores.
- Keywords alternate between a tuning half and a check half (`halfOf` in
  `src/m2/cases.ts`). Settings come from the tuning half only.
- `m2-judge/` holds the advice-only LLM judge's prompt and labels (labels and
  sentence numbers only). `src/m2/judge-prep.ts` writes its inputs to a folder
  outside the repository, since they hold page text.
- Model scores and candidates are cached by hash under `.cache/ai-match-spike/`.
- `stemmer` (MIT) is the one new dependency.

## Spike 3

The third test set, two independent labellers and every method again. The write-up is in
[`docs/methodology/ai-match-spike-3.md`](../../docs/methodology/ai-match-spike-3.md), and the labelling rule in
[`docs/methodology/ai-match-labels.md`](../../docs/methodology/ai-match-labels.md).

- `set3/tune/` and `set3/held-out/`: facts, page addresses with hashes, and planted drafts. No page text.
- `set3/labels-*.json`: the settled label, each labeller's own label, and the reason where they differed.
- `set3/second-*.json`: the other model's own settling of the cases where the labellers differed.
- `set3/settings.json`: each method's setting, frozen on the tuning keywords before the held-out ones were scored.
- `src/m3/`: run in this order, with `DIR` outside any git repository, as its files hold page text.

```bash
node --experimental-strip-types src/m3/build.ts tune          # facts and pages, from the cache
node --experimental-strip-types src/m3/labels.ts prep tune DIR   # then label, then: labels.ts merge tune DIR
node --experimental-strip-types src/m3/passages.ts tune DIR/passages-tune.json
python src/m3/score.py DIR/passages-tune.json DIR/scores-tune.json   # torch and transformers, revisions pinned
python src/m3/combine.py DIR set3
node --experimental-strip-types src/m3/compare.ts tune DIR    # and: compare.ts test DIR
node --experimental-strip-types src/m3/suggest.ts DIR        # the same answers as suggestions, page by page
node --experimental-strip-types src/m3/sheet.ts make DIR     # 100 cases for a person to check, under .cache/
```

## Spike 4

Automatic ticks from a small, cheap language model, and the score worked out from them. The write-up is in
[`docs/methodology/ai-match-spike-4.md`](../../docs/methodology/ai-match-spike-4.md), and the labelling rule in
[`docs/methodology/ai-match-labels-2.md`](../../docs/methodology/ai-match-labels-2.md).

- `set4/held-out/`: facts, page addresses with hashes, and planted drafts for five new keywords. No page text.
- `set4/vague.json`: facts dropped as too vague. `labels-practice-changes.json`: spike 3 labels the new rule changes.
- `set4/labels-held-out.json`: the settled labels. `settling-held-out.json`: the three readings of each disputed one.
- `set4/answers/`: every model's ticks, sentence numbers, cost and time on the final check. No text.
- `src/m4/`: `REQUESTS` holds page text, so it goes outside any git repository. `ask.py` spends money for a request that
  is not in the cache.

```bash
node --experimental-strip-types src/m4/build.ts                  # facts and pages for the new keywords
node --experimental-strip-types src/m3/labels.ts prep final DIR  # then label, then: labels.ts merge final DIR
node --experimental-strip-types src/m4/requests.ts final REQUESTS
(cd ../../backend && uv run python ../packages/ai-match-spike/src/m4/ask.py REQUESTS OUT gemini-3.5-flash-lite)
node --experimental-strip-types src/m4/score.ts final set4/answers/gemini-3.5-flash-lite.json
node --experimental-strip-types src/m4/examples.ts final set4/answers/gemini-3.5-flash-lite.json
node --experimental-strip-types src/m4/recheck.ts final          # how much one edit asks again
```

## Trial of the three-group score

Coverage, Structure and Citability scored on spike 4's drafts and compared with two blind judges. It did not pass. The
write-up is in [`docs/methodology/ai-score-trial.md`](../../docs/methodology/ai-score-trial.md).

- `set5/judge.md`: what the judges were asked. `judges-*.json`: their grades and orders. `judge-key-*.json`: which letter was
  which draft.
- `set5/practice-ticks.json`: the model's saved ticks on spike 3's drafts, as `[label, sentence numbers]`.
- `BLOCKS` and the judges' files hold page text, so they go outside any git repository.

```bash
(cd ../../backend && uv run python ../packages/ai-match-spike/src/m5/blocks.py BLOCKS)   # headings, from the cache
export BLOCKS
node --experimental-strip-types src/m5/judge.ts final DIR        # the blind files
node --experimental-strip-types src/m5/compare.ts final          # add "first" for the rules before the fixes
node --experimental-strip-types src/m5/lists.ts final            # 3 to 12 facts
node --experimental-strip-types src/m5/examples.ts
node --experimental-strip-types src/m5/lookback.ts             # why it failed, worked out afterwards
(cd ../../backend && uv run --with numpy python ../packages/ai-match-spike/src/m5/power.py)   # how big a fair test is
```

## Trial 2: the simpler score

Coverage 80 and Answer up front 20, then 70/15/15 with Citability, tested on twenty new keywords by improving drafts with the app's own tips. The rules,
marks and results are in [`docs/methodology/ai-score-simple-core.md`](../../docs/methodology/ai-score-simple-core.md).

**The drafts named `wrong` and `contradictions`, and the lines in `lines.json`, are false on purpose. Never use them as advice.**

- `set6/keywords.json`: the keywords, chosen before anything was bought. `facts/`: each one's facts and its ranking pages'
  addresses and hashes. No page text.
- `set6/drafts/KEYWORD/VERSION.txt`: every draft, written for this test. `changed-*.json`: the sentences made wrong.
- `set6/checks/`: the model's ticks and opening answers, as labels and sentence numbers. `rubric-*.json`: the compared grader's marks.
- `set6/judge.md`, `judge-key-*.json`, `judges-*.json`: what the judges were asked, which letter was which, and what they said.
- `set6/cited.json`, `cited-parts.json`: the top 30 pages for each keyword, who cites them, and how they score on each part. No page text. Fetched on 23 December 2026.
- The facts were made with builder 0.12.0 (`main` at `3f086ee`). A later builder gives other lists.
- `PAGES` and the judges' files hold page text, so they go outside any git repository.

```bash
(cd ../../backend && uv run python ../packages/ai-match-spike/src/m6/collect.py full PAGES)   # spends money
export PAGES WORK                                                # WORK: a folder outside the repository
node --experimental-strip-types src/m6/run.ts check thin --part full      # spends money if not saved yet
node --experimental-strip-types src/m6/run.ts tips thin --part full
node --experimental-strip-types src/m6/gamed.ts full
node --experimental-strip-types src/m6/rubric.ts full                     # spends money if not cached
node --experimental-strip-types src/m6/judge.ts full DIR
node --experimental-strip-types src/m6/compare.ts all                     # every figure, free, but needs PAGES
node --experimental-strip-types src/m6/warnings.ts                        # where the "check this" warnings point, free

# Which pages AI answers cite. CITED: another file outside the repository
(cd ../../backend && uv run python ../packages/ai-match-spike/src/m6/cited.py CITED)          # spends money
CITED=CITED node --experimental-strip-types src/m6/cited-parts.ts                             # spends money
(cd ../../backend && uv run --with statsmodels python ../packages/ai-match-spike/src/m6/cited_stats.py)   # free
```
