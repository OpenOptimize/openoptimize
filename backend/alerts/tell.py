"""Telling people about alerts by email, Slack and webhook. See docs/decisions/0214.

A run notes what is news for each destination (`news.note`), in the transaction that writes its alerts.
A job then sends all a destination hasn't had as one message: soon after, or when its day's or week's
turn comes (`tick`). What was sent is deleted only once it went, so a failure loses nothing.

Locks: the workspace, the job, then after any alerts the destination, its untold news and a webhook.
"""

from __future__ import annotations

import json
import logging
import smtplib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import urlsplit
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from django.conf import settings
from django.core.mail import EmailMessage
from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from accounts import access, mail
from accounts.access import Action
from accounts.models import User, Workspace, hold_workspace
from briefs import jobs
from briefs.models import Job
from publicapi import webhooks
from publicapi.models import Webhook
from sites.models import Site

from . import changes, digest, news, wording
from .models import Destination, Untold

log = logging.getLogger(__name__)

EVENT = "alerts.changed"
DIGEST_EVENT = "summary.ready"
DIGEST_KIND = "tell_digest"
# Waits between tries, in seconds, as for webhooks.
WAITS = webhooks.BACKOFF
LONGEST_WAIT = 24 * 3600
# https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/
SLACK_HOSTS = ("hooks.slack.com", "hooks.slack-gov.com")

BAD_SLACK = "That isn't a Slack address. It starts with https://hooks.slack.com/"
MAKER_LEFT = "The person who set this up can no longer see alerts. Save it again to start it."
PERSON_LEFT = "This person can no longer see alerts."
HOOK_OFF = "This webhook is turned off."
HOOK_LEFT = "The person who made this webhook can no longer see alerts. Make a new one."
UNREADABLE = "The Slack address can't be read any more. Paste it again."
NO_MAIL = "Email isn't set up on this server."
MAIL_FAILED = "The mail server didn't take the message."
TURNED_OFF = "This was turned off."


# --- setting them up -------------------------------------------------------------------


def people(workspace: Workspace) -> list[User]:
    """Those who can see alerts here, by email."""
    of = User.objects.filter(is_active=True, memberships__organisation_id=workspace.organisation_id)
    everyone = of.filter(memberships__suspended=None).distinct().order_by("email", "id")
    return [person for person in everyone if access.can(person.id, Action.MANAGE, workspace)]


def save(
    workspace: Workspace, site_id: UUID, place_id: UUID | None, given: dict, user: User, base: str
) -> Destination:
    """Add one, or change it. Call it in a transaction that holds the workspace. Raises `changes.Gone` or
    `changes.Refused`."""
    site = Site.objects.in_workspace(workspace).filter(id=site_id).first()
    if site is None:
        raise changes.Gone
    to = Destination(workspace=workspace) if place_id is None else _held(workspace, site_id, place_id)
    was_on, before = to.on, (to.when, to.hour, to.weekday, to.zone)
    to.site = None if given["all_sites"] else site
    to.kind = given["kind"]
    to.name = wording.one_line(given["name"])
    to.levels = [level for level in wording.LEVELS if level in given["levels"]]
    to.digest = given["digest"]
    if not to.levels and not to.digest:
        raise changes.Refused("Choose which alerts to send, or a weekly summary.")
    to.on, to.when, to.hour, to.weekday = given["on"], given["when"], given["hour"], given["weekday"]
    try:
        ZoneInfo(given["zone"])
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise changes.Refused("Unknown time zone.") from None
    to.zone = given["zone"]
    _point(workspace, to, given)
    to.by, to.base, to.problem, to.tries = user, base[:300], "", 0
    now = timezone.now()
    if place_id is None or not was_on or before != (to.when, to.hour, to.weekday, to.zone):
        to.due, to.digest_due = next_due(to, now), _next(to, now, to.weekday)
    to.save()
    waiting = Untold.objects.in_workspace(workspace).filter(destination=to)
    if not to.on:
        # Turned on again, it starts from what is new then.
        _forget(waiting)
    elif to.when == Destination.When.NOW and waiting.exists():
        news.queue(workspace, to.id, now)
    return to


