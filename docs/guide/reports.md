---
title: Read your search reports
description: Ready-made reports on your Search Console figures, how to change and save them, and how to follow searches.
---

**Reports**, under your site's name in the menu, has a card for each report with its main figure and one sentence on what it found.
Select a card to see the pages or searches behind it. Reports are for owners and admins, once Search Console is
[connected](search-console.md). They use figures already stored, so they cost nothing.

## The reports

| Report | What it shows |
| --- | --- |
| **Close to the top** | Searches at positions 4 to 20, and the clicks each could add at a higher position |
| **Low CTR for its position** | Searches with a lower CTR than your usual for that position |
| **Pages losing clicks** | Pages well down on their own best 28 days, without those that dip at this time each year |
| **Pages competing for one search** | Searches where Google keeps changing which of your pages it puts first, and the clicks at stake |
| **Rising pages** and **Steady pages** | Pages getting more clicks than in previous months, and pages that have stayed level |
| **New and lost searches** and **pages** | What your site has started or stopped appearing for |
| **Searches by position** | How many searches you rank for at positions 1 to 3, 4 to 10, 11 to 20 and lower, over time |
| **Days and weekdays** | Every day on a calendar, and the days of the week each page does best on |
| **Pages by month** | Each page in every month, shaded against its own best |
| **Rank tracking** | Your average position each day for the searches you follow |

Low CTR and lost clicks can have a cause that Search Console doesn't show, such as an ad or an answer above your result. Look at
the search itself before you change a page.

## Work through a report

- Select a row to see why it is there, with its data over time.
- **Optimize** builds a brief for the page, and **Continue** opens the one it has, as in [Pages](site-pages.md#start-work-on-a-page).
- **How it's calculated** says which rules and days were used, and what is left out.

**Pages losing clicks** only lists a fall larger than normal variation: at least 3 × the square root of both periods' clicks added together.
- A dash means the figure isn't known. It never means 0.

## Change and save a report

**Settings** changes a report's limits, such as the fewest impressions. They start at your site's own, from **Settings**, **Sites**.
Some reports let you choose the dates as well. The others use set dates, such as the last 28 days or the last 12 months, and say which.

**Filters** choose which rows the table lists, by words in a search or an address, clicks, impressions, CTR or position, where the report has them. The main
figure and the chart stay as they are, for every row. A link to the report keeps its filters. A saved report doesn't.

**Save** keeps the settings and dates under a name. Saved reports are listed on the Reports screen for all owners and admins.

## Follow searches

**Rank tracking** shows where your site comes for the searches you care about, for every day stored.

- Your pages' [target keywords](site-pages.md#set-the-target-keyword) are followed for you, when a person chose them or they have a brief. To follow
  suggested ones too, change **Suggested target keywords** in **Settings**.
- **Follow searches** adds others, for the whole site or for one page.
- You can also select a search in any other report, then **Follow**.
- **Stop following**, beside a search you've opened, takes it off the list. A page keeps its target keyword.

A position here is the average where your site appeared, from Search Console. **It isn't a live check of Google.** It covers
every place and device people searched from, the newest two or three days aren't in yet, and a search you never appear for has no position.
Google also leaves out rare searches, so "not seen" can mean only a few times.

## Small sites

With few clicks, much of what changes is chance. The reports leave that out, and say when there is too little to tell. A
report with nothing in it is often good news, or needs a few more weeks of figures.

Scripts and AI agents can read the same reports. See [the API](api.md#read-the-search-reports).

Next: [See a site's pages](site-pages.md).
