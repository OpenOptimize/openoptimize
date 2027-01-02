# 0233: Reports on a site, built from sections

**Status:** accepted (2026-12-31). Refs #80. Builds on [0232](0232-links-to-a-sites-figures.md).

## Context

A link to a site's figures shows screens. It can't say what happened, put things in an order, or keep November as it was. People did that in a slide deck.

## Decision

**A report is a title, what it is about, and a list of sections in order.** What it is about is chosen once for the whole report: the figures, dates, comparison, kind of search,
country, device and filters, with the same rules as a link. A section can have its own heading, and a list its own number of rows, up to 50. A report has up to 20 sections.
A note is plain text and is never read as HTML.

**Its figures are live or fixed.**

- **Live** figures are worked out each time it is opened, and follow the dates.
- **Fixed** figures are worked out when it is saved, and kept with it. They stay the same when Google changes its figures, or when the site's scopes change. Rewriting a note,
  the title, a heading or the order leaves them alone. A section added later is worked out for the dates the report already has. Changing what the report is about works all of
  them out again.

The report says the day its fixed figures are from. A section added later is worked out for the same dates and says its own, later day. A list made shorter is cut from the one kept.

**What rose and what fell needs two sets of dates of the same length.** Without them the section says so and lists nothing. A comparison that never came in is unknown, not zero. With more than one in ten of the days that should have figures missing from either set, quiet days not counted, it lists nothing too, as almost everything would seem to have moved.

**What was published** is pages sent to WordPress from here that are public now and on this site. A page taken down since goes from reports with fixed figures too: privacy comes before keeping them as they were. So does one whose brief is deleted, as nothing here then says whether it is still public, and one replaced by a new post. Each has the title and address it has now, in case the old ones were taken back. The report keeps which post it is for that, and never sends it. It says that this is all it knows. It never names the brief or who sent it.

**A report is shared with a link like any other**, with the same password, end date, limits and list. The link shows the report and nothing else: the screens' addresses
answer as though they weren't there. Changing a report changes what its links show. Deleting it deletes them. Only owners and admins can build, read or share one.

**It prints from the browser.** The print styles take the app away, turn it light, run it over as many pages as it needs, repeat a table's head, and don't split a row or a
chart. The browser makes the PDF, so the server needs no program for it.

**What a report can be built from is a list** in `backend/sharing/sections.py`. A new section is one line there and a function that answers it, and a component in
`frontend/src/components/report/Report.tsx` if none there fits.

## Consequences

- A fixed report holds a copy of its figures. It outlives them, and goes into a workspace's export.
- A report whose setup this version can't read is listed and can be deleted, and its links open nothing.
- Reports have no line of their own in the menu. They are under **Share**.
- Browsers add their own header and footer to a printed page unless that is turned off in the print window.
