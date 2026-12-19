# 0046: Folders and tags for briefs

**Status:** accepted (2026-12-20). Extends [0021](0021-briefs-list-paging-rename-duplicate.md); adds rows to the lock order of [0038](0038-workspace-score-split.md) and [0040](0040-export-and-delete-a-workspace.md).

## Context

Agencies and in-house teams want to group briefs by client, site or campaign.
A brief usually belongs to one client or site, but can be part of several
campaigns at once. Grouping has to stay inside the workspace like every other
row, survive export and delete, and fit the lock order every path follows.

## Decision

- **Folders and tags, both flat.** A brief sits in at most one folder
  (`Brief.folder`, nullable) and carries any number of tags (`BriefTag`, one
  row per brief and tag). No nested folders, no per-folder permissions and no
  sharing a folder.
- **Every row carries the workspace,** including `BriefTag`, so export, delete
  and the rule that every query names the workspace reach it like any other
  row. A brief only ever points at its own workspace's folder and tags: a
  folder or tag id from another workspace is refused (400) when filing a brief
  or making one, and matches nothing as a list filter. A row tied to another
  workspace's folder or tag (from a bad repair or import) is never shown,
  never matches a filter and is left out of an export. Deleting a folder, tag
  or brief that another workspace's rows still point at is refused (409) and
  deletes nothing, as a workspace delete is; so is filing a brief with a tag
  that such a row already pairs it with.
- **Names are unique in a workspace, whatever their case,** up to 60
  characters, with spaces tidied. Making or renaming to a name in use is
  refused (409). Any member can make, rename and delete them, as they can
  briefs.
- **Deleting never deletes a brief.** Deleting a folder takes its briefs out
  of it; deleting a tag takes it off its briefs. Both in one transaction.
- **Filing is not an edit.** Moving a brief or changing its tags leaves its
  **Last edited** time alone, so filing a batch does not reorder the list. The
  app sends only what was changed, the folder or the tags, so two people
  filing one brief at once do not undo each other's folder move.
- **A duplicate keeps its folder and tags,** the ones that still exist when it
  is made, read together in one statement so the copy never mixes the folder
  from before a filing change with the tags from after it.
- **The list filters by folder (or no folder) and by tag,** with its search,
  state, sort and paging: `GET /briefs?folder=<id>|none&tag=<id>`. The state
  counts follow the folder and tag; the cards stay workspace-wide. Each row
  carries `folder` and `tags`. Searching from the top bar keeps the list's
  filters.
- **The public API reads them and files new briefs.** `GET /api/v1/folders`
  and `GET /api/v1/tags`, `folder` and `tags` on every brief, the same two
  filters on the list, and `folder` and `tags` when making a brief. Folders and
  tags are made and changed in the app.
- **Export and delete.** The archive holds `folders.json`, `tags.json` and
  `brief-tags.json` (pairs of ids), and each brief's folder id in
  `briefs.json`. Workspace delete removes all three tables.
- **Lock order.** Folders and tags come after jobs and before briefs; brief
  tags come after share links and before drafts:
  workspace → job → folder → tag → brief → share links → brief tags → draft → …
  A path that points a brief at a folder or tag holds that folder or tag
  `FOR KEY SHARE` before it locks the brief (a new brief, a duplicate, a
  change), so a delete of the folder or tag, which takes it `FOR UPDATE` and
  then its briefs or brief tags in id order, either finishes first and the
  change is refused, or waits. A rename takes `FOR NO KEY UPDATE`, which waits
  for nobody filing. Renames of one workspace's folders (or tags) take turns
  through an advisory lock first, so two renames that swap names cannot wait
  on each other in the unique index. A brief delete locks its brief tags after its share links.
  Paths that insert brief tags hold the workspace first (decision 0040). The
  lock-order test reads bulk inserts (one array per column) and updates that
  point a row at a new parent, so it sees every lock the commit takes.

## Consequences

- Grouping costs nothing: no search, fetch or rescore.
- The list shows up to two tags on a row and a count of the rest.
- A brief can be in one folder only. Something that needs two belongs in tags.
- Making or deleting folders and tags through the public API, and filing
  existing briefs there, can be added later without changing what is here.
