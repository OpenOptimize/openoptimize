# 0119: Brief and Publishing, and a preview like Google's

**Status:** accepted (2026-12-30). Refs #437. Changes [0061](0061-properties-pane.md) and [0034](0034-import-published-pages.md).

## Context

The side panel's switch said Brief | Properties. "Properties" says what the fields are, not what they are for, and
WordPress had joined them. The search preview was kept plain on purpose, and so did not show what people open it to
see. A page brought in from a site arrived without its SEO title, meta description or slug.

## Decision

- **The switch says Brief | Publishing**: writing the page, then getting it out. The SEO title, meta description
  and slug stay above the draft, as the first two are scored while writing.
- **The preview follows Google's phone layout**, which is about as wide as the panel: the site's icon and name, the
  address, the title and a description that wraps. Its link colour is a token used there and nowhere else. The type
  stays the app's own. A title or description past the top of its range ends in "...", after a whole word
  where there is one. The cut uses the count and range shown beside the field, so the two never disagree. It is a guide: Google cuts by width and can choose other
  text.
- **An import brings the page's own `<title>`, meta description and the last part of its address**, as they are
  live, a site name at the end of the title included. A field someone has already filled in is kept. A home page
  has no slug, and a file ending such as `.html` is dropped.
- **The day a brief was built is in the ⋯ menu.** Beside the switch it had no label, and read as the page's date.
  It can't be set: it is the day of the search results.
- **An image keeps its place when it is pressed.** Its settings open and another image's close, which moved the page.

## Consequences

- Social title, description and image are still to come, as sections of Publishing under the names
  `docs/guide/paste-and-export.md` keeps for them.
