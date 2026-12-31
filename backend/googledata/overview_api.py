"""A site in one line, for All sites and for a site without Search Console. See docs/decisions/0116.
Each number is worked out by the screen it leads to."""

from __future__ import annotations

from uuid import UUID

from django.http import HttpRequest
from ninja import Router, Schema
from ninja.errors import HttpError
from ninja.security import django_auth

from sites.models import DismissedPage

from . import performance, query, sitepages
from .models import Source
from .opportunities_api import found
from .sitepages_api import NumbersOut, SearchOut, _asked, _search

router = Router(auth=django_auth)


class SummaryOut(Schema):
    pages: int
    # How many of them have a content score.
    scored: int
    # The rest is None for someone who may not see figures, and without any.
    search: SearchOut | None
    now: NumbersOut | None
    before: NumbersOut | None
    opportunities: int | None


@router.get("/sites/{site_id}/summary", response=SummaryOut)
def site_summary(request: HttpRequest, site_id: UUID):
    """Over the last 28 final days, beside the 28 before."""
    totals = opportunities = None
    try:
        with query.answering():
            asked = _asked(request, site_id, "28", "previous")
            search = _search(asked, site_id)
            if asked.periods and asked.stand:
                question = performance.Asked(Source.WEB, asked.periods).question()
                said = query.ask(asked.workspace, site_id, question)
                # Unknown when none of the days ever came in, which is not 0.
                totals = said["matched"] if said["days"]["known"][0] else None
                rows, _rate, _estimates = found(asked.workspace, site_id, asked.periods, asked.stand.last)
                own = DismissedPage.objects.in_workspace(asked.workspace).filter(site_id=site_id)
                gone = set(own.values_list("page_id", flat=True))
                opportunities = sum(bool(row.why) and row.id not in gone for row in rows)
            else:
                rows = sitepages.everything(asked.workspace, site_id, None)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    return {
        "pages": len(rows),
        "scored": sum(row.score is not None for row in rows),
        "search": search,
        "now": totals,
        "before": totals["previous"] if totals else None,
        "opportunities": opportunities,
    }
