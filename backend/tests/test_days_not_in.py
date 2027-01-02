"""Screens made before a question could answer "not known", once it does."""

from datetime import UTC, datetime, time, timedelta

import pytest

from accounts.models import Workspace
from filters import brands_api
from googledata import performance
from googledata.models import Property, SearchDay, SearchPart, Source

from .helpers import send
from .test_performance_screen import site  # noqa: F401 - a fixture
from .test_search_console import D1, D2, fake  # noqa: F401 - a fixture
from .test_search_console_query import pair

pytestmark = pytest.mark.django_db(transaction=True)


def test_searches_that_are_not_in_are_not_none_and_nothing_breaks(owner, site):  # noqa: F811
    # As an import leaves it at first: the days are listed, and what was searched on them isn't read.
    SearchDay.objects.filter(day=D2).delete()
    SearchPart.objects.filter(day=D2, source=Source.WEB, kind="own-query").delete()
    found = send(owner, "post", f"/api/sites/{site}/brand-words/preview", {"words": ["gutter"]})
    assert found.status_code == 200, found.content
    assert (found.json()["clicks"], found.json()["rows"]) == (None, [])
    for tail in ("", "/card"):
        said = owner.get(f"/api/sites/{site}/reports/close-to-the-top{tail}")
        assert said.status_code == 200, said.content
        card = said.json()["card"] if not tail else said.json()
        assert card["value"] is None and "come in yet" in card["sentence"]


def _stopped(owner, fake, after: int) -> str:  # noqa: F811
    """A site with a second property that has nothing on the newest day, last imported days after it."""
    made = pair(owner, fake, [D1, D2], [D1])
    at = datetime.combine(D2 + timedelta(days=after), time(12), UTC)
    Property.objects.filter(site_url="https://shop.example.com/").update(imported_at=at)
    return made


def test_a_day_one_property_lacks_is_no_whole_day_in_a_report(owner, fake):  # noqa: F811
    made = _stopped(owner, fake, 0)
    points = performance.daily(Workspace.objects.get(), made, Source.WEB, D1, D2)
    assert points[0].now["clicks"] == 12 and points[-1].now is None


def test_a_property_that_may_only_be_quiet_takes_no_comparison_away(owner, fake):  # noqa: F811
    made = _stopped(owner, fake, 2)
    words = {"words": ["gutter"], "never": []}
    assert send(owner, "put", f"/api/sites/{made}/brand-words", words).status_code == 200
    asked = performance.Asked(Source.WEB, [(D2, D2), (D1, D1)])
    said = brands_api.split(Workspace.objects.get(), made, "words", asked)
    assert said["missing"] == 0 and said["neither"] is not None
    assert said["other"]["previous"]["clicks"] == 12
