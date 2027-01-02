---
title: See which pages Google has indexed
description: How many of your pages are in Google's index, why the rest aren't, and what changed for each page.
---

A page has to be in Google's index before anyone can find it there. **Indexing**, under your site's name in the menu, asks Google
about each of your pages and keeps every change. It's for owners and admins, once Search Console is
[connected](search-console.md) and the site's [pages are found](read-your-site.md).

## Start checking

Press **Start checking**. The screen says how long going through your pages takes. Google allows 2,000 checks a day for each Search
Console property, shared by every site and tool that uses it. Pages with clicks and new pages go first. **Stop checking** keeps what is known.

## Read the screen

- **Indexed pages** counts pages in Google's index when it was last asked. A page it hasn't been asked about isn't counted either way. A gap
  in the chart is a day with no checks. The marks along its foot show [what changed on your site](changes.md).
- **Status by reason** lists Google's reasons in its own words. Select one to see its pages, or the **i** beside it for what it means.
- **Google's address** is there when Google shows another page instead of this one.
- **Last crawled** is when Google last read the page. **Rich results** are the extras it found, such as FAQs.

Select a page to see all of Google's answer and how it changed. Changes are dated the day they were seen, which can be later than the day they
happened.

## What needs attention

**Needs attention** counts pages worth a look. Select a line to see them.

- **Dropped out of the index:** Google had the page and no longer does.
- **New pages not indexed:** found between 14 and 90 days ago. Pages found on the day you added the site aren't counted. If you add a sitemap later, its pages are.
- **In the sitemap, not indexed:** your sitemap lists it, but Google doesn't have it.
- **Google picked another address:** Google shows a different address from the one the page names as its main one.
- **Clicks, but not in the sitemap:** people reach it from search, but your sitemap leaves it out.
- **Not crawled for 90 days:** when we last asked, Google hadn't read it for that long, so it hadn't seen any changes.

A dash means it can't be counted yet. A **+** means there may be more. To read the sitemap again, open **Pages**, then **More**, then **Check for new pages**. A line with no pages isn't shown.

## Sitemaps

Press **Sitemaps** at the top to see every sitemap Search Console knows of, with those in an index under it.

- **Errors** are Google's own. Select them to see what they are in Search Console.
- **Pages listed** is how many addresses the file held when we last read it. Google's own count is under it when it differs.
- **Indexed**, **Not indexed** and **Not checked** are the site's pages in that sitemap, by what Google last said of each. Select a number to see
  the pages. Google no longer gives these itself, so we work them out.
- **Not in Pages** counts addresses in the file that aren't in this site's list of pages.

They are read once a day while checking is on, or when you press **Read again**. A file is fetched at most once a day, so a change to it can take a day to show. A dash means the file couldn't be read yet, and the line says why. Only
XML sitemaps are read. To add or remove a sitemap, use Search Console.

## Alerts

While checking is on, an alert tells you when:

- pages **dropped out of Google**. It is over when they are back, or after eight weeks.
- **new pages** aren't indexed after 14 days. It is over when they are, or 90 days after they were found.
- **too few pages** are indexed: under half of those Google answered for. If your site has many addresses that lead to others, lower this limit. It needs 20 pages with an answer, and an answer for 80% of your pages.

Pages from the same week share one alert. You can change each limit, or turn a check off, for each site. Turning checking off ends its alerts.

## Check a page now

Select one or more pages and press **Check now**. It goes ahead of other checks, and shows how many are left today. Google
answers from its index, so a page you just fixed looks the same until Google reads it again.

## Ask Google to index a page

Open the page and press **Request indexing**. It is there when nothing on the page itself stops Google. It opens the page in Search Console, where you press **Request Indexing**. Google doesn't let other
apps ask for ordinary pages.
