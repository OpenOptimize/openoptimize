# 0172: How a page changed

**Status:** accepted (2026-12-31, issue #437). Follows [0059](0059-reading-a-sites-pages.md), [0082](0082-work-that-comes-round-again.md), [0131](0131-showing-what-changed.md) and [0170](0170-marks-on-charts.md).

## Context

Clicks move because a page changed, and often nobody remembers that it did. The app reads a site's pages for its index and kept only the last read.

## Decision

### What is kept

- **A version of a page is kept only when something is different**: its title, description, headings, main text, links, canonical, robots rules, status, address or redirect, or what robots.txt says of it. Reading the same page
  again only moves on when it was last seen.
- **It is written with the page**, in one transaction, by a hook in the reading job (`indexing.RECORDERS`). The site index knows nothing of what is kept.
- **The first read is something to compare with, not a change.**
- **What isn't known is never a difference.** A page that answers 404 says nothing about its title. When it comes back it is compared with what it last said.
- **A failed read is no answer.** A server error or a refusal leaves the record as it was.
- **Two reads are compared only when they were made the same way.** A page got through the paid reader can come out differently from the same page read plainly, and so can one read by newer rules (`pagerecord.VERSION`). The
  first read after either is a new thing to compare with.
- **Only links in the main text count**, as the site index tells them ([0205](0205-links-between-a-sites-pages.md)). A new menu item would otherwise be a change to every page.
- **When it changed is between two reads**, and the list says both days. The first is the last read that saw what is compared: for a page that was gone or blocked meanwhile, the read before that. A chart marks the day it was found. Both are
  days as Google counts them, like every mark and figure (0170).

### Reading again

- **Once a person has had a site's pages read, they are read again every week.** Anyone who manages sites can turn it off, and it stays off. A site read before this version starts when someone reads it again or turns it on.
- **The addresses its pages link to are checked after a weekly read too**, as after one a person starts (0205). That is also free, at the site's pace and by its robots.txt.
- **It is the same run a person starts**, so it keeps to the site's reading speed and rules, robots.txt included, asks only for pages that changed where the site supports that, and carries on after a restart.
- **It never pays.** It acts for nobody, as a scheduled import does, so it has nobody's say to spend. Pages only a paid read could get are left out, and the screen says how many. A page it can't get this time is left as it was, and so is every page of a host whose `robots.txt` can't be read, which says to ask for nothing and says nothing of the pages. A page someone paid for once is left out until a person's own run reads it plainly again, even if what turned the plain read away has passed.
- **The screen says how many pages it reads and when**, whether it is on or off. Having the pages read is what turns it on, so the count is there from the first read.

### Showing it

- **The browser works out the difference**, block by block and then word by word, with the same code History uses.
- **A site's charts have one mark a day** for page changes, as one new template changes every page. A page's own chart has each of its changes. They are off until someone turns them on.
- **Everyone who sees the site's other changes sees these.** They are what its pages say in public.

## Consequences

- A page that says something new at each read, such as a random quote in its text, has a change each week.
- Every version keeps its whole text. A site of 1,000 pages where a tenth change each week adds some 5,000 versions a year, about 50 MB before the database compresses it. Nothing removes them but deleting the workspace.
- A change made and undone between two reads is never seen, nor is one made by scripts in the reader's browser, as pages are read without running them.
- New pages are found as before, with **Find pages**. This reads the ones already known.
- While a weekly run reads a site, a person can't start one of their own.
