# ruff: noqa: F811 (fixtures are named again where they are used)
"""The Indexing screen's figures, and checking pages someone chose: docs/decisions/0196. Every
address and number is made up."""

from datetime import timedelta
from uuid import uuid4

import pytest
from django.utils import timezone

from accounts.models import Membership
from briefs import jobs
from briefs.models import Job
from googledata.models import SiteProperty
from googledata.properties import google_today
from googleindex import allowance, checking, chosen, listing, reasons, sitemaps
from googleindex.models import Allowance, IndexChange, IndexDay, PageIndex
from sites.models import Page, SitePage

from .helpers import send
from .test_google_connection import disconnect
from .test_google_index import (  # noqa: F401 (fixtures)
    HOME,
    NOT_INDEXED,
    add_pages,
    answer,
    clicks,
    fake,
    refusal,
    site,
    switch,
    turn,
    url,
    work,
)
from .test_search_console import DOMAIN, WWW, site_for, use

pytestmark = pytest.mark.django_db(transaction=True)


def ask(client, site: str, pages: list, status: int = 202) -> dict:
    response = send(client, "post", url(site, "/check"), {"pages": [str(getattr(p, "id", p)) for p in pages]})
    assert response.status_code == status, response.content
    return response.json()


def listed(client, site: str, query: str = "") -> dict:
    response = client.get(url(site, f"/pages{query}"))
    assert response.status_code == 200, response.content
    return response.json()


def tails(found: dict) -> list[str]:
    return [row["address"].removeprefix(HOME) for row in found["rows"]]


# --- check now ----------------------------------------------------------------------------


def test_only_the_chosen_pages_are_checked_with_the_switch_off(owner, fake, site):
    a, b, _ = add_pages(site, "a", "b", "c")
    said = ask(owner, site, [b, a])
    assert (said["state"], said["now"]) == ("off", {"state": "queued", "total": 2, "done": 0, "error": ""})
    work()
    assert fake.order == ["a", "b"]
    said = owner.get(url(site)).json()
    assert said["now"] == {"state": "done", "total": 2, "done": 2, "error": ""}
    assert (said["checked"], said["properties"][0]["used"]) == (2, 2)
    assert IndexDay.objects.get().checked == 2


def test_a_second_check_waits_for_the_first(owner, fake, site):
    pages = add_pages(site, "a", "b")
    ask(owner, site, pages[:1])
    assert "still being checked" in ask(owner, site, pages[1:], 409)["detail"]
    work()
    ask(owner, site, pages[1:])


def test_checks_by_themselves_give_way_to_it(owner, fake, site):
    a, b, c = add_pages(site, "a", "b", "c")
    switch(owner, site)
    fake.on_inspect = lambda address: ask(owner, site, [c]) and None if address == HOME + "a" else None
    work()
    assert fake.order[:3] == ["a", "c", "b"]
    assert len(fake.order) == 3


def test_a_turn_that_starts_while_one_waits_goes_after_it(owner, fake, site):
    _, b = add_pages(site, "a", "b")
    switch(owner, site)
    ask(owner, site, [b])
    work()
    assert fake.order == ["b", "a"]


def test_it_may_use_what_is_kept_back_for_it(owner, fake, site):
    [a, b] = add_pages(site, "a", "b")
    ask(owner, site, [a])
    work()
    Allowance.objects.update(used=allowance.A_DAY - 1)
    assert "only 1 more check today" in ask(owner, site, [a, b], 400)["detail"]
    ask(owner, site, [b])
    work()
    assert owner.get(url(site)).json()["properties"][0]["used"] == allowance.A_DAY


def test_it_says_when_the_day_runs_out_part_way(owner, fake, site):
    ask(owner, site, add_pages(site, "a", "b"))
    fake.on_inspect = lambda address: Allowance.objects.update(used=allowance.A_DAY) and None
    work()
    assert owner.get(url(site)).json()["now"] == {
        "state": "failed",
        "total": 2,
        "done": 1,
        "error": chosen.USED_UP,
    }


def test_it_goes_on_where_it_stopped(owner, fake, site):
    ask(owner, site, add_pages(site, "a", "b"))

    def die(address):
        if address == HOME + "b" and fake.order == ["a", "b"]:
            raise jobs.LeaseLost

    fake.on_inspect = die
    work()
    Job.objects.filter(kind=chosen.JOB).update(status=Job.Status.QUEUED)
    work()
    assert fake.order == ["a", "b", "b"]


