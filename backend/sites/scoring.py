"""Scoring a site's live pages against their target keywords: the `score_pages` job. See
docs/decisions/0112.

Each page is read as an import reads it, then scored by the scorer against the brief for its
keyword, so the number is the one the editor would show. The page is read first: one that can't
be read never costs a brief. Nothing is made in Briefs.

A page is written as soon as it is done, so a run that is stopped keeps what it finished, and one
picked up again after a crash goes on from there. Stopping a run ends its job; the worker finds out
before its next paid request, or before the next page.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from functools import cache
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from ninja.errors import HttpError

from accounts import access
from accounts.access import Action
from accounts.models import User, Workspace, hold_workspace
from briefs import jobs
from briefs.models import Brief, Job
from engine import BUILDER_VERSION, draftdoc, scorer
from engine import build as engine_build
from engine.extract import extract_draft_html
from engine.fetch import fetch
from usage import budget, record

from . import indexing
from .models import KeywordBrief, Page, PageScore, Site

log = logging.getLogger(__name__)

JOB_KIND = "score_pages"
TURNED_AWAY = "The site blocked OpenOptimize, so this page couldn’t be scored."
FAILED = "Something went wrong scoring this page. Try again."
NO_ACCESS = "The person who started this no longer has access. Start it again."
ACTIVE = (Job.Status.QUEUED, Job.Status.RUNNING)


class Busy(Exception):
    """The site's pages are already being scored."""


class NotAllowed(Exception):
    """The person asking can no longer spend for the workspace."""


class CostsMore(Exception):
    """It could now cost more than was agreed to."""


class _Unscored(Exception):
    """Why one page could not be scored, for people to read."""


@dataclass(frozen=True)
class Wanted:
    page: UUID
    keyword: str


# --- the briefs behind the scores ---------------------------------------------------------


def _spelled(keyword: str) -> str:
    from googledata.keywords import spelled

    return spelled(keyword)


def kept(workspace: Workspace, keyword: str, country: str, language: str) -> dict | None:
    """What was built for this keyword to score a page, if a build now would give the same."""
    found = (
        KeywordBrief.objects.in_workspace(workspace)
        .filter(keyword=_spelled(keyword), country=country, language=language, builder=BUILDER_VERSION)
        .first()
    )
    if found is None or found.data.get("weights") != workspace.score_weights():
        return None
    return found.data


def kept_for(brief: Brief) -> dict | None:
    """The same, for a brief's first build. Not once a person has asked for anything more."""
    asked = brief.also or brief.pages or brief.terms_added or brief.terms_off
    if brief.data is not None or asked or brief.device != "desktop":
        return None
    return kept(brief.workspace, brief.keyword, brief.country, brief.language)


def _of_page(workspace: Workspace, wanted: Wanted, country: str, language: str) -> dict | None:
    """The page's own brief, with whatever people changed in it: what its editor scores by."""
    briefs = Brief.objects.in_workspace(workspace).filter(
        page_id=wanted.page, status=Brief.Status.READY, country=country, language=language
    )
    for id_, keyword in briefs.order_by("-updated", "-id").values_list("id", "keyword"):
        if _spelled(keyword) == _spelled(wanted.keyword):
            return briefs.values_list("data", flat=True).get(id=id_)
    return None


def paid_for(workspace: Workspace, keywords: set[str], country: str, language: str) -> set[str]:
    """Which of these keywords, as `spelled`, have a brief kept from scoring."""
    rows = KeywordBrief.objects.in_workspace(workspace).filter(
        keyword__in=keywords,
        country=country,
        language=language,
        builder=BUILDER_VERSION,
        data__weights=workspace.score_weights(),
    )
    return set(rows.values_list("keyword", flat=True))


def estimate(workspace: Workspace, pages: list[Wanted], country: str, language: str) -> Decimal:
    """The most it can cost: every page from the paid reader, and a build for each keyword that
    has no brief yet."""
    needed = {_spelled(w.keyword): w for w in pages}
    have = paid_for(workspace, set(needed), country, language)
    own = Brief.objects.in_workspace(workspace).filter(
        page_id__in=[w.page for w in pages], status=Brief.Status.READY, country=country, language=language
    )
    by_page = {(page, _spelled(keyword)) for page, keyword in own.values_list("page_id", "keyword")}
    builds = {
        spelled
        for w in pages
        if (spelled := _spelled(w.keyword)) not in have and (w.page, spelled) not in by_page
    }
    return budget.estimate_import() * len(pages) + budget.estimate_build("build_brief", None) * len(builds)


# --- starting and stopping ----------------------------------------------------------------


def latest(workspace: Workspace, site_id) -> Job | None:
    return (
        Job.objects.in_workspace(workspace)
        .filter(kind=JOB_KIND, payload__site_id=str(site_id))
        .order_by("-created")
        .first()
    )


def start(
    workspace: Workspace,
    user: User,
    site_id,
    pages: list[Wanted],
    country: str,
    language: str,
    *,
    agreed: Decimal,
    go_ahead: bool = False,
) -> Job | None:
    """Queue a run. None when the site or the workspace has gone."""
    jobs._clear_finished(workspace, JOB_KIND)
    with transaction.atomic():
        if not hold_workspace(workspace.id):
            return None
        if not access.held_can(user.pk, Action.CHANGE, workspace):
            raise NotAllowed
        # Held against a second start, which then finds this one's job.
        sites = Site.objects.in_workspace(workspace).select_for_update(no_key=True)
        if sites.filter(id=site_id).first() is None:
            return None
        going = latest(workspace, site_id)
        if going is not None and going.status in ACTIVE:
            raise Busy
        most = estimate(workspace, pages, country, language)
        if most > agreed:
            raise CostsMore
        budget.guard(workspace, user.pk, most, go_ahead)
        payload = {
            "site_id": str(site_id),
            "user_id": str(user.pk),
            "country": country,
            "language": language,
            "pages": [[str(w.page), w.keyword] for w in pages],
        }
        job = jobs.enqueue(workspace, JOB_KIND, payload)
        Job.objects.in_workspace(workspace).filter(id=job.id).update(result=_tally(len(pages), 0, 0))
        return job


