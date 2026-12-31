---
title: Changes
description: Note what changed on your site and see it on every chart, beside the pages you published from OpenOptimize.
---

**Changes**, under the site's name in the menu, lists what changed on the site and
when, the newest first. The same changes are marked along the foot of every chart
of the site's Search Console figures.

| Mark | What it is |
| --- | --- |
| Circle | A note someone wrote |
| Triangle | A page published or updated [from OpenOptimize](publish-to-wordpress.md) |
| Diamond | An update to how Google ranks pages, with its days shaded |
| Square | Pages that were different when they were read |

A change that took several days has a line from its first day to its last. Point
at a day on a chart to read what happened. With the keyboard, focus the chart and
use the arrow keys.

A mark shows what happened at the same time. It doesn't prove that one caused
the other.

## Add a note

1. Press **Add note** under a chart or in **Changes**. You can also click a day on
   a chart, or press Enter on it.
2. Write what changed.
3. Choose the first and last day. For one day, both are the same.
4. Leave it on **Whole site**, or choose **Some pages** and find them by title or
   URL.

A note about some pages shows on the site's charts and on those pages' own. A note
about the whole site shows on every page's. If a page moves to a new address, its
notes go with it.

To change or delete a note, press it in **Changes**. Anyone who can edit briefs can
add, change and delete notes. Viewers can read them, and guests can't see them.

## Pages you send

A page appears here by itself when you publish or update it on WordPress from
OpenOptimize, with its content score at the time. Sends from before this existed
are there too. A post saved as a draft isn't, because nobody can see it yet. A
scheduled post appears once its time has come.

## Google's search updates

Google says when it begins and finishes each update to how it ranks pages.
OpenOptimize reads that list every six hours. Choose **Google updates** in
**Changes** to see what each one did to your site. This is for owners and admins.

| It says | What it means |
| --- | --- |
| Clicks up, Clicks down | The change was bigger than any your clicks ordinarily make |
| Better than usual, Worse than usual | The same, for a site that is growing or shrinking fast. Clicks can still be up when it is worse than usual |
| No clear change | Your clicks have moved about this much before. It doesn't mean the update did nothing |
| Too early to say | There aren't four full weeks of final figures after it ended |
| Can't say | Some of the days either side have no figures |
| Too little data | There are too few clicks, or too few months of figures, to know what is ordinary |

Press an update to see how it was worked out:

- The four whole weeks before it began are compared with the four after it
  ended, so both sides have the same weekdays.
- **Ordinary** is what your clicks do between such weeks at other times. A change
  outside that range is called one.
- **Pages** and **Searches** list what lost or gained the most clicks. Press one to
  open it in Search Console on the same dates.

You need 10 to 12 months of figures before it can say what is ordinary, so
[import as many as Google has](search-console.md).

An update and a change in the same weeks may have nothing to do with each other.
A holiday or a redesign can look the same, and about one time in fifteen a steady
site's clicks move this much with no cause at all. With under a year of figures, or
over the holidays, it is wrong more often. After one very big rise or fall, smaller
ones look ordinary until it is 16 months old.

To stop reading Google's list, set `OPENOPTIMIZE_SEARCH_UPDATES=0` in `.env` and
restart. Updates already known stay.

## Changes to your pages

Each time OpenOptimize [reads your pages](read-your-site.md) it compares them with
the last time. **Changes → Page changes** lists what is different:

- the title, description, headings, text and links in the text
- the canonical and robots rules, and whether robots.txt allows the page
- the status, such as 404, and where a page redirects

Press a change to see what was there and what is there now. A change happened some
time between two reads, so it shows both days. A page's own changes are in its
panel too, and on its chart.

Once you have read a site's pages, they are read again every week. This is free:
it never pays for a page, and leaves out those only a paid read can get. It keeps
to your site's reading speed and to robots.txt. The top of the list says how many
pages it reads and when, and owners and admins can turn it off there.

The first read is only something to compare with. A menu that changes isn't
counted, as it is on every page. Text that a page's scripts add in the browser isn't
seen.

On charts, page changes are off until you turn them on.

## Choose what shows

Press **Marks** under a chart to turn a kind on or off. It applies to every chart,
and only in your browser.

## Which day is it?

Google counts days in California time, so a change is marked on the day it was
there. In Sydney, a page sent on Tuesday morning is marked on Monday, which is
where Google counts the clicks from that hour.
