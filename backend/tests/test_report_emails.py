"""A report's link sent by email on a schedule (docs/decisions/0234). Nothing here sends real mail:
the test runner swaps in Django's in-memory outbox."""

import re
import smtplib
import threading
from datetime import date, timedelta
from email.policy import SMTP

import pytest
from django.core import mail
from django.db import connection
from django.test import Client
from django.utils import timezone

from briefs import jobs, schedules
from briefs.models import Schedule
from sharing import emails
from sharing.models import LinkEmail, SiteLink, SiteReport

from .helpers import send
from .test_people_email import mail_on  # noqa: F401 - a fixture
from .test_performance_screen import fake, site  # noqa: F401 - fixtures
from .test_site_reports import share, write

pytestmark = pytest.mark.django_db(transaction=True)

MONTHLY = {"to": ["kim@example.com", "alex@example.com"], "every": "month", "day": 4}
WHO = "/api/site-links"


@pytest.fixture
def report(client, site, mail_on):  # noqa: F811
    return write(client, site, sections=[{"kind": "totals"}])


def due() -> LinkEmail:
    """As if its day had come, and the worker had looked."""
    LinkEmail.objects.update(next_on=timezone.now().date())
    Schedule.objects.filter(kind=emails.JOB_KIND).update(due=timezone.now())
    schedules.tick()
    _run()
    return LinkEmail.objects.first()


def _run() -> None:
    while jobs.run_next((emails.JOB_KIND,)):
        pass


@pytest.mark.parametrize(
    ("every", "day", "after", "next_on"),
    [
        ("week", 1, date(2026, 12, 28), date(2027, 1, 4)),  # a Monday to the next
        ("week", 2, date(2026, 12, 28), date(2026, 12, 29)),
        ("week", 7, date(2026, 12, 28), date(2027, 1, 3)),
        ("month", 4, date(2026, 12, 4), date(2027, 1, 4)),
        ("month", 28, date(2027, 1, 31), date(2027, 2, 28)),
        ("month", 5, date(2026, 12, 4), date(2026, 12, 5)),
    ],
)
def test_the_next_day_is_always_later(every, day, after, next_on):
    assert emails.next_day(every, day, after) == next_on


def test_each_person_gets_the_link_and_nothing_it_shows(client, site, report):  # noqa: F811
    link = share(client, site, report, email=MONTHLY)
    assert link["email"]["to"] == MONTHLY["to"] and link["email"]["next_on"] > str(timezone.now().date())
    row = due()
    assert [message.to for message in mail.outbox] == [["kim@example.com"], ["alex@example.com"]]
    first = mail.outbox[0]
    assert first.subject.startswith("November: ")
    assert f"https://briefs.example.com/view/{link['token']}" in first.body
    assert "alex@example.com" not in first.body + str(first.extra_headers)
    assert not re.search(r"clicks|impressions|Sam", first.body, re.I)
    assert row.sent_at and row.trouble == "" and row.next_on > timezone.now().date()
    # Looked at again the same day, it isn't sent twice.
    Schedule.objects.filter(kind=emails.JOB_KIND).update(due=timezone.now())
    schedules.tick()
    _run()
    assert len(mail.outbox) == 2


def test_an_email_to_a_link_with_a_password_says_nothing_of_the_report(client, site, report):  # noqa: F811
    share(client, site, report, email=MONTHLY, password="a long enough one")
    due()
    assert mail.outbox[0].subject == "Your report is ready"
    assert "November" not in mail.outbox[0].body and "a long enough one" not in mail.outbox[0].body


def test_someone_can_stop_theirs_and_cannot_be_put_back(client, site, report):  # noqa: F811
    link = share(client, site, report, email=MONTHLY)
    due()
    token = mail.outbox[0].body.split("/stop-emails#")[1].strip()
    anyone = Client(enforce_csrf_checks=False)
    assert send(anyone, "post", "/api/stop-emails", {"token": token[:-2]}).status_code == 404
    for _ in range(2):
        assert send(anyone, "post", "/api/stop-emails", {"token": token}).status_code == 204
    assert LinkEmail.objects.get().to == ["alex@example.com"]
    said = send(client, "put", f"{WHO}/{link['id']}", {"report_id": report["id"], "email": MONTHLY})
    assert said.status_code == 400 and "kim@example.com asked not to" in said.json()["detail"]
    mail.outbox.clear()
    due()
    assert [message.to for message in mail.outbox] == [["alex@example.com"]]
    # Nor by turning the emails off and on again.
    where, same = f"{WHO}/{link['id']}", {"report_id": report["id"]}
    off = send(client, "put", where, {**same, "email": None}).json()["email"]
    assert (off["to"], off["stopped"]) == ([], 1)
    assert send(client, "put", where, {**same, "email": MONTHLY}).status_code == 400
    # One who asks while they are off isn't put back either.
    other = mail.outbox[0].body.split("/stop-emails#")[1].strip()
    assert send(anyone, "post", "/api/stop-emails", {"token": other}).status_code == 204
    again = send(client, "put", where, {**same, "email": MONTHLY | {"to": ["alex@example.com"]}})
    assert again.status_code == 400
    # It still works once the link is gone.
    LinkEmail.objects.all().delete()
    assert send(anyone, "post", "/api/stop-emails", {"token": token}).status_code == 204


