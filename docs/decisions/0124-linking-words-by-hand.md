# 0124: Words are linked by hand from the same panel, to any page read

**Status:** accepted (2026-12-31, issue #73). Follows [0122](0122-link-targets-are-made-when-asked-for.md) and [0123](0123-links-are-chosen-in-the-brief-panel.md).

## Context

A writer often knows the words they want to link and needs the page. That page may share none of the brief's terms, so it is not in the list the panel has.

## Decision

- **Selecting words turns the Links view into "Link … to"**, with the closest pages first. Letting go of the words brings the lists back.
- **The words have to be in one paragraph and not in code**, as one link can't go across either. Words inside a link choose all of it, so it is changed whole and never cut in two.
- **Closest is the scorer's to say**: pages whose titles have most of the words, then the shorter title, then the order the panel had. No page is turned away.
- **Finding a page is a look-up on the server** through every page read, by the words in its title, main heading or address. Twenty come at a time. It decides nothing about what suits the draft.
- **Only someone who can write can look pages up**, a guest or a share link that can edit among them. They can find any page the site has read by its title. That goes past the related pages 0122 gives everyone, as linking by hand needs it.
- **The toolbar's Link field finds pages too**, and still takes any address.

## Consequences

- Pages left out of the site, not read, or the draft's own page are not found.
- A page can be linked to words that say nothing of it. The writer chose them.