@pytest.mark.parametrize(
    "refused, says",
    [
        (lambda: refusal(403, "PERMISSION_DENIED"), "can't check these pages"),
        (lambda: refusal(403, "PERMISSION_DENIED", "SERVICE_DISABLED"), "is off"),
        (lambda: refusal(503), "isn't answering"),
    ],
)
def test_a_failure_says_what_is_wrong(owner, fake, site, refused, says):
    ask(owner, site, add_pages(site, "a"))
    fake.on_inspect = lambda address: refused()
    work()
    now = owner.get(url(site)).json()["now"]
    assert (now["state"], now["done"]) == ("failed", 0) and says in now["error"]
    assert not PageIndex.objects.filter(checked__isnull=False).exists() and not IndexDay.objects.exists()
    Job.objects.filter(kind=chosen.JOB).update(finished=timezone.now() - timedelta(days=2))
    assert owner.get(url(site)).json()["now"] is None


def test_one_page_google_wont_answer_about_doesnt_stop_the_rest(owner, fake, site):
    ask(owner, site, add_pages(site, "a", "b"))
    fake.on_inspect = lambda address: refusal(403, "PERMISSION_DENIED") if address == HOME + "a" else None
    work()
    now = owner.get(url(site)).json()["now"]
    assert (now["state"], now["done"], now["total"]) == ("done", 1, 2)
    assert PageIndex.objects.get(page__address=HOME + "a").error


def test_pages_in_no_property_or_another_site_are_refused(owner, fake, site):
    [away] = add_pages(site, "x", home="https://other.example.org/")
    [near] = add_pages(site, "a")
    assert "1 of these pages is in none" in ask(owner, site, [near, away], 400)["detail"]
    assert "None of these pages" in ask(owner, site, [away, uuid4()], 400)["detail"]


def test_the_first_pages_refused_do_not_stop_the_rest(owner, fake, site):
    ask(owner, site, add_pages(site, *"abcde"))
    fake.on_inspect = lambda address: refusal(403, "PERMISSION_DENIED") if address[-1] in "abc" else None
    work()
    now = owner.get(url(site)).json()["now"]
    assert (now["state"], now["done"]) == ("done", 2)


def test_one_propertys_failure_leaves_anothers_pages_alone(owner, fake, site):
    fake.add(DOMAIN, {})
    use(owner, site, WWW, DOMAIN)
    pages = add_pages(site, "a") + add_pages(site, "b", home="https://blog.example.com/")
    fake.on_inspect = lambda address: refusal(403, "PERMISSION_DENIED") if address == HOME + "a" else None
    ask(owner, site, pages)
    work()
    now = owner.get(url(site)).json()["now"]
    assert (now["state"], now["done"]) == ("failed", 1) and "can't check" in now["error"]


def test_why_a_property_failed_is_remembered_while_others_go_first(owner, fake, site, monkeypatch):
    fake.add(DOMAIN, {})
    use(owner, site, WWW, DOMAIN)
    pages = add_pages(site, "a") + add_pages(site, "b", "c", home="https://blog.example.com/")
    fake.on_inspect = lambda address: refusal(403, "PERMISSION_DENIED") if address == HOME + "a" else None
    waits = iter([True])
    monkeypatch.setattr(checking, "SLICE_SECONDS", -1)
    monkeypatch.setattr(chosen, "waiting", lambda: len(fake.order) > 1 and next(waits, False))
    ask(owner, site, pages)
    work()
    now = owner.get(url(site)).json()["now"]
    assert (now["state"], now["done"]) == ("failed", 2) and "can't check" in now["error"]
    assert fake.order.count("a") == 1


def test_no_answer_for_any_page_is_said_though_another_check_waits(owner, fake, site, monkeypatch):
    monkeypatch.setattr(checking, "SLICE_SECONDS", -1)
    monkeypatch.setattr(chosen, "waiting", lambda: True)
    fake.on_inspect = lambda address: refusal(503)
    ask(owner, site, add_pages(site, *"ab"))
    work()
    now = owner.get(url(site)).json()["now"]
    assert now["state"] == "failed" and "answer" in now["error"]


