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
