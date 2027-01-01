# 0205: What is kept about the links between a site's pages

**Status:** accepted (2026-12-31, issue #73). Adds to [0059](0059-site-index.md).

## Context

Reading a site kept every link on each page, but not where on the page it was, where it led, or whether
anything was there. A report on internal links needs all three: a menu link on every page says nothing
about which pages the writing points to, and a deleted page is usually in no sitemap, so nothing had read it.

## Decision

- **Each link says where it is:** `nav`, `header`, `footer` or `aside` when an element or ARIA role
  around it says so (the closest wins). Otherwise `text` when it is part of the main text the site index
  already keeps: the whole paragraph, list item or cell around it is in that text, or the link with the
  words either side of it is. Anything else is `other`. Class names and ids are not guessed at, as
  `has-sidebar` on a wrapper would hide a whole page.
- **A link that is a whole block has to be a whole paragraph of the main text,** as a lone word such as
  "Contact" turns up in most texts. A picture on its own is not a link in the text.
- **Up to 2,000 links in the text and 2,000 others are kept for a page,** counted apart.
- **Pages read before this rule are read in full once more.** "Not modified" would keep the old rows.
  Until then what they link to is not known, and every report says how much of the site is.
- **Addresses no page answers for are asked for.** After a site is read, a job of its own asks for every
  linked address inside the site that no page read at that very address: plainly, never paid for, at
  the site's pace and by its rules. It records the answer, and where redirects led. Addresses the rules
  leave out are not asked for, and are "not checked".
- **Where a link leads is worked out when asked for** (`sites/linkgraph.py`), from those answers, then the
  addresses each page is known by, then the scorer's looser spelling, so nothing stored goes stale.
- **Links count only from pages the site lists that stand for themselves:** not redirected, canonical
  to another or gone. A page that asks not to be indexed still counts, as its links are real.
- **Broken means 404 or 410.** A refusal (401, 403, 429) may only refuse us, and a server error may be gone tomorrow.

## Consequences

- Reading a site is followed by more plain requests, one for each linked address that needs asking. They cost nothing.
- A page whose design puts its article in `<aside>` or `<header>` has its links counted as outside the text.
- A short list of links under an article, such as "Read next", is usually `other`, as the main text leaves it out.
- On a page that marks no menu, a menu entry that is also a heading or paragraph of the page would be read as in the text.
- Links added by scripts after the page loads are not seen, as pages are read without running them.

A later check that is refused, gets a server error or gets no answer keeps the earlier answer, so a
passing fault doesn't close a broken link or undo a redirect.
