# 0144: Google Analytics figures sit beside search, never joined to it

**Status:** accepted (2026-12-31). Refs #515. Builds on
[0143](0143-the-analytics-screen.md) and
[0113](0113-the-search-console-screen.md).

## Context

People want to see whether a page that does well on Google also brings visits and
key events. Search Console counts clicks by query. Google Analytics counts visits by
the page they began on, from everywhere, and never says which query one came from.
The two also cut their days in different time zones, so they never match exactly.

## Decision

**The figures are shown next to each other, and never worked out from each other.**
There is no "key events per query" and no "sessions per click": Google doesn't give
what they would need. Wherever both show, the screen says that visits come from
everywhere.

**Three places have them**, for owners and admins, and only with a property:

- **Pages** has columns for sessions, key events and revenue, and can be put in order
  of them. They are only added up while one of them shows.
- **A page's panel** has its visits under its searches, with where they came from.
- **Search Console** has a switch, off to begin with, that puts a second chart right
  under the first. It loads by itself, so the search chart never waits for it.

**Both use Search Console's dates**, down to the points of the chart, so that a rise
in one can be looked for in the other. Google Analytics may not have them all:

- Days it lacks break the line and are counted out loud. With none of them, the
  figures are unknown and never 0.
- When it lacks any day of either period, nothing is compared. A missing day would
  look like a rise or a fall.

**A page known by several addresses has the visits of all of them**, as it has in
Search Console's figures.

**The second chart is hidden while the first is narrowed** by query, page, country or
device, or shows another kind of search. Google Analytics can't be narrowed the same
way, and two charts of different things would be read as one.

**A page whose address differs from another's only after the `?` has no visits here, not
0.** Google Analytics reports the address a visit began on without that part, so they can't
be told apart. The panel says so.

## Consequences

- The list of pages takes longer with the columns on: about 1.2 seconds for 28 days, and 2.4 for two years, on a site with 5,000 pages (measured on a busy server)
- Pages can't be filtered by sessions or key events yet, and the CSV export doesn't
  have the columns.
- A site with Google Analytics and no Search Console has its visits on the
  **Analytics** screen only.