def test_a_stop_while_the_link_is_being_changed_is_kept(client, site, report, monkeypatch):  # noqa: F811
    """The change waits for the row, so it can't write back what it read before."""
    link = share(client, site, report, email=MONTHLY)
    due()
    token = mail.outbox[0].body.split("/stop-emails#")[1].strip()
    read, stopping = emails._addresses, []

    def meanwhile(given):
        stopping.append(threading.Thread(target=lambda: (emails.stop(token), connection.close())))
        stopping[0].start()
        stopping[0].join(0.5)
        # It is waiting for this change, and not lost under it.
        assert stopping[0].is_alive()
        return read(given)

    monkeypatch.setattr(emails, "_addresses", meanwhile)
    weekly = {"report_id": report["id"], "email": MONTHLY | {"every": "week"}}
    assert send(client, "put", f"{WHO}/{link['id']}", weekly).status_code == 200
    stopping[0].join(10)
    row = LinkEmail.objects.get()
    assert (row.to, row.stopped, row.every) == (["alex@example.com"], ["kim@example.com"], "week")


def test_the_header_to_stop_is_whole_as_it_is_sent(client, site, report):  # noqa: F811
    share(client, site, report, email=MONTHLY)
    due()
    raw = mail.outbox[0].message(policy=SMTP).as_bytes().decode()
    [header] = [line for line in raw.split("\r\n") if line.startswith("List-Unsubscribe:")]
    stop = mail.outbox[0].body.split("To stop getting these emails:\n")[1].strip()
    assert header == f"List-Unsubscribe: <{stop}>"


def test_what_cannot_be_sent_is_refused(client, site, report, settings):  # noqa: F811
    share(client, site, report, status=400, email=MONTHLY | {"to": ["not one"]})
    share(client, site, report, status=400, email=MONTHLY | {"to": ["a@example.com\nBcc: b@example.com"]})
    share(client, site, report, status=400, email=MONTHLY | {"every": "week", "day": 8})
    share(client, site, report, status=422, email=MONTHLY | {"to": []})
    share(client, site, report, status=422, email=MONTHLY | {"day": 29})
    fixed = write(client, site, sections=[{"kind": "totals"}], fixed=True)
    share(client, site, fixed, status=400, email=MONTHLY)
    shows = {"screens": ["chart"], "measures": ["clicks"]}
    figures = send(client, "post", f"/api/sites/{site}/links", {"shows": shows, "email": MONTHLY})
    assert figures.status_code == 400
    assert client.get(f"{WHO}/email").json() == {"why_not": ""}
    settings.CSRF_TRUSTED_ORIGINS = []
    share(client, site, report, status=409, email=MONTHLY)
    settings.MAIL_CONFIGURED = False
    share(client, site, report, status=409, email=MONTHLY)
    assert client.get(f"{WHO}/email").json() == {"why_not": emails.NOT_SET_UP}
    # None of them left a link behind.
    assert not SiteLink.objects.exists() and not LinkEmail.objects.exists()


def test_changing_the_link_leaves_the_emails_unless_they_are_changed(client, site, report):  # noqa: F811
    link = share(client, site, report, email=MONTHLY)
    where, same = f"{WHO}/{link['id']}", {"report_id": report["id"]}
    assert send(client, "put", where, {**same, "name": "Kim"}).json()["email"] == link["email"]
    weekly = send(client, "put", where, {**same, "email": MONTHLY | {"every": "week"}}).json()["email"]
    assert weekly["next_on"] <= str(timezone.now().date() + timedelta(days=7))
    assert send(client, "put", where, {**same, "email": None}).json()["email"] is None
    assert LinkEmail.objects.get().to == [] and not Schedule.objects.filter(kind=emails.JOB_KIND).exists()


@pytest.mark.parametrize("how", ["ended", "ran out", "fixed", "off", "failed", "unreadable"])
def test_an_email_that_should_not_go_does_not(client, site, report, settings, monkeypatch, how):  # noqa: F811
    link = share(client, site, report, email=MONTHLY)
    if how == "ended":
        assert send(client, "delete", f"{WHO}/{link['id']}").status_code == 204
    elif how == "ran out":
        SiteLink.objects.update(ends=timezone.now() - timedelta(minutes=1))
    elif how == "fixed":
        SiteReport.objects.update(fixed=True)
    elif how == "unreadable":
        SiteReport.objects.update(sections=[{"kind": 7}])
    elif how == "off":
        settings.MAIL_CONFIGURED = False
    else:
        monkeypatch.setattr(
            mail.EmailMessage, "send", lambda *a, **k: (_ for _ in ()).throw(smtplib.SMTPException("no"))
        )
    row = due()
    assert mail.outbox == []
    if how == "ended":
        assert row is None and not Schedule.objects.filter(kind=emails.JOB_KIND).exists()
    else:
        assert bool(row.trouble) == (how != "ran out")
        assert row.sent_at is None and row.next_on > timezone.now().date()


def test_deleting_the_report_or_the_site_ends_its_emails(client, site, report):  # noqa: F811
    share(client, site, report, email=MONTHLY)
    assert send(client, "delete", f"/api/site-reports/{report['id']}").status_code == 204
    due()
    assert mail.outbox == [] and not Schedule.objects.filter(kind=emails.JOB_KIND).exists()
    share(client, site, write(client, site, sections=[{"kind": "totals"}]), email=MONTHLY)
    assert send(client, "delete", f"/api/sites/{site}").status_code == 204
    assert not LinkEmail.objects.exists()
