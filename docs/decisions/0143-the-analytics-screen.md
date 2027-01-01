# 0143: The Analytics screen splits visits one way at a time

**Status:** accepted (2026-12-31). Refs #515. Builds on
[0141](0141-google-analytics-figures.md), and looks and works as
[0113](0113-the-search-console-screen.md).

## Context

A site's visits are imported by landing page, and again by landing page with channel,
source, country, device or key event. Google never gives two of those together, and
says some figures can't be added up over days. A screen that let people mix them would
be showing numbers nobody has.

## Decision

**Totals and the chart are the visits that began on the site's own pages.** They come
from the landing page figures alone. Each list comes from its own split, and two splits
are never added together.

**A row narrows the whole screen, one way at a time.** Choosing a channel shows its
landing pages and its days, and nothing else, as Google didn't split it further. A key
event has only a count, as Google doesn't say how many visits had it.

**People are only counted when new.** Someone who comes on two days is counted on each,
so days don't add up into a number of people. First visits do.

**Engagement is worked out after adding up**, never averaged. No visits have no rate.

**Unknown is never 0.**
- A day that didn't come in breaks the line, among the newest days too. A day that came
  in without visits is 0.
- A list with none of these dates has no rows, on the screen, beside a page or in the
  download. One that lacks some says how many.
- Revenue the connected account may not see makes any sum it is part of unknown.
- Revenue in two currencies is never added up. When the two periods are in different
  ones, the older is left out and nothing is compared.

**The two newest days are drawn dotted and left out of the totals**, as Google
[can take 24 to 48 hours](https://support.google.com/analytics/answer/11198161) to
finish a day. Later changes are small and are read again (0142).

**What makes a total differ from Google Analytics is said on the screen**: visits with
no page named, small figures held back, rows put together as "(other)", samples, and
days when only some of a site's properties came in.

**It works without Search Console.** A landing page opens its own panel and leads to its
brief or to Optimize when it is one of the site's pages.

The line chart is written so that any figures can be drawn with it (`Plot.tsx`). The
Search Console chart keeps its own for now.

## Consequences

- "Mobile visits from search" can't be asked. It would need another split from Google,
  and about as many rows as all the others.
- On made-up figures for 5,000 pages and two years, the chart takes about 0.6 seconds
  and the longest list under 4. The usual 28 days take under a second each.
- Each list is added up in full before it is put in order, so its cost grows with the
  dates, not with the page of the list.
