# 0145: Visits from AI tools are told by a list kept as data

**Status:** accepted (2026-12-31). Refs #515. Builds on
[0143](0143-the-analytics-screen.md).

## Context

People follow links in the answers of ChatGPT, Perplexity, Gemini and others. Google
Analytics has a channel for them,
[AI Assistant](https://support.google.com/analytics/answer/9756891), but doesn't
publish which websites it knows, and earlier visits stay in Referral. We already
import each landing page's visits by source, which is enough to tell them.

## Decision

**`backend/analytics/ai_tools.py` lists each tool with the websites its links come
from.** A visit is from a tool when its source is one of them or a subdomain. The list
is read when the screen is, so a new line counts for every day already held.

- **A bare name counts only when nothing else has it**: `chatgpt` and `perplexity` do.
  "gemini", "claude" and "copilot" don't, as anyone's newsletter could be called that.
- **A visit Google marks `ai-assistant` from a website we don't list** is under "Other
  AI tools".
- **Ads aren't answers.** A paid medium is left out, by the rule Google uses for its
  own paid channels.

**"AI tools" is a list on the Analytics screen**, and narrows it as the others do: to
one tool, or to all of them at once, with their landing pages and days.

**What is missed is said next to the figures.** An app or a copied link often sends no
source, and Google then counts the visit as Direct. Google's own AI Overviews and AI
Mode are in Organic Search and can't be told apart. We don't guess at either.

## Consequences

- The figures are a floor, not a count of everyone an AI answer sent.
- They can differ from Google's AI Assistant channel, both ways.
- New tools need a line. Nobody is told when one appears, but it shows under Sources.
