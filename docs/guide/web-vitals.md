---
title: See how fast people find your pages
description: Core Web Vitals for your site and each page, from people using Chrome, and how many of your clicks go to pages that pass.
---

**Core Web Vitals**, under your site's name in the menu, shows how fast your site was for real people, on phones and on computers. The figures are
Google's, from people using Chrome, and free. It's for owners and admins, once the site's [pages are found](read-your-site.md).

## Before you start

Whoever runs your install has to add a Google key. It's free, and the steps are in
[Install](install.md#core-web-vitals).

Then press **Start checking**. Google is asked about your site first, then about your pages, those with most clicks first. 1,000 pages take about half an
hour. After that it happens once a week, as Google adds a week at a time. **Stop checking** keeps what is known.

## Read the figures

- **LCP** is how long until the main part of the page shows. Good is 2.5 seconds or less.
- **INP** is how long the page takes to answer a tap, click or key. Good is 200 ms or less.
- **CLS** is how much things jump about while the page is open. Good is 0.1 or less.

Each is what three in four visits were at least as good as, over 28 days. The bar under a figure shows how many visits were good, middling and poor. Select a
figure to see it over time. The dashed line is where good ends.

A page **passes** when all three are good. If Google has no INP, the other two decide.

## When there is no data

Google gives figures only for pages enough people visit in Chrome, and doesn't say how many that is. On most sites that is a small part of the pages.

- **No data:** Google has nothing for the page. It may be fast or slow.
- **Not enough data:** Google has some figures, but not both LCP and CLS.
- **Not checked yet:** Google hasn't answered for it yet.

We never fill in the site's figures for a page.

## Clicks to pages that pass

This is the part of your Google clicks, in the last 28 days with figures, that went to pages that pass. Clicks to pages without data are in the total and shown on
their own line. The clicks are from every kind of device, whichever you have picked. Without [Search Console](search-console.md) it is the part of your pages instead. Select a
line to see its pages.

## The whole site

These figures are for everything on your site's host, such as `www.example.com`. If your site here is one folder of it, they include the rest of the host.

## Alerts

While checking is on, an alert tells you when the whole site no longer passes on phones or computers, or when pages with 10 clicks or more no longer do. It has to be at least 10% worse than
the last week that passed. It is over when it passes again, or after eight weeks. You can change the 10% and the 10 clicks for each site. Without Search Console figures, every page counts.

## Find what makes a page slow

Open the page and press **See what slows it down**. It opens Google's PageSpeed Insights, which tests the page and says what to fix. After a fix, the
figures here take about five weeks to show all of it.

The figures are from the [Chrome UX Report](https://developer.chrome.com/docs/crux), under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
