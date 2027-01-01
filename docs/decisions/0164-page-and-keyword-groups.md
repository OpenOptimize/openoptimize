# 0164: Page groups and keyword groups

**Status:** accepted (2026-12-31). Builds on [0160](0160-filters-every-site-screen-shares.md) and
[0161](0161-saved-filters-and-long-lists.md). Refs #437.

## Context

People look after a site by its parts: a shop, a set of guides, everything searched about one service. A filter can show one part for a moment. It
can't be named, compared with the others or followed as pages come and go.

## Decision

- **A group is its rules, and who is in it is never kept.** It is worked out when asked for, so a new page or search is in it at once and nothing
  half built can be shown. The rules are the filters of 0160, on the group's own kind only: the URL and brief tags for
  pages, and the text, kind, number of words and brand for searches. A folder is "URL starts with". A rule can't name another group, because two
  could each wait for the other.
- **Pages and searches can also be chosen by hand**, to add or to leave out. Leaving out wins. They are kept as text and not as rows, because a search
  has another row for each property and loses it when the property goes. A search is matched whatever its capitals. A list has the same limit as in 0161.
- **A page is one page, whatever addresses it has had.** Rules are held against the address it has now, so a page that moved out of a folder leaves the
  group with all its past figures. An address Google gives that is no page of the site is held against as it is. A page chosen by hand is found by any
  address it has had. Pages, Opportunities and Search Console all ask the same code, and a test holds the group's own figures to theirs.
- **A tag is a brief's tag.** A page has the tags of the briefs that are for it. Searches have no such link, so keyword groups have no tags.
- **A group that is gone is an error and not an empty answer.** "In none" and "in all" would both be wrong. A tag a rule uses can be deleted too. Then that
  one group says so, and the others still show. A filter that uses it names it. A pattern Postgres can't read isn't saved.
- **A priority is a mark on a group.** Priorities come first in the list, and the filters **Priority pages** and **Priority searches** find every one of a kind
  at once, including those marked later.
- **Figures follow the rules every list has.** Pages are counted by page and once each. Clicks, impressions and positions are added up first and shares worked
  out after, so a page in two groups counts in each. Groups overlap, so there is no total of them. A keyword group has only searches Google names
  ([0163](0163-anonymized-queries.md)), and the screen says so. Nothing is compared when a day of either period is missing.
- **A page group's count is of pages in the site's list, and its figures are of every address Google has.** So the figures are the same as Search Console's
  with that filter, and can be more than Pages adds up to. A keyword group counts only searches that led to or showed an address of the site, as a property
  can hold other sites too.
- **Page groups can be seen by everyone who sees the site's pages, and changed by those who can change them.** Keyword groups, and figures of any
  group, are for owners and admins, like all Search Console figures. For anyone else a filter on searches finds nothing, as before.
- **All groups of a kind are added up from one question to the database.** With 1.7 million rows and 100,000 searches, twenty page groups took about
  1 second and twenty keyword groups about 6, on a busy 16-core machine. That is fast enough not to keep figures ready-made.
- Groups are in the workspace's export and go when the site or the workspace does.
