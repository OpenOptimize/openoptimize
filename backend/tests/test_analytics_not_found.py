# ruff: noqa: F811 - fixtures of another file
"""Addresses people land on that a site has no page at (docs/decisions/0146). All made up."""

from __future__ import annotations

import pytest
from django.utils import timezone

from analytics import importing
from analytics import titles as wording
from analytics.importing import _came
from analytics.models import AnalyticsPart, AnalyticsProperty, Kind, NotFoundDay, NotFoundTitles
from sites.addresses import page_key
from sites.models import Page, PageUrl, Site, SitePage

from .helpers import send
from .test_analytics_import import NUMBER, ago, fake, site, use, visit, work  # noqa: F401
from .test_site_pages import make_site

HOST = "www.example.com"
GONE = "Page not found - Example"


def lost(path: str, came: str = "", title: str = GONE, **more) -> dict:
    return visit(path, pageTitle=title, pageReferrer=came, **more)


def get(client, site: str, status: int = 200, **asked) -> dict:
    said = client.get(f"/api/sites/{site}/not-found", asked)
    assert said.status_code == status, said.content
    return said.json()


def by_name(said: dict) -> dict[str, dict]:
    return {row["name"].removeprefix(HOST): row for row in said["rows"]}


def titles(client, site: str, words, status: int = 200) -> dict:
    said = send(client, "put", f"/api/sites/{site}/not-found/titles", {"titles": words})
    assert said.status_code == status, said.content
    return said.json()


def a_page(site: str, path: str, title: str = "", **more) -> Page:
    own = Site.objects.get(id=site)
    now = timezone.now()
    address = f"https://{HOST}{path}"
    page = Page.objects.create(
        workspace=own.workspace, address=address, title=title, first_seen=now, last_seen=now, **more
    )
    key, host, found = page_key(address)
    PageUrl.objects.create(workspace=own.workspace, page=page, key=key, host=host, path=found)
    SitePage.objects.create(workspace=own.workspace, site=own, page=page)
    return page


pytestmark = pytest.mark.django_db(transaction=True)


def test_only_pages_whose_title_says_so_are_kept(owner, fake, site):
    fake.add(days={ago(4): [
        visit("/", sessions=9),
        lost("/old", "https://other.example/list?email=sam@agency.example#x", sessions=3),
        lost("/old", f"https://{HOST}/guides/", sessions=1),
        visit("/peugeot", pageTitle="Peugeot 404 parts", sessions=5),
    ]})  # fmt: skip
    use(owner, site, NUMBER)
    work()
    assert set(NotFoundDay.objects.values_list("came", "views")) == {
        ("other.example/list", 3),
        (f"{HOST}/guides", 1),
    }
    [row] = get(owner, site)["rows"]
    assert (row["name"], row["title"], row["views"], row["before"]) == (f"{HOST}/old", GONE, 4, None)
    assert row["address"] == f"https://{HOST}/old"
    assert [one["source"] for one in row["came"]] == ["other.example/list", f"{HOST}/guides"]
    assert not row["made_up"] and row["ai"] == []


def test_one_an_ai_tool_led_to_is_made_up_unless_it_was_a_page(owner, fake, site):
    a_page(site, "/was-here")
    fake.add(days={ago(4): [
        lost("/invented", "https://chatgpt.com/", sessions=2),
        lost("/was-here", "https://www.perplexity.ai/search", sessions=1),
        lost("/typed"),
    ]})  # fmt: skip
    use(owner, site, NUMBER)
    work()
    rows = by_name(get(owner, site))
    assert {name: (r["made_up"], r["was_page"]) for name, r in rows.items()} == {
        "/invented": (True, False),
        "/was-here": (False, True),
        "/typed": (False, False),
    }
    assert rows["/invented"]["ai"] == [{"source": "ChatGPT", "views": 2}]
    assert set(by_name(get(owner, site, show="ai"))) == {"/invented", "/was-here"}
    assert set(by_name(get(owner, site, show="was_page"))) == {"/was-here"}
    assert set(by_name(get(owner, site, q="INVENT"))) == {"/invented"}


def test_the_page_with_the_most_alike_address_is_suggested(owner, fake, site):
    a_page(site, "/guides/clean-gutters", "Clean gutters")
    a_page(site, "/guides/clean-gutters-fast-and-well")
    a_page(site, "/guides/paint-a-fence")
    a_page(site, "/guides/gutters-clean-up", status_code=404)
    fake.add(days={ago(4): [
        lost("/blog/clean-gutters-guide", sessions=3),
        lost("/guides/unrelated"),
        lost("/guides/clean-gutters"),
    ]})  # fmt: skip
    use(owner, site, NUMBER)
    work()
    rows = by_name(get(owner, site))
    assert rows["/blog/clean-gutters-guide"]["nearest"]["title"] == "Clean gutters"
    assert rows["/guides/unrelated"]["nearest"] is None
    # Never itself.
    assert rows["/guides/clean-gutters"]["nearest"]["address"].endswith("/clean-gutters-fast-and-well")


def test_a_word_in_most_addresses_makes_none_alike(owner, fake, site):
    for n in range(12):
        a_page(site, f"/guides/room-{n}")
    a_page(site, "/guides/room-kitchen")
    fake.add(days={ago(4): [lost("/guides/room-99"), lost("/room-kitchen")]})
    use(owner, site, NUMBER)
    work()
    rows = by_name(get(owner, site))
    assert rows["/guides/room-99"]["nearest"] is None
    assert rows["/room-kitchen"]["nearest"]["address"].endswith("/guides/room-kitchen")


