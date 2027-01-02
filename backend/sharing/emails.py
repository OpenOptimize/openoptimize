"""A report's link, sent by email every week or month. See docs/decisions/0234.

An email holds the link and nothing it shows, so the link's password, end date and off switch all
still count."""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from email.policy import SMTP
from uuid import UUID

from django.conf import settings
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.mail import EmailMessage
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone
from ninja import Field, Schema
from ninja.errors import HttpError

from accounts import mail
from accounts.models import hold_workspace
from briefs import schedules

from .models import LinkEmail, SiteLink
from .reports import stored

JOB_KIND = "email_report"
# Looked at each day. Which day it goes is the row's to say.
EVERY = timedelta(days=1)
SALT = "sharing.emails.stop"
MOST = 10

NOT_SET_UP = "Email isn’t set up on this server."
NO_ADDRESS = "Email needs this server’s own URL. Set DJANGO_CSRF_TRUSTED_ORIGINS."
FIXED = (
    "Snapshot reports never change, so they can’t be emailed on a schedule. Switch the report to Live first."
)
NOT_A_REPORT = "Only a link to a report can be sent on a schedule."
UNREADABLE = (
    "This report was saved in a different version of OpenOptimize, so it can’t be "
    "opened here. Open it in the app to fix it."
)
NO_TOKEN = "This link can’t be shown any more. Create a new one."


class EmailIn(Schema):
    to: list[str] = Field(min_length=1, max_length=MOST)
    every: LinkEmail.Every
    # Monday is 1, or the day of the month. No later than the 28th, which every month has.
    day: int = Field(ge=1, le=28)


def why_not() -> str:
    """Why nothing can be sent from here, or nothing."""
    if not settings.MAIL_CONFIGURED:
        return NOT_SET_UP
    # The worker has no request to read the address from.
    return "" if settings.CSRF_TRUSTED_ORIGINS else NO_ADDRESS


def next_day(every: str, day: int, after: date) -> date:
    """The first such day after this one."""
    if every == LinkEmail.Every.WEEK:
        return after + timedelta(days=(day - after.isoweekday() - 1) % 7 + 1)
    if day > after.day:
        return after.replace(day=day)
    return (after.replace(day=1) + timedelta(days=calendar.monthrange(after.year, after.month)[1])).replace(
        day=day
    )


def today() -> date:
    return timezone.now().date()


def _addresses(given: list[str]) -> list[str]:
    found: dict[str, str] = {}
    for address in (one.strip() for one in given):
        try:
            # Django's own check lets a few through inside quotes, and no mail can be sent to them.
            if not address.isprintable():
                raise ValidationError("unprintable")
            validate_email(address)
        except ValidationError:
            raise HttpError(400, f"“{address[:80]}” isn’t an email address.") from None
        found.setdefault(address.casefold(), address)
    return list(found.values())


def put(link: SiteLink, given: EmailIn | None, *, new: bool = False) -> None:
    """Set who gets a link and when, or stop. Called with the workspace and the link held."""
    # Held, so what someone stops or the worker sends in between isn't undone.
    rows = LinkEmail.objects.in_workspace(link.workspace_id).select_for_update()
    was = None if new else rows.filter(link=link).first()
    if given is None:
        if was:
            # Kept for as long as the link is, with who asked not to get them.
            schedules.drop(link.workspace_id, JOB_KIND, was.id)
            was.to, was.trouble = [], ""
            was.save(update_fields=["to", "trouble"])
        return
    if link.report is None:
        raise HttpError(400, NOT_A_REPORT)
    to = _addresses(given.to)
    if given.every == LinkEmail.Every.WEEK and given.day > 7:
        raise HttpError(400, "Choose a day of the week.")
    same = was is not None and (was.every, was.day, was.to) == (given.every, given.day, to)
    if same:
        return
    if link.report.fixed:
        raise HttpError(400, FIXED)
    if why := why_not():
        raise HttpError(409, why)
    row = was or LinkEmail(workspace_id=link.workspace_id, link=link)
    # Someone who asked not to get them isn't put back by whoever sends them.
    if left := [address for address in to if address.casefold() in row.stopped]:
        raise HttpError(400, f"{', '.join(left)} unsubscribed from these emails.")
    if was is None or not was.to or (was.every, was.day) != (given.every, given.day):
        row.next_on = next_day(given.every, given.day, today())
    row.to, row.every, row.day, row.trouble = to, given.every, given.day, ""
    row.save(update_fields=["to", "every", "day", "trouble", "next_on"] if was else None)
    schedules.add(link.workspace, JOB_KIND, row.id)


