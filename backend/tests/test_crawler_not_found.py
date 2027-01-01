"""Addresses crawlers asked for that were never there: docs/decisions/0190. Every log here is made up."""

from __future__ import annotations

import csv
import io

import pytest

from crawlers import figures_api, notfound
from crawlers.models import CrawlerLog
from crawlers.notfound import Closest, words

from .test_crawler_logs import add_file, count, site  # noqa: F401 - fixtures
from .test_crawler_reading import GPTBOT, asked, text
from .test_crawlers_screen import FAKE, ago, checked, pages  # noqa: F401 - fixtures

pytestmark = pytest.mark.django_db(transaction=True)
OWN = ("/au/guides/how-much-does-gutter-cleaning-cost", "/au/guides", "/au/guides/part-2", "/au/roofs-2026")


@pytest.fixture
def looked_for(owner, site):  # noqa: F811
    lines = [
        asked("/au/guides/gutter-cleaning-cost", GPTBOT, ago(2), status=404),
        asked("/au/guides/gutter-cleaning-cost", at=ago(3), status=404),
        asked("/au/nothing-like-it", GPTBOT, ago(3), status=410),
        # Was there once, long before these dates, and sent crawlers on from another.
        asked("/au/gone", at=ago(2), status=404),
        asked("/au/gone", at=ago(50), status=200),
        asked("/au/moved", at=ago(2), status=404),
        asked("/au/moved", at=ago(50), status=301),
        # A page of the site that isn't answering, one refused, a picture, and a fake.
        asked("/au/guides/part-2", at=ago(2), status=404),
        asked("/au/secret", at=ago(2), status=403),
        asked("/au/a.png", at=ago(2), status=404),
        asked("/au/probe", at=ago(2), status=404, ip=FAKE),
    ]
    add_file(owner, site, text(*lines))
    count()
    pages(site, *OWN)
    return site


def get(client, at: dict, **asks) -> dict:
    said = client.get(f"/api/sites/{at['id']}/crawlers/unknown", asks)
    assert said.status_code == 200, said.content
    return said.json()


def test_only_addresses_that_were_never_there_are_listed(owner, looked_for):
    said = get(owner, looked_for)
    assert [(r["at"], r["now"], r["of"], r["status"]) for r in said["rows"]] == [
        ("example.com/au/guides/gutter-cleaning-cost", 2, 2, 404),
        ("example.com/au/nothing-like-it", 1, 1, 410),
    ]
    assert said["rows"][0]["closest"]["address"] == f"https://example.com{OWN[0]}"
    assert said["rows"][1]["closest"] is None


def test_the_list_is_narrowed_like_the_others(owner, looked_for):
    assert [r["now"] for r in get(owner, looked_for, kind="ai")["rows"]] == [1, 1]
    assert get(owner, looked_for, q="nothing")["total"] == 1
    assert [r["at"] for r in get(owner, looked_for, check="failed")["rows"]] == ["example.com/au/probe"]
    assert get(owner, looked_for, files="true")["total"] == 3


@pytest.mark.parametrize(
    ("asked_for", "closest"),
    [
        ("/au/guides/gutter-cleaning-costs.html", OWN[0]),
        ("/blog/Gutter_Cleaning_Cost/", OWN[0]),
        ("/au/guides/gutter-cleaning-cost/index.php", OWN[0]),
        ("/au/roofs-2025", OWN[3]),  # only the year is another
        ("/au/guides/part-3", None),  # another part isn't nearly this one
        ("/au/guides/unheard-of", None),  # only the folder is the same
        ("/au/gutter", None),  # one word of many
        ("/", None),
        ("/%E4%BD%A0/%00", None),
    ],
)
def test_the_closest_page_is_found_by_a_fixed_rule(owner, looked_for, asked_for, closest):
    log = CrawlerLog.objects.get(site_id=looked_for["id"])
    found = Closest(log).to(f"example.com{asked_for}")
    assert (found.address if found else None) == (closest and f"https://example.com{closest}")


def test_alike_pages_go_by_the_folder_then_the_shorter(owner, looked_for):
    pages(looked_for, "/au/tips/brush-kit", "/au/shop/brush-kit", "/au/brush-kit-sale")
    find = Closest(CrawlerLog.objects.get(site_id=looked_for["id"])).to
    assert find("example.com/au/tips/brush-kits").address == "https://example.com/au/tips/brush-kit"
    assert find("example.com/x/brush-kits").address == "https://example.com/au/shop/brush-kit"


@pytest.mark.parametrize(
    ("own", "asked_for"),
    [
        (["/au/2", "/au/part-2"], "/au/page/2"),
        (["/au/12-days-of-christmas"], "/au/2019/05/12/"),
        (["/au/v3-guide"], "/au/v2-guide"),
        (["/au/phone15-case"], "/au/phone14-case"),
        (["/au/this-house"], "/au/this-product"),
        (["/au/बच्चों-की-कहानी"], "/au/किराने-की-सूची"),
        (["/au/product.php?id=5", "/au/product.php?id=6"], "/au/products"),
        # Nothing is known of what these name, so not their folder either.
        (["/au/2019"], "/au/what-is-it"),
        (["/au/2019"], "/au/!!!"),
        (["/au/how-to"], "/au"),
        (["/au/%F1%EB%EE%ED%FB%E9"], "/au/%EF%F0%E8%E2%E5%F2"),
    ],
)
def test_one_that_isnt_the_page_meant_is_never_suggested(owner, looked_for, own, asked_for):
    pages(looked_for, *own)
    assert Closest(CrawlerLog.objects.get(site_id=looked_for["id"])).to(f"example.com{asked_for}") is None


