# 0018: Moving a draft in and out by paste, copy and Word file

**Status:** accepted (2026-12-15)

## Context

Most drafts start or finish in a word processor. Until a brief can be linked
to a document directly, copy and paste is the path between the two, so it has
to keep a draft's structure in both directions.

## Decision

- **Paste keeps structure and drops styling.** The editor's schema already
  discards what a draft cannot hold (fonts, colours, sizes, spacing).
  `frontend/src/lib/paste.ts` runs first and repairs what word processors keep
  in styling instead of tags:
  - Word lists arrive as paragraphs with a level in their style and the marker
    typed in. They are rebuilt as bulleted or numbered lists, nested by level.
  - Headings deeper than level 3 become level 3, the deepest a draft has.
  - A link keeps only its address. A picture keeps its address, description
    and title. Tracking attributes, classes and sizes are left behind.
  - A picture whose address is a file on the writer's computer is left out,
    because nobody else could see it.
  - Blank paragraphs used for spacing are removed.
- **Pictures are still by address only.** A picture pasted from a hosted
  document points at that host, and may stop loading if the host expires the
  address. Storing pictures is a separate piece of work.
- **Copy draft** puts the whole draft on the clipboard as HTML with a
  plain-text twin. Where the browser's clipboard API is unavailable (an
  install served over plain HTTP), it falls back to the older copy command so
  self-hosted installs without HTTPS still work.
- **Word export is made in the browser** with the `docx` library (MIT), loaded
  only when someone asks for a Word file so the editor does not carry its
  size. Nothing is sent to the server. A picture is put in the file when the
  browser is allowed to read it and Word can hold its format (PNG, JPEG, GIF,
  BMP); otherwise the file carries a link to it.
- Tables export to Word with their header row marked as a repeating header.

## Consequences

- The paste tests read sample clipboard HTML through the same schema the
  editor uses (`frontend/src/lib/draft-schema.ts`). The samples in
  `frontend/test/fixtures/paste/` are written to match what each source puts
  on the clipboard; replace them with captured ones when a difference shows
  up in use.
- Tests that need a browser's DOM run under `jsdom`, a development dependency.
