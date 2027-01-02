# 0236: Reports and links in the public API and MCP server

**Status:** accepted (2026-12-31). Refs #80. Builds on [0033](0033-public-api-and-webhooks.md), [0094](0094-search-console-figures-are-queried-freely.md), [0232](0232-links-to-a-sites-figures.md) and [0233](0233-reports-on-a-site.md).

## Decision

**Reports can be read, not made.** A token can list a site's reports, read what one says and list the links that share a site. The figures come from the same function the app and links use, so
all three always agree, and each section carries its notes on what is missing. Making a report or a link through the API is left for when someone asks for it: a link lets anyone see
figures, so a person makes it.

**A link's address is never given**, nor its password, who made it or who it is emailed to. A token that leaks would otherwise open every link, for longer than the token itself lasts.

**It needs a token made by an owner or an admin**, as the Search Console figures do.

**A section's `answer` has the shape of its kind**, so a new kind of section needs no change here. The description of the API says so, and doesn't list every shape.

## Consequences

- Reading a live report works its figures out again each time, as opening it in the app does.
