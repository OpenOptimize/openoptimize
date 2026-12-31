# 0173: What a change did to clicks

**Status:** accepted (2026-12-31, issue #437). Follows [0170](0170-marks-on-charts.md), [0171](0171-googles-search-updates.md) and [0172](0172-how-a-page-changed.md).

## Context

People change pages and want to know if it helped. Clicks also move with the season, with Google's updates and by chance, so before and after alone says little. An answer that sounds sure when it isn't is worse than none.

## The method, in plain words

All of it is in `backend/changes/effect.py`, with nothing random in it.

1. **Compare the same number of weeks before and after.** Whole weeks, so both sides have the same weekdays. The day of the change is in neither.
2. **Do the same for similar pages that didn't change**, and take the middle one's movement. That is what would likely have happened anyway. The middle one, not their total: one page that doubles for its own reasons would move a total, and
   with five pages that made most answers wrong.
3. **The effect is how much more or less the tested pages moved than that.** Tested pages are counted together.
4. **Look at how far the two drifted apart when nothing had been done.** The same comparison is made at every week before the change, as far back as there are figures, none of it touching the change. The usual size of those differences, widened by Student's t for how
   few separate stretches of weeks they come from, is the range either side of the effect.
5. **If the range has nought in it, the answer is "no clear effect".** If not, clicks went up or down by somewhere in the range.

## Other choices

- **The length is chosen at the start and nothing is said before the end.** 2, 4, 6 or 8 weeks. Looking every week and stopping when it looks good finds effects that aren't there.
- **Similar pages are the nearest in clicks before the change**, up to 20, from a quarter to four times a tested page's. What they did after is never looked at when choosing. Each tested page takes a turn.
- **A page that changed in those weeks is left out**: by the page log, by a send from here, or as part of another test. If it changed some time between two reads, any of which is in those weeks, it is out. Pages seen to be the same on both sides are taken first. One that
  wasn't read on both sides can still be used, and the screen counts them, as unread doesn't mean unchanged.
- **It says why it can't tell**: too early, days without figures, under 100 clicks, under three weeks of history for each week of the test (and never under six), or fewer than five similar pages.
- **What else happened is named, not corrected for**: Google updates in those weeks, and other changes to the tested pages.
- **A test keeps addresses, not pages** (as notes do), so it follows a page that moves.
- **The result isn't kept.** It is worked out each time from the figures there are, by the same rules.
- **A test started from a send** has its page, day, draft revision and content score. The score before is that of the send before it, or of the page as it was imported. It is never worked out again, and "not known" when neither is there. Only a page that was live already can be
  tested: a new one has no before.
- **Everyone who sees the site's changes sees that there is a test.** What it found is Search Console figures, so it is for owners and admins.

## How often it is right

On 300 made-up sites a row: 20 similar pages sharing a season, each wandering a little by itself. "Pages that wander" move three times as much. The last column is how often the true effect was in the range.

| What was done | Weeks before / each side | Clicks a week | Says up | Says down | In range |
| --- | --- | --- | --- | --- | --- |
| Nothing | 52 / 4 | 300 | 3% | 2% | 95% |
| Nothing | 26 / 4 | 300 | 1% | 2% | 97% |
| Nothing | 16 / 4 | 300 | 1% | 1% | 98% |
| Nothing | 52 / 2 | 300 | 1% | 2% | 97% |
| Nothing | 52 / 8 | 300 | 3% | 3% | 94% |
| Nothing, pages that wander | 52 / 4 | 300 | 3% | 2% | 95% |
| Nothing, and every page fell 30% | 52 / 4 | 300 | 3% | 2% | 95% |
| Nothing, five similar pages and one doubled | 52 / 4 | 300 | 1% | 2% | 97% |
| Nothing | 52 / 4 | 20 | 1% | 2% | 97% |
| Nothing, tested because it was the worst of 20 lately | 52 / 4 | 300 | 3% | 1% | 96% |
| Nothing, tested because it was the worst of 20 lately | 52 / 4 | 20 | **12%** | 0% | 85% |
| +10% | 52 / 4 | 300 | 26% | 0% | 95% |
| +20% | 52 / 4 | 300 | 72% | 0% | 97% |
| +20%, half a year before | 26 / 4 | 300 | 61% | 0% | 95% |
| +20%, pages that wander | 52 / 4 | 300 | 29% | 0% | 94% |
| +40% | 52 / 4 | 300 | 100% | 0% | 95% |
| +40% | 52 / 4 | 20 | 39% | 0% | 97% |
| −10% | 52 / 4 | 300 | 0% | 32% | 96% |
| −20% | 52 / 4 | 300 | 0% | 82% | 91% |
| −40% | 52 / 4 | 300 | 0% | 100% | 94% |

## Consequences

- About one test in twenty of a change that did nothing says it did something. Someone who runs many should expect a few.
- A page picked because it just did badly tends to recover by itself. For a small page that can pass for an effect, and the guide says so.
- A big earlier change to a tested page is part of its history, so it widens the range. That errs toward "no clear effect".
- An effect that builds slowly is averaged over the weeks after, so it comes out smaller than it ends up.
- Links from the tested pages to similar ones, or two pages after the same search, can move the similar pages too. Nothing here can see that.
- Only clicks are judged. Position and the content score are shown beside them.
- Real sites are messier than made-up ones. These numbers are how the method does when its assumptions hold.
