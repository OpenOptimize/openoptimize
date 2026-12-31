"""Taking in what crawlers asked a site for: docs/decisions/0185. Every log here is made up, with
addresses from the ranges kept for documentation."""

import gzip
import io
import itertools
import json
import re
import threading
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.core.management import call_command
from django.db import connection, transaction
from django.test import Client
from django.utils import timezone

from accounts.models import Membership, Organisation, User, Workspace, hold_workspace
from briefs import jobs
from briefs.models import Job, SharedRequestCount
from crawlers import counting, logs, reading, taking
from crawlers.models import (
    MANY,
    CrawledAddress,
    CrawlerDay,
    CrawlerLog,
    CrawlerPageDay,
    CrawlerRequest,
    LogBatch,
    LogDay,
    LogUpload,
)
from crawlers.taking import Request
from sites.models import Page, PageUrl, Site

from .helpers import send
from .test_crawler_reading import GOOGLEBOT, GPTBOT, NOW, PERSON, asked, combined, text
from .test_site_pages import make_site

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def site(owner):
    return make_site(owner)


@pytest.fixture
def log(owner, site) -> dict:
    said = send(owner, "post", f"/api/sites/{site['id']}/crawler-log")
    assert said.status_code == 200, said.content
    return said.json()


def post(log: dict, body: bytes, secret: str | None = None, **headers):
    bearer = f"Bearer {log['secret'] if secret is None else secret}"
    return Client(enforce_csrf_checks=True).post(
        log["path"],
        data=body,
        content_type="application/x-ndjson",
        headers={"Authorization": bearer, **headers},
    )


def count() -> None:
    """Count what is waiting, as the worker would once its little wait is over."""
    Job.objects.filter(kind=logs.COUNT_JOB, status="queued").update(run_after=timezone.now())
    call_command("runworker", "--once")
    assert not Job.objects.filter(status="failed").exists()


def add_file(client: Client, site: dict, body: bytes, name="access.log", status=201) -> dict:
    token = client.get("/api/session").json().get("csrf") or client.cookies["csrftoken"].value
    said = client.put(
        f"/api/sites/{site['id']}/crawler-log/files?name={name}",
        data=body,
        content_type="application/octet-stream",
        headers={"X-CSRFToken": token},
    )
    assert said.status_code == status, said.content
    return said.json()


def paths() -> dict[str, int]:
    rows = CrawlerPageDay.objects.select_related("address")
    found: dict[str, int] = {}
    for row in rows:
        found[row.address.path] = found.get(row.address.path, 0) + row.requests
    return found


# --- what is kept ---


def test_a_batch_is_counted_and_people_are_dropped(owner, site, log):
    body = text(
        asked(),
        asked(at=NOW + timedelta(seconds=5), status=304),
        asked(agent=GPTBOT),
        asked("/au/style.css"),
        asked("/robots.txt"),
        asked("/nz/flights"),  # another part of the host than the site
        asked(host="www.example.com", at=NOW + timedelta(seconds=9)),
        asked(host="other.example"),
        asked(agent=PERSON, ip="198.51.100.77", path="/au/private-visit"),
        asked(at=NOW + timedelta(days=4)),
        asked(at=NOW - timedelta(days=5000)),
        "nonsense",
    )
    said = post(log, body)
    assert said.status_code == 200, said.content
    assert said.json() == {
        "lines": 12,
        "kept": 6,
        "people": 1,
        "inner": 0,
        "outside": 2,
        "dates": 2,
        "unreadable": 1,
    }
    # What waits to be counted has nothing of the person's, and nobody's address or user agent.
    waiting = json.dumps(list(LogBatch.objects.values_list("rows", flat=True)))
    for gone in ("private-visit", "198.51.100.77", "192.0.2.10", "Mozilla"):
        assert gone not in waiting
    count()
    assert not LogBatch.objects.exists()
    assert paths() == {"/au/flights": 4, "/au/style.css": 1, "/robots.txt": 1}
    assert CrawlerRequest.objects.count() == 6
    assert sum(CrawlerDay.objects.values_list("requests", flat=True)) == 6
    row = CrawlerDay.objects.get(crawler="googlebot", status=200, page=True)
    assert (row.requests, row.size, row.sized, row.check_state) == (2, 10240, 2, "none")
    now = owner.get(f"/api/sites/{site['id']}/crawler-log").json()
    assert now["received"]["kept"] == 6
    assert now["first_kept_at"] and now["received_at"]


