# 0104: Pages can be added to a brief by address

**Status:** accepted (2026-12-29). Refs #454. Builds on
[0011](0011-choosing-pages-and-also-cover.md) and
[0012](0012-changing-pages-rebuilds-the-brief.md).

## Context

A brief read only what a search listed. People also know pages worth learning from that do not
rank, such as their own best page or a new competitor.

## Decision

- **An added page counts like any other ticked page**: in the terms, the ranges and the averages. It
  goes under the main keyword, so it helps set the word range and the structure checks too. A page
  that is ticked but counts less would need explaining in every number.
- **It is marked, not ranked.** It is `added` in the brief, with a rank of 0, and shows "Added by
  you" or a + where the others show their rank. The score's Explain panel counts added pages apart
  from the ranking ones. In the AI search score's average, which takes the first few pages by rank,
  it comes last.
- **The title and description length goals leave it out.** They come from what the search results
  show, often cut short, and no search showed this page. For the page's own score, its `<title>` and
  meta description stand in, or it would lose those points for no reason.
- **A page the list already has is ticked there.** Addresses that differ only in http or https,
  `www.`, a slash at the end or a fragment are the same page. In the rare case that they are not,
  the listed one is read. One that a later search lists becomes that result, ticked or not as it was.
- **The rules for an address are those of a page import**
  ([0034](0034-import-published-pages.md)): http or https, standard ports, no sign-in details, no
  private names or addresses. What a name resolves to is checked when it is read, at each redirect,
  and the request goes to the address that was checked. A search result's own rules are looser, so
  the builder is told which pages were typed in. A refusal under these rules is not cached, and any
  other failure is kept for added pages alone, so neither stands in the way of the same page as a
  search result. A cached copy, and a page the paid
  service read, are held to the same rules: the address and where the read ended up. A paid page
  that is refused stays in the cache, so a rebuild does not pay for it again.
- **It goes through the page cache like the others**, so a rebuild reads the copy it has, even while
  the page's name does not resolve.
- **One direct read has 20 seconds in all.** Anyone who can change a brief picks the address, and a
  page that sends a little at a time could otherwise hold a worker for hours.
- **One that cannot be read is listed with the reason.** It stays ticked when the pages are changed,
  so a rebuild says so again.
- **A first build that can read too few pages goes back to Choose pages**, with the ticks as they
  were and the reason beside each page that could not be read. Trying the same pages again would
  fail again. It is a `brief.failed` event, as a failed rebuild is.
- **Every added address is kept on the brief** (`pages_added`), ticked or not, so it can be ticked
  again. That includes one unticked before it was first sent (`unticked` in the request). A rebuild that fails puts them back as they were.
- **A search with too few results still opens Choose pages**, with a line that says to add pages. It
  used to fail the brief, which kept people from adding the ones it needed.
- There is no limit on how many. The budget is asked about the number of pages chosen when that is
  more than a build would read by itself.

Builder version `0.21.0`. The score does not change.

## Not done

Pasted text, files, and pages behind a sign-in.
