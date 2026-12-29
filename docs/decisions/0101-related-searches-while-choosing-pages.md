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
- **Picking some searches for those alone and comes back to Choose pages.** What the earlier
  searches found is on the brief already, so they are not asked for again and nothing they listed
  moves or goes. The monthly budget is asked about one search for each new keyword, which is the
  most it can cost.
- **Only the listed searches are taken.** Free text belongs on New brief.
- **The ticks go with the request and are kept beside each result** (`ticked` in `found`). They
  survive a reload while the search runs. A page listed before stays as it was, ticked or not.
  A new one starts ticked if a build would read it by default.
- **A search that fails goes back to choosing**, with the results, ticks and keywords from before
  and the reason. The job carries the keywords it had, as a rebuild carries its settings. This holds
  for a crash too, since both end in the same place.

## Not done

Search volumes, and suggestions while typing. Both need another paid source.