def test_no_column_could_hold_an_ip_address_or_a_user_agent():
    columns = {f.name for m in (CrawlerLog, *MANY) for f in m._meta.concrete_fields}
    assert not {c for c in columns if re.search(r"(^|_)(ip|agent|referr?er|cookie)", c)}


def test_an_unknown_size_is_never_zero(log):
    post(log, text(asked(bytes=None), asked(at=NOW + timedelta(seconds=1), bytes=100)))
    count()
    assert sorted(CrawlerRequest.objects.values_list("size", flat=True), key=str) == [100, None]
    row = CrawlerDay.objects.get()
    assert (row.requests, row.size, row.sized) == (2, 100, 1)


def test_sent_again_nothing_is_counted_twice(log):
    # Two alike in one batch are two requests in the same second.
    body = text(asked(), asked(), asked(agent=GPTBOT))
    for _ in range(3):
        assert post(log, body).json()["kept"] == 3
        count()
    # Even in another format, from a server that counts the size otherwise.
    assert post(log, combined(size="99", ip="192.0.2.99").encode()).json()["kept"] == 1
    count()
    assert paths() == {"/au/flights": 3}


def test_a_name_of_its_own_tells_requests_apart(log):
    body = text(asked(id="a"), asked(id="a"), asked(id="b"))
    post(log, body)
    post(log, body)
    count()
    assert paths() == {"/au/flights": 2}


def test_a_worker_in_front_of_the_site_doesnt_count_a_request_twice(log):
    line = {
        "ClientRequestHost": "example.com",
        "ClientRequestURI": "/au/flights",
        "ClientRequestUserAgent": GOOGLEBOT,
        "EdgeResponseStatus": 200,
        "EdgeStartTimestamp": NOW.isoformat(),
    }
    said = post(
        log,
        text(
            json.dumps(line | {"RayID": "a", "ClientRequestSource": "eyeball", "ParentRayID": ""}),
            json.dumps(line | {"RayID": "b", "ClientRequestSource": "edgeWorkerFetch", "ParentRayID": "a"}),
            json.dumps(line | {"RayID": "c", "ParentRayID": "a"}),
            json.dumps(line | {"RayID": "d", "WorkerSubrequest": True}),
        ),
    ).json()
    assert (said["kept"], said["inner"]) == (1, 3)


def test_a_query_is_kept_only_for_a_page_the_site_lists(site, log):
    workspace = Workspace.objects.get()
    when = timezone.now()
    page = Page.objects.create(
        workspace=workspace, address="https://example.com/au/?p=12", first_seen=when, last_seen=when
    )
    urls = {"workspace": workspace, "page": page, "host": "example.com"}
    PageUrl.objects.create(**urls, key="example.com/au/?p=12", path="/au/?p=12")
    PageUrl.objects.create(**urls, key="example.com/au/caf%c3%a9", path="/au/caf%c3%a9")
    post(
        log,
        text(
            asked("/au/?p=12"),
            asked("/au/?p=13"),
            asked("/au/?email=jo@example.com"),
            asked("/au/caf%C3%A9"),
            asked("/au/café", at=NOW + timedelta(seconds=1)),
        ),
    )
    count()
    # And an address spelled another way is still the page the site lists.
    assert paths() == {"/au/?p=12": 1, "/au/?p": 1, "/au/?email": 1, "/au/caf%c3%a9": 2}


