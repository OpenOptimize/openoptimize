# 0151: Low CTR is judged by the site's usual searches, and a fall by a page's own best month

**Status:** accepted (2026-12-31). Builds on [0114](0114-opportunities.md) and
[0150](0150-reports-are-registered-and-share-one-screen.md).

## Context

A CTR is low only beside something. An average from other sites says nothing of this one. The site's own average is no better: people who
search for its name nearly always click, so it puts every other search below it.

Opportunities compares two sets of dates. A page that has fallen for a year looks steady that way, and one that is out of season looks like
it has a problem.

## Decision

**Low CTR for its position**

- **The usual CTR at a position is the middle half of the site's own searches there, added up.** The quarter with the highest CTR and the
  quarter with the lowest are set aside. Between two positions it is in proportion.
- **It needs 10 searches at a position**, each shown at least as often as the site's limit (100 to begin with). Without them that position has
  no usual CTR, and its searches aren't listed.
- **A search is listed when it gets half the usual clicks or fewer, and at least 10 would be usual.** With fewer expected, getting 5 or fewer is
  often chance. When no search could be judged at all, the report says so instead of saying none is low.
- **It never says the page is at fault.** Search Console doesn't report what else was on the results page. The row and the report both say
  that an AI Overview or ads could be the reason.

**Pages losing clicks**

- **A month is 28 days, back from the newest day**, so each has as many of every weekday. The last one is set beside the page's best of
  all those before.
- **The size of a fall that counts is the one Opportunities uses.** Both call the same code with the site's own limits.
- **It also has to be more than chance:** at least 3 × the square root of both months' clicks added together. The best of many months is partly
  luck, and on a small site most of it is.
- **A page is seasonal when it is no lower than at this time last year**, 13 months of 28 days ago, by the same percentage. Those are
  left out and counted, and a setting lists them. A page with less than half of today's clicks last year had only begun, so that isn't
  taken as a season.
  A page that hasn't been well above today at any time in the last year didn't come and go with a season, so it isn't seasonal either.
- **A gap is never a fall.** A day of the last month that hasn't come in is left out of every month. An earlier month with a day missing is
  passed over, for its best and for last year. With fewer than 21 of the last 28 days in, or no whole month before, a page isn't judged, and
  the card and the report say how many there are. One of a site's properties can be behind the others, so this is decided for each page: a
  day is missing when no property that covers one of its addresses has that day. A day a property was asked about and had nothing on is a
  quiet one, not a gap.
- **Its dates aren't chosen**, as it looks at everything stored. A report says so in the registry.

None of this chooses a brief's terms or changes a score.

## Consequences

With less than 13 months of 28 days before the last, a season can't be told from a fall. The report says so and lists both.

One very good month counts as a page's best, even if it was a single event. The row gives its dates, so it can be judged.

A small site often has no usual CTR at all. The report says there is too little data, not that nothing is wrong.
