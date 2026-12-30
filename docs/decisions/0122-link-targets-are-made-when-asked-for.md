# 0122: A brief's link targets are worked out when they are asked for

**Status:** accepted (2026-12-31, issue #73). Follows [0083](0083-internal-link-suggestions.md) and [0121](0121-closest-words-to-link.md).
Changes who sees what in [0053](0053-sites-scopes-and-markets.md) and [0111](0111-target-keywords.md).

## Context

The editor needs the pages of a brief's site its draft could link to. The scorer ranks them from the brief and every page's profile, which takes
seconds on a large site. The list goes out of date when the brief is rebuilt, a page is read again, a rule, target keyword or search changes, or the draft is published.

## Decision

- **The list is kept in a row of its own, one for each brief**, and not in the brief's data, which is the brief as it was built.
- **It is checked each time it is asked for.** A digest of everything it came from is compared with the one it was made from, and it is made again
  when they differ. Nothing that changes a page, a rule or a search has to remember the briefs it affects.
- **Every page is ranked, the best 500 are kept, and the full count is given.** 500 is what the editor can check on each edit.
- **The draft's own page is left out**, at every address it is known by, and so is every page the draft was published to.
- **A skipped page is saved with the draft**, by its address, and can be brought back by any address the page has had, or one the scorer takes for the same page. It stays there if the site is changed, so it is still skipped if the site comes back.
- **Everyone who can open the draft gets the site's name, its home address and the titles and addresses of these pages**: members, viewers, guests on the briefs given to them, and
  share links. They can't choose links without them. Guests still get no list of sites, no site settings and no site id. This eases 0053.
- **Search Console figures go to owners and admins only.** Others may still be offered words that are a search, because the words are often the
  best ones. They get no clicks or impressions, and searches of the same length come in A to Z order, so the order gives no figures away.
  The words are marked `other`, and nothing on screen says they are a search, though someone who reads the API's answer can tell. This eases 0111.
  Hiding that too would mean offering writers different, weaker words from the ones owners get.
  Of two searches of the same length in one draft, owners are offered the one shown more and others the first in the alphabet.
- **Skipping needs the right to write**: guests and share links that can edit, not viewers.

## Consequences

- The first person to open the links of a brief after a change waits for them. On a made-up site of 10,000 pages, on a laptop, making the list took 2 to 6 seconds
  and checking it under 1.
- A very large site takes longer and more memory: on a busy laptop, 30,000 made-up pages took 20 seconds and 0.8 GB the first time, and 100,000 took 34 seconds and
  2.2 GB. The scorer stops at 60 seconds, so a site of several hundred thousand pages may get an error in place of the list.
- The ids of the site's pages are fetched and sent back as one array: the whole list is never joined to the pages in the database. Until Postgres measures its tables again after
  a site is read, it can take them for tiny and compare every page with every listing: 10,000 pages then took up to 38 seconds to list and 23 to check.
- Two people asking at once may both make the list, and each uses that memory. They make the same one.
- The list is not in a workspace's export, as it can be made from what is. Skipped pages are.
