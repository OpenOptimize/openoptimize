"""Alerts about Google's index and Core Web Vitals: docs/decisions/0201. Every answer is made up."""

# ruff: noqa: F811 (fixtures)

from datetime import date, timedelta

import pytest
from django.utils import timezone

from alerts.models import Alert, SiteCheck
from briefs import jobs
from googledata.models import SiteProperty
from googledata.properties import GOOGLE_ZONE, google_today
from googleindex import checking, checks
from googleindex.models import IndexChange, IndexDay, PageIndex
from sites.models import Page, SitePage

from . import test_web_vitals as vitals
from .test_google_index import (  # noqa: F401 (fixtures)
    HOME,
    add_pages,
    again,
    answer,
    fake,
    site,
    switch,
    turn,
    work,
)
from .test_google_index_screen import ask, refusal

pytestmark = pytest.mark.django_db(transaction=True)
OUT = answer("NEUTRAL", "Crawled - currently not indexed")
GONE = answer("NEUTRAL", "Not found (404)")


def look() -> None:
    while jobs.run_next(jobs.ALERT_KINDS):
        pass


def open_(check: str) -> list[Alert]:
    rows = Alert.objects.filter(check_name=check, status=Alert.Status.OPEN)
    return list(rows.order_by("created"))


def next_turn(owner, site) -> None:
    again(owner, site)
    look()


# --- pages that dropped out ---------------------------------------------------------------


def test_a_page_that_drops_out_is_said_until_it_is_back(owner, fake, site):
    add_pages(site, "a", "b")
    switch(owner, site)
    work()
    look()
    assert not Alert.objects.exists()
    fake.answers[HOME + "a"] = OUT
    next_turn(owner, site)
    [alert] = open_("indexing.dropped")
    assert alert.title == "1 page dropped out of Google" and [i["name"] for i in alert.items] == [HOME + "a"]
    assert "Crawled - currently not indexed (1 page)" in alert.notes[0]
    # Another in the same week joins it.
    fake.answers[HOME + "b"] = GONE
    next_turn(owner, site)
    [alert] = open_("indexing.dropped")
    assert alert.title == "2 pages dropped out of Google"
    fake.answers.clear()
    next_turn(owner, site)
    assert not open_("indexing.dropped")


def test_what_someone_asks_about_is_said_the_same_day(owner, fake, site):
    [page] = add_pages(site, "a")
    switch(owner, site)
    work()
    look()
    fake.answers[HOME + "a"] = OUT
    ask(owner, site, [page])
    work()
    look()
    assert len(open_("indexing.dropped")) == 1


def test_a_page_never_in_the_index_did_not_drop_out(owner, fake, site):
    add_pages(site, "a")
    fake.answers[HOME + "a"] = OUT
    switch(owner, site)
    work()
    next_turn(owner, site)
    assert not Alert.objects.exists()


def test_a_page_long_out_is_how_things_are(owner, fake, site):
    add_pages(site, "a")
    switch(owner, site)
    work()
    fake.answers[HOME + "a"] = OUT
    next_turn(owner, site)
    assert open_("indexing.dropped")
    IndexChange.objects.filter(indexed=False).update(seen=timezone.now() - checks.SETTLED)
    next_turn(owner, site)
    assert not open_("indexing.dropped")


def test_an_answer_that_says_nothing_leaves_the_alert(owner, fake, site):
    add_pages(site, "a")
    switch(owner, site)
    work()
    fake.answers[HOME + "a"] = OUT
    next_turn(owner, site)
    fake.answers[HOME + "a"] = answer("VERDICT_UNSPECIFIED", "")
    next_turn(owner, site)
    assert PageIndex.objects.get().indexed is None and open_("indexing.dropped")
    # But for no longer than one that says it is out.
    Alert.objects.update(began=google_today() - checks.SETTLED)
    next_turn(owner, site)
    assert not open_("indexing.dropped")


def test_a_pause_right_after_a_part_of_a_turn_keeps_no_alert_waiting(owner, fake, site, monkeypatch):
    add_pages(site, "a", "b")
    switch(owner, site)
    work()
    look()
    fake.answers[HOME + "a"] = OUT
    fake.on_inspect = lambda address: refusal(503) if address.endswith("b") else None
    # A part of a turn ends after each page, and the next begins with no answer.
    monkeypatch.setattr(checking, "SLICE_SECONDS", -1)
    monkeypatch.setattr(checking, "IN_A_ROW", 1)
    next_turn(owner, site)
    assert open_("indexing.dropped")


def test_the_next_turn_queued_meanwhile_keeps_no_alert_waiting(owner, fake, site, monkeypatch):
    add_pages(site, "a", "b")
    switch(owner, site)
    work()
    look()
    fake.answers[HOME + "a"] = OUT

    def ask_of(address):
        if address.endswith("b"):
            return refusal(503)
        # As the schedule does while this turn is still going.
        workspace = Page.objects.get(address=address).workspace
        jobs.enqueue(workspace, checking.JOB, {"subject": str(site)})

    fake.on_inspect = ask_of
    monkeypatch.setattr(checking, "SLICE_SECONDS", -1)
    monkeypatch.setattr(checking, "IN_A_ROW", 1)
    next_turn(owner, site)
    assert open_("indexing.dropped")


