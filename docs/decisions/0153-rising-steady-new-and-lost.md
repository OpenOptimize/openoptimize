# 0153: Rising and steady are judged over months, and new and lost by what was never shown

**Status:** accepted (2026-12-31). Builds on [0150](0150-reports-are-registered-and-share-one-screen.md) and
[0151](0151-low-ctr-and-pages-losing-clicks.md).

## Context

One month beside the one before says little. A page can look like it is rising because the month before was a bad one, and on a small site most
changes from month to month are chance.

## Decision

A month is 28 days, as in 0151, and gaps are handled the same way by the same code.

**Rising pages**

- **The last month is set beside the average of the three before.** It is listed when it is up by 20% or more, by the clicks that matter for a
  site of its size (the rule Opportunities uses), and by more than chance. An earlier month with a day missing is passed over, unless it had
  more than the others even so, and the row says which months it went by.
- **A page that rose at this time last year too is listed, and says so.** A rise is worth knowing about even when it is the season.

**Steady pages**

- **A page is steady when none of its last six months is more than 20% from its average.** For a page with few clicks that is less than what
  counts vary by with nothing changed, so 2 × the square root of its average is used when that is more.
- **A page the rules for rising pages or for pages losing clicks would list, over the same six months, isn't steady.** One can slide by a third
  with no month a fifth from the average.
- **It needs three whole months and an average of 10 clicks.** With fewer, every page would be steady.

**New and lost, for searches and for pages**

- **New is shown 10 times or more on these dates and never on the ones before**, which are as many. Lost is the other way round. Something shown
  about 10 times and then not at all is more than chance.
- **Each row says when it was last seen**, from everything stored. A search can be new on these dates and not new to the site.
- **Nothing is called lost because figures are missing.** With more than a quarter of the days not in for a page, it isn't judged. A search
  can be for any page, so the report says it can't tell when any part of the site lacks that many.
- **Nor is what a smaller gap could hide.** What is first shown soon after missing days may have begun in them, and what was last shown soon
  before them may have gone on. Soon is within the longest it went between two days it was shown on: one shown every third day, or only on workdays,
  isn't new until it has gone longer than that without being shown. Those aren't judged, and the report says how many there are. A row whose other dates have days missing says that too.
- **A page is last seen under any address it has had**, as its other figures are.

None of this chooses a brief's terms or changes a score.

## Consequences

Google leaves out rare searches, so one that became rarer can look lost. The report says so.

New and lost need as many days before the dates chosen. With all the days held chosen there is nothing before them, and the reports say so.