def said(link: SiteLink) -> dict | None:
    """What the people here are told about it."""
    row = getattr(link, "email", None)
    if row is None or not (row.to or row.stopped):
        return None
    return {
        "to": row.to,
        "every": row.every,
        "day": row.day,
        "next_on": row.next_on,
        "sent_at": row.sent_at,
        "stopped": len(row.stopped),
        "trouble": row.trouble,
    }


def run(job) -> None:
    """Send what is due today. The day is moved on before anything is sent, so nothing that goes
    wrong half way sends the same email twice. An email missed is better than one sent again."""
    row_id = UUID(job.payload["subject"])
    with transaction.atomic():
        if not hold_workspace(job.workspace_id):
            return
        rows = LinkEmail.objects.in_workspace(job.workspace_id)
        row = (
            rows.select_for_update(of=("self",))
            .select_related("link__site", "link__report")
            .filter(id=row_id)
            .first()
        )
        if row is None:
            # Its link, report or site was deleted.
            schedules.drop(job.workspace_id, JOB_KIND, row_id)
            return
        link = row.link
        if link.revoked:
            schedules.drop(job.workspace_id, JOB_KIND, row_id)
            row.delete()
            return
        if row.next_on > today():
            return
        if not row.to or (link.ends and link.ends <= timezone.now()):
            # Moved on all the same, so a link given longer goes out on its day and not at once.
            row.next_on = next_day(row.every, row.day, today())
            row.save(update_fields=["next_on"])
            return
        why = why_not() or _why_not_this(link)
        row.next_on, row.trouble = next_day(row.every, row.day, today()), why
        row.save(update_fields=["next_on", "trouble"])
        messages = [] if why else [_message(row, address) for address in row.to]
    if not messages:
        return
    failed = 0
    for message in messages:
        # One each, so nobody sees who else gets it.
        try:
            mail.send(message, "report")
        except mail.MailFailed:
            failed += 1
    trouble = f"The last email couldn’t be sent to {failed} of {len(messages)}." if failed else ""
    sent = {} if failed == len(messages) else {"sent_at": timezone.now()}
    rows.filter(id=row_id).update(trouble=trouble, **sent)


def _why_not_this(link: SiteLink) -> str:
    if link.report.fixed:
        return FIXED
    if not link.token:
        return NO_TOKEN
    return "" if stored(link.report) else UNREADABLE


class Message(EmailMessage):
    """With room for a long address in a header, which folding would break into pieces."""

    def message(self, *, policy=SMTP):
        # The longest line email allows.
        return super().message(policy=policy.clone(max_line_length=998))


def _message(row: LinkEmail, address: str) -> EmailMessage:
    link, install = row.link, mail.install_address()
    # Before its password is given, a link says nothing of what it is to.
    what = "A report" if link.password else " ".join(f"{link.report.title}: {link.site.name}".split())
    stop = f"{install}/stop-emails#{signing.dumps([str(row.id), address], salt=SALT)}"
    body = f"{what}\n\n{install}/view/{link.token}\n\nUnsubscribe:\n{stop}\n"
    if link.password:
        body = body.replace("\n\nTo stop", "\n\nIt opens with the password you were given.\n\nTo stop", 1)
    return Message(
        "Your report is ready" if link.password else what,
        body,
        to=[address],
        headers={"List-Unsubscribe": f"<{stop}>"},
    )


def stop(token: str) -> bool:
    """Take an address off, for whoever has its email. Asked again, it is still off."""
    try:
        row_id, address = signing.loads(token, salt=SALT)
        found = LinkEmail.objects.filter(id=UUID(row_id)).values_list("workspace_id", flat=True).first()
    except (signing.BadSignature, ValueError, TypeError):
        return False
    if found is None:
        # The emails have stopped for everyone, or the link is gone.
        return True
    with transaction.atomic():
        if not hold_workspace(found):
            return True
        row = LinkEmail.objects.in_workspace(found).select_for_update().filter(id=row_id).first()
        if row is not None and address.casefold() not in row.stopped:
            row.to = [one for one in row.to if one.casefold() != address.casefold()]
            row.stopped = [*row.stopped, address.casefold()]
            row.save(update_fields=["to", "stopped"])
    return True