def test_turning_checking_off_ends_its_alerts(owner, fake, site):
    add_pages(site, "a")
    switch(owner, site)
    work()
    fake.answers[HOME + "a"] = OUT
    next_turn(owner, site)
    switch(owner, site, False)
    look()
    assert not open_("indexing.dropped")


def test_nothing_is_said_before_google_answers(owner, fake, site):
    add_pages(site, "a")
    fake.live.clear()
    switch(owner, site)
    work()
    look()
    assert not Alert.objects.exists() and not IndexDay.objects.exists()
    assert {row.unsure for row in SiteCheck.objects.filter(check_name__startswith="indexing.")} == {
        "Google hasn't answered for any page yet."
    }


# --- new pages ----------------------------------------------------------------------------


@pytest.mark.parametrize(("age", "said"), [(13, False), (15, True), (91, False)])
def test_new_pages_get_two_weeks(owner, fake, site, age, said):
    add_pages(site, "old")
    [page] = add_pages(site, "new", seen=timezone.now() - timedelta(days=age))
    fake.answers[HOME + "new"] = OUT
    switch(owner, site)
    work()
    look()
    found = open_("indexing.new-out")
    assert bool(found) == said
    if said:
        assert found[0].title == "1 new page not in Google"
        assert found[0].began == (page.first_seen + timedelta(days=14)).astimezone(GOOGLE_ZONE).date()
        fake.answers.clear()
        next_turn(owner, site)
        assert not open_("indexing.new-out")


# --- too few ------------------------------------------------------------------------------


def stands(site: str, pages: int, checked: int, indexed: int, ago: int = 0) -> None:
    row = {"pages": pages, "checked": checked, "indexed": indexed}
    workspace = SitePage.objects.filter(site_id=site).first().workspace_id
    day = google_today() - timedelta(days=ago)
    IndexDay.objects.create(workspace_id=workspace, site_id=site, day=day, **row)


def look_at(site: str, monkeypatch, *found: int) -> list[Alert]:
    monkeypatch.setattr(
        checking, "counts", lambda w, s: dict(zip(("pages", "checked", "indexed"), found, strict=True))
    )
    PageIndex.objects.update(tried=timezone.now() - timedelta(days=1))
    turn(site)
    look()
    return open_("indexing.coverage")


def test_too_few_in_the_index_is_said_and_over_only_when_clear_of_the_limit(owner, fake, site, monkeypatch):
    add_pages(site, "a")
    switch(owner, site)
    work()
    assert not look_at(site, monkeypatch, 100, 100, 50)
    stands(site, 100, 100, 60, ago=3)
    stands(site, 100, 100, 49, ago=2)
    stands(site, 100, 70, 10, ago=1)
    [alert] = look_at(site, monkeypatch, 100, 90, 44)
    assert alert.title == "Only 48% of pages are in Google"
    assert alert.began == google_today() - timedelta(days=2)
    assert [p["value"] for p in alert.series["points"][-4:]] == [60, 49, None, 48.9]
    assert any("10 pages have no clear answer" in note for note in alert.notes)
    assert look_at(site, monkeypatch, 100, 100, 51)
    assert not look_at(site, monkeypatch, 100, 100, 52)


def test_a_small_site_or_one_hardly_checked_gets_none(owner, fake, site, monkeypatch):
    add_pages(site, "a")
    switch(owner, site)
    work()
    assert not look_at(site, monkeypatch, 19, 19, 0)
    assert not look_at(site, monkeypatch, 100, 79, 0)
    assert "fewer than 80%" in SiteCheck.objects.get(check_name="indexing.coverage").unsure
    assert look_at(site, monkeypatch, 100, 80, 0)
    # One answer fewer than the limit isn't an end to it.
    assert look_at(site, monkeypatch, 20, 19, 0)


def test_a_site_with_nothing_left_to_ask_through_has_no_alerts(owner, fake, site, monkeypatch):
    add_pages(site, "a")
    switch(owner, site)
    work()
    assert look_at(site, monkeypatch, 100, 100, 0)
    SiteProperty.objects.all().delete()
    turn(site)
    look()
    assert not open_("indexing.coverage")


# --- Core Web Vitals ----------------------------------------------------------------------

LAST = date(2026, 12, 26)
PASSES, SLOW = vitals.GOOD, vitals.SLOW


@pytest.fixture
def chrome(monkeypatch) -> vitals.FakeCrux:
    monkeypatch.setenv("GOOGLE_CRUX_API_KEY", vitals.KEY)
    monkeypatch.setattr(vitals.crux, "RETRIES", ())
    made = vitals.FakeCrux()
    monkeypatch.setattr(vitals.crux.httpx, "post", made)
    return made


