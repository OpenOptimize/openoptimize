# 0111: A page has one target keyword, suggested until a person chooses

**Status:** accepted (2026-12-29). Builds on [0110](0110-a-sites-pages.md).

## Context

To judge a page, or build a brief for it, you need to know what it should rank for. Search Console
says what each page is found for, but not which of those matters.

## Decision

- **The keyword belongs to the page in one site**, not to the page alone. A page can be in two overlapping
  sites written for different countries, and people there search differently.
- **First the one a person chose, then the keyword of the page's brief, then a suggestion.** Only the first is
  stored. It is never changed for them, and is kept if the page drops out of the sitemap for a day.
- **The suggestion is a search the page already has.** One that says what the page is about comes first: every
  word that matters is in its title or address, it has at least two such words, and it covers at least half of
  the words in the address. Then one the page does well for: position 20 or better, with 3 clicks or 10
  impressions. Among those, the most clicks win, then the most impressions, then A to Z. Below 3 clicks,
  clicks are chance and don't count.
- **The title comes before clicks**, as a page often gets stray clicks for something it isn't about.
- **A suggestion goes to one page of the site**, the one it suits best, so we never set two pages against each
  other. People can choose the same one twice, and then both are flagged.
- **It always looks at the last three months held**, whatever dates are on screen, at each page's 25 most clicked
  searches. The same figures always give the same answer.
- **Another search is offered over a chosen one** only with twice its clicks and at least 10 more.
- **Suggestions are made from Search Console figures, so only those who may see figures see them.** Everyone else
  sees the keywords that were chosen or came from a brief.
  Since [0122](0122-link-targets-are-made-when-asked-for.md), everyone may be offered those words for a link, without being told they are a search.

This picks one search from a list. It has no part in choosing a brief's terms or in a score, which stay in
`backend/engine` and `packages/scorer`.

## Consequences

A suggestion can change as new figures come in. Someone who wants it to stay put chooses it.
