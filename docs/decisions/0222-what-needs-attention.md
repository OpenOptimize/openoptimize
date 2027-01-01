# 0222: What needs attention, by a rule people can read

**Status:** accepted (2026-12-31). Follows [0220](0220-all-sites-side-by-side.md) and [0082](0082-work-that-comes-round-again.md).

## Context

With many sites, the question is which to open first. Sorting by the biggest fall answers it badly: a ski shop leads the list every spring, and a stopped
import is not in it at all.

## Decision

- **Two things need attention:** figures that stopped coming in, and clicks lost. Stopped figures come first, as nothing can be said of those sites until
  they are back. Sites held up by the same thing are one line.
- **A fall is at least 30 clicks and at least 20%,** over 28 days against the 28 before. Thirty clicks keeps tiny sites out, as they go up
  and down by that share by chance. Twenty percent keeps out what a big site loses in any month.
- **What the season took is taken off.** If the site had at least 100 clicks in the earlier of the same two months last year (364 days back, so the weekdays
  match) and fell, the same share is expected to go this year. Only a loss beyond that counts, by the same limits, and it is what falls are sorted by. A rise last
  year promises nothing, so none is expected. Without last year's figures nothing is taken off, and the screen says so.
- **Each site is judged up to its own last day,** as Google is a day or two later with some. One whose last day is more than ten days ago has no recent days to judge.
  Nor does one with more days that Google cut short than in the 28 before. While a day's pages are still to come, no page is named.
- **The dates are always the last 28 days,** not those chosen for the list, so what is first doesn't change while looking around.
- **Why, in one line.** Clicks are impressions times CTR. The impressions lost, at the CTR the site had, would have brought some of the lost clicks. If that is two
  thirds or more, it was **shown less**. If it is a third or less, it was **clicked less when shown**. Otherwise it was both. A position is given when it got worse
  by one or more.
- **The page that lost most clicks is named for the first five,** as each means going through all of a site's pages.
- **Open alerts are not in it yet.** They come from alert rules, which are a separate piece of work. They belong in the same list.
- No score, no model and nothing random. The limits are in `portfolio/attention.py`.

## Consequences

- A site in its first year can be listed for a seasonal fall.
- A slow slide of less than 20% a month is never listed. **Biggest fall** over longer dates shows it.
