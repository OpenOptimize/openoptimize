# 0072: Search Console figures join pages by address, and searches become anchor phrases

**Status:** accepted (2026-12-23). Refs #328. Builds on
[0059](0059-site-index.md) and [0071](0071-search-console-figures.md).

## Context

The figures are held by property, with the address as Google gave it. Internal
link suggestions (#73) need them by page: which searches name a page, and how
much it is seen. A site's owner also needs to see what joined nothing.

## Decision

- **Joined by the address in one spelling** (`page_key`), against every address
  a page has been known by. Figures for an old address belong to the page that
  has it now.
- **A page's figures come from every property the workspace's sites use**, still
  counted once. A page has one profile however many sites list it, so its profile
  can't depend on which site is asking.
- **Windows count back from the newest day held**, not from today: 28 days for
  what a site shows, 90 for profiles, pages from clicks and the unmatched list.
  A profile then changes only when the data does.
- **A page with clicks joins the site's list**, if the site's path rules allow it.
  Finding pages again counts those clicks as another place pages come from, so
  the page stays while it has them. Impressions alone don't add a page: Google shows
  many addresses nobody wants listed, such as old filters. `robots.txt` is checked
  when the page is read, as for an address pasted by hand.
- **Nothing is dropped.** An address in the site's scopes that matches no page is
  listed with why. One outside the scopes is counted, not listed.
- **Searches become anchor phrases** by the rule in
  [the methodology](../methodology/README.md#site-index). The scorer decides which
  are the same; no matching is done in Python.
- **`profile["search"]`** holds the page's clicks, impressions, average position
  and the days they cover, or nothing. Position is averaged with exact decimals,
  so the order rows were added up in never shows.
- **One job joins them**, on the thread for long jobs, after an import ends in any
  way, and after a site's properties change or a site is deleted. Reading pages
  ends with the same step. It reads first and holds no locks, then writes a profile
  only if it is still the one it read and the same properties are in use, and does
  the rest again. Changes to a workspace's properties and these writes take turns. A site busy with
  its pages is left for five minutes.
- **Profile version 2.** A page's own words are picked as in version 1, so an older
  profile gains its searches without the page being read or counted again.

## Consequences

- The content score, term selection and briefs don't change. Nothing in a brief
  reads a profile yet.
- After an import every profile in the workspace is looked at again. Only those
  that differ are written.
- An address whose clicks are replaced or grow too old in the moment between
  reading them and listing the page may still be listed. The next find corrects it.
- A page that only ever gets impressions stays off the list until its sitemap,
  or a person, adds it.
- A site's totals and a page's profile can differ: the first uses that site's own
  properties, the second every property in the workspace.
