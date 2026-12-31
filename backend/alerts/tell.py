"""Telling people about alerts by email, Slack and webhook. See docs/decisions/0214.

A run notes what is news for each destination (`news.note`), in the transaction that writes its alerts.
A job then sends all a destination hasn't had as one message: soon after, or when its day's or week's
turn comes (`tick`). News is marked before a message sets off and settled once it went, so neither a
failure nor what happens meanwhile is lost.

Locks: the workspace, the job, a site, then after any alerts the destination, what it was told and a webhook.
"""

from __future__ import annotations

import json
import logging
import smtplib
import socket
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
from ninja.errors import HttpError

from accounts import access, mail
from accounts.access import Action
from accounts.models import User, Workspace, hold_workspace
from briefs import jobs
from briefs.models import Job
from publicapi import webhooks
from publicapi.models import Webhook
from sites import api as sites_api
from sites.models import Site

from . import changes, digest, news, wording
from .models import Destination, Told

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
# What a mail server says, or doesn't, before it has the message.
NOT_SENT = (
    smtplib.SMTPRecipientsRefused,
    smtplib.SMTPSenderRefused,
    smtplib.SMTPAuthenticationError,
    smtplib.SMTPConnectError,
    smtplib.SMTPDataError,
    ConnectionRefusedError,
    socket.gaierror,
    ValueError,
)
CHANGED = "This was changed while it was sending."
STOPPED = "Something went wrong sending the last message."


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
    # What was queued is for how it was. Jobs come first in the lock order.
    queued = _unqueue(workspace, place_id) if place_id else set()
    try:
        # Pointing a place at the site locks it at the end anyway, which is too late: whoever deletes a site
        # takes that first and the places after.
        sites_api.hold(workspace.id, site_id)
    except HttpError:
        raise changes.Gone from None
    site = Site.objects.in_workspace(workspace).get(id=site_id)
    to = _held(workspace, site_id, place_id) if place_id else Destination(workspace=workspace)
    was_kind = to.kind if place_id else ""
    had_digest = to.digest and place_id is not None
    was_on, before, summed = to.on, _clock(to), _summary_clock(to)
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
    _point(workspace, to, given, was_kind)
    to.by, to.base, to.problem, to.tries = user, base[:300], "", 0
    now = timezone.now()
    new = place_id is None or not was_on
    if new or before != _clock(to):
        to.due = next_due(to, now)
    if new or summed != _summary_clock(to) or (to.digest and not had_digest):
        to.digest_due = _next(to, now, to.weekday)
    to.save()
    told = Told.objects.in_workspace(workspace).filter(destination=to)
    if not to.on:
        # Turned on again, it starts from what is new then.
        _forget(told)
        return to
    if to.site_id:
        _forget(told.exclude(alert__site=to.site_id))
    # One that was to be tried again still is, but not one whose time has been changed.
    same = before == _clock(to)
    if (to.when == Destination.When.NOW or (news.JOB_KIND in queued and same)) and told.exclude(
        news=""
    ).exists():
        news.queue(workspace, to.id, now)
    if to.digest and summed == _summary_clock(to) and DIGEST_KIND in queued:
        _queue_digest(workspace, to.id, now)
    return to


def _unqueue(workspace: Workspace, place_id: UUID) -> set[str]:
    """The kinds of job it had."""
    jobs_of = Job.objects.in_workspace(workspace).filter(
        kind__in=(news.JOB_KIND, DIGEST_KIND), status=Job.Status.QUEUED, payload__destination=str(place_id)
    )
    held = dict(jobs_of.select_for_update().order_by("id").values_list("id", "kind"))
    jobs_of.filter(id__in=held).delete()
    return set(held.values())


def _queue_digest(workspace: Workspace, place_id: UUID, at: datetime, tries: int = 0) -> None:
    job = jobs.enqueue(workspace, DIGEST_KIND, {"destination": str(place_id), "tries": tries})
    Job.objects.in_workspace(workspace).filter(id=job.id).update(run_after=at)


def _point(workspace: Workspace, to: Destination, given: dict, was_kind: str) -> None:
    """Where it goes, with nothing left of another kind."""
    K = Destination.Kind
    # One whose person or webhook can get nothing any more can still be turned off.
    if not given["on"] and to.kind == was_kind != K.SLACK:
        if to.kind == K.EMAIL and given["person"] == to.person_id is not None:
            return
        if to.kind == K.WEBHOOK and given["webhook"] == to.webhook_id is not None:
            return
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
    _unqueue(workspace, place_id)
    to = _held(workspace, site_id, place_id)
    _forget(Told.objects.in_workspace(workspace).filter(destination=to))
    to.delete()


