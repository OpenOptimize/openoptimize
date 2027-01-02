---
title: See how a site is doing
description: A site's Overview, and all your sites side by side.
---

Each site has its own place in the menu, under its name. Select the name to change to another site, see **All sites** or add
one. A site opens on **Overview**.

## Overview

![A site's Overview: clicks, impressions, CTR and position, then pages to work on, top queries, and pages gaining and losing clicks.](./images/site-overview.webp)

- **Performance**: clicks, impressions, CTR and position on one chart. Select a figure to turn its line on or off. Each line has its own
  scale, and the dashed line is the dates you compare with. Change either at the top.
- **Top opportunities**: the first five from [Opportunities](opportunities.md), with **Optimize** or **Continue** beside each.
  These always cover the last 28 days.
- **Top queries**: the searches that brought the most clicks.
- **Gaining clicks** and **Losing clicks**: the pages that changed most since the dates before. They need
  dates of the same length to compare.

**Customize** chooses which boxes show and in what order. It is for you only, and the same on every site. **Separate charts** is there too, turned
off to begin with. **Reset** goes back to the usual boxes.

Select any row or **See all** to open the screen it came from, on the same dates. The button beside a chart makes
[a picture of it](share-figures.md#copy-a-chart-as-a-picture) to share.

These figures are for owners and admins, once Search Console is [connected](search-console.md). Without it, and for everyone
else except guests, Overview shows how many pages were found and how many are scored. While figures are importing, it shows the
days already in and how many are left.

## All sites

With more than one site, **All sites** puts them side by side: clicks, impressions, CTR and position, how each has changed, and a
small chart of clicks. Show them as a table or as cards, and sort by **Clicks**, **Biggest fall** or **Name**. The biggest fall is the
most clicks lost, not the largest percent. It needs dates of the same length to compare.

Every site is shown for the same dates, which end on the newest day that at least half of your sites have. Select a site to
open its Overview on those dates. One without all of them opens on its own newest days instead.

A change is only shown when every day of both dates is there. Otherwise the site says why:

- **No figures after** or **Figures start**: the site has figures for only some of these dates.
- **Some days are missing**: days between never came in.
- **Needs attention**: its Search Console figures have stopped. Select it to see why.
- A **+** after a number: there could be more, as some days are missing or were cut short by Google.

New figures can take a few minutes to show here. A site whose figures are still being worked out says **Adding up…**.

Under **⋯** beside a site, **Pin to top** keeps it first and **Hide** leaves it out. Both are only for you. Hidden sites are under the
list, and a search finds them too.

### Needs attention

The sites to look at first are above the list. It always covers each site's own last 28 days, whatever dates you choose:

1. Sites with no new data, with what to do about it.
2. Sites that lost at least 30 clicks and 20% against the 28 days before, most clicks first.

If a site also fell at this time last year, only what it lost beyond that counts. One that fell by little more than that is left out, and **?** names it.
Without last year's figures, a fall could be the season.

Each fall says why in a line: the site was **shown less**, or **clicked less when shown**, or both. For the first five it names the page that lost most clicks.
Select the site or the page to see it on those dates, up to its last day with figures. Sites you hide are left out.

### Groups

Put sites together by client, brand or anything else: open the menu that says **All sites**, then **New group**. A site can be in
several. A group shows only its own sites, with their total and one chart above them.

A group is yours alone until you tick **Share with everyone in this workspace**. Then everyone but guests sees it, and you, owners and
admins can change it. Viewers can make groups for themselves. Deleting a group keeps its sites.

No page is counted twice in a total. Under the chart it says how many of the sites are added up, and **Which are left out?** says why:

- **Already counted in** another: the site is part of it, such as a folder of a whole site.
- **Shares pages with** another: they cover some of the same pages, so only the wider one is counted.
- **No figures** for these dates, or for only some of them. Compared with nothing, a site with only some of the days is still counted.

CTR is all the clicks over all the impressions. In the position, a site counts by its impressions.

### Across several sites

**Compare searches and pages across all sites** is above the list, and in a group it covers that group. For owners and admins.

- **Searches** and **Pages** list those whose clicks **fell** or **rose** most, added up over all the sites. Select one to see it site by site, and a site to see its own figures.
- **Competing sites** lists searches where your sites are in each other's way: shown at least 100 times in one country, with 20% or more of that for each of two or more sites.
  Searches where all of them average position 3 or better are left out, as there is nothing to fix.

Under the switches it says how many sites are added up, and which are left out and why. Anonymized queries aren’t included. Clicks are added up from
pages, so they can differ a little from a site's own total.

### When a site moves

If a site moved to a new address, open the menu at the end of its row on All sites and choose **Record a site move**. Say which site took over and the day
it moved. Both have to be sites here, with their own Search Console figures. For owners and admins.

You then see both sites and their total on one chart, and their clicks since the move beside the same weekdays just before it. Both end on the last day known for both sites. Below is each old page that
Google was showing before the move, and its new one:

- **Across:** Google shows the new page.
- **Not shown by Google yet:** there is a new page, and Google hasn't shown it on these days.
- **Sent to the new home page:** an inner page that now leads only to the front page. Google often treats that as a page that is gone.
- **Leads to another site:** its redirect goes to neither of the two.
- **Its new page doesn’t open:** the redirect leads to a page that was missing when it was last read.
- **No new page found:** no redirect, and nothing at the same address on the new site.

New pages are found by the redirect from the old page, or by having the same address on the new site. Redirects are seen when
[the old site's pages are read](read-your-site.md), so read them again after the move. A search for
the old site's pages after the move can drop them from its list, and then they aren't read.

Notes and pages you published are [marked on the charts](changes.md).

Next: [Find what to work on next](opportunities.md).
