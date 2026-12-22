# 0060: Postgres keeps a brief's rows in the brief's workspace

**Status:** accepted (2026-12-21). Refs #198. Backs up the workspace rule in
`AGENTS.md` and the access checks of [0051](0051-access-per-workspace.md).

## Context

A draft, an upload, a share link, a brief's tag and a guest's assignment each
store a workspace and a brief separately. The app always reads them through the
workspace, but nothing in the database stopped a row from saying workspace A
while its brief is in workspace B. A bug, a bad import or a hand-edited row
could make one, and workspace A would then see it. Row-level security, later,
reads each row's own `workspace_id`, so the two must agree.

Postgres can enforce this with a composite foreign key or with a trigger.

## Decision

- **A composite foreign key, not a trigger.** `Brief` gets a unique constraint
  on `(workspace, id)`, and each child gets a second foreign key on
  `(workspace_id, brief_id)` to it, named `<table>_brief_same_workspace`. The
  existing key on `brief_id` alone stays, so Django still cascades a brief's
  delete as before. A foreign key is declared, checked on every insert and
  update on both sides (moving a brief to another workspace while it has rows
  is refused too), checked against existing rows when it is added, and cannot
  be missed by a code path. A trigger is code that can have a gap and checks
  nothing that is already there. Neither is checked in a session that turns
  triggers off (`session_replication_role = replica`, which takes a superuser or
  a role granted that setting), so the app's own checks for such rows stay.
- **Raw SQL.** Django has no composite foreign key, so migration
  `briefs/0020` adds the keys with `RunSQL`. Only the unique constraint is in the
  model, so Django knows about it.
- **Deferred to commit**, like every key Django makes. Loading fixtures and
  deleting a workspace write rows in an order that is only right once the
  transaction ends. A mismatched row is still refused: the transaction fails
  at commit.
- **Tables covered:** `briefs_draft`, `briefs_upload`, `briefs_sharelink`,
  `briefs_brieftag` and `accounts_briefassignment`. A new table that holds both
  a workspace and a brief gets the same key in its own migration (so far
  `publishing_publication`, decision 0066). Cost records
  and webhook deliveries keep a brief's id as plain history, with no key at
  all, so they outlive the brief; they are left as they are.
- **The upgrade checks first and changes nothing.** Before adding the keys it
  looks for rows already filed under another workspace than their brief. If it
  finds any, it stops and lists them (the first 20, and how many more), and the
  upgrade does not go past that step. It holds the brief table and every child
  against writes from the check until the keys are in, so a row written
  meanwhile cannot slip past the list. If a write still running when the
  upgrade starts (an old worker finishing a job) holds a table the upgrade
  needs, Postgres may stop one of the two, and nothing is lost either way. If
  it stops the upgrade, the web container exits, restarts and runs the upgrade
  again. If it stops the write, that write is undone and fails, as on any
  database error. The upgrade never moves or deletes data itself: only the
  person running the install knows which workspace is right.

## Fixing rows the upgrade names

Each named row says which workspace it is in and which its brief is in. Look
at each one before changing anything, in
`docker compose exec db psql -U openoptimize openoptimize`, then run the upgrade
again. Change only the rows the upgrade named, by their ids.

- **A draft or upload that really is that brief's** (its text or image is the
  brief's own) moves to the brief's workspace:

  ```sql
  UPDATE briefs_draft d SET workspace_id = b.workspace_id
  FROM briefs_brief b WHERE b.id = d.brief_id AND d.id IN ('<id from the upgrade>');
  ```

  The same with `briefs_upload` for an image. Moving an image makes its
  address work again in the brief's workspace.
- **A draft that is not the brief's** is emptied and moved, not deleted: every
  brief has exactly one draft, and the app expects to find it. This keeps the
  brief and clears what the other workspace wrote:

  ```sql
  UPDATE briefs_draft d SET workspace_id = b.workspace_id,
    doc = '{"type": "doc", "content": [{"type": "paragraph"}]}', seo_title = '',
    description = '', slug = '', excerpt = '', featured_mode = 'first',
    featured_upload_id = NULL, featured_alt = '', revision = 0,
    score = NULL, words = 0, scorer = '', facts_ticked = '[]', updated = now(),
    done_at = NULL, done_revision = NULL, done_by_name = '', done_by_link_label = NULL
  FROM briefs_brief b WHERE b.id = d.brief_id AND d.workspace_id <> b.workspace_id
    AND d.id IN ('<id from the upgrade>');
  ```

  Revision 0 marks it untouched, as a new draft is, and the check on the
  workspace means running it again later changes nothing.
- **Anything else** goes: an upload that is not the brief's, and every
  share link, brief tag and guest assignment named. Those give access or point
  at a tag of their own workspace, so moving one could reopen a link that had
  stopped working or tie the brief to another workspace's tag. Make new ones
  in the app if they are still wanted:

  ```sql
  DELETE FROM briefs_sharelink WHERE id IN ('<id from the upgrade>');
  ```

  The same with `briefs_upload`, `briefs_brieftag` or
  `accounts_briefassignment`. Before deleting an upload, take it off any draft
  that chose it as the featured image, as the app would:

  ```sql
  UPDATE briefs_draft SET featured_upload_id = NULL, featured_mode = 'first'
  WHERE featured_upload_id IN ('<id from the upgrade>');
  ```

## Consequences

- Postgres itself refuses a mismatched row, whatever writes it.
- A brief can no longer be moved to another workspace on its own: its rows
  would have to move in the same transaction.
- A backup made before this upgrade can't be loaded over the upgraded database
  with `pg_restore --clean`: the new key on guest assignments stops the old
  brief table being dropped. The install guide says to empty the database
  first when restoring a backup from an older version.
- Out of scope here: jobs (they re-read the brief through their own workspace),
  and the brief's own links to a folder, tag, site or page in its workspace.
