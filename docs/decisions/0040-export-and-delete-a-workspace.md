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
  database allows one export in progress per person. Once that row is held,
  the person must still be an owner: one removed or demoted meanwhile gets 403.
- **An export is one moment.** The archive is read in one `REPEATABLE READ`
  transaction, so an edit made while it is written is either all in or all
  out: a draft's JSON and Markdown always agree, and an image listed is an
  image included. A download is read the same way, and the check that it may
  be downloaded happens inside that same snapshot, so an archive replaced or
  expired after the check, even before its first byte, is still sent whole.
  Older archives the new one replaces are deleted after the snapshot ends, so
  an archive expired meanwhile does not fail the export. A part missing
  from the archive ends the download with an error rather than a short file.
- **A slow export keeps its job.** The worker holds the job's row locked while
  it writes the archive. The sweep that hands lost jobs to another worker
  skips locked rows, so a long export is never built twice. A job attempt
  that has been handed on changes nothing, not even the export's status.
- **Long downloads are not cut off.** The web server runs threaded workers
  (`gthread`). A sync worker is killed once one request passes its timeout,
  which a large archive on a slow line would.
- **A download is for the owner who asked, and expires.** It is served only
  to that person, only while they are still an owner of the workspace
  (checked in the same snapshot the bytes are read from, so at that one
  moment they were both an owner and entitled to the archive), and only for
  `EXPORT_HOURS` (24) after it is ready. Anyone else, including
  another owner, gets 404. Expired archives are deleted by the worker every
  few minutes, when an export runs and when an owner opens the list. A newer
  archive replaces the same person's older ones, and only older ones, so two
  exports finishing close together never remove each other. The response is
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
  links, invite links and keys into drafts and notes. Every string people
  wrote is checked before anything is turned into JSON or Markdown (either
  can hide a token: JSON writes a line break as `\n`, Markdown escapes `_`):
  the token in any `/s/`, `/api/shared/`, `/invite/` or `/reset/` address,
  anything that starts like an access token (`oo_`) or webhook secret
  (`whsec_`) wherever it starts, even straight after other text, the
  workspace's share link tokens wherever they appear, in any case, and the
  install's own keys, however short, are replaced with `redacted`. In a
  document, the pieces of one run of text that formatting splits (half a
  token in bold) are checked together, as a reader sees them. Only strings
  are changed, never the archive's structure: JSON keys, numbers, ids and
  paths stay as they are, so a short install key cannot break a file or an
  image link. Share link tokens are found by hash, one lookup per place a
  token could start, so a workspace with thousands of links redacts as fast
  as one with none. They are read through the link itself, so this works
  whether the token is stored readable or sealed (decision 0042), and no
  form of it (token, hash or sealed copy) is ever written. The workspace's
  name, in `workspace.json` and `manifest.json`, is checked the same way.
- **Odd documents still export, at a sensible size.** A draft can be written
  through a share link, so its shape is not trusted. Heading levels are kept
  between 1 and 6 and list numbers to a sensible range. Text is escaped once,
  however deeply it is nested; a mark repeated on one piece of text is
  written once; only a table's header is padded to its widest row. A
  document nested deeper than 40 levels, or whose Markdown would pass 32 MB,
  or too malformed to convert, gets a one-line note in its Markdown file; its
  JSON is still in the archive. Each stored row is written as compact JSON on
  one line, so its size follows the stored value's, not the square of its
  depth, and every step of turning a draft into Markdown takes time in
  proportion to its text. JSON entries are written as ZIP64, so one past
  2 GiB is still written. File names carry the brief's whole id, so no two
  are the same.
- **Every model is decided.** `workspaces/archive.py` lists each model in
  `IN_ARCHIVE` or `LEFT_OUT`. A test finds every model with a foreign key to
  a workspace or organisation and fails if one is in neither, so a new table
  cannot be missed silently. Another test builds rows of every such model in
  two workspaces and checks the archive holds each of the first's and nothing
  of the second's. Another scans the archive for every secret and token.
- **Export and delete are bound to the workspace on screen.** Starting an
  export carries the id of the workspace the page was loaded for, as delete
  does, and is refused (409) if the person is now signed in to another. A
  page left open after signing in to another workspace in a second tab turns
  both off until it is reloaded.
- **An export is ready only with its job done.** The transaction that writes
  the archive and marks it ready also marks its job done (decision 0038,
  rule 5). Removing the person's older archives comes after, on its own; if
  that fails, the worker's housekeeping removes any archive that a newer
  ready one of the same person's has replaced.
- **Delete needs the workspace's name typed** exactly as shown (case and
  inner spaces matter; outer spaces do not). The request also carries the id
  of the workspace on screen, and must match the workspace the person is
  signed in to: two workspaces can share a name, and a tab left open must not
  delete the other one. The screen says it cannot be undone and suggests
  exporting first.