def _point(workspace: Workspace, to: Destination, given: dict) -> None:
    """Where it goes, with nothing left of another kind."""
    K = Destination.Kind
    if to.kind != K.SLACK:
        to.address_sealed = ""
    elif given["address"].strip():
        try:
            to.seal(check_slack(given["address"]))
        except ValueError as e:
            raise changes.Refused(str(e)) from None
    elif not to.address_sealed:
        raise changes.Refused("Paste the Slack address.")
    to.person = None
    if to.kind == K.EMAIL:
        to.person = next((p for p in people(workspace) if p.id == given["person"]), None)
        if to.person is None:
            raise changes.Refused("Choose someone who can see alerts.")
    to.webhook = None
    if to.kind == K.WEBHOOK:
        hooks = Webhook.objects.in_workspace(workspace).filter(revoked=None, id=given["webhook"])
        to.webhook = hooks.first()
        if to.webhook is None:
            raise changes.Refused("Choose a webhook that is on.")


def remove(workspace: Workspace, site_id: UUID, place_id: UUID) -> None:
    to = _held(workspace, site_id, place_id)
    _forget(Untold.objects.in_workspace(workspace).filter(destination=to))
    to.delete()


def _forget(waiting: QuerySet[Untold]) -> None:
    ids = list(waiting.select_for_update().order_by("id").values_list("id", flat=True))
    waiting.filter(id__in=ids).delete()


def _held(workspace: Workspace, site_id: UUID, place_id: UUID) -> Destination:
    rows = Destination.objects.in_workspace(workspace).filter(Q(site=site_id) | Q(site=None), id=place_id)
    to = rows.select_for_update(no_key=True).first()
    if to is None:
        raise changes.Gone
    return to


# --- when --------------------------------------------------------------------------------


def next_due(to: Destination, now: datetime) -> datetime | None:
    """The next time its clock shows its hour, on its day for a weekly one."""
    if to.when == Destination.When.NOW:
        return None
    return _next(to, now, to.weekday if to.when == Destination.When.WEEKLY else None)


def _next(to: Destination, now: datetime, weekday: int | None) -> datetime:
    zone = ZoneInfo(to.zone)
    today = now.astimezone(zone).date()
    for ahead in range(9):
        day = today + timedelta(days=ahead)
        at = datetime(day.year, day.month, day.day, to.hour, tzinfo=zone).astimezone(now.tzinfo)
        if at > now and (weekday is None or day.weekday() == weekday):
            return at
    raise AssertionError("a week has every day in it")


def tick() -> None:
    """Queue what is due. One of the worker's housekeeping tasks."""
    due = Destination.objects.filter(_due(timezone.now()), on=True)
    for row_id, workspace_id in list(due.order_by("due", "id").values_list("id", "workspace_id")):
        try:
            _turn(row_id, workspace_id)
        except Exception as e:
            log.error("Could not queue alerts for destination %s: %s", row_id, type(e).__name__)


def _due(now: datetime) -> Q:
    return Q(due__lte=now) | Q(digest=True, digest_due__lte=now)


def _turn(row_id: UUID, workspace_id: UUID) -> None:
    with transaction.atomic():
        # Never waited for: this runs on the thread that builds briefs.
        if not hold_workspace(workspace_id, wait=False):
            return
        rows = Destination.objects.in_workspace(workspace_id).filter(id=row_id)
        now = timezone.now()
        to = rows.filter(_due(now), on=True).select_for_update(skip_locked=True, no_key=True).first()
        if to is None:
            return
        workspace = Workspace(id=workspace_id)
        if to.digest and to.digest_due and to.digest_due <= now:
            rows.update(digest_due=_next(to, now, to.weekday))
            jobs.enqueue(workspace, DIGEST_KIND, {"destination": str(to.id), "tries": 0})
        if to.due is None or to.due > now:
            return
        rows.update(due=next_due(to, now))
        if Untold.objects.in_workspace(workspace_id).filter(destination=to).exists():
            news.queue(workspace, to.id, now)


# --- sending -----------------------------------------------------------------------------


class Failed(Exception):
    """It didn't go. The message is for people, and never holds an address."""

    def __init__(self, message: str, again: bool, wait: int = 0) -> None:
        super().__init__(message)
        self.again = again
        self.wait = wait


@dataclass(frozen=True)
class _Claimed:
    to: Destination
    message: wording.Message | None
    rows: list[UUID]