def test_other_words_ask_google_for_every_day_again(owner, fake, site):
    fake.add(days={
        ago(3): [lost("/a"), lost("/b", title="Nothing here, mate")],
        ago(60): [lost("/c", title="Nothing here, mate")],
    })  # fmt: skip
    use(owner, site, NUMBER)
    work()
    assert get(owner, site)["usual"] and set(by_name(get(owner, site))) == {"/a"}
    said = titles(owner, site, ["  Nothing   here ", "nothing here", ""])
    assert said == {"titles": ["Nothing here"], "usual": False}
    # Until they are in, those days aren't known.
    waits = get(owner, site)
    assert waits["absent"] and waits["coming"] and not waits["rows"]
    assert owner.get(f"/api/sites/{site}/not-found.csv").status_code == 400
    fake.asked.clear()
    work()
    assert set(by_name(get(owner, site, range="all"))) == {"/b", "/c"}
    asked = [b for b in fake.asked if "dimensionFilter" in b]
    # Only this kind is read again for the settled day.
    assert len(fake.kinds_asked(ago(60))) == 1 and asked
    # What came in for other words is gone, so going back to the usual ones asks again too.
    assert titles(owner, site, None)["usual"]
    assert AnalyticsProperty.objects.get().status == "queued"


def test_words_changed_while_an_import_ends_are_read_by_it(owner, fake, site, monkeypatch):
    fake.add(days={ago(3): [lost("/a"), lost("/b", title="Oh dear")]})
    use(owner, site, NUMBER)
    read, changed = importing._read, []

    def then_change(*given):
        read(*given)
        if not changed:
            changed.append(titles(owner, site, ["oh dear"]))

    monkeypatch.setattr(importing, "_read", then_change)
    work()
    assert changed and AnalyticsProperty.objects.get().status == "done"
    assert set(by_name(get(owner, site))) == {"/b"}


def test_google_is_asked_for_the_words_as_typed(owner, fake, site):
    fake.add(days={ago(3): [visit("/")]})
    use(owner, site, NUMBER)
    work()
    titles(owner, site, ["Außer Betrieb", "außer betrieb"])
    [row] = AnalyticsProperty.objects.all()
    assert wording.titles_for(row) == ["Außer Betrieb"]
    work()
    row.refresh_from_db()
    assert row.not_found_titles == ["Außer Betrieb"]
    # Other capitals find the same titles, so nothing is asked for again.
    titles(owner, site, ["AUßER BETRIEB"])
    row.refresh_from_db()
    assert row.status == "done"


def test_a_site_with_its_own_words_can_be_deleted(owner, fake, site):
    titles(owner, site, ["Oh dear"])
    assert send(owner, "delete", f"/api/sites/{site}").status_code == 204
    assert not NotFoundTitles.objects.exists() and not Site.objects.filter(id=site).exists()


def test_views_before_are_unknown_until_every_day_of_both_is_in(owner, fake, site):
    fake.add(
        days={ago(3): [lost("/a", sessions=4)], ago(31): [lost("/a", sessions=4)], ago(80): [visit("/")]}
    )
    use(owner, site, NUMBER)
    work()
    said = get(owner, site, compare="previous")
    assert said["compared"] and by_name(said)["/a"]["before"] == by_name(said)["/a"]["views"]
    AnalyticsPart.objects.filter(kind=Kind.NOT_FOUND, day=ago(40)).delete()
    said = get(owner, site, compare="previous")
    assert not said["compared"] and by_name(said)["/a"]["before"] is None


def test_a_site_only_sees_its_own_words(owner, fake, site):
    fake.add(days={ago(3): [lost("/a"), lost("/b", title="Oh dear")]})
    use(owner, site, NUMBER)
    work()
    other = make_site(owner, name="Other", home="https://www.example.com/other")["id"]
    use(owner, other, NUMBER)
    work()
    titles(owner, other, ["oh dear"])
    work()
    assert set(by_name(get(owner, site))) == {"/a"}


@pytest.mark.parametrize("words", [["ab"], ["x" * 101], [f"phrase {n}" for n in range(21)]])
def test_odd_words_are_refused(owner, fake, site, words):
    titles(owner, site, words, 400)


def test_never_held_is_unknown_and_not_none(owner, fake, site):
    assert get(owner, site)["search"]["state"] == "connect"
    fake.add(days={ago(3): [lost("/a")], ago(4): [visit("/")]})
    use(owner, site, NUMBER)
    work()
    AnalyticsPart.objects.filter(kind=Kind.NOT_FOUND, day=ago(4)).delete()
    said = get(owner, site)
    assert said["missing"] == 1 and not said["absent"]
    AnalyticsPart.objects.filter(kind=Kind.NOT_FOUND).delete()
    assert get(owner, site)["absent"]


def test_the_download_is_safe_and_names_the_page_to_send_people_to(owner, fake, site):
    a_page(site, "/clean-gutters")
    fake.add(days={ago(3): [lost("/clean-gutter/gutters", title="=1+1 page not found")]})
    use(owner, site, NUMBER)
    work()
    text = owner.get(f"/api/sites/{site}/not-found.csv").content.decode("utf-8-sig")
    assert f"https://{HOST}/clean-gutters," in text and "'=1+1" in text


@pytest.mark.parametrize(
    ("said", "kept"),
    [
        ("https://WWW.Other.example/a/?q=sam#top", "www.other.example/a"),
        ("https://other.example", "other.example"),
        ("https://sam:secret@other.example/a", "other.example/a"),
        ("android-app://com.example.app/", "com.example.app"),
        ("(not set)", ""),
        ("https://[bad", ""),
        ("", ""),
    ],
)
def test_where_people_came_from_is_kept_without_what_could_be_theirs(said, kept):
    assert _came(said) == kept