@pytest.mark.parametrize("code", [503, 403])
def test_one_odd_last_page_doesnt_fail_a_check_that_made_way(owner, fake, site, monkeypatch, code):
    monkeypatch.setattr(checking, "SLICE_SECONDS", -1)
    monkeypatch.setattr(chosen, "waiting", lambda: True)
    fake.on_inspect = lambda address: refusal(code) if address.endswith("c") else None
    ask(owner, site, add_pages(site, *"abc"))
    work()
    now = owner.get(url(site)).json()["now"]
    assert (now["state"], now["done"], now["total"]) == ("done", 2, 3)


def test_an_outage_after_an_answer_is_said_though_another_check_waits(owner, fake, site, monkeypatch):
    monkeypatch.setattr(checking, "SLICE_SECONDS", -1)
    monkeypatch.setattr(chosen, "waiting", lambda: True)
    fake.on_inspect = lambda address: None if address.endswith("a") else refusal(503)
    ask(owner, site, add_pages(site, *"abcdefg"))
    work()
    now = owner.get(url(site)).json()["now"]
    assert (now["state"], now["done"]) == ("failed", 1) and "isn't answering" in now["error"]
    assert "g" not in fake.order


def test_an_outage_from_the_start_ends_a_check_after_a_few(owner, fake, site, monkeypatch):
    monkeypatch.setattr(checking, "SLICE_SECONDS", -1)
    monkeypatch.setattr(chosen, "waiting", lambda: True)
    fake.on_inspect = lambda address: refusal(503)
    ask(owner, site, add_pages(site, *"abcdefg"))
    work()
    now = owner.get(url(site)).json()["now"]
    assert now["state"] == "failed" and "isn't answering" in now["error"]
    assert "d" not in fake.order


def test_one_that_stood_aside_is_not_finished_by_the_worker_that_let_it_go(owner, fake, site, monkeypatch):
    monkeypatch.setattr(checking, "SLICE_SECONDS", -1)
    waits = iter([True])
    monkeypatch.setattr(chosen, "waiting", lambda: next(waits, False))
    real, held = chosen.stand_aside, []

    def taken(*args):
        try:
            real(*args)
        finally:
            # Another worker has it before this one has let go.
            held.append(jobs.claim((chosen.JOB,)))

    monkeypatch.setattr(chosen, "stand_aside", taken)
    ask(owner, site, add_pages(site, *"abc"))
    jobs.run_next((chosen.JOB,))
    assert Job.objects.get(kind=chosen.JOB).status == "running"
    jobs.run(held[0])
    now = owner.get(url(site)).json()["now"]
    assert (now["state"], now["done"]) == ("done", 3)


def test_checks_by_themselves_leave_what_was_promised(owner, fake, site, monkeypatch):
    add_pages(site, *"abcd")
    monkeypatch.setattr(chosen, "_promised", lambda: {allowance.key_of(WWW): allowance.A_DAY - 2})
    switch(owner, site)
    work()
    assert len(fake.inspected) == 2


def test_a_property_taken_off_before_it_starts_is_said(owner, fake, site):
    ask(owner, site, add_pages(site, "a"))
    SiteProperty.objects.all().delete()
    work()
    assert owner.get(url(site)).json()["now"]["error"] == chosen.CHANGED and not fake.inspected


def test_what_is_waiting_counts_against_what_is_left(owner, fake, site):
    pages = add_pages(site, "a", "b")
    other = site_for(owner, WWW + "other/", name="Other")
    use(owner, other, WWW)
    for page in pages:
        SitePage.objects.create(workspace_id=page.workspace_id, site_id=other, page=page)
    ask(owner, site, pages[:1])
    work()
    Allowance.objects.update(used=allowance.A_DAY - 2)
    ask(owner, site, pages)
    assert "no more checks today" in ask(owner, other, pages, 400)["detail"]


def test_a_check_past_the_end_of_the_day_counts_on_both(owner, fake, site, monkeypatch):
    today = google_today()
    now = [today]
    for module in (checking, allowance, chosen):
        monkeypatch.setattr(module, "google_today", lambda: now[0])
    ask(owner, site, add_pages(site, "a", "b"))
    fake.on_inspect = lambda a: now.__setitem__(0, today + timedelta(days=1)) if a[-1] == "b" else None
    work()
    assert list(IndexDay.objects.order_by("day").values_list("day", "checked")) == [
        (today, 1),
        (today + timedelta(days=1), 2),
    ]


