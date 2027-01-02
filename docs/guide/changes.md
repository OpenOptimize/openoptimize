---
title: Changes
description: Note what changed on your site and see it on every chart, beside the pages you published from OpenOptimize.
---

**Changes**, under the site's name in the menu, lists what changed on the site and
when, the newest first. The same changes are marked along the foot of every chart
of the site's Search Console figures, and on the one of its [indexed pages](indexing.md).

| Mark | What it is |
| --- | --- |
| Circle | A note someone wrote |
| Triangle | A page published or updated [from OpenOptimize](publish-to-wordpress.md) |
| Diamond | An update to how Google ranks pages, with its days shaded |
| Square | Pages that were different when they were read |
| Upside-down triangle | The day of a change you are [testing](#test-a-change) |
| Triangle pointing right | Pages that [moved](#when-a-page-moves) to a new address |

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
| No clear change | The change was within what is ordinary for your clicks. It doesn't mean the update did nothing |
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
A holiday or a redesign can look the same, and now and then a site's clicks move
this much with no cause at all. That is more likely with under a year of figures,
and around the holidays. After one very big fall, others like it look ordinary for as
long as it is in your figures.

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

## Test a change

An SEO test says what a change did to the clicks of the pages you changed, and how
sure that is. It compares them with similar pages on the same site that stayed the
same, so a quiet month, or a Google update that hits every page alike, isn't taken for its effect.

1. In **Changes → SEO tests**, press **Start test**.
2. Say what changed, and on which day.
3. Choose how many weeks to compare: 2, 4, 6 or 8 on each side.
4. Find the pages and choose them.

When you update a live page [from OpenOptimize](publish-to-wordpress.md), press **Start
SEO test** after it is sent. The page, the day and the content score before and
after are filled in.

A test says nothing until all its weeks have figures. Then it gives a range:

| It says | What it means |
| --- | --- |
| +8% to +31% clicks | Clicks are that much higher than they would likely have been |
| No clear effect | The range has 0% in it, so there may have been no effect |
| Too early to say | It is waiting for the last day it needs |
| Too little data | There are too few clicks, weeks of figures, or similar pages that stayed the same |
| Can't say | Some of the days have no figures |

- **Similar pages** are up to 20 pages nearest to yours in clicks *before* the
  change. Pages known to have changed in those weeks are left out, and so are ones
  that had stopped getting clicks or had only just begun. The list
  says how many weren't read on both sides, where a change could be missed.
- **The range** comes from how far your pages and the similar ones drifted apart in the
  weeks before, when you had done nothing. Pages that jump about give a wide one.
- You need three weeks of figures before the change for each week you compare,
  and at least six. A full year is better. For a new page, that is counted from the first day it
  was in Google's results. When you test several pages, any too new are left out and named.

About 1 test in 20 of a change that did nothing says it did something. It
is more often wrong for pages with few clicks, and when you test a page *because*
it just had a bad month, as such pages tend to recover on their own. A page with a season of
its own, such as a gift guide in December, can look like it worked when it only came round again. In made-up tests
of ordinary pages with a year of figures, 300 clicks a week and four weeks a side, a change of 40%
was found about three times in four, and one of 20% about one time in three. With only 16 weeks of
figures, or pages that jump about more, it finds fewer. Five pages with the same 20% change,
tested together, showed it four times in five. To find small changes, change several
similar pages together.

Anyone who can edit can start a test. What it found is Search Console data, so owners and
admins see it.

## When a page moves

When a page redirects to another address on your site, the two become one page. Its figures, charts, notes and
tests have the clicks of both, so a move doesn't look like one page dying and another
starting from nothing. This happens by itself when your pages are read.

**Changes → Moved pages** lists every old address and the page it is now. The day is when
the redirect was first seen, which can be after it was made. An address that only differs by a capital, a
slash at the end or `www.` isn't listed.

If a page moved without a redirect, say so:

1. In **Changes → Moved pages**, press **Merge pages**.
2. Type the old address and the new one. For many at once, choose **A list** and
   paste them, with an old and a new address on each line.
3. Give the day it moved, if you know it, to have it marked on charts.

The new address has to be one of the site's pages. The old one can be any address, such as
one on a domain you used before. It adds figures only if the site covers that domain and
has its Search Console property. A status such as 301 between or after the two is fine.

To undo one, press **Separate**. Each address is its own page again, with its own figures.
They stay apart even if one still redirects to the other. **Join again** puts them back. A page that was joined isn't read again, so if you
bring an old address back to life, separate it.

- In **Search Console**, the list of pages is by address, as Google counts them. Both
  addresses are there, and both open the same page.
- The old page's target keyword, content score and brief stay with it. The new
  page's are used. They are back if you separate the two.
- A page is the same on every site in the workspace, so joining two joins them on each.

Owners and admins can join and separate pages.

## Read it from elsewhere

The [API](api.md#read-what-changed) and an [AI agent](api.md#use-it-from-an-ai-agent-mcp) can read everything on this
screen. Notes, tests and joined pages are only made in the app.

## Choose what shows

Press **Marks** under a chart to turn a kind on or off. It applies to every chart,
and only in your browser.

## Which day is it?

Google counts days in California time, so a change is marked on the day it was
there. In Sydney, a page sent on Tuesday morning is marked on Monday, which is
where Google counts the clicks from that hour.
