# 0171: What Google's search updates did to a site

**Status:** accepted (2026-12-31, issue #437). Follows [0170](0170-marks-on-charts.md), [0034](0034-import-published-pages.md) and [0113](0113-the-search-console-screen.md).

## Context

When clicks fall, the first question is whether Google changed something. Google says when each ranking update began and ended on its
[Search Status Dashboard](https://status.search.google.com/summary), with a [public feed](https://status.search.google.com/incidents.json) and its
[schema](https://status.search.google.com/incidents.schema.json). Laying those dates over a chart is easy. Saying what an update did is not: clicks move every week by themselves, and a
tool that calls each move an effect is wrong more often than it is right.

## Decision

### Reading the list

- **The worker reads the feed every six hours**, through the checks every outside address goes through (0034), and an hour after a failure. Nothing about any site is sent.
  `OPENOPTIMIZE_SEARCH_UPDATES=0` turns it off. An install with no site doesn't read it.
- **Updates belong to no workspace.** They are the same public facts for everyone, so there is one copy, with nothing of anyone's in it. They aren't in exports.
- **None is ever deleted.** The feed goes back about a year and Search Console figures 16 months. Those that finished before this was written are in the code, from the dashboard's own pages.
- **An update is an incident on Google's "Ranking" product with the status "information".** Ranking faults and problems with crawling or serving are neither.
- **The start is the day Google says it released it, not the feed's `begin`.** Google has announced updates before releasing them, and `begin` was then the day of the announcement, once eight
  days early. One only announced is listed as not started and is never marked.
- **Days are Google's**, in California, as the figures are.

### What it did

Everything is in `changes/compare.py`, and uses only sums and sorting.

1. **Take the four whole weeks before the first day and after the last**, so both sides have the same weekdays. The days of the rollout are in neither. It waits for all four: an answer from fewer
   came and went as each week arrived.
2. **Work out the change in clicks.** A day with no figures makes it unknown. It is never counted as 0.
3. **Make the same comparison at every other time there are figures for**, a week apart, leaving out any that would have this update between or inside its two sides. That is what this site's clicks
   ordinarily do between such weeks.
4. **Widen each side of that range by half**, measured from the middle comparison. Each side is on its own, so a big rise once doesn't make a big fall ordinary. It is a change only if it falls outside.

It says so when it can't tell: **too early** before all four weeks after the end are final, **too little data** with fewer than 100 clicks in all or fewer than 30 ordinary comparisons, and
**no clear change** inside the range. For 30 comparisons a two-week update needs 10 to 12 months of figures, the most when it is in the middle of them. With fewer, the clicks are shown with no verdict.

This needs no assumption about how clicks are spread, and the reader can check it. It was tried on made-up sites of about 170 clicks a day, 200 for each line, with an update of two weeks whose true
effect was known and which ended four weeks before the last day. "Drifting" sites wander by about 2% a day for no reason, which is hard on any method.

| Site and days of figures | Nothing happened, called a change | 10% fewer, found | 20% fewer, found | 30% fewer, found |
| --- | --- | --- | --- | --- |
| Steady, 317 | 2% | 73% | 100% | 100% |
| Steady, 487 | 0% | 62% | 100% | 100% |
| Drifting, 317 | 6% | 15% | 44% | 76% |
| Drifting, 387 | 9% | 16% | 32% | 60% |
| Drifting, 487 | 2% | 5% | 24% | 54% |

Without the extra half, and with 20 comparisons, nothing at all was called a change up to 31% of the time.

### Showing it

- **Only the whole site gets a verdict.** Below it are the pages and searches that gained or lost the most clicks between the same dates, from the same table as the Search Console screen. Among hundreds
  of pages some always move a lot, so none is called an effect.
- **An update to Discover is judged by Discover clicks**, and the rest by web search.
- **Other updates in the same weeks are named**, as their effects can't be told apart.
- **What an update did is for owners and admins**, as Search Console figures are. When it happened is for everyone who sees the site's changes.

## Consequences

- With about ten updates a year, expect a false "up" or "down" once in several years on a steady site, and up to once a year on one that drifts.
- It can't tell an update from something else that began in the same weeks: a holiday, a redesign. The marks on the chart are there for that, and the report says so.
- A season that turns quickly looks like a change until there has been one before to compare with. With a yearly swing of 30%, nothing at all was called a change 11% of the time with ten months of figures, and
  never with sixteen. A holiday dip of 40% after the update was called a change every time with ten months, and never with sixteen.
- One big fall, from an earlier update or a holiday, makes falls of that size ordinary while it is in the figures. A made-up site that had really lost 30% before was told "no clear change" of another real loss of
  30%. So those words come with the ordinary range, and never say nothing happened.
- The range is worked out from all the figures there are, so what an update did can be told differently later, when something bigger has happened since.
- "Up" and "down" are measured from what is ordinary, not from nought. When a growing site grows less than usual it says "worse than usual" and gives the rise.
- A small effect on a small site is not found, and "no clear change" doesn't mean there was none.
- What Google writes is read by its words ("released", "Preannounced"). If it words one another way, `begin` is used, or the day of the notice for one that was announced first. A date in the words that can't be
  right isn't used. One announced and not begun after 90 days is no longer listed. The feed's real wording was checked on 31 December 2026.