def _forget(told: QuerySet[Told]) -> None:
    ids = list(told.select_for_update(of=("self",)).order_by("id").values_list("id", flat=True))
    told.filter(id__in=ids).delete()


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
            _queue_digest(workspace, to.id, now)
        if to.due is None or to.due > now:
            return
        rows.update(due=next_due(to, now))
        if Told.objects.in_workspace(workspace_id).filter(destination=to).exclude(news="").exists():
            news.queue(workspace, to.id, now)


# --- sending -----------------------------------------------------------------------------


class Failed(Exception):
    """It didn't go. The message is for people, and never holds an address."""

    def __init__(self, message: str, again: bool, wait: int = 0, unsure: bool = False) -> None:
        super().__init__(message)
        self.again = again
        self.wait = wait
        # It may have arrived all the same.
        self.unsure = unsure


@dataclass(frozen=True)
class _Claimed:
    to: Destination
    message: wording.Message | None
    # What the message says of each alert, by the row that asked for it.
    said: dict[UUID, str]
    # Those an earlier message may have told already.
    unsure: set[UUID]


def run(job: Job) -> None:
    with jobs.leased(job):
        claimed = _gather(job)
    if claimed is None:
        return
    failed: Failed | None = None
    if claimed.message is not None:
        try:
            send(claimed.to, claimed.message)
        except Failed as e:
            failed = e
    with jobs.leased(job):
        _record(claimed, failed)


def _gather(job: Job) -> _Claimed | None:
    """What it hasn't had that is still so, marked as on its way. An alert someone has dealt with meanwhile
    isn't news."""
    place = job.payload.get("destination")
    rows = Destination.objects.in_workspace(job.workspace_id).filter(id=place, on=True)
    if not rows.select_for_update(no_key=True).exists():
        return None
    same = Job.objects.in_workspace(job.workspace_id).filter(kind=job.kind, payload__destination=place)
    if same.filter(status=Job.Status.RUNNING).exclude(id=job.id).exists():
        # Another worker is sending to it now. What that message lacks goes after it.
        news.queue(job.workspace, UUID(place), timezone.now() + news.TOGETHER)
        return None
    to = rows.select_related("person", "webhook", "workspace", "site").get()
    told = Told.objects.in_workspace(to.workspace).filter(destination=to).exclude(news="")
    ids = list(told.select_for_update().order_by("id").values_list("id", flat=True))
    waiting = list(told.filter(id__in=ids).select_related("alert__site").order_by("id"))
    kept = [r for r in waiting if _still_so(r, to)]
    for row in waiting:
        if row not in kept:
            row.heard = row.alert.over is None and (row.heard or row.sending)
            _settle(row, "")
    told.filter(id__in=[r.id for r in kept]).update(sending=True)
    message = wording.news(to, kept, base_of(to)) if kept else None
    return _Claimed(to, message, {r.id: r.news for r in kept}, {r.id for r in kept if r.sending})


def _still_so(row: Told, to: Destination) -> bool:
    if row.news == Told.News.OVER:
        return row.alert.over is not None
    return news.shown(row.alert) in to.levels


def _settle(row: Told, left: str, sending: bool = False) -> None:
    """Keep what it has heard and what is left to say, or nothing when there is neither."""
    rows = Told.objects.in_workspace(row.workspace_id).filter(id=row.id)
    if row.heard or left:
        rows.update(heard=row.heard, news=left, sending=sending)
    else:
        rows.delete()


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
        jobs.heartbeat(job)
        # Working it out can take minutes. Someone may have turned the place off or changed it since.
        now_is = Destination.objects.in_workspace(to.workspace).filter(id=to.id).first()
        if now_is is None or not _as_it_was(to, now_is):
            failed = Failed(CHANGED, again=False)
        elif message is None:
            if job.payload.get("tries"):
                # What went wrong before was with something there is no more need to send.
                Destination.objects.in_workspace(to.workspace).filter(id=to.id).update(problem="")
            return
        else:
            send(to, message)
    except Failed as e:
        failed = e
    with jobs.leased(job):
        rows = Destination.objects.in_workspace(to.workspace).filter(id=to.id)
        now_is = rows.select_for_update(no_key=True).first()
        if now_is is None:
            return
        same = _as_it_was(to, now_is)
        if failed is None and to.kind == Destination.Kind.WEBHOOK:
            more = message.body
            if not same:
                failed = Failed(CHANGED, again=False)
            elif not webhooks.queue_event(to.workspace, DIGEST_EVENT, None, only=to.webhook, more=more):
                failed = Failed(HOOK_OFF, again=False)
        if failed is None:
            rows.update(sent=timezone.now(), problem="")
        elif same:
            _digest_again(job, str(failed), failed.again, failed.wait)
        elif now_is.on and now_is.digest and _summary_clock(now_is) == _summary_clock(to):
            # It goes elsewhere now, or covers something else. At another time, it waits for that.
            _queue_digest(to.workspace, to.id, timezone.now())