- **Delete removes every row in the workspace in one transaction:** briefs,
  drafts, uploads, share links, invites, reset links, API tokens, webhooks
  and their log, queued and running jobs, and exports. It follows the two
  rules below, which every other path that delete can meet follows too.
- **Rule 1: one lock order.** A transaction that changes or locks a
  workspace's rows takes its locks in this order, and never goes back to an
  earlier step:
  1. the workspace row: `FOR UPDATE` to delete the workspace, `FOR KEY SHARE`
     (`hold_workspace`) for anything else;
  2. the organisation's memberships;
  3. accounts, in id order;
  4. the workspace's other rows (briefs, invites, reset links, jobs, exports,
     webhooks and so on), with the rows decision 0038 orders in its order:
     jobs, briefs, share links, drafts, uploads, webhooks, deliveries.

  A step can be left out, never reordered, and a step already passed is
  taken again only for rows the transaction already holds. Delete locks all
  of step 4's rows in that order before it deletes any, so a draft save that
  holds a brief and wants its draft either finishes first or waits for the
  delete and finds them gone. Inserting a row that points at a
  workspace makes Postgres take step 1 itself, so a transaction that inserts
  one takes step 1 explicitly before anything else. With one order, delete
  and any other work never wait on each other in a circle: each either
  finishes before the delete starts or finds the workspace gone. A test
  records every statement the whole test suite runs, on every thread, and
  fails on any transaction that takes these locks out of order, goes back to
  a step for rows it does not hold, or takes several accounts out of id
  order.
- **Rule 2: every statement names the workspace.** In delete, export,
  download and their clean-up, each statement on a workspace table filters on
  that table's own workspace column (memberships: the organisation),
  including every table it joins, each held to this workspace's id. Rows are deleted table by table on that
  column alone, never through Django's cascade, which follows foreign keys
  into whatever workspace the other end is in. Before anything is deleted,
  every foreign key between workspace tables is checked in both directions: a
  row here pointing at another workspace's row, or one there pointing here,
  means the data is tied across workspaces. Delete then refuses (409) and
  deletes nothing; export clean-up leaves that archive alone. The only
  statements not scoped this way return ids and nothing else: which accounts
  another workspace still names, and which workspaces have archives past
  their time. A test records every statement delete, export, download and
  clean-up run, and fails on any other.
- **A build stops paying once its brief is gone.** A worker part way through
  a job of that workspace finds nothing left and stops quietly. A brief build
  checks its brief is still there right before each paid request: each
  search, the search provider's link converter, and a page read's paid
  fallback, after it has waited for that address's paying lock. A page
  import checks the same way before its paid fallback: its brief, and the
  person's access to the workspace. A paid read that fails keeps its result
  under the lock it already holds, never waiting on it again. At most four
  searches run at once, and the next starts only after the check.
- **People.** Memberships belong to the organisation, which holds one
  workspace in this release. When its last workspace goes, the organisation
  and its memberships go. Then every account the workspace named (members,
  former members who authored its rows, and whoever accepted its invites) is
  deleted, unless another workspace still has it: as a member, or named on
  any of its rows, such as a brief they wrote there or an export they asked
  for. Deleting such an account would reach into the other workspace, so it
  stays. If that leaves it in no workspace at all, it is switched off, as
  when someone is removed from their last workspace: it stays as an author,
  and an invite can bring it back. Someone also in another workspace keeps
  their account and that membership. An invite never accepted names nobody, since its email may be
  anyone's: invites record who accepted them. The accounts are held locked
  while this is decided, so an invite accepted elsewhere at that moment, or
  another workspace's delete, waits and then sees the result; two
  workspaces deleted at once leave no account behind.
- **Everyone is signed out.** Every session of every person the workspace
  named is deleted, including people who keep an account elsewhere, and the
  browser that asked is signed out. Each account also has a session epoch,
  part of what every session it signs in is checked against; delete raises
  it for everyone it signs out. A session that a sign-in, an accepted invite
  or a password reset stores after the delete has committed carries the old
  epoch, so it signs nobody in, whatever order the sign-in's response and the
  delete finish in. On an install with no accounts left, the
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
- A workspace whose rows were already tied to another workspace's cannot be
  deleted until someone who runs the install sorts those rows out.
- The web server's workers each run four threads, and so may hold up to four
  database connections.
- A new model holding workspace data fails the tests until it is added to
  the archive or left out with a reason, and delete removes it either way.
- Delete is final. There is no soft delete or grace period, and a database
  backup is the only way back.
- Sessions are found by reading every session row. That is fine for a team's
  install; a very large hosted install may want a session table keyed by user.
