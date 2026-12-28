"""Starting work on many pages at once: a brief for each, and someone to write them. See
docs/decisions/0114."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from django.db import transaction

from accounts import api as people
from accounts.access import Action, held_can
from accounts.models import BriefAssignment, User, Workspace, hold_workspace
from briefs import jobs
from briefs.models import Brief, Draft
from usage import budget

from . import scoring
from .scoring import CostsMore, NotAllowed, Wanted


class NoWriter(Exception):
    """The person to write them isn't a guest here."""


@dataclass(frozen=True)
class Started:
    built: int
    given: int


def start(
    workspace: Workspace,
    user: User,
    site_id: UUID,
    pages: list[Wanted],
    have: list[UUID],
    country: str,
    language: str,
    *,
    agreed: Decimal,
    go_ahead: bool = False,
    writer: UUID | None = None,
) -> Started | None:
    """Queue a brief for each of `pages`, and give them and the briefs in `have` to `writer`. All or
    none of it. None when the workspace has gone."""
    from .api import hold, page_held

    with transaction.atomic():
        # Decision 0040, rule 1: the workspace, the memberships, the site and pages, then briefs.
        if writer is not None:
            people._hold_both(workspace, user.pk, writer)
            membership = people.guest_membership(workspace, writer)
            if membership is None:
                raise NoWriter
        elif not hold_workspace(workspace.id):
            return None
        else:
            membership = None
        if not held_can(user.pk, Action.CHANGE, workspace):
            raise NotAllowed
        # Held against another start, which then finds these briefs made.
        Workspace.objects.select_for_update(no_key=True).get(id=workspace.id)
        hold(workspace.id, site_id)
        for wanted in sorted(pages, key=lambda w: str(w.page)):
            page_held(workspace.id, site_id, wanted.page)
        begun = Brief.objects.in_workspace(workspace).filter(page_id__in=[w.page for w in pages])
        already = dict(begun.order_by("updated", "id").values_list("page_id", "id"))
        pages = [w for w in pages if w.page not in already]
        if pages:
            most = scoring.estimate(workspace, pages, country, language)
            if most > agreed:
                raise CostsMore
            budget.guard(workspace, user.pk, most, go_ahead)
        made = []
        for wanted in pages:
            brief = Brief.objects.create(
                workspace=workspace,
                keyword=wanted.keyword,
                country=country,
                language=language,
                site_id=site_id,
                page_id=wanted.page,
                created_by=user,
            )
            Draft.objects.create(workspace=workspace, brief=brief)
            jobs.enqueue(workspace, "build_brief", {**jobs.build_payload(brief, user.pk), "batch": True})
            made.append(brief.id)
        if membership is None:
            return Started(len(made), 0)
        old = Brief.objects.in_workspace(workspace).filter(id__in=[*have, *already.values()])
        held = list(old.select_for_update().order_by("id").values_list("id", flat=True))
        theirs = BriefAssignment.objects.filter(workspace=workspace, membership=membership)
        have_it = set(theirs.filter(brief_id__in=held).values_list("brief_id", flat=True))
        BriefAssignment.objects.bulk_create(
            BriefAssignment(workspace=workspace, brief_id=id_, membership=membership)
            for id_ in [*held, *made]
            if id_ not in have_it
        )
        return Started(len(made), len(held) + len(made))