@pytest.mark.parametrize(
    "path", ["/au/?\x00x", "/au/\ud800", "/au/" + "x" * 3000, "http://[bad", "*", "/au/?\ud800=1"]
)
def test_an_address_that_cant_be_stored_is_unreadable(log, path):
    said = post(log, text(asked(path), asked()))
    assert (said.json()["unreadable"], said.json()["kept"]) == (1, 1)
    count()
    assert paths() == {"/au/flights": 1}


def test_an_address_with_a_nul_in_it_is_kept_as_it_is_spelled(log):
    """Things that look for holes ask for these. Postgres can't hold the character itself."""
    post(log, text(asked("/au/\x00x"), asked("/au/%00y"), asked("/au/%FF")))
    count()
    assert paths() == {"/au/%00x": 1, "/au/%00y": 1, "/au/%FF": 1}


def test_the_longest_address_fits_with_its_query(log):
    """The question mark takes room too. One over would fail to be stored, again and again."""
    longest = "/au/" + "x" * 1995
    said = post(log, text(asked(longest + "?a"), asked(longest), asked("/au/" + "x" * 1994 + "?a"))).json()
    assert (said["kept"], said["unreadable"]) == (2, 1)
    count()


def test_sizes_too_big_to_be_true_dont_overflow_the_total(log, monkeypatch):
    post(log, text(*[asked(bytes=2**50, at=NOW + timedelta(seconds=n)) for n in range(3)], asked()))
    count()
    assert (CrawlerDay.objects.get().requests, CrawlerDay.objects.get().size) == (4, 5120)
    assert taking.SIZE_MAX * 4_000_000 < 2**63


def test_requests_that_are_alike_all_count_however_they_are_split(owner, site, log, monkeypatch):
    monkeypatch.setattr(logs, "ROWS", 2)
    post(log, text(*[asked()] * 5))
    count()
    assert paths() == {"/au/flights": 5}
    add_file(owner, site, text(*[asked()] * 7))
    count()
    assert paths() == {"/au/flights": 7}


def test_made_up_addresses_stop_taking_room(log, monkeypatch):
    monkeypatch.setattr(counting, "ADDRESSES_MAX", 3)
    post(log, text(*[asked(f"/au/{n}") for n in range(3)]))
    count()
    post(log, text(*[asked(f"/au/{n}") for n in range(8)]))
    count()
    assert CrawledAddress.objects.count() == 4
    assert paths() == {"/au/0": 1, "/au/1": 1, "/au/2": 1, "": 5}


# --- the address and its secret --------------------------------------------------------------


def other_site(client) -> dict:
    body = {"name": "Other", "home": "https://other.example/", "markets": [{"country": "AU"}]}
    made = send(client, "post", "/api/sites", body)
    assert made.status_code == 201, made.content
    said = send(client, "post", f"/api/sites/{made.json()['id']}/crawler-log")
    return said.json() | {"site": made.json()["id"]}


def test_one_sites_secret_opens_no_others(owner, log):
    other = other_site(owner)
    wrong = [
        post(other, asked().encode(), secret=log["secret"]),
        post(log, asked().encode(), secret=other["secret"]),
        post(log, asked().encode(), secret=""),
        post(log, asked().encode(), secret=log["secret"] + "x"),
        post(log | {"path": "/api/crawler-logs/00000000-0000-4000-8000-000000000000"}, b""),
        post(log | {"path": "/api/crawler-logs/nonsense"}, b""),
        post(log, asked().encode(), Authorization=f"Basic {log['secret']}"),
        owner.post(log["path"], data=b"", content_type="text/plain"),
    ]
    assert {r.status_code for r in wrong} == {401}
    assert len({r.content for r in wrong}) == 1
    assert not LogBatch.objects.exists() and not Job.objects.filter(kind=logs.COUNT_JOB).exists()
    # Each goes to the site that holds the secret, whatever the lines say.
    assert post(other, asked("https://example.com/au/flights").encode()).json()["outside"] == 1