def test_long_checks_take_turns(owner, fake, site, monkeypatch):
    monkeypatch.setattr(checking, "SLICE_SECONDS", -1)
    kept = []
    real = chosen.stand_aside
    monkeypatch.setattr(chosen, "stand_aside", lambda *a: (kept.append(IndexDay.objects.count()), real(*a)))
    ask(owner, site, add_pages(site, "a", "b"))
    for name, tails_ in (("Two", "cd"), ("Three", "ef")):
        other = site_for(owner, f"{WWW}{name.lower()}/", name=name)
        use(owner, other, WWW)
        ask(owner, other, add_pages(other, *tails_))
    work()
    assert "".join(fake.order) == "acebdf"
    # The day is written before each is let go of.
    assert kept[:3] == [1, 2, 3]
    now = owner.get(url(site)).json()["now"]
    assert (now["state"], now["done"], now["total"]) == ("done", 2, 2)


def test_what_a_running_check_still_has_to_ask_is_promised(owner, fake, site, monkeypatch):
    found = []
    monkeypatch.setattr(
        chosen, "_keep", lambda *a, real=chosen._keep: (real(*a), found.append(dict(chosen._promised())))
    )
    ask(owner, site, add_pages(site, *"abc"))
    work()
    assert [sum(f.values()) for f in found] == [2, 1, 0]
    assert not chosen._promised()


def test_unlike_failures_are_not_added_up(owner, fake, site):
    ask(owner, site, add_pages(site, *"abcdefg"))
    refused = {
        "b": refusal(403, "PERMISSION_DENIED"),
        "c": refusal(403, "PERMISSION_DENIED"),
        "d": refusal(500),
    }
    fake.on_inspect = lambda address: refused.get(address[-1])
    work()
    now = owner.get(url(site)).json()["now"]
    assert (now["state"], now["done"]) == ("done", 4)


def test_access_lost_part_way_ends_it(owner, fake, site, monkeypatch):
    monkeypatch.setattr(chosen, "REFUSED_IN_A_ROW", 3)
    ask(owner, site, add_pages(site, *"abcdefgh"))
    fake.on_inspect = lambda address: refusal(403, "PERMISSION_DENIED") if len(fake.order) > 1 else None
    work()
    now = owner.get(url(site)).json()["now"]
    assert (now["state"], now["done"]) == ("failed", 1) and "can't check" in now["error"]
    # The last was the page it had answered for, asked again.
    assert len(fake.inspected) == 5


def test_an_answer_ends_the_notice_that_there_is_no_access(owner, fake, site):
    pages = add_pages(site, "a")
    switch(owner, site)
    fake.on_inspect = lambda address: refusal(403, "PERMISSION_DENIED")
    work()
    assert owner.get(url(site)).json()["properties"][0]["problem"] == "no-access"
    fake.on_inspect = lambda address: None
    ask(owner, site, pages)
    work()
    assert owner.get(url(site)).json()["properties"][0]["problem"] == ""


def test_a_job_waiting_for_a_worker_counts_as_checking(owner, fake, site):
    add_pages(site, "a")
    said = switch(owner, site)
    assert owner.get(url(site)).json()["checking"], said
    work()
    after = owner.get(url(site)).json()
    assert (after["checking"], after["waiting"]) == (False, 0)


def test_it_stops_when_google_is_disconnected_or_the_person_loses_their_role(owner, fake, site):
    [a] = add_pages(site, "a")
    ask(owner, site, [a])
    Membership.objects.update(role="member")
    work()
    Membership.objects.update(role="owner")
    assert owner.get(url(site)).json()["now"]["error"] == chosen.NO_ACCESS
    ask(owner, site, [a])
    disconnect(owner)
    work()
    assert owner.get(url(site)).json()["now"]["state"] == "failed"
    assert fake.inspected == []


# --- the lists ----------------------------------------------------------------------------


