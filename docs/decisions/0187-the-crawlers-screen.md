# 0187: The Crawlers screen shows whole days, and leaves out fakes until asked

**Status:** accepted (2026-12-31, issue #517). Follows [0185](0185-taking-in-what-crawlers-ask-for.md) and [0186](0186-checking-a-crawler-is-who-it-says.md).

## Context

The figures come from a log, which can stop, start and have holes. They hold requests from anyone who says they are a crawler. A chart that joins up a missing day, or counts a fake as Googlebot, is wrong in a way nobody would notice.

## Decision

- **A day on which nothing came in is a gap, not zero.** The log says which days it has anything for. A total over dates with a gap is what was logged, and the screen says how many days are missing, or when the log starts. Dates with nothing at all have no total, no list and nothing compared with them.
- **Days are UTC,** as a log's times are turned into it on the way in. The dates end yesterday, so today never looks like a fall. Today is shown only while it is all there is. When a log stops, the days since are gaps, and the screen gives the last day it has.
- **A point is a day for up to 92 days, and a week after that.**
- **Requests that failed the check are left out until someone asks for them.** Those that can't be checked are counted, as they are not known to be fakes. The list of crawlers always says how many of each there were, whatever is being shown.
- **When at least 20 were checked and nine in ten failed, of everything that came on those dates, the screen says the log is the likely cause:** it probably has the address of a proxy in front of the site. It offers to show everything.
- **Pages only, until asked for files as well.** A crawler that draws the page asks for every script and picture on it, which hides what it read.
- **Every kind shares one scale,** so two lines can be compared by eye. A tile for each kind turns its line on or off.
- **More requests are not shown as better or worse.** The figure before is given with no color.
- **"Not visited" is the site's own pages that no crawler asked for in the dates chosen,** with the last time one did. A page asked for by any address it is known by counts as visited. A fake's visit doesn't.
- **A page of the site opens the same panel as everywhere else,** with its crawlers beside its clicks. An address that isn't one of its pages opens a panel with its crawlers alone.
- **It is for owners and admins,** as every other source of figures is ([0071](0071-search-console-figures.md)).

## Consequences

- A page no log covers looks the same as one no crawler asked for. The guide says a site needs a log of every request, not a sample.
- Something in front of the site that answers from its own cache hides those requests from the server's log. The data then has to come from there.
- The last status code is the last answer in the dates shown, which may not be what the page gives now.
