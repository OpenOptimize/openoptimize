"""How each person arranged a site's Overview (docs/decisions/0226)."""

import pytest

from accounts.models import Workspace
from portfolio.models import OverviewLayout

from .helpers import send
from .test_workspace_access import _login, place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db

URL = "/api/overview-layout"
BOXES = [{"name": "queries", "shown": True}, {"name": "each-figure", "shown": False}]


def test_each_person_arranges_their_own(place):  # noqa: F811
    owner = place["owner"]
    assert owner.get(URL).json() == {"boxes": []}
    assert send(owner, "put", URL, {"boxes": BOXES}).json() == {"boxes": BOXES}
    send(owner, "put", URL, {"boxes": BOXES[::-1]})
    assert owner.get(URL).json() == {"boxes": BOXES[::-1]}
    assert _login("ada@example.com").get(URL).json() == {"boxes": []}
    # Back to how it was, with nothing left behind.
    assert send(owner, "put", URL, {"boxes": []}).json() == {"boxes": []}
    assert not OverviewLayout.objects.exists()


def test_a_box_is_there_once_and_has_a_plain_name(owner):
    for boxes in (
        BOXES[:1] * 2,
        [{"name": "<b>", "shown": True}],
        [{"name": f"a{'b' * n}", "shown": True} for n in range(41)],
    ):
        assert send(owner, "put", URL, {"boxes": boxes}).status_code == 422
    assert not OverviewLayout.objects.in_workspace(Workspace.objects.get()).exists()
