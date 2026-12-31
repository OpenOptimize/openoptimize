# 0189: How far each page gets with AI tools

**Status:** accepted (2026-12-31, issue #517). Follows [0187](0187-the-crawlers-screen.md).

## Context

An AI tool reads a page, uses it in an answer, and someone comes from that answer. Nobody outside the AI makers can see the middle step. A site's log shows the first, and Google Analytics the last. People want to know where a page stops.

## Decision

- **A list of the site's own pages, each at one step:** *read* once an AI crawler was given it, *asked for, not given* when some asked and none was, or *not asked for*. Each page is at one, so the steps add up to the site.
- **Given means a 2xx answer, or 304,** which tells the crawler it already has the page. A redirect isn't the page. The address it leads to has requests of its own.
- **By any address the page is known by,** as for pages not visited.
- **AI crawlers only.** Both kinds count at first, and either can be chosen alone: a page read only for training may never be used in an answer. Fakes are left out until asked for.
- **It never says a page was used in an answer.** No log shows that. The screen says so.
- **Visits from AI answers join the same rows** once a site has them from Google Analytics. Until then the list says nothing of visits rather than showing zero. [0193](0193-visits-from-ai-tools-beside-crawlers.md) has how.

## Consequences

- An AI tool can also know a page from elsewhere: a copy, a search engine's results, or a crawler that says it is a browser. Not asked for in these dates isn't proof that it doesn't have it.
- All the site's pages are worked out on each look, as the site's Pages screen does, so the steps can be counted.
