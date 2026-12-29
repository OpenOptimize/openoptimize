# 0030: The writer's brief sits beside the draft, never in it

**Status:** accepted (2026-12-16). Where it is shown was changed by [0087](0087-writers-brief-in-the-panel.md). The brief's own export carries it since [0103](0103-brief-as-markdown.md).

## Context

Editors need somewhere to tell the writer the audience, angle, outline, links,
tone and deadline. A brief had a keyword, terms and pages, but no place for
that, so editors pasted a brief table at the top of the draft. The table was
then scored as content and went out in every export.

Two ways out were weighed in issue #138: a "not scored" block inside the draft
that the scorer skips and the exports strip, or a separate writer's brief kept
next to the draft. Content tools and editorial teams already keep instructions
beside the draft and share them through the writer's link; none we found
marks part of the draft as not scored.

## Decision

- **The writer's brief is its own document on the brief** (`Brief.writer_brief`,
  rich text in the same schema as a draft, with its own revision so a stale tab
  cannot overwrite newer instructions). Free text, no fixed fields.
- **It is never in the draft.** The scorer is handed the built brief and the
  draft, and neither holds it, so the score is identical with or without it
  (tested) and the scorer version does not move. Copy, HTML, Markdown and Word
  read only the draft's editor, and the API's draft never carries it.
- **Shown beside the draft**, above the score, folded or open (remembered per
  browser). Owners and workspace members edit it. A shared link shows it read
  only unless the link was made with "Can also change the writer's brief"
  (`ShareLink.can_edit_brief`), which only counts on a link that can write.
  A view-only reader with nothing in it sees nothing.
- **Pasting a brief table offers to move it.** When pasted content starts with
  a table whose caption or first cell says "Brief", a bar offers **Move to
  writer's brief** or **Keep in draft**. Nothing moves without the click.
  Only the table that paste put in moves, with a caption line only if it came
  in the same paste; undoing the paste withdraws the offer. The writer's brief
  is saved with the table first, and the table leaves the draft only once that
  save is kept. A refused save (changed elsewhere, too long, offline) leaves
  the table in the draft, so the worst case is a copy in both, never a loss.
- **Duplicate copies it.** Share links are still not copied (decision 0021).

## Consequences

- Nothing has to be stripped on the way out, and no part of a draft can be
  hidden from the score.
- Every new export or integration must read the draft only. The tests in
  `frontend/test/writer-brief.test.ts` and `backend/tests/test_writer_brief.py`
  check this for the current ones.
- The Google Docs sidebar shows the writer's brief read only, above the
  score. It scores the article tab, never a tab named "Brief" (decision 0028),
  so a Doc can keep its own brief tab without it being scored or synced.
- There are no comment-only links yet. When they come, they read the writer's
  brief like a view-only link.
