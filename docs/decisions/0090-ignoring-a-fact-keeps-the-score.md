# 0090: Ignoring an AI fact does not change the score

**Status:** accepted (2026-12-27). Builds on [0049](0049-fact-checklist.md) and [0074](0074-ai-search-score.md).

## Context

AI answers for a keyword often name products or services the writer's business
does not sell. Those facts stay in the list of things to cover, and an editor
had no way to tell a writer to leave one out. Taking them out of the score was
considered.

## Decision

- **A fact counts whatever the business sells.** The score says how much of what
  AI answers say is in the draft. Which facts to use is for the brief to say. If
  ignoring a fact raised the score, two drafts for one keyword could no longer be
  compared, nor could a draft and the ranking pages.
- **Ignore only sets a fact aside.** It leaves the list of facts to cover and the
  count of suggestions, and goes to an **Ignored** list that says it still counts
  as not covered. **Bring back** undoes it.
- **It is saved on the draft** as `Draft.facts_ignored`, by the fact's text and
  under the same locks as a tick. It goes with a copy and a workspace export, and
  a rebuild keeps it for a fact it keeps word for word. A share link that can edit
  the draft can change it.
- **It is separate from a tick.** An ignored fact the draft covers is shown with
  the covered ones.
- **The scorer never sees it**, so no version changes.
- The public API gives `ignored` on each fact and each point of the AI search
  score, and the MCP tools mark them or list them apart, so an AI agent leaves them out.
- A line of the draft that disagrees with an ignored fact is still shown to
  check, because the line is in the draft either way.

## Consequences

- A draft that rightly leaves facts out has a lower score. Compare it with the
  ranking pages' average, not with 100.
