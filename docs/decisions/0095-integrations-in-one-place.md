# 0095: Outside accounts are connected in one place

**Status:** accepted (2026-12-29). Moves the screens in
[0068](0068-wordpress-publishing.md) and
[0070](0070-google-connection.md). How each connects is unchanged.

## Context

Google was connected under Sites and WordPress under Publishing. Neither said which Search
Console properties the workspace could read without opening a site first.

## Decision

- **Settings has one Integrations section**, in Publishing's place. A later source gets a
  heading there, not a section of its own.
- **An account is connected there, and a site picks what it uses.** Choosing a site's
  properties stays with the site ([0071](0071-search-console-figures.md)).
- **It lists every property** the connected accounts can read, and any a site uses that
  they can't, so losing access to one never hides it. The list is asked of Google each
  time and not stored.
- **Google not answering is said above the list**, and nothing else on the screen waits for it.
- `/settings/publishing` goes to Integrations with its query, as an approval started before an
  upgrade comes back there.

## Consequences

Opening the section makes one or two more requests to Google. They are free.
