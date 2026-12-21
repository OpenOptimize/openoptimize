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
  triggers off (`session_replication_role = replica`, which only a superuser can
  set), so the app's own checks for such rows stay.
- **Raw SQL.** Django has no composite foreign key, so migration
  `briefs/0020` adds the keys with `RunSQL`. Only the unique constraint is in the
  model, so Django knows about it.
- **Deferred to commit**, like every key Django makes. Loading fixtures and
  deleting a workspace write rows in an order that is only right once the
  transaction ends. A mismatched row is still refused: the transaction fails
  at commit.
- **Tables covered:** `briefs_draft`, `briefs_upload`, `briefs_sharelink`,
  `briefs_brieftag` and `accounts_briefassignment`. A new table that holds both
  a workspace and a brief gets the same key in its own migration. Cost records
  and webhook deliveries keep a brief's id as plain history, with no key at
  all, so they outlive the brief; they are left as they are.
- **The upgrade checks first and changes nothing.** Before adding the keys it
  looks for rows already filed under another workspace than their brief. If it
  finds any, it stops and lists them (the first 20, and how many more), and the
  upgrade does not go past that step. It holds the brief table and every child
  against writes from the check until the keys are in, so a row written
  meanwhile cannot slip past the list. It never moves or deletes data itself: only the
  person running the install knows which workspace is right.

## Fixing rows the upgrade names

Each named row says which workspace it is in and which its brief is in. Fix
them in `docker compose exec db psql -U openoptimize openoptimize`, then run the
upgrade again. Moving a row is right only when it is part of the brief's own
content. A row that gives access or points at another workspace's things has to
go:

- **Drafts and uploads** are the brief's own content. Move them to the brief's
  workspace:

  ```sql
  UPDATE briefs_draft d SET workspace_id = b.workspace_id
  FROM briefs_brief b WHERE b.id = d.brief_id AND d.workspace_id <> b.workspace_id;
  UPDATE briefs_upload u SET workspace_id = b.workspace_id
  FROM briefs_brief b WHERE b.id = u.brief_id AND u.workspace_id <> b.workspace_id;
  ```

- **Share links, a brief's tags and guest assignments** give access or point
  at a tag in their own workspace. Moving one could reopen a link that stopped
  working, or tie the brief to another workspace's tag. Delete them, and make
  new ones from the app if they are still wanted:

  ```sql
  DELETE FROM briefs_sharelink l USING briefs_brief b
  WHERE b.id = l.brief_id AND l.workspace_id <> b.workspace_id;
  DELETE FROM briefs_brieftag t USING briefs_brief b
  WHERE b.id = t.brief_id AND t.workspace_id <> b.workspace_id;
  DELETE FROM accounts_briefassignment a USING briefs_brief b
  WHERE b.id = a.brief_id AND a.workspace_id <> b.workspace_id;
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
