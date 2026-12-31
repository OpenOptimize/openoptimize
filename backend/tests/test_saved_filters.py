"""Saved filters and long pasted lists: docs/decisions/0161. Every query here is made up."""

import json
from uuid import uuid4

import pytest

from filters.models import KeptFilter, SavedFilter

from .helpers import send
from .test_filters import BUY, CLEAN, site  # noqa: F401 - `site` is a fixture
from .test_search_console import fake  # noqa: F401 - a fixture
from .test_site_index import fixture_site  # noqa: F401 - a fixture
from .test_site_pages import site_web  # noqa: F401 - a fixture
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import _login, place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)

GUARD = json.dumps([{"on": "query", "operator": "contains", "value": "guard"}])


BUYING = json.dumps([{"on": "query_is", "operator": "is", "value": "buying"}])


def ask(client, method: str, site: str, tail: str = "", body=None, status: int = 200):  # noqa: F811
    path = f"/api/sites/{site}/{tail}"
    answer = client.get(path) if method == "get" else send(client, method, path, body)
    assert answer.status_code == status, answer.content
    return answer.json() if answer.content else None


def saved(client, site: str) -> dict[str, dict]:  # noqa: F811
    return {row["name"]: row for row in client.get(f"/api/sites/{site}/saved-filters").json()}


def test_one_is_seen_by_its_maker_until_it_is_shared(place, fixture_site):  # noqa: F811
    owner, made, _, _ = fixture_site
    site = made["id"]  # noqa: F811
    mel, vic, gus = (_login(f"{who}@example.com") for who in ("mel", "vic", "gus"))
    row = ask(mel, "post", site, "saved-filters", {"name": "  Guards ", "filters": GUARD}, 201)
    assert (row["name"], row["mine"], row["shared"]) == ("Guards", True, False)
    assert json.loads(row["filters"]) == json.loads(GUARD)
    assert "Guards" in saved(mel, site) and not saved(owner, site) and not saved(vic, site)
    at = f"saved-filters/{row['id']}"
    # Nobody else can tell it is there, an owner included.
    for them in (owner, vic):
        ask(them, "patch", site, at, {"name": "Mine now"}, 404)
        ask(them, "delete", site, at, status=404)
    ask(mel, "patch", site, at, {"shared": True})
    assert saved(vic, site)["Guards"]["can_change"] is False
    ask(vic, "delete", site, at, status=403)
    assert saved(owner, site)["Guards"]["can_change"] is True
    # Or a name could say that a private one has it.
    ask(owner, "patch", site, at, {"name": "Gutter guards"}, 403)
    assert ask(owner, "patch", site, at, {"name": "Guards", "filters": BUYING})["name"] == "Guards"
    assert ask(mel, "patch", site, at, {"name": "Gutter guards"})["name"] == "Gutter guards"
    ask(owner, "delete", site, at, status=204)
    assert not SavedFilter.objects.exists()
    ask(gus, "get", site, "saved-filters", status=403)


def test_someone_who_only_reads_can_save_but_not_share(place, fixture_site):  # noqa: F811
    _, made, _, _ = fixture_site
    vic = _login("vic@example.com")
    ask(vic, "post", made["id"], "saved-filters", {"name": "A", "filters": GUARD, "shared": True}, 403)
    row = ask(vic, "post", made["id"], "saved-filters", {"name": "A", "filters": GUARD}, 201)
    ask(vic, "patch", made["id"], f"saved-filters/{row['id']}", {"shared": True}, 403)


def test_what_cannot_be_used_is_not_saved(owner, site):  # noqa: F811
    for filters in (
        "[]",
        "nope",
        '[{"on": "query", "operator": "matches", "value": "(?=a)"}]',
        f"kept:{uuid4()}",
        "kept:x",
    ):
        ask(owner, "post", site, "saved-filters", {"name": "A", "filters": filters}, 400)
    ask(owner, "post", site, "saved-filters", {"name": "  ", "filters": GUARD}, 400)
    ask(owner, "post", site, "saved-filters", {"name": "A", "filters": GUARD}, 201)
    ask(owner, "post", site, "saved-filters", {"name": "A", "filters": GUARD}, 409)
    ask(owner, "post", str(uuid4()), "saved-filters", {"name": "A", "filters": GUARD}, 404)


def test_a_long_list_is_kept_once_and_used_by_its_id(owner, site):  # noqa: F811
    words = [BUY, CLEAN, *(f"made up {n}" for n in range(3000))]
    filters = json.dumps([{"on": "query", "operator": "in", "values": words}])
    first = ask(owner, "post", site, "kept-filters", {"filters": filters}, 201)["id"]
    assert ask(owner, "post", site, "kept-filters", {"filters": filters}, 201)["id"] == first
    named = f"kept:{first}"
    table = owner.get(f"/api/sites/{site}/performance/table", {"filters": named}).json()
    assert {row["name"] for row in table["rows"]} == {BUY, CLEAN}
    assert owner.get(f"/api/sites/{site}/pages", {"filters": named}).status_code == 200
    back = ask(owner, "get", site, f"kept-filters/{first}")
    assert json.loads(back["filters"]) == json.loads(filters)
    # Saved in full, so it doesn't rest on the one kept.
    row = ask(owner, "post", site, "saved-filters", {"name": "Long", "filters": named}, 201)
    assert json.loads(row["filters"]) == json.loads(filters)
    gone = owner.get(f"/api/sites/{site}/performance", {"filters": f"kept:{uuid4()}"})
    assert gone.status_code == 400 and "no longer here" in gone.json()["detail"]


def test_kept_ones_are_not_found_from_another_workspace_and_go_with_the_site(owner, site):  # noqa: F811
    from accounts.models import Workspace
    from filters import kept, tree

    kept_id = ask(owner, "post", site, "kept-filters", {"filters": GUARD}, 201)["id"]
    ask(owner, "post", site, "saved-filters", {"name": "A", "filters": GUARD}, 201)
    mine = Workspace.objects.get()
    other = Workspace.objects.create(name="Other", organisation=mine.organisation)
    assert kept.find(mine, site, kept_id)
    with pytest.raises(tree.Refused):
        kept.find(other, site, kept_id)
    assert send(owner, "delete", f"/api/sites/{site}").status_code == 204
    assert not KeptFilter.objects.exists() and not SavedFilter.objects.exists()


def test_what_postgres_cannot_hold_is_cleaned_or_refused(fixture_site):  # noqa: F811
    owner, made, _, _ = fixture_site
    odd = r'[{"on":"query","operator":"in","values":["a\u0000b","c\ud83d"]}]'
    row = ask(owner, "post", made["id"], "saved-filters", {"name": "Odd", "filters": odd}, 201)
    assert json.loads(row["filters"])[0]["values"] == ["ab", "c?"]
    ask(owner, "post", made["id"], "kept-filters", {"filters": odd}, 201)
    for number in ("NaN", "1e999"):
        wrong = f'[{{"on":"query","operator":"contains","value":"a","to":{number}}}]'
        ask(owner, "post", made["id"], "kept-filters", {"filters": wrong}, 400)
