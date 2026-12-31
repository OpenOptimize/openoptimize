"""Searches Google counts and won't name: docs/decisions/0163. Every query and number here is made up."""

import json

import pytest

from googledata.models import SearchDay, SearchPart

from .test_google_connection import connect
from .test_search_console import D1, D2, D3, WWW, fake, fetch, site_for, use  # noqa: F401 - `fake` is a fixture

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
    said = client.get(f"/api/sites/{site}/performance/hidden", {"compare": "none", **asked})
    assert said.status_code == status, said.content
    return said.json()


SPAN = f"{D1}_{D3}"


def test_what_is_left_of_the_total_is_hidden(owner, site):
    said = get(owner, site, range=SPAN)
    assert said["now"] == {"clicks": 36, "impressions": 600, "hidden_clicks": 12, "hidden_impressions": 300}
    assert [p["now"]["hidden_clicks"] for p in said["points"]] == [0, 4, 8]
    assert (said["days"], said["days_asked"], said["days_missing"], said["days_cut"]) == (3, 3, 0, 0)
    # A page with none hidden isn't in the list.
    assert [(p["address"], p["clicks"], p["hidden_clicks"]) for p in said["pages"]] == [(SHOP, 18, 12)]
    assert (said["pages_total"], said["pages_days"], said["before"]) == (1, 3, None)


def test_a_day_without_both_is_not_called_hidden(owner, site):
    parts = SearchPart.objects.filter(day=D3, source="web", kind="own-query")
    assert parts.update(capped=True)
    said = get(owner, site, range=SPAN)
    assert (said["now"]["clicks"], said["now"]["hidden_clicks"], said["days"]) == (20, 4, 2)
    assert said["points"][-1]["now"] is None
    assert (said["days_missing"], said["days_cut"]) == (0, 1)
    # Nor is one without the site's own named searches. By page there are both.
    parts.delete()
    said = get(owner, site, range=SPAN)
    assert (said["now"]["clicks"], said["now"]["hidden_clicks"], said["days"]) == (36, 12, 3)
    assert SearchDay.objects.filter(day=D3).delete()[0]
    said = get(owner, site, range=SPAN)
    assert (said["now"]["clicks"], said["now"]["hidden_clicks"], said["days"]) == (20, 4, 2)
    assert (said["days_missing"], said["days_cut"], said["pages_days"]) == (1, 0, 2)


def test_it_is_compared_only_when_every_day_is_measured(owner, site):
    both = get(owner, site, range=f"{D2}_{D2}", compare=f"{D1}_{D1}")
    assert (both["now"]["hidden_clicks"], both["before"]["hidden_clicks"]) == (4, 0)
    SearchPart.objects.filter(day=D1, kind="own-query").update(capped=True)
    assert get(owner, site, range=f"{D2}_{D2}", compare=f"{D1}_{D1}")["before"] is None


def test_what_google_takes_them_out_of_says_so(owner, site):
    query = json.dumps([{"on": "query", "operator": "contains", "value": "gutter"}])
    for asked in ({"country": "aus"}, {"device": "mobile"}, {"filters": query}):
        said = get(owner, site, **asked)
        assert said["now"] is None and "Clear those" in said["why"], asked
    page = json.dumps([{"on": "address", "operator": "contains", "value": "shop"}])
    assert get(owner, site, range=SPAN, filters=page)["now"]["hidden_clicks"] == 12