def test_a_new_secret_ends_the_old_one_and_off_ends_both(owner, site, log):
    where = f"/api/sites/{site['id']}/crawler-log"
    assert send(owner, "post", where).json()["secret"] == log["secret"]
    new = send(owner, "post", f"{where}/secret").json()
    assert new["path"] == log["path"] and new["secret"] != log["secret"]
    assert post(log, asked().encode()).status_code == 401
    assert post(new, asked().encode()).status_code == 200
    off = send(owner, "delete", where).json()
    assert (off["on"], off["secret"], off["path"]) == (False, "", "")
    assert post(new, asked().encode()).status_code == 401
    count()
    assert paths() == {"/au/flights": 1}


def test_the_secret_is_not_in_the_database_as_it_is(log):
    with connection.cursor() as cursor:
        cursor.execute("SELECT * FROM crawlers_crawlerlog")
        assert log["secret"] not in str(cursor.fetchall())


def test_only_owners_and_admins(owner, site, log):
    workspace = Workspace.objects.get()
    user = User.objects.create_user("member@example.com", "a long enough passphrase", name="M")
    Membership.objects.create(user=user, organisation=workspace.organisation, role="member")
    member = Client(enforce_csrf_checks=True)
    login = {"email": "member@example.com", "password": "a long enough passphrase"}
    assert send(member, "post", "/api/login", login).status_code == 200
    where = f"/api/sites/{site['id']}/crawler-log"
    assert member.get(where).status_code == 403
    assert send(member, "post", where).status_code == 403
    assert send(member, "post", f"{where}/secret").status_code == 403
    assert send(member, "delete", where).status_code == 403
    add_file(member, site, b"", status=403)
    assert Client().get(where).status_code == 401


def test_another_workspaces_site_is_not_found(owner):
    org = Organisation.objects.create(name="Bravo")
    theirs = Workspace.objects.create(organisation=org, name="Bravo")
    site = Site.objects.create(workspace=theirs, name="Theirs", home="https://theirs.example/")
    where = f"/api/sites/{site.id}/crawler-log"
    assert owner.get(where).status_code == 404
    assert send(owner, "post", where).status_code == 404
    add_file(owner, {"id": site.id}, b"", status=404)
    assert not CrawlerLog.objects.exists()


# --- limits --------------------------------------------------------------------------------


def test_too_many_batches_are_told_to_wait(log, settings):
    settings.CRAWLER_BATCHES_PER_SITE = 2
    SharedRequestCount.objects.all().delete()
    assert [post(log, b"").status_code for _ in range(3)] == [200, 200, 429]
    assert int(post(log, b"")["Retry-After"]) > 0


def test_guessing_a_secret_is_slowed_down(log, settings):
    settings.SHARED_MISSES_PER_ADDRESS = 2
    assert [post(log, b"", secret="no").status_code for _ in range(3)] == [401, 401, 429]
    assert post(log, b"").status_code == 200


def test_a_batch_too_big_or_broken_is_not_taken_at_all(log, monkeypatch):
    monkeypatch.setattr(logs, "SENT", reading.Limits(10**6, 10**6, 3))
    assert post(log, text(*[asked()] * 4)).status_code == 413
    assert post(log, gzip.compress(text(*[asked()] * 3))[:60]).status_code == 400
    assert post(log, gzip.compress(b"x" * 2_000_000)).status_code == 413
    assert not LogBatch.objects.exists()
    assert post(log, gzip.compress(text(*[asked()] * 3))).json()["kept"] == 3


def test_nothing_more_is_taken_when_the_worker_is_far_behind(log, monkeypatch):
    monkeypatch.setattr(logs, "WAITING_MAX", 1)
    assert post(log, asked().encode()).status_code == 200
    assert post(log, asked().encode()).status_code == 503


