# 0101: Related searches are offered while the pages are chosen, and a failed search loses nothing

**Status:** accepted (2026-12-29). Refs #450. Builds on
[0011](0011-choosing-pages-and-also-cover.md).

## Context

A brief can cover more than one keyword, but the person had to think of the others before the
search. The search itself lists related ones, which were read and thrown away.

## Decision

- **They are offered on Choose pages**, where the person already decides what the brief is made
  from. Only the main keyword's are offered: those of an added keyword drift from the subject.
  Any the brief already covers, or longer than a keyword can be, are left out.
- **Picking some searches again and comes back to Choose pages.** The searches already made come
  from the cache, which keeps them for good, so only the new ones cost anything. If the cache has lost
  one, the search step buys it again, so the monthly budget is asked about every search the cache
  does not hold.
- **Only the listed searches are taken.** Free text belongs on New brief.
- **The ticks go with the request and are kept beside each result** (`ticked` in `found`). They
  survive a reload while the search runs. A page listed before stays as it was, ticked or not.
  A new one starts ticked if a build would read it by default. A ticked page that the results no
  longer list is kept.
- **A search that fails goes back to choosing**, with the results, ticks and keywords from before
  and the reason. The job carries the keywords it had, as a rebuild carries its settings. This holds
  for a crash too, since both end in the same place.

## Not done

Search volumes, and suggestions while typing. Both need another paid source.