def stop(workspace: Workspace, site_id) -> None:
    """End the site's run. What it has scored is kept."""
    with transaction.atomic():
        if not hold_workspace(workspace.id):
            return
        going = Job.objects.in_workspace(workspace).filter(
            kind=JOB_KIND, payload__site_id=str(site_id), status__in=ACTIVE
        )
        for job in going.select_for_update().order_by("id"):
            Job.objects.in_workspace(workspace).filter(id=job.id).update(
                status=Job.Status.DONE,
                finished=timezone.now(),
                result={**(job.result or {}), "stopped": True},
            )


def _tally(total: int, done: int, failed: int) -> dict:
    return {"total": total, "done": done, "failed": failed}


# --- the run ------------------------------------------------------------------------------


def run(job: Job) -> None:
    site = Site.objects.in_workspace(job.workspace).filter(id=job.payload["site_id"]).first()
    if site is None:
        return
    country, language = job.payload["country"], job.payload["language"]
    pages = [Wanted(UUID(page), keyword) for page, keyword in job.payload["pages"]]
    # Dealt with by an attempt that was cut short.
    before = PageScore.objects.in_workspace(job.workspace).filter(site_id=site.id, tried__gte=job.created)
    past = dict(before.values_list("page_id", "error"))

    def alive() -> None:
        # Raises once the run was stopped or the job lost, so nothing more is paid for.
        jobs.heartbeat(job)
        if not Site.objects.in_workspace(job.workspace).filter(id=site.id).exists():
            raise jobs.Gone
        if not access.can(job.payload["user_id"], Action.CHANGE, job.workspace):
            raise jobs.JobFailed(NO_ACCESS)

    pace = indexing._paced(job.workspace_id, site.id, site.rate, 0, alive)
    done = failed = 0
    for wanted in pages:
        if wanted.page in past:
            done, failed = done + 1, failed + bool(past[wanted.page])
            continue
        alive()
        found, error = None, ""
        try:
            found = _score(job, wanted, country, language, pace, alive)
        except (jobs.Gone, jobs.LeaseLost, jobs.JobFailed):
            raise
        except _Unscored as e:
            error = str(e)
        except Exception:
            log.exception("Page %s could not be scored", wanted.page)
            error = FAILED
        done, failed = done + 1, failed + bool(error)
        _write(job, site.id, wanted, found, error, _tally(len(pages), done, failed))
        record.flush()


def _score(
    job: Job, wanted: Wanted, country: str, language: str, pace: indexing._Pace, alive: Callable[[], None]
) -> dict:
    address = (
        Page.objects.in_workspace(job.workspace)
        .filter(id=wanted.page)
        .values_list("address", flat=True)
        .first()
    )
    if address is None:
        raise _Unscored(jobs.UNREADABLE)
    # Read and turned into a draft exactly as `jobs.import_page` and the editor do it.
    extract = cache(extract_draft_html)
    with pace():
        source = fetch(
            address, usable=lambda html, url: bool(extract(html, url)), for_import=True, before_paying=alive
        )
    html = extract(source.html, source.final_url or source.url) if source.html else None
    if not html:
        refused = source.error in [f"HTTP {status}" for status in indexing.REFUSALS]
        raise _Unscored(TURNED_AWAY if refused else jobs.UNREADABLE)
    if len(html.encode("utf-8")) > settings.MAX_DRAFT_BYTES:
        raise _Unscored("That page is too long to score.")
    doc = draftdoc.from_html(html)
    data = _of_page(job.workspace, wanted, country, language) or kept(
        job.workspace, wanted.keyword, country, language
    )
    if data is None:
        data = _build(job, wanted.keyword, country, language, alive)
    # An imported draft starts with no SEO title or description, so neither does this.
    return scorer.score_doc(data, doc)


def _build(job: Job, keyword: str, country: str, language: str, alive: Callable[[], None]) -> dict:
    def progress(_message: str) -> None:
        alive()
        record.flush()

    try:
        data = engine_build.build(
            keyword,
            country,
            language,
            weights=job.workspace.score_weights(),
            progress=progress,
            still_wanted=jobs.on_own_connection(alive),
        )
    except engine_build.BuildError as e:
        raise _Unscored(str(e)) from e
    with jobs.leased(job):
        KeywordBrief.objects.in_workspace(job.workspace).update_or_create(
            workspace=job.workspace,
            keyword=_spelled(keyword),
            country=country,
            language=language,
            defaults={"data": data, "builder": data.get("builder", "")},
        )
    return data


def _write(job: Job, site_id, wanted: Wanted, found: dict | None, error: str, tally: dict) -> None:
    from .api import hold, page_held

    now = timezone.now()
    values: dict = {"tried": now, "error": error[:500]}
    if found is not None:
        values |= {
            "keyword": wanted.keyword,
            "score": found["score"],
            "words": found["words"],
            "scorer": found["scorer"],
            "measured": now,
        }
    with jobs.leased(job):
        try:
            hold(job.workspace_id, site_id)
            page_held(job.workspace_id, site_id, wanted.page)
        except HttpError:
            pass  # taken out of the site meanwhile: nothing to write it against
        else:
            PageScore.objects.in_workspace(job.workspace).update_or_create(
                workspace=job.workspace, site_id=site_id, page_id=wanted.page, defaults=values
            )
        jobs._current(job).update(result=tally, locked=now)
