# 0016: Ranges for subheadings, paragraphs and images

**Status:** accepted (2026-12-14). The title weight is updated by
[0029](0029-seo-title-and-description.md): weights are now points, 5 for the
title and 5 shared by the other checks on the draft.

## Context

The structure part had four checks: the keyword in the title, the keyword in
the opening, a least number of subheadings, and brief terms in subheadings.
Issue 48 asked for ranges taken from the ranking pages for the number of
headings, paragraphs and images, each explainable like the checks before them.

Three things had to be settled: how a range is set, where an image count comes
from (pages were read without images, and the editor could not hold one), and
how the new checks share the structure part without moving old scores.

## Decision

- **Three new check kinds**, each with a `min` and a `max`:
  `subheading_range`, `paragraph_range` and `image_range`. A check passes when
  the draft's count is inside the range, both ends included. There is no part
  credit, as with the other checks.
- **The subheading range replaces the least number of subheadings** in new
  briefs, under the same check id. Two checks on one number would say the same
  thing twice. The scorer still knows `min_subheadings`, for older briefs.
- **A range runs from the first quartile to the second-highest page**, the
  rule already used for a term's range (methodology, step 6). With fewer than
  three pages the top is the highest. The first to third quartile, which the
  word guide uses, would fail a quarter of the ranking pages at each end of
  each check; the word guide can afford that only because it carries no
  weight. The old clamp on subheadings (2 to 12) is gone: the pages decide.
- **Counts are not scaled for length.** Like term ranges, they describe a
  draft of typical length and do not move as the draft grows.
- **Main keyword's pages only.** As record 0011 says for structure: the pages
  found for "also cover" keywords do not set these ranges.
- **The scorer counts.** A new `shape` operation returns subheadings,
  paragraphs and images for a list of blocks. The builder calls it for every
  page and the scorer uses the same function on the draft, so a range and the
  number held against it cannot drift apart. A paragraph is a `p` block: list
  items, quotes and table cells are not paragraphs.
- **Images are a block with no text.** `Block` gains the type `image`, always
  with empty text. Alt text is not read from the pages and not from the draft,
  so adding images never changes a word count or a term count.
- **Images on a page are counted in a second extraction pass.** Asking
  trafilatura for images in the one pass changed the text it kept on 13 of 85
  cached pages, which would have moved term ranges for no reason anyone could
  explain. So the text is extracted exactly as before, and a second pass with
  images on is used only to count image addresses in the main content, each
  once. The image blocks are added after the text blocks; where an image sat
  does not matter to a count.
- **The editor can hold an image.** It could not before, and a check nobody
  can pass would be a fake. The Tiptap image extension (MIT) is added: an
  article pasted in keeps its images, and a toolbar button adds one by its
  address with a description. Images are referenced by address only. Nothing
  is uploaded or stored, and pasted images that carry their own data are
  dropped, so a draft stays small.
- **No image check when the pages have none.** A range whose top is nought is
  left out of the brief. A range that starts at nought reads "up to" its top
  and fails only when the draft goes over.
- **The title counts as much as the other checks together.** Record 0009 made
  the title half of the structure part by giving it 3 against three others at
  1. With more checks the builder sets the title's weight to the number of
  other checks, so it stays half: 5 points at the default split, and 1 point
  for each of the other five. Every new check counts 1.
- **Older briefs are untouched.** They carry their own checks and weights, and
  the scorer scores what a brief lists. The same brief and draft give the same
  score as under scorer 0.2.0.
- **Labels say the target and the draft's count**, for example
  "Images: 2 to 6 (this draft has 1)", and the fix says how many to add or
  remove.
- **Versions.** Scorer 0.3.0, builder 0.5.0. No schema bump: the new check
  kinds, `Competitor.paragraphs` and `Competitor.images` are additions, and the
  scorer and the builder ship together.

## Consequences

- A new brief has five or six structure checks instead of four. The opening,
  subheading and heading-term checks are each worth 1 point instead of 1.67.
- Reading a page runs the extractor twice. It is processor time on a page
  already fetched; nothing extra is fetched or paid for.
- A ranking page can fail a range: by construction about a quarter sit below
  the bottom and one sits above the top. Their scores against the brief drop
  by a point for each.
- The image count is what the extractor finds in the main content. Pages that
  load images by script alone are counted as having fewer than a reader sees.
- A draft with images by address shows them from the sites that host them.
- `Result` gains `paragraphs` and `images` beside `subheadings`.

## Considered

- **Leaving images out** until the editor has uploads. Rejected: counting an
  image needs only an address, and the issue asks for the check.
- **Counting `<img>` tags in the raw page.** Counts logos, avatars, adverts and
  tracking pixels.
- **One extraction pass with images on.** Simpler, but it changes the text of
  some pages (see above).
- **Part credit for a near miss.** The other checks are pass or fail and at
  about a point each the difference would be noise.
- **Counting alt text as words.** It would make the draft's term counts depend
  on text the pages were never read for.
