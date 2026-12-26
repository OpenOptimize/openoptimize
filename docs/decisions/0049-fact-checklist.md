# 0049: AI answer facts as a checklist the writer ticks

**Status:** accepted (2026-12-20). Builds on [0043](0043-ai-answer-facts.md).
Amended by [0074](0074-ai-search-score.md) (2026-12-26): once that score is built, a small model
ticks facts, the writer can overrule it, and the ticks feed a separate AI search score.

## Context

Decision 0043 stores, on each brief, the facts that at least two AI answers
repeat for its keyword. The plan was to label each fact automatically as
covered or not by the draft (#206). A test on real pages (#230) showed that
matching is not reliable enough yet, so the maintainer decided to show the
facts as a checklist the writer ticks, with no automatic labels and no
number out of 100. A few things had to be settled: where the ticks live, what
a tick points at, how ticks are saved alongside the draft's text, and who can
change them.

## Decision

- **Ticks are saved on the draft**, as `Draft.facts_ticked`, a list of fact
  texts. The draft is what a writer works on and what a share link opens, so
  the ticks go wherever the draft goes: a workspace export writes them with
  the draft's other columns, and a duplicate copies them. A duplicate starts
  with an empty draft, so its ticks no longer mean "this text covers it".
  Issue #207 asks for them anyway: a copy is usually the start of a related
  piece, and the ticks are the writer's notes on which facts they mean to
  cover. Unticking is one click; retyping a list from memory is not.
- **A tick names a fact by its text, not its id.** The builder numbers facts
  afresh on every build (`fact-1`, `fact-2`, …), so an id can point at a
  different fact after a rebuild. A fact a rebuild keeps word for word keeps
  its tick. A tick whose fact is gone is not shown or counted, and is dropped
  the next time any fact is ticked.
- **One fact at a time, without a revision.** `PUT /api/briefs/{id}/draft/facts`
  and `PUT /api/shared/{token}/draft/facts` take `{"fact": "...", "ticked": true}`
  and answer with every tick the draft now has. Ticking is not a save of the
  text: it does not raise the draft's revision, so ticking never makes an
  open tab's next save look stale, and two people ticking different facts
  both stand. A fact the brief does not have is refused with 409 and a plain
  message to reload. The editor sends ticks in the order they are made, one
  after another, and shows the answer to the latest.
- **Locks.** A tick locks brief, then share link, then draft, the order every
  write takes (decision 0038), and reads the brief's facts from the locked
  brief, so a rebuild cannot change them between the check and the write.
- **Share links.** A link that can edit the draft can tick. A view-only link
  sees the ticks but cannot change them (403). Whether the link can still edit
  is checked again under the link's lock inside the write, as a shared save
  is, so a link made view only or revoked meanwhile ticks nothing.
- **Not a score.** The panel shows "4 of 6 ticked". It is never called a
  score, never feeds the 100-point score, and the scorer never sees the ticks
  or the facts (the brief's `ai` section is left out of what it reads).
- **The public API and MCP** return the facts on `GET /api/v1/briefs/{id}`
  with `sources`, `answers` and `ticked`. They read the ticks; they do not
  change them.
- **No facts.** A brief built before builder 0.8.0 has no `ai` section and
  says to rebuild. A brief whose answers agreed on nothing says so.

## Consequences

- Writers get the facts now, without waiting for a matcher that can be
  trusted. When one exists (#206), it can suggest ticks; the writer's own
  ticks stay theirs.
- A fact reworded by a rebuild loses its tick, even if it says the same
  thing. Matching ticks by meaning would need the matcher this decision
  avoids.
- Ticks change the draft's `updated` time, so a ticked brief moves up a list
  sorted by last change.