def run(job: Job) -> None:
    rows = Destination.objects.in_workspace(job.workspace_id).select_related("person", "webhook", "workspace")
    to = rows.filter(id=job.payload.get("destination"), on=True).first()
    if to is None:
        return
    claimed = _gather(to)
    failed: Failed | None = None
    if claimed.message is not None:
        jobs.heartbeat(job)
        try:
            send(to, claimed.message)
        except Failed as e:
            failed = e
    with jobs.leased(job):
        _record(to, claimed, failed)


def _gather(to: Destination) -> _Claimed:
    """What it hasn't had that is still so. An alert someone has dealt with meanwhile isn't news."""
    waiting = Untold.objects.in_workspace(to.workspace).filter(destination=to)
    rows = list(waiting.select_related("alert__site").order_by("id"))
    kept = [r for r in rows if r.news == Untold.News.OVER or news.shown(r.alert) in to.levels]
    kept = [r for r in kept if r.news == Untold.News.NEW or r.alert.over is not None]
    message = wording.news(to, kept, base_of(to)) if kept else None
    return _Claimed(to, message, [r.id for r in rows])


def run_digest(job: Job) -> None:
    """Work out one place's weekly summary and send it."""
    rows = Destination.objects.in_workspace(job.workspace_id).select_related("person", "webhook", "workspace")
    to = rows.filter(id=job.payload.get("destination"), on=True, digest=True).first()
    if to is None:
        return
    message, failed = None, None
    try:
        if why := stopped(to):
            raise Failed(why, again=False)
        sites = Site.objects.in_workspace(to.workspace)
        if to.site_id is not None:
            sites = sites.filter(id=to.site_id)
        order = list(sites.order_by("name", "id"))
        message = digest.message(to, order, base_of(to), timezone.now(), lambda: jobs.heartbeat(job))
        if message is None:
            return
        jobs.heartbeat(job)
        send(to, message)
    except Failed as e:
        failed = e
    with jobs.leased(job):
        now_is = Destination.objects.in_workspace(to.workspace).filter(id=to.id)
        if now_is.select_for_update(no_key=True).first() is None:
            return
        if failed is None:
            if to.kind == Destination.Kind.WEBHOOK:
                webhooks.queue_event(to.workspace, DIGEST_EVENT, None, only=to.webhook, more=message.body)
            now_is.update(sent=timezone.now(), problem="")
            return
        now_is.update(problem=str(failed)[:300])
        tries = job.payload.get("tries", 0)
        if failed.again and tries < len(WAITS):
            wait = min(max(WAITS[tries], failed.wait), LONGEST_WAIT)
            again = jobs.enqueue(to.workspace, DIGEST_KIND, job.payload | {"tries": tries + 1})
            at = timezone.now() + timedelta(seconds=wait)
            Job.objects.in_workspace(to.workspace).filter(id=again.id).update(run_after=at)


def base_of(to: Destination) -> str:
    # Without a set address, the one the person who saved it had this app open at.
    return mail.install_address() if settings.CSRF_TRUSTED_ORIGINS or not to.base else to.base


def _record(to: Destination, claimed: _Claimed, failed: Failed | None) -> None:
    rows = Destination.objects.in_workspace(to.workspace).filter(id=to.id)
    now_is = rows.select_for_update(no_key=True).first()
    if now_is is None:
        return
    if failed is None:
        told = Untold.objects.in_workspace(to.workspace).filter(destination=to, id__in=claimed.rows)
        ids = list(told.select_for_update().order_by("id").values_list("id", flat=True))
        told.filter(id__in=ids).delete()
        if claimed.message is not None:
            if to.kind == Destination.Kind.WEBHOOK:
                # In this transaction, so it is queued just when its news is told. It has tries of its own.
                webhooks.queue_event(to.workspace, EVENT, None, only=to.webhook, more=claimed.message.body)
            rows.update(sent=timezone.now(), problem="", tries=0)
        return
    tries = now_is.tries + 1
    again = failed.again and tries <= len(WAITS)
    rows.update(problem=str(failed)[:300], tries=tries if again else 0)
    if again and now_is.on:
        wait = min(max(WAITS[tries - 1], failed.wait), LONGEST_WAIT)
        news.queue(to.workspace, to.id, timezone.now() + timedelta(seconds=wait))


