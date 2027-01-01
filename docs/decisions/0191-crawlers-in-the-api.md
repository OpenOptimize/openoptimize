# 0191: What crawlers did, in the public API and for AI agents

**Status:** accepted (2026-12-31, issue #517). Follows [0094](0094-search-console-figures-are-queried-freely.md) and [0187](0187-the-crawlers-screen.md).

## Context

Everything on the Crawlers screen should be readable by a script or an AI agent too. The screen makes some choices for the person looking at it, such as offering another comparison when the one chosen can't be made. Someone reading an answer in code doesn't see that.

## Decision

- **Six answers, all read only:** a summary, the pages asked for, the pages no crawler asked for, how far each page gets with AI tools, the addresses that were never there, and one page. They come from the same code as the screen, so they can't disagree with it.
- **The answer is always to the question asked.** Dates or a comparison are never swapped for others. Dates cut to what the log holds are said to be, and a comparison that can't be made is null with the reason.
- **Anything a list can't use is refused by name.** The list of AI crawlers has no comparison, for one. Leaving that out without a word would give an answer to another question, as in [0117](0117-search-console-answers-are-never-quietly-wrong.md).
- **Unknown is null and never 0.** Each answer lists the days nothing came in for, and its notes say in words what to know first.
- **Asking past the last row gives none,** where the screen shows the last page again. A script that reads until there are no more would never stop.
- **The same people can ask as can see the screen:** a token made by someone who is an owner or admin now.
- **Nothing here can write.** Requests are sent in with the site's own secret ([0185](0185-taking-in-what-crawlers-ask-for.md)), which can't read.
- **Three MCP tools** cover the six, so an agent has fewer to choose from. The four lists are one tool.

## Consequences

- The AI and not visited lists work out every page of the site for each answer, so reading a very large site in many small parts is slow. The most rows at once is 1,000.
