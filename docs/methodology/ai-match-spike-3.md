# Spike 3: a test set that can be trusted, and the matchers run again

Refs [#206](https://github.com/OpenOptimize/openoptimize/issues/206). Follows [spike 2](ai-match-spike-2.md), which found
no method good enough and blamed part of that on the test set. Code and data are in `packages/ai-match-spike/`.

## The pass mark, set before testing

This section was written and committed before any label was made or any method was run. The numbers are spike 2's,
unchanged.

A method passes only if all of these hold:

1. **"This draft covers this fact": at least 90% precision and at least 80% recall.**
2. **Contradictions: at least 80% precision, or no contradiction flags at all.**
3. In **each** of four groups: the tuning keywords, all drafts; the tuning keywords, published pages only; the held-out
   keywords, all drafts; the held-out keywords, published pages only.

Contradicted and missing both count as "not covered" for the first point.

The held-out keywords are used once. Settings are chosen on the tuning keywords only, by the same measure as spike 2
(F0.5 for "covered": precision counts twice as much as recall), and frozen before the held-out keywords are scored. If a
bug forces a second run on them, this page will say so.

A pass on the point estimate is what the bar asks for. The counts and a 95% range are given beside each percentage, so a
narrow pass can be seen for what it is.

## The test set

- **Tuning keywords:** the ten from #230, with the same 20 published pages and ten planted drafts. Their facts are
  sampled again and read by the builder from #322 (0.10.0). The old check half is part of this set now: it has been looked
  at twice.
- **Held-out keywords:** seven new ones, chosen before anything was fetched because sources tend to disagree on them:
  how often should you replace a mattress; how long does cooked chicken last in the fridge; how much protein do i need to
  build muscle; how to remove rust from tools; when to prune roses in australia; how much does it cost to install solar
  panels in australia; how often should you service your car. Each has its first three readable organic results (not video
  or social sites, 200 to 3,500 words, by rank) and one planted draft.
- **Facts per keyword:** at most 16. All of them when there are 16 or fewer; otherwise the 8 most backed, and 8 spaced
  evenly through the rest, so less agreed facts are tested too.
- **Labels:** by [the written rule](ai-match-labels.md).
- **Differences:** settled by the rule, with the reason recorded beside each. They are close calls, so the results are
  also given for only the cases where both labellers agreed from the start. The pass mark is judged on the full set.
