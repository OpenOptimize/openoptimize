# 0011: Choosing a brief's pages, and "also cover" keywords

**Status:** accepted (2026-12-14)

## Context

The design drew two options on the new brief screen that the first release
left out (record 0007): ticking which ranking pages a brief reads, and extra
keywords to cover. The search takes a minute or more, so it cannot run inside
a web request, and a build ran as one job from keyword to brief.

## Decision

- **Two jobs, one extra status.** A brief made with "Choose pages" on gets a
  `find_pages` job that runs the search only, stores the results on the brief
  and sets it to `choosing`. Picking pages (`POST /briefs/{id}/pages`) stores
  the addresses and queues the usual `build_brief` job. A brief made without
  the option is built in one job as before. A brief that is `choosing` does
  not count towards the limit on briefs in flight, because nothing is running.
- **The build searches again, from the cache.** The builder is given the
  picked addresses (`only=`) and runs its normal search, which the cache
  answers, so ranks, titles and "people also ask" questions stay in the brief
  and the pages left out are listed as "Not chosen". A picked page the search
  no longer lists is still read.
- **A person's pick overrides the skip rules.** The same-site, not-an-article
  and enough-pages rules become notes and default ticks. Limits are 3 to 15
  pages; fifteen keeps a build to a few minutes.
- **"Also cover" keywords are forced terms, not extra searches.** Up to five,
  each under 80 characters. They head the term list, carry a weight of at
  least 2.0 and are marked `added`. One search per brief stays the rule, so
  the cost of a brief does not grow with the number of keywords. Merging the
  results of several searches is a different feature and is not ruled out.
- **Term selection stays in Python, counting in the scorer.** An added term is
  one more entry in the list the scorer counts; no matching logic was written
  for it.
- **No schema bump.** `Term.added` and `Brief.also` are optional and are
  evidence only: the scorer ignores them, and older briefs without them stay
  valid. The builder version went to 0.4.0.

## Consequences

- The picked addresses and the "also cover" keywords are kept on the brief, so
  "Try again" rebuilds with the same choices.
- A person can build a brief from pages the default rules would skip, which
  can make a weaker brief. The notes beside each result say why a page would
  normally be left out.
- An "also cover" keyword that no page uses still asks the writer for one or
  two uses. That is the point of asking for it, and the evidence panel says so.
- A brief left at `choosing` waits for ever. Nothing is running, so it costs
  nothing; it shows in the list as "Choose pages".
