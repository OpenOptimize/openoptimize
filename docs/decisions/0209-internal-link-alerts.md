# 0209: Alerts for internal links

**Status:** accepted (2026-12-31, issue #73). Uses the alerts engine of [0210](0210-alerts-engine.md).

## Decision

- **Two checks,** run after linked addresses are checked: broken links between the site's pages, and
  pages that lost every link to them.
- **Lost means had and has none.** Each page keeps the last day another page linked to it in its text.
  A page that never had a link is in the report, not in an alert.
- **Nothing is said on half the data.** Lost links wait until every listed page's links are read. A
  linked address not asked for yet leaves its alert as it is.
- Several that begin in one week share an alert.

## Consequences

- A page that was the only one linking, and now answers with an error, counts as a lost link.
- The first run notes which pages have links and can report no losses.

After review: the date is kept on the site's listing of a page, as sites can share pages. What an
unreadable page linked to when last read is not counted as lost or fixed, and one page that can never
be read does not stop the check. The fewest pages to speak of counts the newly lost ones.
