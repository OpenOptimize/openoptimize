# 0061: The Properties pane

**Status:** accepted (2026-12-21), changed by [0119](0119-the-publishing-side.md): the switch says Publishing, and the
preview follows Google's layout. Refs #248. Builds on [0054](0054-page-properties.md), which holds the fields;
the layout rules are those of [0045](0045-browser-layout-tests.md) and the roles those of [0051](0051-access-per-workspace.md).

## Context

The featured image, its alt text and the excerpt (0054) belong on screen, but not above the draft, where the
SEO title, meta description and slug already sit. The sidebar has the room. Several things had to be settled:
where the pane goes, how a person gets to it, what it shows to someone who may only read, and what the server
says when a save of these fields is refused.

## Decision

- **A switch in the sidebar header, Brief | Properties.** Not a new column and not a tab on the page: the brief
  is already a drawer under 1024 px and the pane reuses it. The choice is remembered per browser, as the
  writer's brief and the SEO fields are.
- **The score chip always opens the brief.** Under 1024 px it stands in for Show brief, and a tap on a score
  wants the score. It does not change the remembered choice.
- **A reader sees the switch only when something is set**: an excerpt, a featured image choice other than the
  automatic one, an alt text or a slug. This is what the empty writer's brief does (0030). Nothing set means
  nothing to read, so no switch.
- **The pane is one scrolling card**, so a short screen reaches all of it, as the brief panel does.
- **The preview names the site by host.** The brief's site carries a `host` for this, taken from the site's
  home address. A guest, who is shown no site (0053), and a share link see "your site". The preview is the
  app's own type and never copies any search engine's look. The keyword stands in until a title is written.
- **The featured image is worked out in the browser** from the draft as it stands, so a change in the text shows
  at once, and the exports read the same (0054). The server's `resolved` stays the answer for a reader of the API: a
  browser can't tell an upload whose file is gone, so a draft whose first image was deleted may show it, and carry
  it in an export, until the next load.
- **A choice is one of the brief's own uploads**, from the draft's images or a new upload. An image from another
  site can't be chosen, as the server holds no row for it. The new upload is not put in the text.
- **A refused save names the fields it carried.** A 403 on a save that has `slug`, `excerpt`, a featured image
  or its alt text ends "so the slug and excerpt were not saved". The screen never offers the edit to those who
  can't make it; the message is for the API and for a link ended while a page was open.

## Consequences

- Canonical and social text, and WordPress settings, add sections below these in the same card.
- `site.host` is an added field (0033).
- The preview can show a draft's first image a little longer than the server would, as above.
