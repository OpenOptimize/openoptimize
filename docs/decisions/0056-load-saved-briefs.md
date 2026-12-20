# 0056: Load saved briefs without building them again

**Status:** accepted (2026-12-20). Refs #283.

## Context

Example briefs cost money to build: searches, page fetches and AI answers. The
public demo and development installs both want real-looking content, and a
workspace could be exported but not loaded back, so every reset meant paying
for the same builds again. Saved briefs also hold other sites' headings and AI
answer text, so they cannot ship in the repository.

## Decision

- **A management command, not an API.** `manage.py load_seed <file>
  --workspace <id|default>` loads a JSON file of briefs, each with its built
  data, writer's brief, folder, tags and draft. Only someone who can run
  commands on the server can load one. The file stays outside the repository.
- **Ready at once, nothing spent.** Each brief is made `ready` with the data
  in the file. No job is queued, nothing is searched or fetched, and no cost is
  recorded, because nothing was paid for.
- **Scored here.** The score in the file is ignored. Each written draft is
  scored by the scorer the API uses, so it matches this install's scorer. A
  draft nobody wrote in (revision 0) stays unscored, as in the app. Every
  brief is put to the scorer before anything is written, so one it cannot read
  stops the load instead of being saved as ready.
- **All or nothing.** The file is checked first, then `--clear` and every
  insert run in one transaction. A bad entry, or anything that fails part way,
  leaves the workspace as it was, `--clear` included.
- **One load into a workspace at a time.** The transaction holds the
  workspace, then a per-workspace advisory lock, so two loads never both find a
  brief missing and add it twice.
- **Folders and tags are matched by name as the database's unique rule
  matches them** (its own lower case), and made when missing, only for the
  briefs being added: a load that adds nothing changes nothing. Two names that
  are the same tag to the database link the brief to it once. The load takes
  the lock a rename takes first, then holds the existing rows in id order.
- **A seed carries no images.** A draft or writer's brief that shows an
  image uploaded to the app, by any address, is refused: the upload is not in
  the file, and `--clear` would delete the one it points at. Images from other
  sites are kept.
- **Documents hold only what the editor holds.** A draft or writer's brief
  with a block or formatting the editor does not have is refused. The editor
  would open it empty, and the next save would replace the loaded text.
- **Ticks and done come back as they were.** Ticked facts are kept where they
  name a fact the brief has, as a save keeps them. A draft marked done keeps
  its time and who marked it (as text, decision 0052), at revision 0 too; one
  marked "edited since" stays so.
- **Loading twice adds nothing.** A ready brief with the same keyword and
  market, and the same title or none, is skipped; a queued or failed one is
  not the seed's brief. A brief the seed lists twice is added once. "Or none"
  covers a load made before the seed carried titles. A brief with another
  title, such as the sample brief, is a different brief.
- **The market must be one the app offers.** Country, language and device are
  checked against the app's lists, so a brief whose rebuild would fail is
  refused up front.
- **`--clear` is off by default.** It deletes the workspace's briefs inside the
  load's transaction, in decision 0040's order. Every folder and tag the seed
  uses is held first, as a folder or tag delete holds the group before its
  briefs. Then each table is locked for all the briefs at once, in decision
  0038's order and in id order: briefs, share links, brief tags, drafts,
  uploads, then guest assignments (through `accounts.access`, decision 0051).
  The app's brief delete now locks a brief's guest assignments before the
  cascade too. A draft save or rebuild either finishes first or waits and finds its
  brief gone. Folders and tags stay.
- **A brief another workspace holds a row on is not deleted.** Django's
  cascade follows a foreign key into any workspace. Only a bad import makes
  such a row. Both the app's brief delete and `--clear` now refuse when any row
  the delete would reach (a draft, link, upload, tag or guest) belongs to
  another workspace, not only a tag link.
- **Built data is checked for the fields the app reads**, as the builder
  writes them (`packages/scorer/src/types.ts`): locale, terms with their
  numbers, variants, uses and signals, checks, word range, competitors with
  their headings and reading, the reading guide, and questions.
  Terms set aside must have distinct places inside the full list. The scorer
  must return a score. A
  missing number makes the scorer return no score rather than fail, so that is
  refused too. Terms set aside (`data.off`) are kept on the brief by name as
  well, so a rebuild leaves them out.

## Consequences

- The demo resets for free, and a development install gets real content
  without search keys.
- A seed made by a much older builder is loaded as it is. The app shows it as
  it would show any brief built by that builder; a rebuild brings it up to
  date and costs what a build costs.
