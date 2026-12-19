"""A draft marked done when the writing is finished (decision 0052). Never part of the score."""

from __future__ import annotations

from datetime import datetime

from ninja import Schema

from accounts.models import Workspace, has_access

from .models import Draft


class DoneOut(Schema):
    at: datetime
    # Who marked it: a person's name, or the share link it came through.
    by: str
    # The draft changed after it was marked done. It stays done.
    edited_since: bool


class DoneIn(Schema):
    done: bool
    # The revision the person saw. Marking a draft that has moved on since is refused, so what is
    # marked done is what was on their screen. Left out by the public API.
    revision: int | None = None


def can_edit_draft(user_id, workspace: Workspace) -> bool:
    """Whether this person may change a brief's draft, and so mark it done or undo it.

    The one place the app and the public API ask. Every member can today; per-workspace roles
    (#195) refuse viewers here.
    """
    return has_access(user_id, workspace)


def who(draft: Draft, shared: bool = False) -> str:
    """Who marked it. A share link is never shown a team member's email address, nor a name
    that is one."""
    if draft.done_by_link_label is not None:
        label = draft.done_by_link_label
        if shared and "@" in label:
            return "A share link"
        return f"Share link: {label}" if label else "A share link"
    name = draft.done_by_name
    if shared and "@" in name:
        return "Someone on the team"
    return name or "Someone on the team"


def person_name(user) -> str:
    """What the team sees for the person who marked it: their name, else their email."""
    return (user.name or user.email) if user is not None else ""


def done_out(draft: Draft | None, shared: bool = False) -> dict | None:
    if draft is None or draft.done_at is None:
        return None
    return {
        "at": draft.done_at,
        "by": who(draft, shared),
        "edited_since": draft.revision != draft.done_revision,
    }
