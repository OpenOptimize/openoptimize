# 0208: Pages that should link to a page or a draft

**Status:** accepted (2026-12-31, issue #73). Builds on [0122](0122-link-targets-are-made-when-asked-for.md) and
[0205](0205-links-between-a-sites-pages.md). Scorer 0.12.0.

## Decision

- **It is link suggestions turned round:** one target, every other page as the text. The scorer picks the
  names and matches them, so there is no second version of the matching.
- **Only names count:** the target keyword, title, main heading, address and a search the page is found
  for. A subheading or a distinctive term may be about anything.
- **A page that links to it in its text is left out.** One that links only from a menu is still offered,
  as a link in the writing is what is missing.
- **A draft is looked for by its title and the brief's keyword,** as last saved. A published page's own
  address is left out of the list.
- **Looked for only when asked,** as it reads every page of the site.
- **Impressions, and that a name is a search, are for those who may see Search Console figures**
  (decision 0122).
- **Share links don't offer it,** as it names other pages of the site with their sentences.

## Consequences

- The time it takes grows with the number of pages.
- The words already linked on a page are not offered again, wherever on the page they are.

After review: a title or H1 other pages share, and a one-word name that is not a chosen target keyword,
are not looked for. A link's words close a place only when written once on the page or when they hold one
of the names. Only pages whose links are known are offered.
