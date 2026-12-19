# 0052: Mark a draft done

**Status:** accepted (2026-12-20). Refs #238.

## Context

A team needs to say a draft is finished, and to filter the briefs list by it.
Several things had to be settled: where the state lives, what "edited since
done" means without a clock, who may change it, what a share link may do, and
how it reaches webhooks and the API.

## Decision

- **Done is a state of the draft, not of the brief.** `Draft` gets `done_at`,
  `done_revision`, `done_by_name` and `done_by_link_label`. Nothing else changes: it
  is never read by the scorer, so done never changes the score. Only a brief
  that is ready can be marked done.
- **"Edited since done" compares revisions.** Marking done records the draft's
  revision. The draft counts as edited since when its revision is no longer
  that one. No clock is used. Editing keeps it done. Marking it done again
  after an edit starts again from now, and marking a draft already done at
  its current revision changes nothing and sends nothing.
- **Marking done is not an edit.** The fields are written by an update that
  leaves the draft's last-edited time and revision alone, so the list's sort
  by last edited and an open tab's next save are not disturbed.
- **Who marked it is kept as text, never a foreign key.** A person is kept
  as their name, or their email when they have no name, at the time. A share
  link is kept as its label. A foreign key to the user or the link would
  make deleting either write to the draft row without its lock, or take a
  lock on the account at commit that runs against decision 0040's order
  (a member's removal holds the account, then waits for webhooks). Text has
  neither problem and survives the person leaving. A share link is shown
  "Share link: Kim", and never a team member's email address, nor a name
  that is one: it reads "Someone on the team" instead.
- **One edit check.** `briefs.done.can_edit_draft(user_id, workspace)` is the
  only place the app and the public API ask whether someone may mark a draft
  done. Today every member can. Per-workspace roles (#195) refuse viewers
  there and nowhere else. It is asked again once the brief is held, so a
  member removed or a token revoked while the request waited changes
  nothing. A share link needs `can_edit`, checked under the link's lock; a
  view-only link sees the status and has no button.
- **Marking is refused for a draft that moved on.** The editor sends the
  revision it saved and is showing, and a draft at another revision answers
  409 with a plain message, so what is marked done is what the person saw.
  The editor also saves first, and does not mark a draft whose save failed.
  Undoing needs no revision. The public API sends none.
- **Routes.** `PUT /api/briefs/{id}/done`, `PUT /api/shared/{token}/done` and
  `PUT /api/v1/briefs/{id}/done`, each with `{"done": true|false}`. The state is
  also `done` on the draft, on a brief's list row, on the shared view and on
  the public API's brief summary: `{at, by, edited_since}` or null.
- **List.** `state=done` shows ready briefs whose draft is done, in the app and
  in the public API, and the counts carry `done`. A done brief is still under
  All and Ready, and the stage in the row reads Done, ahead of At target and
  With writer, but never hides Building, Choose pages or Failed.
- **Locks.** A write holds the workspace, then the brief (and share link),
  then the draft, the order every write takes (decisions 0038 and 0040). The
  `draft.done` webhook is queued in the same transaction, only when the state
  changes to done. Undoing sends no event.
- **Webhook.** `draft.done`, with the brief in the usual body. It is offered
  as a choice when adding a webhook and is off unless chosen.
- **MCP.** A `set_done` tool, and `done` in `get_brief` and `list_briefs`.
- **Workspace export.** The draft's done columns are written with its others
  (decision 0049 does the same for ticks). A share link's label is the text
  the team already sees in the export.

## Consequences

- A team can see at a glance which drafts are finished, and filter for them.
- Done is a label the team sets by hand. Nothing is checked: a draft below
  its target can be marked done.
- A public API request already past the token check when the token is revoked
  can still finish. The check is repeated under the brief's lock, which
  narrows the window; like the API's other writes it is not closed.
- Approval flows, client sign-off and publishing (#77) are not covered, and
  would build on this state rather than replace it.
- Removing or deleting someone keeps the draft done, with their name still on it.