def next_week(site: str) -> None:
    long_ago = timezone.now() - timedelta(days=8)
    vitals.SiteVitals.objects.update(tried=long_ago)
    vitals.PageVitals.objects.update(tried=long_ago)
    vitals.turn(site)
    look()


def test_a_site_that_no_longer_passes_is_said_until_it_does(owner, chrome, site):
    chrome.held[vitals.ORIGIN, "phone"] = vitals.answer(PASSES, PASSES, SLOW, SLOW)
    vitals.switch(owner, site)
    vitals.work()
    look()
    [alert] = open_("web-vitals.site-worse")
    assert alert.title == "Core Web Vitals no longer pass on phones"
    assert alert.what.endswith("LCP went from 1,800 ms to 4,600 ms.")
    assert alert.began == LAST - timedelta(weeks=1) and alert.day == LAST
    # Google having too few visits to say isn't good news, and nor is another figure that fails.
    for weeks in (
        [PASSES, SLOW, {"inp": 120, "cls": "0.05"}],
        [{**PASSES, "inp": None}, SLOW, {**PASSES, "inp": 600}],
        None,
    ):
        chrome.held[vitals.ORIGIN, "phone"] = weeks and vitals.answer(*weeks, last=LAST + timedelta(weeks=1))
        next_week(site)
        assert open_("web-vitals.site-worse")
    chrome.held[vitals.ORIGIN, "phone"] = vitals.answer(SLOW, PASSES, last=LAST + timedelta(weeks=2))
    next_week(site)
    assert not open_("web-vitals.site-worse")


@pytest.mark.parametrize(
    ("weeks", "said"),
    [
        # Always slow, so nothing changed.
        ([SLOW, SLOW], False),
        # A hair over the limit.
        ([{**PASSES, "lcp": 2450}, {**PASSES, "lcp": 2550}], False),
        ([{**PASSES, "lcp": 2450}, {**PASSES, "lcp": 2550}, {**PASSES, "lcp": 2700}], True),
        # Many times nothing is still next to nothing.
        ([{**PASSES, "cls": "0.09"}, {**PASSES, "cls": "0.105"}], False),
        ([{**PASSES, "cls": "0.00"}, {**PASSES, "cls": "0.13"}], True),
        # It had no figure before, so nobody knows that it got worse.
        ([{"lcp": 1800, "cls": "0.05"}, {**PASSES, "inp": 600}], False),
        # A small move of one figure doesn't hide a big one of another.
        ([{**PASSES, "lcp": 2450, "cls": "0.09"}, {**PASSES, "lcp": 2800, "cls": "0.105"}], True),
        # Since longer than eight weeks.
        ([PASSES, *[SLOW] * 9], False),
        ([PASSES, *[SLOW] * 8], True),
    ],
)
def test_only_a_real_change_for_the_worse_counts(owner, chrome, site, weeks, said):
    chrome.held[vitals.ORIGIN] = vitals.answer(*weeks)
    vitals.switch(owner, site)
    vitals.work()
    look()
    assert len(open_("web-vitals.site-worse")) == (2 if said else 0)


def test_pages_that_got_slower_share_an_alert(owner, chrome, site, monkeypatch):
    add_pages(site, "a", "b", "c")
    for tail in "abc":
        chrome.held[HOME + tail] = vitals.answer(PASSES, SLOW)
    vitals.clicks(monkeypatch, {"a": 50, "b": 90, "c": 9})
    vitals.switch(owner, site)
    vitals.work()
    look()
    [alert] = open_("web-vitals.pages-worse")
    # The page with too few clicks is left out, and each is there once for both kinds of device.
    assert [i["name"] for i in alert.items] == [HOME + "b", HOME + "a"]
    assert alert.title == "2 pages no longer pass Core Web Vitals"
    assert [(f["name"], f["now"]) for f in alert.items[0]["figures"]] == [
        ("LCP on computers (ms)", 4600),
        ("LCP on computers before (ms)", 1800),
        ("LCP on phones (ms)", 4600),
        ("LCP on phones before (ms)", 1800),
    ]
    # A page at a new address is another page's figures.
    Page.objects.filter(address=HOME + "b").update(address=HOME + "moved")
    next_week(site)
    assert [i["name"] for i in open_("web-vitals.pages-worse")[0].items] == [HOME + "a"]
    vitals.switch(owner, site, False)
    look()
    assert not open_("web-vitals.pages-worse")


def test_a_round_cut_short_says_nothing(owner, chrome, site):
    chrome.held[vitals.ORIGIN] = vitals.answer(PASSES, SLOW)
    add_pages(site, "a")
    chrome.held[HOME + "a"] = vitals.refusal(403, "API_KEY_INVALID")
    vitals.switch(owner, site)
    vitals.work()
    look()
    assert not Alert.objects.exists()
    assert not SiteCheck.objects.filter(check_name__startswith="web-vitals").exists()