def test_a_body_sent_in_chunks_isnt_taken_to_be_empty(log):
    """Django sees no length and reads nothing, and the sender would be told all was well."""

    def chunked(**extra):
        environ = {"CONTENT_LENGTH": "", "HTTP_TRANSFER_ENCODING": "chunked", **extra}
        headers = {"Authorization": f"Bearer {log['secret']}"}
        return Client().post(log["path"], data=b"", content_type="text/plain", headers=headers, **environ)

    assert chunked().status_code == 411
    body = io.BytesIO(asked().encode())
    assert chunked(**{"wsgi.input_terminated": True, "wsgi.input": body}).json()["kept"] == 1


def test_one_job_counts_everything_that_came_in(log):
    for n in range(5):
        post(log, asked(at=NOW + timedelta(seconds=n)).encode())
    assert Job.objects.filter(kind=logs.COUNT_JOB).count() == 1
    count()
    assert paths() == {"/au/flights": 5}


# --- files ---------------------------------------------------------------------------------


def test_a_file_is_read_as_it_comes_and_says_what_was_in_it(owner, site, monkeypatch):
    monkeypatch.setattr(logs, "ROWS", 3)
    body = text(
        *[combined(f"/au/{n % 4}", at=NOW + timedelta(seconds=n)) for n in range(10)],
        *[combined("/au/seen-by-a-person", agent=PERSON)] * 5,
        "junk",
    )
    said = add_file(owner, site, gzip.compress(body), name="access.log.1.gz")
    assert (said["status"], said["error"], said["name"]) == ("counting", "", "access.log.1.gz")
    assert said["counts"] == {
        "lines": 16, "kept": 10, "people": 5, "inner": 0, "outside": 0, "dates": 0, "unreadable": 1,
    }  # fmt: skip
    count()
    add_file(owner, site, body)
    count()
    now = owner.get(f"/api/sites/{site['id']}/crawler-log").json()
    # A file needs no address to be sent to.
    assert (now["on"], now["received_at"]) == (False, None)
    assert [(u["status"], u["found"]) for u in now["uploads"]] == [
        ("done", {"new": 0, "repeats": 10, "late": 0, "lost": 0}),
        ("done", {"new": 10, "repeats": 0, "late": 0, "lost": 0}),
    ]
    assert paths() == {"/au/0": 3, "/au/1": 3, "/au/2": 2, "/au/3": 2}