def stopped(to: Destination) -> str:
    """Why nothing may be sent there, if so. Asked every time, as someone's access can end."""
    K = Destination.Kind
    if not access.can(to.by_id, Action.MANAGE, to.workspace):
        return MAKER_LEFT
    if to.kind == K.EMAIL:
        if to.person_id is None or not access.can(to.person_id, Action.MANAGE, to.workspace):
            return PERSON_LEFT
        return "" if settings.MAIL_CONFIGURED else NO_MAIL
    if to.kind == K.WEBHOOK:
        if to.webhook is None or to.webhook.revoked is not None:
            return HOOK_OFF
        return "" if access.can(to.webhook.created_by_id, Action.MANAGE, to.workspace) else HOOK_LEFT
    return ""


def send(to: Destination, message: wording.Message) -> None:
    """Send one message, or raise `Failed`. Never inside a transaction. A webhook's is only checked:
    its caller queues it."""
    if why := stopped(to):
        raise Failed(why, again=False)
    if to.kind == Destination.Kind.EMAIL:
        _email(to.person, message)
    elif to.kind == Destination.Kind.SLACK:
        _slack(to, message)


def _email(person: User, message: wording.Message) -> None:
    try:
        mail.send(EmailMessage(message.subject, wording.as_email(message), to=[person.email]), "alerts")
    except mail.MailFailed as e:
        refused = isinstance(e.__cause__, smtplib.SMTPRecipientsRefused | ValueError)
        raise Failed(MAIL_FAILED, again=not refused) from None


def check_slack(address: str) -> str:
    """The address as it is kept. Raises `ValueError` with what to do."""
    address = address.strip()
    try:
        webhooks.check_url(address)
        parts = urlsplit(address)
    except (webhooks.Refused, ValueError):
        raise ValueError(BAD_SLACK) from None
    plain = parts.scheme == "https" and parts.port in (None, 443) and not parts.query and not parts.fragment
    if parts.hostname not in SLACK_HOSTS or not plain or len(parts.path.strip("/").split("/")) < 3:
        raise ValueError(BAD_SLACK)
    return address


def _still_on(to: Destination) -> Callable[[], bool]:
    rows = Destination.objects.in_workspace(to.workspace)
    return rows.filter(id=to.id, on=True, address_sealed=to.address_sealed).exists


def _slack(to: Destination, message: wording.Message) -> None:
    address = to.unseal()
    if address is None:
        raise Failed(UNREADABLE, again=False)
    body = json.dumps(wording.as_slack(message)).encode()
    headers = {"Content-Type": "application/json", "User-Agent": webhooks.USER_AGENT}
    try:
        # The guarded sender: it looks the host up, refuses private networks and follows no redirect.
        said = webhooks._post(address, body, headers, _still_on(to))
    except webhooks.TurnedOff:
        raise Failed(TURNED_OFF, again=False) from None
    except webhooks.Refused:
        raise Failed("Slack couldn't be reached.", again=True) from None
    except TimeoutError:
        raise Failed("Slack took too long to answer.", again=True) from None
    except (httpx.HTTPError, OSError) as e:
        raise Failed(f"Slack couldn't be reached ({type(e).__name__}).", again=True) from None
    if said.status_code == 200:
        return
    if said.status_code == 429:
        wait = said.headers.get("Retry-After", "")
        raise Failed("Slack asked to slow down.", again=True, wait=int(wait) if wait.isdecimal() else 0)
    if said.status_code >= 500:
        raise Failed(f"Slack had a problem ({said.status_code}).", again=True)
    raise Failed(
        f"Slack refused it ({said.status_code}). The address may have been removed there. Paste a new one.",
        again=False,
    )


def test(to: Destination) -> str:
    """Send a test now. Says what went wrong, or nothing. Never inside a transaction."""
    sites = Site.objects.in_workspace(to.workspace)
    site = to.site or sites.order_by("-is_default", "created", "id").first()
    if site is None:
        return "Add a site first."
    message = wording.test(to, site, base_of(to))
    try:
        send(to, message)
    except Failed as e:
        return str(e)
    if to.kind == Destination.Kind.WEBHOOK and not webhooks.queue_event(
        to.workspace, EVENT, None, only=to.webhook, more=message.body
    ):
        return HOOK_OFF
    return ""
