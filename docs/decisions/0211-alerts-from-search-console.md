# 0211: What alerts say about Search Console figures

**Status:** accepted (2026-12-31). Builds on [0210](0210-alerts-engine.md), [0072](0072-search-console-and-pages.md) and
[0114](0114-opportunities.md).

## Context

Search figures move every day by chance, by the day of the week and by the season. An alert that says so is worse than none, as people stop reading them. A small site
has the most chance in its figures. But a real fall should be said within days.

## Decision

Eight checks, each with a fixed rule. All use final web search figures, counted as everywhere else. A person can change the limits in **bold** for each site, or
turn a check off.

| Check | Says it when | Level |
|---|---|---|
| Clicks fell | The last 7 days are **25%** and **20** clicks below a usual week, and lower than each of the four before | Needs a look |
| Impressions fell | The same, with **30%** and **500** | Watch |
| Pages losing clicks | A page's last 28 days are **40%** and **30** clicks below its best 28 of the six before, and lower than all six | Needs a look when they lost a twentieth of the site's clicks or more, or else Watch |
| Pages that stopped appearing | Not shown once in 7 days, after **50** impressions or more in each of the four weeks before | Needs a look |
| Pages rising fast | A page's last 14 days are **50%** and **20** clicks above the better of the two 14 days before | Good news |
| Searches that left the top | Average position in the top **10** for 28 days with **100** impressions, and past 11 in the 14 days after | Needs a look when they had 10 clicks or more, or else Watch |
| Searches new in the top | In the top **10** for 14 days with **50** impressions, and past 11 or not shown in the 28 days before | Good news |
| Figures stopped coming in | The Google sign-in ended or the keys were refused: at once. An import that fails for another reason: after **48** hours without a finished one | Needs a look |

What holds for all of them:

- **Only whole weeks are compared,** so each side has the same weekdays.
- **A change has to be more than chance:** three times the square root of the clicks it is measured against. A fall from 9 clicks to 1 isn't, whatever its percentage.
- **A usual week is the middle one of the four before,** so one odd week doesn't decide.
- **A dip that comes every year is left out.** What a site or page fell by in the same weeks last year is taken off what it is expected to have. Weeks are 364 days apart,
  so the weekdays match. Without last year's figures the alert says it can't tell.
- **An open alert is over at half its limits,** or for a search at the limit itself. One right at its limit would otherwise come and go.
- **A fall of the whole site is measured from the weeks before it began,** for as long as it is open. After 8 weeks it is how things are now, and the alert ends. The same
  goes for pages gone and searches lost. Good news about searches lasts 28 days.
- **Missing days are never a fall.** A week with one missing isn't used. For pages, a missing day is left out of every period compared. With too many missing, the check says it
  can't say (0210).
- **Pages and searches that begin together share an alert** (0210), so each check opens one a week at most.
- **A page that stopped appearing isn't also one losing clicks.**
- **A search shown less than twice the limit and then not at all isn't said to be lost:** Google leaves rare searches out, so it may still be there.

## How it was tuned

On made-up sites over three months, with changes by chance, by weekday, and by a quarter from week to week for each page:

- One with 6 clicks a day, whose pages never really change, got no alert.
- One with about 10 clicks a day over 30 pages got one alert about pages losing clicks and one about a page rising.
- Comparing pages with their best alone gave an alert on most days: the best of six months is partly luck. So a page has to be at its lowest too.

The first of these is a test.

## Consequences

- A slow decline of a page shows once it adds up to 40% within six months. One slower than that shows in Opportunities and reports instead.
- Google gives no more than 16 months, so for a page whose best was over 3 months ago last year's dip can't always be worked out. Then no lower than the same weeks last year counts as that dip.
- A position is an average over countries and pages. More impressions from a country where the site ranks lower can look like a fall.
- Real accounts will show whether the starting limits are right. They can change without touching what people set.