def _as_it_was(to: Destination, now_is: Destination) -> bool:
    kept = _where(now_is) == _where(to) and _summary_clock(now_is) == _summary_clock(to)
    return kept and now_is.site_id == to.site_id and now_is.on and now_is.digest


def _digest_again(job: Job, problem: str, again: bool, wait: int = 0) -> None:
    place, tries = UUID(job.payload["destination"]), job.payload.get("tries", 0)
    Destination.objects.in_workspace(job.workspace_id).filter(id=place).update(problem=problem[:300])
    if again and tries < len(WAITS):
        later = timedelta(seconds=min(max(WAITS[tries], wait), LONGEST_WAIT))
        _queue_digest(job.workspace, place, timezone.now() + later, tries + 1)


def on_digest_failed(job: Job) -> None:
    rows = Destination.objects.in_workspace(job.workspace_id).filter(id=job.payload.get("destination"))
    if rows.filter(on=True, digest=True).select_for_update(no_key=True).exists():
        _digest_again(job, STOPPED, again=True)


def base_of(to: Destination) -> str:
    # Without a set address, the one the person who saved it had this app open at.
    return mail.install_address() if settings.CSRF_TRUSTED_ORIGINS or not to.base else to.base


def _where(to: Destination) -> tuple:
    return to.kind, to.person_id, to.webhook_id, to.address_sealed


def _clock(to: Destination) -> tuple:
    return to.when, to.hour, to.weekday, to.zone


def _summary_clock(to: Destination) -> tuple:
    """When the weekly summary goes. How often alerts do is nothing to it."""
    return to.hour, to.weekday, to.zone


def _record(claimed: _Claimed, failed: Failed | None) -> None:
    to = claimed.to
    rows = Destination.objects.in_workspace(to.workspace).filter(id=to.id)
    now_is = rows.select_for_update(no_key=True).first()
    if now_is is None:
        return
    told = Told.objects.in_workspace(to.workspace).filter(destination=to, id__in=claimed.said)
    held = list(told.select_for_update(of=("self",)).select_related("alert").order_by("id"))
    moved = _where(now_is) != _where(to) or _clock(now_is) != _clock(to)
    if failed is None and claimed.message is not None and to.kind == Destination.Kind.WEBHOOK:
        if not now_is.on or _where(now_is) != _where(to):
            failed = Failed(CHANGED, again=False)
        # In this transaction, so it is queued just when its news is told. It has tries of its own.
        elif not webhooks.queue_event(to.workspace, EVENT, None, only=to.webhook, more=claimed.message.body):
            failed = Failed(HOOK_OFF, again=False)
    left = _heard(claimed, held, failed)
    if failed is None:
        if claimed.message is not None:
            rows.update(sent=timezone.now(), problem="", tries=0)
        elif now_is.tries:
            # What couldn't be sent for a while needn't be any more.
            rows.update(problem="", tries=0)
        if left and now_is.on and now_is.when == Destination.When.NOW:
            news.queue(to.workspace, to.id, timezone.now() + news.TOGETHER)
    elif moved:
        # It goes elsewhere now, or at another time, and this says nothing about that.
        if left and now_is.on and (now_is.when == Destination.When.NOW or _clock(now_is) == _clock(to)):
            news.queue(to.workspace, to.id, timezone.now())
    elif now_is.on:
        _again(now_is, str(failed), failed.again, failed.wait)


def _heard(claimed: _Claimed, held: list[Told], failed: Failed | None) -> bool:
    """Settle what the message said, and what has happened since. Whether there is more to say."""
    N = Told.News
    more = False
    for row in held:
        said, since = claimed.said[row.id], row.news
        unsure = failed is not None and (failed.unsure or row.id in claimed.unsure)
        if failed is None:
            left = since if since != said else ""
            # One that ended without that being news has nothing more to hear.
            row.heard = said == N.NEW and (row.alert.over is None or bool(left))
        elif unsure or since == said:
            # It may have heard, so it is told what came of it.
            left = since
        else:
            # It heard nothing, so the two cancel out, as they would have before it was sent. An end is
            # still news to one that had heard before.
            left = N.OVER if since == N.OVER and row.heard else ""
        _settle(row, left, sending=unsure)
        more |= bool(left)
    return more


