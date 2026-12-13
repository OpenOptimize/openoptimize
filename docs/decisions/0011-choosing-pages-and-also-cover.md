# 0011: Choosing a brief's pages, and "also cover" keywords

**Status:** accepted (2026-12-14)

## Context

The design drew two options on the new brief screen that the first release
left out (record 0007): ticking which ranking pages a brief reads, and extra
keywords to cover. The search takes a minute or more, so it cannot run inside
a web request, and a build ran as one job from keyword to brief.

A first version kept extra keywords cheap: no search of their own, and at most
five. The maintainer rejected both. OpenOptimize is a tool for professionals;
how many keywords a brief covers, and what that costs on their own search key,
is their call. Limits that exist only to save cost or time are not added.

## Decision

- **Every keyword is searched.** Each "also cover" keyword gets its own
  search and adds up to five pages to the main keyword's ten. Pages are listed
  once, under the first keyword that found them, and one already read counts
  towards a later keyword's five. There is no limit on the number of keywords.
  Searches run four at a time, because each takes a minute or more.
- **The main keyword stays the centre.** Terms come from all pages read. The
  word range, the length that ranges are scaled to and the structure checks
  come from the main keyword's pages alone, and the keyword checks look for
  the main keyword.
- **Extra keywords are also kept as terms**, marked `added`, with a weight of
  at least 2.0, so the phrase itself is always asked for.
- **Two jobs, one extra status.** A brief made with "Choose pages" on gets a
  `find_pages` job that runs the searches only, stores the results on the
  brief and sets it to `choosing`. Picking pages (`POST /briefs/{id}/pages`)
  stores the addresses and queues the usual `build_brief` job. A brief made
  without the option is built in one job as before. A brief that is `choosing`
  does not count towards the limit on briefs in flight: nothing is running.
- **The build searches again, from the cache.** The builder is given the
  picked addresses (`only=`) and runs its normal searches, which the cache
  answers, so ranks, titles and questions stay in the brief and the pages left
  out are listed as "Not chosen". A picked page the search no longer lists is
  still read.
- **A person's pick overrides the skip rules.** The same-site, not-an-article
  and enough-pages rules become notes and default ticks. The only limit is the
  three pages a brief needs.
- **Long builds keep their job.** Each progress step refreshes the job's lock,
  so a brief with many keywords is not taken for a lost job and run twice.
- **Term selection stays in Python, counting in the scorer.** No matching
  logic was written for added terms or extra pages.
- **No schema bump.** `Term.added`, `Brief.also` and `Competitor.keyword` are
  optional and are evidence only: the scorer ignores them, and older briefs
  without them stay valid. The builder version went to 0.4.0.

## Consequences

- A brief costs one search per keyword, and takes longer with each one. The
  new brief screen says how many searches a brief will make before it starts.
- Keywords that are far apart give a term list that is far apart: each topic's
  terms are used by only some of the pages, so their weights are lower than in
  a single-keyword brief. That is the honest picture of such a page.
- The picked addresses and the extra keywords are kept on the brief, so "Try
  again" rebuilds with the same choices.
- A person can build a brief from pages the default rules would skip. The
  notes beside each result say why a page would normally be left out.
- A brief left at `choosing` waits for ever. Nothing is running, so it costs
  nothing; it shows in the list as "Choose pages".
