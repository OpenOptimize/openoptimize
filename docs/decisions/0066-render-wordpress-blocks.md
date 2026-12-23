# 0066: One TypeScript renderer turns a draft into WordPress blocks, run like the scorer

**Status:** accepted (2026-12-22). Issue #261, part of WordPress publishing
(#77). Builds on [0004](0004-server-side-scoring.md) and
[0055](0055-wordpress-write-paths.md).

## Context

A send to WordPress can start in the editor, the public API or MCP, so the
server has to make the markup itself. Until now only the browser's editor could
turn a draft into HTML.

The options were to write the renderer in Python, to run the editor's own HTML
output on the server and convert that, or to write it in TypeScript and run it
under Node.

## Decision

`packages/render` is that renderer. The backend runs `src/cli.ts` as a child
process with JSON in and out, as it runs the scorer. `backend/briefs/render.py`
is the only door to it. The shapes are in the package's README.

**Why not Python.** The draft's shape is defined by the editor, in TypeScript. In
TypeScript a test can hold the renderer to the editor's real schema, so a new
node can't be added without a rule for it, and the browser's own exports can
move here later. The image already has Node.

**Why not the editor's HTML.** It needs a browser's document on the server, and
the result would still have to be taken apart, because WordPress keeps sizes,
alignment and list structure in its own form.

The package has no runtime dependencies. WordPress's own packages are GPL, so
none is used or copied: the markup comes from what the block editor was seen to
accept and write back.

### Choices someone would otherwise guess at

- **The title is the first heading at the draft's top level**, whatever its
  level. If that heading is empty the draft has no title, rather than the next
  heading being taken for one.
- **The title is given twice**, as words and escaped. WordPress reads a title as
  HTML, and an Editor's is stored as sent, so only the escaped one is safe.
- **Images are listed before they are uploaded.** `images` runs the same walk as
  `wordpress`, so a draft with no title stops before anything is uploaded.
- **Errors the sender must act on are answers with a code**, not text on
  standard error as the scorer gives.
- **What a WordPress list item or table cell can't hold** is flattened as 0055
  set out. Headings there stay as lines of text, so they are not parted from the
  words under them. Text after a nested list joins the text before it, because
  WordPress keeps an item's text ahead of its lists.
- **Empty paragraphs, headings, quotes and code blocks are left out.** The editor
  adds an empty paragraph at the end of most drafts.
- **The draft is untrusted.** Anyone with a writing share link can save any JSON
  as one. Attributes are checked against the values they may have, and a block's
  comment holds only numbers and fixed words.
- **Shortcodes and embeds are switched off.** WordPress runs `[name]` as a
  shortcode and swaps an address alone on a line for an embed, even in text. The
  draft shows both as words, so they are escaped to stay words. A writer who
  wants either adds it in WordPress.
- **The wrapper runs `uploads.kept_doc` first**, so an image saved with a full
  address, a key or a share link is read as the upload it is and never sent on.
  `kept_doc` reads images' addresses, text and the links on text. The wrapper
  shows it the rest of what is written out as well: captions, descriptions, hover
  titles, links on a line break, and addresses with control characters in them.
- **The renderer checks each image and link address again as it writes it**, with
  Node's URL parser, which follows the standard browsers do. A check that reads
  an address in its own way can be got round by a spelling a browser reads
  differently, and the post is public.

### Checked in WordPress

WordPress 7.2.0, in the spike's throwaway setup under its own name. A draft for
each of the spike's 31 entries and 23 more that it had not tried (merged cells
both ways, cell alignment, lettered lists, everything inside a quote, blocks
moved out of list items and cells, text that looks like markup, and others) was
rendered and:

- parsed in the block editor: every block valid;
- sent together as one post, by an Editor and by an Author, and opened in the
  editor: 128 blocks, none invalid, no warnings;
- viewed logged out: no script, event handler, embed or gallery from the text.

An Editor's post was stored exactly as sent. An Author's goes through
WordPress's own HTML filter, which put `class` before `start` on a numbered
list; every block was still valid.

## Consequences

- One renderer for every way of sending, tested without WordPress against markup
  WordPress accepted.
- #263 and #264 must not compare stored content with what was sent to find an
  edit: an Author's can differ from the start. `modified_gmt` is the test (0055).
- Escaping lasts until someone edits and saves the post in WordPress. Its editor
  then writes `[` and a lone address plainly, as if they were typed there. That
  is a person at the site choosing to save it.
- Highlight is a plain `<mark>`, a code block loses its language, and a caption is
  plain words, because the draft or the block has nowhere for more.
- A new node or mark in the editor fails a test until it has a rule here.
