# 0013: Leaving terms out and adding your own

**Status:** accepted (2026-12-14)

## Context

A brief's terms came only from the pages and the "also cover" keywords. A
professional often knows a term is wrong for their piece (a competitor's
product, an angle they are not taking) or that one is missing. The maintainer
wants these to be the writer's call, with no limit on how many.

## Decision

- **Leaving a term out** moves it from `terms` to `off` in the brief, with
  its place in the list (`at`). The scorer only ever reads `terms`, so
  nothing in the scorer changes and no scoring logic lives outside it. One
  function, `engine.build.leave_out`, does the move for both the builder and
  the API.
- It takes effect **at once**, without a rebuild: the stored brief is
  edited and the draft is re-scored on the server. The other terms keep
  their tiers, weights and ranges; the next-ranked candidate does not move
  up to fill the gap. A brief with a term left out is the same brief minus
  that term, which is easy to explain.
- **Adding a term** stores it on the brief (`terms_added`) and rebuilds from
  the same pages, because its forms, range and evidence come from the pages.
  It is treated like an "also cover" keyword's term but gets no search and
  is not a keyword. From the cache a rebuild takes seconds.
- The choices are kept on the brief (`terms_added`, `terms_off`) and passed
  to every later build, so they survive a change of pages.
- One endpoint, `PUT /briefs/{id}/terms`, takes the full state (`off`,
  `added`). A rebuild that fails puts both back as they were (record 0012).
- No limit on either list. A term is at most 120 characters.
- Only the workspace's members can change terms. A share link sees the
  result.

## Consequences

- No builder or scorer version change: with nothing added or left out, the
  same pages give the same brief and the same score.
- `off` and `at` are optional, evidence-only fields, so the brief schema
  stays at 1.
- After a term is left out, the ranking pages' own scores still reflect the
  earlier term list until the next rebuild. Refreshing them needs the pages'
  text, which the brief does not store.
- The structure check that counts terms in subheadings keeps its target,
  which was set from all the terms.
- A name in `terms_off` that matches no term is kept and ignored, so a term
  stays out if a later rebuild brings it back.
