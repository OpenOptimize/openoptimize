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
  while one is being made returns the same export, even if two requests
  arrive at once: they queue behind the person's membership row, and the
  database allows one export in progress per person.
- **An export is one moment.** The archive is read in one `REPEATABLE READ`
  transaction, so an edit made while it is written is either all in or all
  out: a draft's JSON and Markdown always agree, and an image listed is an
  image included. A download is read the same way, so an archive replaced or
  expired part way through a download is still sent whole. A part missing
  from the archive ends the download with an error rather than a short file.
- **A slow export keeps its job.** The worker holds the job's row locked while
  it writes the archive. The sweep that hands lost jobs to another worker
  skips locked rows, so a long export is never built twice. Any job attempt
  that has been handed on cannot mark the job done or failed.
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
- **Credentials pasted into content are taken out.** People paste share
  links, invite links and keys into drafts and notes. Every JSON row and
  Markdown file is checked as text before it is written: the token in any
  `/s/`, `/api/shared/`, `/invite/` or `/reset/` address, anything that starts
  like an access token (`oo_`) or webhook secret (`whsec_`), the workspace's
  share link tokens wherever they appear, and the install's own keys are
  replaced with `redacted`.
- **Odd documents still export.** Heading levels are kept between 1 and 6,
  list numbers to a sensible range, and a document too deep or malformed to
  turn into Markdown gets a one-line note in its Markdown file; its JSON is
  still in the archive.
- **Every model is decided.** `workspaces/archive.py` lists each model in
  `IN_ARCHIVE` or `LEFT_OUT`. A test finds every model with a foreign key to
  a workspace or organisation and fails if one is in neither, so a new table
  cannot be missed silently. Another test builds rows of every such model in
  two workspaces and checks the archive holds each of the first's and nothing
  of the second's. Another scans the archive for every secret and token.
- **Delete needs the workspace's name typed** exactly as shown (case and
  inner spaces matter; outer spaces do not). The request also carries the id
  of the workspace on screen, and must match the workspace the person is
  signed in to: two workspaces can share a name, and a tab left open must not
  delete the other one. The screen says it cannot be undone and suggests
  exporting first.
- **Delete removes every row in the workspace in one transaction.** It locks
  the workspace row first, then its memberships. Anything else that works on
  the workspace (an export, an invite being accepted) holds the same row with
  a lighter lock, so it either finishes before the delete starts or finds the
  workspace gone. The delete removes
  briefs, drafts, uploads, share links, invites, reset links, API tokens,
  webhooks and their log, queued and running jobs, and exports. Tables are
  emptied children first, so a large table is never loaded to cascade from;
  any other model with a workspace key is swept up after them. A worker part
  way through a job of that workspace finds nothing left and stops quietly:
  a brief build checks its brief is still there before each search or page
  fetch, so it spends nothing more.
- **People.** Memberships belong to the organisation, which holds one
  workspace in this release. When its last workspace goes, the organisation
  and its memberships go. Then every account the workspace named (members,
  former members who authored its rows, and accounts made from its invites)
  is deleted, unless another workspace still has it: as a member, or named on
  any of its rows, such as a brief they wrote there or an export they asked
  for. Deleting such an account would reach into the other workspace, so it
  stays. Someone also in another workspace keeps their account and that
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
- A delete waits for an export of the same workspace that is being written,
  and a long download keeps one database transaction open while it is sent.
- A new model holding workspace data fails the tests until it is added to
  the archive or left out with a reason, and delete removes it either way.
- Delete is final. There is no soft delete or grace period, and a database
  backup is the only way back.
- Sessions are found by reading every session row. That is fine for a team's
  install; a very large hosted install may want a session table keyed by user.
