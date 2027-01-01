"""Searches Google counts and won't name: docs/decisions/0163. Every query and number here is made up."""

import json

import pytest

from googledata.models import SearchDay, SearchPart

from .test_google_connection import connect
from .test_search_console import D1, D2, D3, DOMAIN, WWW, fake, fetch, site_for, use  # noqa: F401 - `fake` is a fixture
from .test_site_index import fixture_site  # noqa: F401 - a fixture
from .test_site_pages import site_web  # noqa: F401 - a fixture
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import _login, place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)

GUIDE, SHOP = f"{WWW}guide", f"{WWW}shop"
NAMED = [
    (GUIDE, "gutter guard", "aus", 6, 60, 3.0, "MOBILE", ()),
    (SHOP, "buy gutters", "aus", 2, 40, 5.0, "MOBILE", ()),
]
RARE = (SHOP, None, "aus", 4, 100, 2.0, "MOBILE", ())


@pytest.fixture
def site(owner, fake) -> str:  # noqa: F811
    connect(owner, fake)
    fake.add(WWW, {D1: NAMED, D2: [*NAMED, RARE], D3: [*NAMED, RARE, RARE]})
    made = site_for(owner)
    use(owner, made, WWW)
    fetch(owner, made, 3)
    return made


def get(client, site: str, status: int = 200, **asked) -> dict:
    said = client.get(f"/api/sites/{site}/performance/anonymized", {"compare": "none", **asked})
    assert said.status_code == status, said.content
    return said.json()


SPAN = f"{D1}_{D3}"


def test_what_is_left_of_the_total_is_anonymized(owner, site):
    said = get(owner, site, range=SPAN)
    assert said["now"] == {
        "clicks": 36,
        "impressions": 600,
        "anonymized_clicks": 12,
        "anonymized_impressions": 300,
    }
    assert [p["now"]["anonymized_clicks"] for p in said["points"]] == [0, 4, 8]
    assert (said["days"], said["days_asked"], said["days_missing"], said["days_cut"]) == (3, 3, 0, 0)
    # A page with none anonymized isn't in the list.
    assert [(p["address"], p["clicks"], p["anonymized_clicks"]) for p in said["pages"]] == [(SHOP, 18, 12)]
    assert (said["pages_total"], said["pages_days"], said["before"]) == (1, 3, None)


def test_a_day_without_both_is_not_called_anonymized(owner, site):
    parts = SearchPart.objects.filter(day=D3, source="web", kind="own-query")
    assert parts.update(capped=True)
    said = get(owner, site, range=SPAN)
    assert (said["now"]["clicks"], said["now"]["anonymized_clicks"], said["days"]) == (20, 4, 2)
    assert said["points"][-1]["now"] is None
    assert (said["days_missing"], said["days_cut"]) == (0, 1)
    # Nor is one without the site's own named searches, and it doesn't take the others with it.
    parts.delete()
    said = get(owner, site, range=SPAN)
    assert (said["now"]["clicks"], said["now"]["anonymized_clicks"], said["days"]) == (20, 4, 2)
    assert (said["days_missing"], said["days_cut"], said["counted"]) == (1, 0, "property")
    # Only where the property has none of them is it by page.
    said = get(owner, site, range=f"{D3}_{D3}")
    assert (said["now"]["clicks"], said["now"]["anonymized_clicks"], said["counted"]) == (16, 8, "page")
    assert SearchDay.objects.filter(day=D3).delete()[0]
    assert get(owner, site, range=SPAN)["pages_days"] == 2


def test_days_compared_with_never_take_the_answer_away(owner, site):
    SearchDay.objects.update(capped=True)
    SearchPart.objects.filter(day=D1, kind="own-query").delete()
    said = get(owner, site, range=f"{D2}_{D2}", compare=f"{D1}_{D1}")
    assert (said["now"]["anonymized_clicks"], said["before"]) == (4, None)


def test_only_the_top_rows_is_a_reason_of_its_own(owner, site):
    SearchDay.objects.update(capped=True)
    SearchPart.objects.filter(kind="own-query").update(capped=True)
    said = get(owner, site, range=SPAN)
    assert said["now"] is None and "only its top rows" in said["why"] and said["days_cut"] == 3


def test_it_is_compared_only_when_every_day_is_measured(owner, site):
    both = get(owner, site, range=f"{D2}_{D2}", compare=f"{D1}_{D1}")
    assert (both["now"]["anonymized_clicks"], both["before"]["anonymized_clicks"]) == (4, 0)
    SearchPart.objects.filter(day=D1, kind="own-query").update(capped=True)
    assert get(owner, site, range=f"{D2}_{D2}", compare=f"{D1}_{D1}")["before"] is None


def test_a_country_and_filters(owner, site):
    query = json.dumps([{"on": "query", "operator": "contains", "value": "gutter"}])
    said = get(owner, site, filters=query)
    assert said["now"] is None and "only finds the ones Google names" in said["why"]
    # The site's own figures have them in a country too. Those of its pages don't.
    country = json.dumps([{"on": "country", "operator": "is", "value": "aus"}])
    for asked in ({"country": "aus"}, {"device": "mobile"}, {"filters": country}):
        said = get(owner, site, range=SPAN, **asked)
        assert (said["now"]["clicks"], said["now"]["anonymized_clicks"]) == (36, 12), asked
        assert said["pages"] == [] and "For pages" in said["pages_why"]
    page = json.dumps([{"on": "address", "operator": "contains", "value": "shop"}])
    assert get(owner, site, range=SPAN, filters=page)["now"]["anonymized_clicks"] == 12
    said = get(owner, site, range=SPAN, filters=page, country="aus")
    assert said["now"] is None and "For pages" in said["why"]


def test_a_day_only_another_property_has_is_not_a_quiet_one(owner, fake):  # noqa: F811
    connect(owner, fake)
    days = {D1: [*NAMED, RARE], D2: [*NAMED, RARE], D3: [*NAMED, RARE]}
    fake.add(WWW, days)
    fake.add(DOMAIN, days)
    made = site_for(owner)
    use(owner, made, WWW, DOMAIN)
    fetch(owner, made, 3)
    dates = {"range": f"{D3}_{D3}", "compare": f"{D1}_{D2}"}
    www = {"property__site_url": WWW, "day": D1}
    for model in (SearchPart, SearchDay):
        assert model.objects.filter(**www).delete()[0]
    said = get(owner, made, **dates)
    assert said["now"]["anonymized_clicks"] == 4 and said["before"] is None


def test_pages_say_when_google_gave_only_the_top_rows(owner, site):
    SearchDay.objects.update(capped=True)
    said = get(owner, site, range=SPAN)
    assert said["now"]["anonymized_clicks"] == 12 and "only its top rows" in said["pages_why"]


def test_only_owners_and_admins_see_it(place, fixture_site):  # noqa: F811
    _, made, _, _ = fixture_site
    for who in ("mel", "vic", "gus"):
        get(_login(f"{who}@example.com"), made["id"], 403)
