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
- **Folders and tags are matched by name, whatever the case**, as the app's
  own unique rule matches them, and made when missing.
- **Ticks and done come back as they were.** Ticked facts are kept where they
  name a fact the brief has, as a save keeps them. A draft marked done keeps
  its time and who marked it (as text, decision 0052), at revision 0 too; one
  marked "edited since" stays so.
- **Loading twice adds nothing.** A brief with the same keyword and market,
  and the same title or none, is skipped. "Or none" covers a load made before
  the seed carried titles. A brief with another title, such as the sample
  brief, is a different brief.
- **`--clear` is off by default.** It deletes the workspace's briefs one at a
  time with the same delete the app uses, so it takes locks in the same order
  (decisions 0038, 0040). Folders and tags stay. That delete now refuses a
  brief that another workspace holds any row on (a draft, link, upload, tag or
  guest), not only a tag, since the cascade would follow it across.

## Consequences

- The demo resets for free, and a development install gets real content
  without search keys.
- A seed made by a much older builder is loaded as it is. The app shows it as
  it would show any brief built by that builder; a rebuild brings it up to
  date and costs what a build costs.