def test_the_list_says_how_each_page_stands(owner, fake, site, monkeypatch):
    add_pages(site, "a", "b", "c")
    fake.answers[HOME + "b"] = answer(
        "NEUTRAL",
        "Alternate page with proper canonical tag",
        googleCanonical=HOME + "a",
        userCanonical=HOME + "a",
    )
    fake.on_inspect = lambda address: refusal(400, "INVALID_ARGUMENT") if address == HOME + "c" else None
    switch(owner, site)
    work()
    found = listed(owner, site, "?sort=address")
    assert tails(found) == ["a", "b", "c"]
    a, b, c = found["rows"]
    assert (a["status"], a["reason"], a["google_address"]) == ("indexed", "Submitted and indexed", "")
    assert (a["rich"], a["rich_types"], a["clicks"]) == ("PASS", ["FAQ"], None)
    assert (b["status"], b["google_address"], b["own_address"]) == ("not-indexed", HOME + "a", HOME + "a")
    # Never "not indexed" for a page Google has said nothing about.
    assert (c["status"], c["reason"], c["checked"]) == ("unknown", "", None)
    assert found["counts"] == {"indexed": 1, "not_indexed": 1, "unknown": 1}
    assert [(r["reason"], r["indexed"], r["pages"]) for r in found["reasons"]] == [
        ("Alternate page with proper canonical tag", False, 1),
        ("Submitted and indexed", True, 1),
    ]
    assert all(r["meaning"] for r in found["reasons"])
    assert found["days"] == [{"day": google_today().isoformat(), "pages": 3, "checked": 2, "indexed": 1}]


def test_it_is_searched_narrowed_and_sorted(owner, fake, site, monkeypatch):
    add_pages(site, "a", "b", "c", "d")
    fake.answers[HOME + "b"] = fake.answers[HOME + "c"] = NOT_INDEXED
    clicks(monkeypatch, {"a": 1, "b": 5, "c": 9})
    monkeypatch.setattr(listing.search_pages, "_last_day", lambda w, s: google_today())
    ask(owner, site, list(Page.objects.exclude(address=HOME + "d")))
    work()
    assert tails(listed(owner, site)) == ["c", "b", "a", "d"]
    assert tails(listed(owner, site, "?status=not-indexed")) == ["c", "b"]
    assert tails(listed(owner, site, "?status=unknown")) == ["d"]
    assert tails(listed(owner, site, "?reason=Submitted and indexed")) == ["a"]
    assert tails(listed(owner, site, "?q=EXAMPLE.com/b")) == ["b"]
    # One without a date comes last whichever way it is sorted.
    assert tails(listed(owner, site, "?sort=checked"))[-1] == "d"
    assert tails(listed(owner, site, "?sort=checked&direction=desc"))[-1] == "d"
    assert owner.get(url(site, "/pages?sort=answer")).status_code == 422
    monkeypatch.setattr("googleindex.api.PAGE_SIZE", 3)
    assert tails(listed(owner, site, "?page=9")) == ["d"]


def test_a_page_shows_its_history(owner, fake, site):
    [page] = add_pages(site, "a")
    switch(owner, site)
    work()
    fake.answers[HOME + "a"] = {
        **NOT_INDEXED,
        "richResultsResult": {
            "detectedItems": [
                {
                    "richResultType": "FAQ",
                    "items": [
                        {"name": "One", "issues": [{"issueMessage": "Missing name", "severity": "ERROR"}]},
                        {"name": "Two", "issues": [{"issueMessage": "Add a date", "severity": "WARNING"}]},
                    ],
                }
            ]
        },
    }
    Allowance.objects.update(day=google_today() - timedelta(days=1))
    PageIndex.objects.update(tried=timezone.now() - timedelta(days=2))
    turn(site)
    found = owner.get(url(site, f"/pages/{page.id}")).json()
    assert [h["status"] for h in found["history"]] == ["not-indexed", "indexed"]
    assert found["meaning"].startswith("Google read the page")
    assert found["sitemaps"] == ["https://www.example.com/sitemap.xml"]
    assert found["row"]["status"] == "not-indexed" and found["row"]["site_url"] == WWW
    assert found["link"].startswith("https://search.google.com/")
    assert found["rich"] == [
        {
            "type": "FAQ",
            "items": 2,
            "issues": [{"message": "Missing name", "error": True}, {"message": "Add a date", "error": False}],
        }
    ]