def _again(to: Destination, problem: str, again: bool, wait: int = 0) -> None:
    """Say what went wrong and, if it may pass, queue another try."""
    tries = to.tries + 1
    again = again and tries <= len(WAITS)
    rows = Destination.objects.in_workspace(to.workspace_id).filter(id=to.id)
    rows.update(problem=problem[:300], tries=tries if again else 0)
    if again:
        later = timedelta(seconds=min(max(WAITS[tries - 1], wait), LONGEST_WAIT))
        news.queue(Workspace(id=to.workspace_id), to.id, timezone.now() + later)


def on_failed(job: Job) -> None:
    """The job itself stopped, such as when the worker was lost twice. Its news is still there."""
    rows = Destination.objects.in_workspace(job.workspace_id).filter(
        id=job.payload.get("destination"), on=True
    )
    to = rows.select_for_update(no_key=True).first()
    if (
        to is not None
        and Told.objects.in_workspace(job.workspace_id).filter(destination=to).exclude(news="").exists()
    ):
        _again(to, STOPPED, again=True)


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


def send(to: Destination, message: wording.Message, *, test: bool = False) -> None:
    """Send one message, or raise `Failed`. Never inside a transaction. A webhook's is only checked:
    its caller queues it."""
    if why := stopped(to):
        raise Failed(why, again=False)
    if to.kind == Destination.Kind.EMAIL:
        _email(to.person, message)
    elif to.kind == Destination.Kind.SLACK:
        _slack(to, message, test)


def _email(person: User, message: wording.Message) -> None:
    try:
        mail.send(EmailMessage(message.subject, wording.as_email(message), to=[person.email]), "alerts")
    except mail.MailFailed as e:
        raise Failed(
            MAIL_FAILED, again=not _for_good(e.__cause__), unsure=not isinstance(e.__cause__, NOT_SENT)
        ) from None


def _for_good(cause: BaseException | None) -> bool:
    """Whether the mail server would say the same again. An answer in the 400s means not now: a full
    mailbox, or a server that makes strangers wait."""
    if isinstance(cause, smtplib.SMTPRecipientsRefused):
        return all(code >= 500 for code, _ in cause.recipients.values())
    if isinstance(cause, smtplib.SMTPDataError | smtplib.SMTPSenderRefused):
        return cause.smtp_code >= 500
    return isinstance(cause, ValueError)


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


def _still_there(to: Destination, test: bool) -> Callable[[], bool]:
    rows = Destination.objects.in_workspace(to.workspace).filter(id=to.id, address_sealed=to.address_sealed)
    # A test is for one that is off too.
    return (rows if test else rows.filter(on=True)).exists


def _slack(to: Destination, message: wording.Message, test: bool) -> None:
    address = to.unseal()
    if address is None:
        raise Failed(UNREADABLE, again=False)
    body = json.dumps(wording.as_slack(message)).encode()
    headers = {"Content-Type": "application/json", "User-Agent": webhooks.USER_AGENT}
    try:
        # The guarded sender: it looks the host up, refuses private networks and follows no redirect.
        said = webhooks._post(address, body, headers, _still_there(to, test))
    except webhooks.TurnedOff:
        raise Failed(CHANGED, again=False) from None
    except webhooks.Refused:
        raise Failed("Slack couldn't be reached.", again=True) from None
    except TimeoutError:
        raise Failed("Slack took too long to answer.", again=True, unsure=True) from None
    except (httpx.HTTPError, OSError) as e:
        raise Failed(
            f"Slack couldn't be reached ({type(e).__name__}).",
            again=True,
            unsure=not isinstance(e, httpx.ConnectError | httpx.ConnectTimeout),
        ) from None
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


TEST_EVERY = timedelta(seconds=10)
# From one workspace in a minute, whatever the place.
TESTS = 10


def _may_test(to: Destination) -> bool:
    """A test goes to someone's inbox and holds a web thread while it is sent."""
    now = timezone.now()
    places = Destination.objects.in_workspace(to.workspace)
    if places.filter(tested__gt=now - timedelta(minutes=1)).count() >= TESTS:
        return False
    ready = Q(tested=None) | Q(tested__lte=now - TEST_EVERY)
    return places.filter(ready, id=to.id).update(tested=now) == 1


def test(to: Destination) -> str:
    """Send a test now. Says what went wrong, or nothing. Never inside a transaction."""
    sites = Site.objects.in_workspace(to.workspace)
    site = to.site or sites.order_by("-is_default", "created", "id").first()
    if site is None:
        return "Add a site first."
    if not _may_test(to):
        return "A test was sent a moment ago. Wait a little before the next."
    message = wording.test(to, site, base_of(to))
    try:
        send(to, message, test=True)
    except Failed as e:
        return str(e)
    if to.kind == Destination.Kind.WEBHOOK and not webhooks.queue_event(
        to.workspace, EVENT, None, only=to.webhook, more=message.body
    ):
        return HOOK_OFF
    return ""