def test_a_file_that_breaks_off_keeps_what_came_and_says_so(owner, site):
    lines = [combined(f"/au/{n}", at=NOW + timedelta(seconds=n)) for n in range(5000)]
    whole = gzip.compress(text(*lines))
    said = add_file(owner, site, whole[: len(whole) // 2])
    assert "ends early" in said["error"]
    count()
    assert LogUpload.objects.get().status == "failed"
    some = CrawlerRequest.objects.count()
    assert 0 < some < 5000
    add_file(owner, site, whole)
    count()
    assert CrawlerRequest.objects.count() == 5000 == sum(paths().values())


def test_one_file_at_a_time_for_a_site(owner, site):
    add_file(owner, site, b"")
    LogUpload.objects.update(status="reading")
    add_file(owner, site, b"", status=409)
    LogUpload.objects.update(touched=timezone.now() - timedelta(hours=1))
    add_file(owner, site, b"")


def test_a_fault_of_ours_while_reading_leaves_a_failed_file(owner, site, monkeypatch):
    whole = taking.whole
    monkeypatch.setattr(taking, "whole", lambda v, most: 1 / 0 if v == 418 else whole(v, most))
    said = add_file(owner, site, text(asked(), asked(status=418)))
    assert "went wrong" in said["error"] and said["counts"]["kept"] == 1


def test_a_reader_that_stopped_answering_leaves_a_failed_file(owner, site):
    given = iter([combined().encode() + b"\n"])

    def read(_size: int) -> bytes:
        try:
            return next(given)
        except StopIteration:
            raise OSError("gone") from None

    user, workspace = User.objects.get(), Workspace.objects.get()
    upload = logs.take_file(workspace, user.pk, site["id"], "a.log", read)
    assert "stopped arriving" in upload.error
    count()
    assert paths() == {"/au/flights": 1}
    # And one cut off with nobody left to say so is settled by the worker.
    LogUpload.objects.update(status="reading", error="", touched=timezone.now() - timedelta(hours=1))
    counting.forget()
    assert (LogUpload.objects.get().status, LogUpload.objects.get().error) == ("failed", counting.STOPPED)


# --- how long it is kept ---------------------------------------------------------------------


def test_single_requests_go_and_totals_stay_and_a_closed_day_takes_no_more(log, settings, monkeypatch):
    monkeypatch.setattr(counting, "CLEAR", 2)
    long_ago = NOW - timedelta(days=100)
    old = text(*[asked(f"/au/{n}", at=long_ago) for n in range(5)])
    post(log, old + b"\n" + asked().encode())
    count()
    # An old day that came in today is kept as long as any other, so it isn't counted twice.
    counting.forget()
    assert CrawlerRequest.objects.count() == 6
    LogDay.objects.update(added=timezone.now() - timedelta(days=91))
    counting.forget()
    assert CrawlerRequest.objects.count() == 1
    assert dict(LogDay.objects.values_list("day", "state")) == {
        long_ago.date(): "cleared",
        NOW.date(): "open",
    }
    before = paths()
    assert sum(before.values()) == 6
    post(log, old)
    count()
    assert paths() == before


def test_clearing_out_goes_on_where_it_stopped(log, monkeypatch):
    monkeypatch.setattr(counting, "CLEAR", 2)
    ticks = itertools.count()
    # Not the clock itself: the test runner reads that too.
    monkeypatch.setattr(counting, "time", SimpleNamespace(monotonic=lambda: next(ticks)))
    monkeypatch.setattr(counting, "CLEAR_SECONDS", 1)  # so each pass has one go
    long_ago = NOW - timedelta(days=100)
    post(log, text(*[asked(f"/au/{n}", at=long_ago) for n in range(5)]))
    count()
    LogDay.objects.update(added=timezone.now() - timedelta(days=91))
    left = []
    for _ in range(4):
        counting.forget()
        left.append((CrawlerRequest.objects.count(), LogDay.objects.get().state))
    assert left == [(3, "closed"), (1, "closed"), (0, "cleared"), (0, "cleared")]


def work() -> None:
    """One go of the worker, with whatever failed before now due again."""
    LogBatch.objects.update(due=timezone.now())
    Job.objects.filter(kind=logs.COUNT_JOB, status="queued").update(run_after=timezone.now())
    call_command("runworker", "--once")


def test_a_failure_part_way_counts_none_of_a_batch_and_is_tried_again(log, monkeypatch):
    post(log, text(asked(), asked(agent=GPTBOT)))
    adding = counting._add_up
    monkeypatch.setattr(counting, "_add_up", lambda *a: (adding(*a), 1 / 0))
    work()
    assert not CrawlerRequest.objects.exists() and not CrawlerDay.objects.exists()
    again = Job.objects.get(kind=logs.COUNT_JOB, status="queued")
    assert again.run_after > timezone.now() + timedelta(minutes=4)
    monkeypatch.setattr(counting, "_add_up", adding)
    work()
    assert sum(paths().values()) == 2


@pytest.fixture
def failing(monkeypatch):
    counted = counting._count

    def count_or_fail(log, rows, *more):
        return 1 / 0 if rows[0].path == "/au/bad" else counted(log, rows, *more)

    monkeypatch.setattr(counting, "_count", count_or_fail)


def test_one_busy_site_doesnt_keep_the_others_waiting(owner, log, monkeypatch):
    other = make_site(owner, name="Second", home="https://example.com/nz/")
    second = send(owner, "post", f"/api/sites/{other['id']}/crawler-log").json()
    for n in range(3):
        post(log, asked(at=NOW + timedelta(seconds=n)).encode())
    post(second, asked("/nz/flights").encode())
    monkeypatch.setattr(counting, "TURN_SECONDS", -1)
    Job.objects.filter(kind=logs.COUNT_JOB).update(run_after=timezone.now())
    jobs.run_next((logs.COUNT_JOB,))
    jobs.run_next((logs.COUNT_JOB,))
    assert not LogBatch.objects.filter(log_id=second["path"].rsplit("/", 1)[-1]).exists()
    assert LogBatch.objects.exists()
    monkeypatch.undo()
    count()
    assert paths() == {"/au/flights": 3, "/nz/flights": 1}


def test_batches_that_cant_be_counted_hold_up_nothing(log, failing):
    for n in range(4):
        post(log, asked("/au/bad", at=NOW + timedelta(seconds=n)).encode())
    post(log, asked("/au/good").encode())
    work()
    assert paths() == {"/au/good": 1}
    # What comes next doesn't wait for them to be tried again either.
    post(log, asked("/au/next").encode())
    job = Job.objects.get(kind=logs.COUNT_JOB, status="queued")
    assert job.run_after < timezone.now() + timedelta(minutes=1)
    count()
    assert paths() == {"/au/good": 1, "/au/next": 1}
    assert list(LogBatch.objects.values_list("tries", flat=True)) == [1] * 4


def test_what_never_can_be_counted_is_let_go_and_said(owner, site, log, failing, monkeypatch):
    monkeypatch.setattr(logs, "ROWS", 2)
    add_file(owner, site, text(*[asked("/au/bad", at=NOW + timedelta(seconds=n)) for n in range(6)]))
    for _ in range(counting.TRIES):
        work()
    assert not LogBatch.objects.exists()
    said = owner.get(f"/api/sites/{site['id']}/crawler-log").json()
    assert said["lost"] == said["uploads"][0]["found"]["lost"] == 6
    assert (said["uploads"][0]["status"], said["uploads"][0]["error"][:2]) == ("failed", "6 ")


def test_failed_batches_dont_stop_a_file_being_read(owner, site, log, failing, monkeypatch):
    monkeypatch.setattr(logs, "ROWS", 1)
    monkeypatch.setattr(logs, "FILE_WAITING_MAX", 2)
    monkeypatch.setattr(logs, "STUCK_SECONDS", 0)
    monkeypatch.setattr(logs.time, "sleep", lambda _s: count())
    lines = [asked("/au/bad" if n < 5 else f"/au/{n}", at=NOW + timedelta(seconds=n)) for n in range(10)]
    said = add_file(owner, site, text(*lines))
    assert (said["counts"]["kept"], said["error"]) == (10, "")


def test_a_file_waits_while_the_worker_is_busy_with_others(owner, site, log, monkeypatch):
    monkeypatch.setattr(logs, "ROWS", 1)
    monkeypatch.setattr(logs, "FILE_WAITING_MAX", 2)
    monkeypatch.setattr(logs, "STUCK_SECONDS", 1)
    workspace = Site.objects.get(id=site["id"]).workspace
    other = Job.objects.create(
        workspace=workspace, kind=logs.REMOVE_JOB, payload={}, status="running", locked=timezone.now()
    )
    clock, naps, seen = [0.0], [], []

    def nap(_seconds):
        """Five seconds go by. This site's turn comes after every sixth."""
        naps.append(1)
        clock[0] += 5
        seen.append(LogUpload.objects.get().touched)
        LogUpload.objects.update(touched=timezone.now() - timedelta(minutes=14))
        Job.objects.filter(id=other.id).update(locked=timezone.now())
        if len(naps) % 6 == 0:
            Job.objects.filter(kind=logs.COUNT_JOB, status="queued").update(run_after=timezone.now())
            jobs.run_next((logs.COUNT_JOB,))

    monkeypatch.setattr(logs, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=nap))
    said = add_file(owner, site, text(*[asked(at=NOW + timedelta(seconds=n)) for n in range(6)]))
    assert (said["counts"]["kept"], said["error"]) == (6, "")
    assert len(naps) >= 6
    assert min(seen) > timezone.now() - timedelta(minutes=10)


def test_clearing_out_takes_turns_as_well(owner, site, log, monkeypatch):
    post(log, asked().encode())
    count()
    assert send(owner, "delete", f"/api/sites/{site['id']}").status_code == 204
    monkeypatch.setattr(counting, "TURN_SECONDS", -1)
    jobs.run_next((logs.REMOVE_JOB,))
    assert CrawlerLog.objects.exists()
    assert Job.objects.filter(kind=logs.REMOVE_JOB, status="queued").count() == 1
    while jobs.run_next((logs.REMOVE_JOB,)):
        pass
    assert not CrawlerLog.objects.exists()


def test_one_cut_short_isnt_taken_to_be_whole(owner, site, log):
    """The server gives what came and then nothing, as at the end of any other."""
    body = text(asked(), asked(agent=GPTBOT))
    short = {"CONTENT_LENGTH": str(len(body) + 40)}

    def cut() -> dict:
        return {**short, "wsgi.input": io.BytesIO(body)}

    headers = {"Authorization": f"Bearer {log['secret']}"}
    refused = Client().post(log["path"], data=body, content_type="text/plain", headers=headers, **cut())
    assert refused.status_code == 400 and not LogBatch.objects.exists()
    token = owner.get("/api/session").json().get("csrf") or owner.cookies["csrftoken"].value
    to = f"/api/sites/{site['id']}/crawler-log/files"
    said = owner.put(to, data=body, headers={"X-CSRFToken": token}, **cut()).json()
    assert "stopped arriving" in said["error"] and said["counts"]["kept"] == 1


def test_the_worker_cant_end_before_what_it_was_relied_on_for_is_there(log):
    """A batch relies on a job that is waiting to start. The worker takes that job meanwhile."""
    post(log, asked().encode())
    Job.objects.filter(kind=logs.COUNT_JOB).update(run_after=timezone.now())
    seen = []

    def worker() -> None:
        seen.append(jobs.run_next((logs.COUNT_JOB,)))
        connection.close()

    workspace = Workspace.objects.get()
    held = CrawlerLog.objects.get()
    with transaction.atomic():
        hold_workspace(workspace.id)
        logs.wake(workspace, held.id, timedelta(0))
        thread = threading.Thread(target=worker)
        thread.start()
        thread.join(5)
        assert seen == [False]  # it passes the job by rather than take it
        row = Request(int(NOW.timestamp()), "example.com", "/au/late", "", 200, "gptbot", None, str(uuid4()))
        logs._hold_log(held)
        logs._store(held, [row], None)
    count()
    assert paths() == {"/au/flights": 1, "/au/late": 1}


def test_what_was_left_waiting_is_picked_up_by_the_housekeeping(log):
    post(log, asked().encode())
    Job.objects.filter(kind=logs.COUNT_JOB).delete()
    counting.forget()
    assert not Job.objects.filter(kind=logs.COUNT_JOB).exists()  # it has only just come in
    LogBatch.objects.update(received=timezone.now() - timedelta(minutes=10))
    counting.forget()
    counting.forget()
    assert Job.objects.filter(kind=logs.COUNT_JOB).count() == 1
    count()
    assert paths() == {"/au/flights": 1}


def test_a_deleted_site_lets_go_at_once_and_is_cleared_out(owner, site, log, monkeypatch):
    monkeypatch.setattr(counting, "CLEAR", 2)
    other = other_site(owner)
    post(other, asked("/").encode())
    post(log, text(*[asked(f"/au/{n}") for n in range(5)]))
    count()
    post(log, asked("/au/waiting").encode())
    assert send(owner, "delete", f"/api/sites/{site['id']}").status_code == 204
    assert post(log, asked().encode()).status_code == 401
    count()
    assert CrawlerLog.objects.count() == 1
    assert paths() == {"/": 1}
    for model in MANY:
        assert not model.objects.exclude(log__site_id=other["site"]).exists()