def test_a_link_from_an_answer_only_ever_leads_to_google():
    assert listing._search_console({"inspectionResultLink": "javascript:alert(1)"}) == ""
    assert listing._search_console({"inspectionResultLink": "https://search.google.com.evil.example/"}) == ""


def test_an_answer_in_another_shape_is_read_as_empty():
    assert listing.rich_of({"richResultsResult": "x"}) == []
    assert listing.rich_of({"richResultsResult": {"detectedItems": [None, {"items": 3}]}}) == [
        {"type": "", "items": 0, "issues": []}
    ]


def test_the_same_page_spelled_another_way_is_not_another_address():
    assert listing.other("https://www.example.com:443/a", "https://www.example.com/a") == ""
    assert listing.other("https://www.example.com/a/", "https://www.example.com/a") != ""


def test_reasons_are_known_by_their_letters_and_no_more():
    assert reasons.meaning("Crawled – currently not indexed") == reasons.meaning(
        "Crawled - currently not indexed"
    )
    assert reasons.meaning("Excluded by ‘noindex’ tag")
    assert reasons.meaning("Something Google says from next year") == ""


def test_it_is_for_owners_and_admins_of_the_workspace(owner, fake, site):
    [page] = add_pages(site, "a")
    assert owner.get(url(str(uuid4()), "/pages")).status_code == 404
    assert owner.get(url(site, f"/pages/{uuid4()}")).status_code == 404
    Membership.objects.update(role="member")
    for tail in ("/pages", f"/pages/{page.id}"):
        assert owner.get(url(site, tail)).status_code == 403
    ask(owner, site, [page], 403)


def test_every_kind_of_check_shares_the_thread():
    assert set(jobs.INSPECT_KINDS) == {checking.JOB, chosen.JOB, sitemaps.JOB}


# --- needs attention ------------------------------------------------------------------------


def known(page: Page, ago: int = 3, **more) -> PageIndex:
    """What Google said of a page, without asking."""
    now = timezone.now()
    fields = {
        "checked": now,
        "indexed": False,
        "coverage": "Crawled - currently not indexed",
        "crawled": now,
        **more,
    }
    return PageIndex.objects.create(
        workspace_id=page.workspace_id,
        page=page,
        address=page.address,
        tried=now,
        changed=now - timedelta(days=ago),
        **fields,
    )


def change(page: Page, ago: int, indexed: bool | None, address: str = "") -> None:
    IndexChange.objects.create(
        workspace_id=page.workspace_id,
        page=page,
        address=address or page.address,
        seen=timezone.now() - timedelta(days=ago),
        indexed=indexed,
    )


def needs(client, site: str) -> dict:
    return {n["need"]: n["pages"] for n in listed(client, site)["needs"]}


def test_a_page_that_dropped_out_says_when(owner, fake, site):
    out, never, back = add_pages(site, "out", "never", "back")
    for page, indexed in ((out, False), (never, False), (back, True)):
        known(page, indexed=indexed)
    for ago, indexed in ((40, True), (30, False), (20, True), (9, False), (3, None), (2, False)):
        change(out, ago, indexed)
    change(never, 9, False)
    for ago, indexed in ((20, True), (9, False), (3, True)):
        change(back, ago, indexed)
    found = listed(owner, site, "?need=dropped")
    assert tails(found) == ["out"]
    # The last time it dropped, not the first, and not when the reason changed after that.
    assert found["rows"][0]["dropped"][:10] == (timezone.now() - timedelta(days=9)).date().isoformat()
    assert needs(owner, site)["dropped"] == 1


def test_a_page_that_moved_did_not_drop_out(owner, fake, site):
    [page] = add_pages(site, "a")
    known(page)
    change(page, 40, True, HOME + "old")
    change(page, 9, False)
    assert needs(owner, site)["dropped"] == 0


def test_a_page_not_asked_about_lately_is_not_called_stale(owner, fake, site):
    [page] = add_pages(site, "a")
    then = timezone.now() - timedelta(days=100)
    known(page, checked=then, indexed=True, crawled=then - timedelta(days=1))
    assert needs(owner, site)["stale"] == 0


