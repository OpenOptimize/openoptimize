# 0193: Visits from AI tools beside what their crawlers read

**Status:** accepted (2026-12-31, issue #517). Joins [0189](0189-how-far-a-page-gets-with-ai.md) to [0145](0145-visits-from-ai-tools.md).

## Context

The list of pages read by AI says how far a page got in the site's own log. Google Analytics knows who then came from an AI tool. Each is half of one question, on two screens.

## Decision

- **Each page of the list has its visits from AI tools.** They are the figures the Analytics screen has, by the same rules and the same list of tools. Nothing is counted again here.
- **By every address the page is known by,** as its crawler requests are.
- **Visits are not a fourth step.** A page can have them without being read on these dates, from a copy the AI tool had before. So the three steps still add up to the site, and visits stand beside them.
- **From any AI tool, whichever crawlers are chosen.** GPTBot collects pages to train models and another crawler of the same maker looks things up. Tying visits to one of them would be a guess.
- **Not known is a dash, never 0:** without Google Analytics, or with no day of it held.
- **A 0 is only for whole figures.** With a day missing, held from before Google had finished counting it, or one Google sampled, held small figures back on or put its smallest rows together on, a page none were found for has a dash. What was found still counts, as at least that many. Google takes two or three days to count one, so dates up to yesterday are rarely whole. So these pages have a filter of their own, *None found, not certain*, and the one for no visits lists only those known to have had none.
- **Each source stands on its own.** On dates the log has nothing for, the pages and their visits are still listed, and the step of each is unknown.
- **Only the visits are asked for.** The Analytics screen's table also works out revenue and every other measure, which this list has no use for.
- **The dates are the screen's.** Google counts days in the property's time zone and a log is in UTC. The difference is at most the hours between them, at each end. It is said in the guide and not corrected, as Google's figures come by whole days.
- The public API and the MCP server have the same field.

## Consequences

- Google's newest days come in later than a log's, so the last day or two are often missing from visits.
- What 0145 can't see isn't here either: visits with no source, and Google's own AI answers.
