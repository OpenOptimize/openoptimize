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
  be missed by a code path. A trigger is code that can have a gap, is skipped by
  some bulk loads, and checks nothing that is already there.
- **Raw SQL.** Django has no composite foreign key, so migration
  `briefs/0020` adds the keys with `RunSQL`. Only the unique constraint is in the
  model, so Django knows about it.
- **Deferred to commit**, like every key Django makes. Loading fixtures and
  deleting a workspace write rows in an order that is only right once the
  transaction ends. A mismatched row is still refused: the transaction fails
  at commit.
- **Tables covered:** `briefs_draft`, `briefs_upload`, `briefs_sharelink`,
  `briefs_brieftag` and `accounts_briefassignment`. A new table that holds both
  a workspace and a brief gets the same key in its own migration.
- **The upgrade checks first and changes nothing.** Before adding the keys it
  looks for rows already filed under another workspace than their brief. If it
  finds any, it stops and lists them (the first 20, and how many more), and the
  upgrade does not go ahead. It never moves or deletes data itself: only the
  person running the install knows which workspace is right.

## Fixing rows the upgrade names

Each named row says which workspace it is in and which its brief is in. In
`docker compose exec db psql -U openoptimize openoptimize`, either move the row
into its brief's workspace or delete it. For example, for a draft:

```sql
UPDATE briefs_draft d SET workspace_id = b.workspace_id
FROM briefs_brief b WHERE b.id = d.brief_id AND d.workspace_id <> b.workspace_id;
```

The same statement works for the other tables named. Then run the upgrade
again.

## Consequences

- Postgres itself refuses a mismatched row, whatever writes it.
- A brief can no longer be moved to another workspace on its own: its rows
  would have to move in the same transaction.
- Out of scope here: jobs (they re-read the brief through their own workspace),
  and the brief's own links to a folder, tag, site or page in its workspace.
