# 0040: Export and delete a workspace

**Status:** accepted (2026-12-18)

## Context

Self-hosters want to take their work with them or close an install down, and a
hosted version will need both for privacy law. An owner had no way to get a
whole workspace out, or to remove it, short of the database. Both touch every
table that holds workspace data, so both need a rule that does not depend on
someone remembering each table.

## Decision

- **Owners only.** Starting an export, listing exports, downloading and
  deleting all refuse a member (403) and anyone signed out (401).
- **The export is a background job** on the Postgres queue (decision 0005),
  kind `export_workspace`. The archive is written to a temporary file and
  stored in Postgres, like uploads (decision 0023), in 8 MB parts so neither
  building it nor sending it holds the whole file in memory. Asking again
  while one is being made returns the same export.
- **A download is for the owner who asked, and expires.** It is served only
  to that person, only while they are still an owner of the workspace, and
  only for `EXPORT_HOURS` (24) after it is ready. Anyone else, including
  another owner, gets 404. Expired archives are deleted by the worker every
  few minutes, when an export runs and when an owner opens the list. A newer
  archive replaces the same person's older one. The response is
  `Cache-Control: no-store`.
- **What the archive holds.** One zip with a folder named for the workspace
  and the date:

  | File | Holds |
  | --- | --- |
  | `workspace.json` | name, organisation name, created, score split |
  | `people.json` | each member's id, name, email, role and when they joined |
  | `invites.json` | email, role and dates of each invite |
  | `briefs.json` | every brief's columns, including the built brief, its searches, term changes and the writer's brief |
  | `drafts.json` | every draft's columns, including the Tiptap JSON, SEO title and description |
  | `drafts/*.md` | each draft as Markdown, with front matter |
  | `writers-briefs/*.md` | each non-empty writer's brief as Markdown |
  | `images.json`, `images/` | each upload's details and its file |
  | `share-links.json` | label, permissions, dates and brief of each link |
  | `manifest.json`, `README.txt` | format version, counts, what is left out |

  Rows are written column by column, so a column added later is exported
  without anyone remembering to. Foreign keys are written as ids. Draft
  Markdown follows the editor's own Markdown download, with uploaded images
  pointing at their copies in the archive.
- **What it leaves out, and why.** Never written, on any model: a column
  named `token`, `token_hash`, `secret` or `password`. Left out whole:
  - reset links (credentials, and only hashes are stored);
  - API tokens and webhooks with their delivery log (credentials and signing
    secrets; make new ones where the data goes);
  - the job queue (how the server works, not workspace content);
  - earlier exports;
  - accounts' password hashes, sessions and staff flags, and the install's
    search provider keys, which are not workspace rows at all.

  Share links keep their label and permissions without the token that opens
  them. People who left the workspace appear only as the ids on rows they
  made.
- **Every model is decided.** `workspaces/archive.py` lists each model in
  `IN_ARCHIVE` or `LEFT_OUT`. A test finds every model with a foreign key to
  a workspace or organisation and fails if one is in neither, so a new table
  cannot be missed silently. Another test builds rows of every such model in
  two workspaces and checks the archive holds each of the first's and nothing
  of the second's. Another scans the archive for every secret and token.
- **Delete needs the workspace's name typed** exactly as shown (case and
  inner spaces matter; outer spaces do not). The screen says it cannot be
  undone and suggests exporting first.
- **Delete removes every row in the workspace in one transaction,** holding
  the organisation's memberships so nobody is added or removed meanwhile:
  briefs, drafts, uploads, share links, invites, reset links, API tokens,
  webhooks and their log, queued and running jobs, and exports. Tables are
  emptied children first, so a large table is never loaded to cascade from;
  any other model with a workspace key is swept up after them. A worker part
  way through a job of that workspace finds nothing left and stops quietly.
- **People.** Memberships belong to the organisation, which holds one
  workspace in this release. When its last workspace goes, the organisation
  and its memberships go. Then every account the workspace named (members, and
  former members who authored its rows) that is left in no organisation is
  deleted. Someone also in another workspace keeps their account and that
  membership.
- **Everyone is signed out.** Every session of every person the workspace
  named is deleted, including people who keep an account elsewhere, and the
  browser that asked is signed out. On an install with no accounts left, the
  next visit shows first-run setup.
- **Shared cache files stay.** Search results and fetched pages under
  `.cache/` are shared by the install and hold no workspace data. Short-lived
  request counts for share links and sign-in attempts also stay and expire as
  usual.

## Consequences

- An owner can take everything out in one file and read it without
  OpenOptimize. There is no import yet; the format carries a version number
  for when there is.
- A large workspace makes a large archive in the database for up to a day.
- A new model holding workspace data fails the tests until it is added to
  the archive or left out with a reason, and delete removes it either way.
- Delete is final. There is no soft delete or grace period, and a database
  backup is the only way back.
- Sessions are found by reading every session row. That is fine for a team's
  install; a very large hosted install may want a session table keyed by user.