def test_a_new_page_is_given_two_weeks(owner, fake, site):
    now = timezone.now()
    add_pages(site, "old", seen=now - timedelta(days=200))
    pages = {}
    for tail, days in (("late", 15), ("early", 13), ("long", 91), ("in", 15), ("unasked", 15)):
        [pages[tail]] = add_pages(site, tail, seen=now - timedelta(days=days))
    for tail in ("late", "early", "long", "in"):
        known(pages[tail], indexed=tail == "in")
    assert tails(listed(owner, site, "?need=new-out")) == ["late"]


def test_the_pages_a_site_started_with_are_not_new(owner, fake, site):
    pages = add_pages(site, "a", "b", seen=timezone.now() - timedelta(days=20))
    for page in pages:
        known(page)
    assert needs(owner, site)["new-out"] == 0


def test_a_new_sites_pages_are_not_new_when_another_site_had_some(owner, fake, site):
    [shared] = add_pages(site, "au/shared")
    other = site_for(owner, WWW + "other/", name="Other")
    since = timezone.now() - timedelta(days=20)
    SitePage.objects.create(workspace_id=shared.workspace_id, site_id=other, page=shared, listed=since)
    for page in add_pages(other, "x", "y", seen=since):
        known(page)
    assert needs(owner, other)["new-out"] == 0
    # Nor are those listed before that was kept, while one that came later is.
    SitePage.objects.filter(page=shared).update(listed=None)
    assert needs(owner, other)["new-out"] == 2


def test_a_page_not_crawled_for_ninety_days(owner, fake, site):
    now = timezone.now()
    for tail, crawled in (("stale", now - timedelta(days=94)), ("lately", now), ("never", None)):
        known(add_pages(site, tail)[0], indexed=True, crawled=crawled)
    assert tails(listed(owner, site, "?need=stale")) == ["stale"]


def test_another_address_counts_only_when_the_page_did_not_ask_for_it(owner, fake, site):
    known(add_pages(site, "leads")[0], google_canonical=HOME + "main", coverage="Page with redirect")
    for tail, own in (("asked", HOME + "main"), ("not-asked", HOME + "not-asked"), ("silent", "")):
        known(add_pages(site, tail)[0], google_canonical=HOME + "main", user_canonical=own)
    assert sorted(tails(listed(owner, site, "?need=other-address"))) == ["not-asked", "silent"]


def test_sitemaps_and_clicks_are_unknown_until_they_are_read(owner, fake, site, monkeypatch):
    pages = {tail: add_pages(site, tail)[0] for tail in ("in", "out", "missing")}
    known(pages["in"], indexed=True)
    known(pages["out"])
    known(pages["missing"], indexed=True)
    found = needs(owner, site)
    assert (found["sitemap-out"], found["clicks-no-sitemap"]) == (None, None)
    for tail, mapped in (("in", True), ("out", True), ("missing", False)):
        SitePage.objects.filter(page=pages[tail]).update(in_sitemap=mapped)
    found = needs(owner, site)
    assert (found["sitemap-out"], found["clicks-no-sitemap"]) == (1, None)
    clicks(monkeypatch, {"in": 4, "missing": 2})
    monkeypatch.setattr(listing.search_pages, "_last_day", lambda w, s: google_today())
    assert needs(owner, site)["clicks-no-sitemap"] == 1
    assert tails(listed(owner, site, "?need=clicks-no-sitemap")) == ["missing"]
    # One that came since, with clicks: it may be in the sitemap or not.
    add_pages(site, "late")
    clicks(monkeypatch, {"in": 4, "missing": 2, "late": 9})
    [found] = [n for n in listed(owner, site)["needs"] if n["need"] == "clicks-no-sitemap"]
    assert found == {"need": "clicks-no-sitemap", "pages": 1, "least": True, "figures": False}
    clicks(monkeypatch, {"in": 4, "late": 9})
    assert needs(owner, site)["clicks-no-sitemap"] is None
    assert tails(listed(owner, site, "?need=sitemap-out")) == ["out"]
    assert owner.get(url(site, "/pages?need=luck")).status_code == 422


def test_a_page_that_comes_back_to_the_list_is_not_new(owner, fake, site):
    now = timezone.now()
    page, _ = add_pages(site, "a", "b", seen=now - timedelta(days=40))
    known(page)
    SitePage.objects.filter(page=page).update(listed=now - timedelta(days=20))
    assert needs(owner, site)["new-out"] == 0
