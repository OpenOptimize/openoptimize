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
   few separate stretches of weeks those comparisons cover, is the range either side of the effect.
5. **If the range has nought in it, the answer is "no clear effect".** If not, clicks went up or down by somewhere in the range.

## Other choices

- **The length is chosen at the start and nothing is said before the end.** 2, 4, 6 or 8 weeks. Looking every week and stopping when it looks good finds effects that aren't there. So does trying each length, so a page has one test for each day it changed. For a day long past the answer comes at once, and nothing stops someone deleting a test to try again.
- **Similar pages are the nearest in clicks before the change**, up to 20, from a quarter to four times a tested page's. Both the clicks since the tested page began and those in the weeks before the change have to be that near, or a page that had
  died, or only just begun, would stand for how a live one moves. What their clicks did after is never looked at when choosing. They do have to be in the site's list when the answer is worked out, so an answer can move a little when one of them is removed from the site. Each tested page takes a turn.
- **A page's history begins when it was first in results.** The weeks before aren't weeks of no clicks: counted as such, its own launch would look like ordinary drift and hide any effect. Several pages tested together go by the newest, but one with under three weeks of figures for each week of the test is left out and named, or it would stop the others being judged. A similar page counts
  only for the weeks it was there, and a week with fewer than five of them isn't used.
- **Days without figures cost the comparisons they touch**, and those left are counted as separate only when they share no weeks. Counting the weeks alone tripled false answers on a short history.
- **A page that changed in those weeks is left out**: by the page log, by a send from here, or as part of another test, on this site or one that shares the page. If it changed some time between two reads, any of which is in those weeks, it is out. Pages seen to be the same on both sides are taken first. One that
  wasn't read on both sides can still be used, and the screen counts them, as unread doesn't mean unchanged.
- **It says why it can't tell**: too early, days without figures, under 100 clicks, under three weeks of history for each week of the test (and never under six), or fewer than five similar pages.
- **What else happened is named, not corrected for**: Google updates in those weeks, and other changes to the tested pages.
- **A test keeps addresses, not pages** (as notes do), so it follows a page that moves.
- **The result isn't kept.** It is worked out each time from the figures there are, by the same rules.
- **A test started from a send** has its page, day, draft revision and content score. The score before is that of the last send readers saw before that day (a scheduled one counts from when it went live, not when it was sent), and "not known" if that one had none. With no send before it, it is the page's as it was imported before this one. It is never worked out again. Only a page that was live already can be
  tested: a new one has no before. The page has to be in the site's list, or there is nothing to follow.
- **Everyone who sees the site's changes sees that there is a test.** What it found is Search Console figures, so it is for owners and admins. People who only read don't see the send's score or revision, as in 0170.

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

Those are pages of one size, all there from the start. The next are 300 made-up sites of 200 pages of very different sizes, choosing the similar ones too, 52 weeks before and four each side.

| The site | What was done | Says up | Says down | In range |
| --- | --- | --- | --- | --- |
| All pages there throughout | Nothing | 3% | 1% | 96% |
| All pages there throughout | +20% | 48% | 0% | 95% |
| All pages there throughout | +40% | 95% | 0% | 98% |
| Half had died, a fifth were new | Nothing | 2% | 2% | 96% |
| Half had died, a fifth were new | +40% | 90% | 0% | 93% |
| The tested page was 16 weeks old | Nothing | 1% | 2% | 98% |
| The tested page was 16 weeks old | +40% | 76% | 0% | 99% |
| The tested page was 26 weeks old | Nothing | 2% | 3% | 95% |
| The tested page was 26 weeks old | +40% | 91% | 0% | 99% |

## Consequences

- About one test in twenty of a change that did nothing says it did something. Someone who runs many should expect a few.
- A page picked because it just did badly tends to recover by itself. For a small page that can pass for an effect, and the guide says so.
- A big earlier change to a tested page is part of its history, so it widens the range. That errs toward "no clear effect".
- An effect that builds slowly is averaged over the weeks after, so it comes out smaller than it ends up.
- Links from the tested pages to similar ones, or two pages after the same search, can move the similar pages too. Nothing here can see that.
- Only clicks are judged. Position and the content score are shown beside them.
- **A page with a season of its own can fool it**, such as a gift guide tested into December. Similar pages don't share that season and a year of figures shows it once at most. In a second reviewer's made-up sites, a page that always rises by half in one month, tested in that month, came out as "up" most of the time.
- An update from Google that hits pages very unequally does the same to a lesser degree. Those in the weeks compared are named beside the answer.
- Google sends a limited number of rows for a day. On a very large site the smallest pages can be missing from it and count as no clicks. The screen says on how many days.
- Real sites are messier than made-up ones. With noise from day to day and slow trends of their own, that reviewer's pages of 300 clicks a week had +20% found in 31% of tests and +40% in 75%, with the true effect still in the range 93 to 99% of the time. Five such pages tested together had +20% found in 81%. These numbers are how the method does when its assumptions hold.