def test_a_page_with_nothing_after_the_question_mark_stands_for_the_others(owner, looked_for):
    pages(looked_for, "/au/product.php?id=5", "/au/product.php")
    find = Closest(CrawlerLog.objects.get(site_id=looked_for["id"])).to
    assert find("example.com/au/products").address == "https://example.com/au/product.php"


def test_a_word_every_address_has_tells_nothing_apart(owner, looked_for, monkeypatch):
    monkeypatch.setattr(notfound, "COMMON", 2)
    pages(looked_for, "/au/widget-red", "/au/widget-blue", "/au/widget-green")
    find = Closest(CrawlerLog.objects.get(site_id=looked_for["id"])).to
    assert find("example.com/au/widget-black") is None
    assert find("example.com/au/red-widgets").address == "https://example.com/au/widget-red"


def test_more_than_one_thing_can_tell_a_page_from_those_like_it(owner, looked_for, monkeypatch):
    monkeypatch.setattr(notfound, "COMMON", 2)
    towns = [f"/au/{town}/plumbing" for town in ("alba", "bari", "como", "dover")]
    models = [f"/au/shop/red-widget-model-{n}" for n in (17, 27, 37)]
    costs = ["/au/gutter-cost", "/au/gutter-paint", "/au/gutter-guard"]
    costs += ["/au/roof-cost", "/au/wall-cost", "/au/roof-cleaning", "/au/wall-cleaning", "/au/tile-cleaning"]
    pages(looked_for, *towns, *models, *costs, "/au/gutter-cleaning-prices")
    find = Closest(CrawlerLog.objects.get(site_id=looked_for["id"])).to

    def found(path: str) -> str | None:
        page = find(f"example.com{path}")
        return page and page.address.removeprefix("https://example.com")

    # Its folder, when the last part is the same in too many.
    assert found("/au/como/plumbing.html") == "/au/como/plumbing"
    assert found("/au/plumbing.html") is None
    # A number only one has, with words that all have. A number and nothing else is never enough.
    assert found("/au/shop/red-widget-27") == "/au/shop/red-widget-model-27"
    assert found("/au/shop/blue-27") is None
    # Two words that many have, and few have together.
    assert found("/au/gutter-cleaning-guide") == "/au/gutter-cleaning-prices"
    assert found("/au/gutter-sizes") is None


def test_a_page_found_after_it_was_asked_for_is_known_however_it_is_spelled(owner, looked_for):
    odd = [asked(f"/au/{at}", at=ago(2), status=404) for at in ("caf%C3%A9", "%e4%bd%a0", "%7Eus")]
    add_file(owner, looked_for, text(*odd), name="b.log")
    count()
    assert get(owner, looked_for)["total"] == 5
    pages(looked_for, "/au/café", "/au/%E4%BD%A0", "/au/~us")
    assert get(owner, looked_for)["total"] == 2


def test_addresses_from_before_utf8_are_told_apart(owner, looked_for):
    old = [asked(f"/au/{at}", at=ago(2), status=404) for at in ("%EF%F0%E8%E2%E5%F2", "caf%E8", "caf%e9")]
    add_file(owner, looked_for, text(*old), name="b.log")
    count()
    pages(looked_for, "/au/%F1%EB%EE%ED%FB%E9", "/au/caf%E9")
    found = {row["at"] for row in get(owner, looked_for)["rows"]}
    assert {"example.com/au/%EF%F0%E8%E2%E5%F2", "example.com/au/caf%E8"} <= found
    assert "example.com/au/caf%e9" not in found


def test_an_export_that_takes_too_long_is_refused(owner, looked_for, monkeypatch):
    class Slow(Closest):
        def to(self, address):
            monkeypatch.setattr(figures_api.time, "monotonic", lambda: float("inf"))
            return super().to(address)

    monkeypatch.setattr(notfound, "Closest", Slow)
    said = owner.get(f"/api/sites/{looked_for['id']}/crawlers/unknown.csv")
    assert said.status_code == 400 and "too many to export" in said.json()["detail"]


def test_words_are_whole_and_plain():
    assert words("How-to_Clean%20Gutters-2026.html") == {"clean", "gutter"}
    assert words("किराने-की-सूची") == {"किराने", "की", "सूची"}


def test_it_can_be_taken_away(owner, looked_for):
    said = owner.get(f"/api/sites/{looked_for['id']}/crawlers/unknown.csv")
    rows = list(csv.DictReader(io.StringIO(said.content.decode("utf-8-sig"))))
    assert [(r["Requests"], r["Closest page"]) for r in rows] == [
        ("2", f"https://example.com{OWN[0]}"),
        ("1", ""),
    ]
