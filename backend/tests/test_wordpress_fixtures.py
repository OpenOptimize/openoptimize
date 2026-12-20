"""The WordPress spike's fixtures (#260, decision 0055): they replay with no
network, they hold no secrets, and they still show what the decision record
says WordPress does."""

import json
import re
from urllib.parse import urlencode

import httpx
import pytest

from .wordpress_fixtures import CAPTURED, SITE, exchanges, load, transport

ALL = list(exchanges())


def test_there_are_fixtures_for_every_area():
    groups = {group for group, _, _ in ALL}
    assert groups >= {
        "connect",
        "authorize",
        "media",
        "terms",
        "posts",
        "faults",
        "seo-yoast",
        "seo-rankmath",
        "seo-aioseo",
        "seo-seopress",
        "seo-tsf",
    }


@pytest.mark.parametrize(("group", "name", "fixture"), ALL, ids=[f"{g}/{n}" for g, n, _ in ALL])
def test_each_fixture_replays_without_a_network(group, name, fixture):
    request = fixture["request"]
    body = None
    if "json" in request:
        body = json.dumps(request["json"]).encode()
    elif "form" in request:
        body = urlencode(request["form"]).encode()
    with httpx.Client(transport=transport(fixture)) as client:
        response = client.request(request["method"], request["url"], content=body)
    assert response.status_code == fixture["response"]["status"]
    if fixture["response"].get("json") is not None:
        assert response.json() == fixture["response"]["json"]


SECRETS = [
    re.compile(r"Basic (?!\{\{BASIC_AUTH\}\})[A-Za-z0-9+/=]{8,}"),
    re.compile(r"\b[A-Za-z0-9]{4}( [A-Za-z0-9]{4}){5}\b"),  # an application password, chunked
    re.compile(r"password=(?!\{\{APP_PASSWORD\}\})[A-Za-z0-9%]{10,}"),
    re.compile(r"wordpress_(logged_in|sec)_[0-9a-f]{8,}"),
    re.compile(r"_wpnonce\W+(value=)?\W*[0-9a-f]{10}\b"),
    re.compile(r"spike-(admin|editor|author|contributor)-pw"),
    re.compile(r"localhost:8260"),
]


@pytest.mark.parametrize("path", sorted(CAPTURED.glob("*/*.json")), ids=lambda p: f"{p.parent.name}/{p.stem}")
def test_no_fixture_holds_a_secret(path):
    text = path.read_text()
    for pattern in SECRETS:
        assert not pattern.search(text), f"{pattern.pattern} in {path.name}"


# What the decision record says, checked against the recordings.


def test_discovery_link_header_and_plain_permalinks():
    pretty = load("connect", "head-home-link-header")["response"]["headers"]["link"]
    assert pretty == f'<{SITE}/wp-json/>; rel="https://api.w.org/"'
    plain = load("connect", "http-head-home-link-header")["response"]["headers"]["link"]
    assert plain == f'<{SITE}/index.php?rest_route=/>; rel="https://api.w.org/"'
    # With plain permalinks /wp-json/ is the home page, not the REST root.
    wrong = load("connect", "http-wp-json-plain-permalinks")["response"]
    assert wrong["status"] == 200 and wrong["headers"]["content-type"].startswith("text/html")


def test_rest_root_advertises_the_authorise_screen():
    root = load("connect", "rest-root")["response"]["json"]
    assert root["authentication"]["application-passwords"]["endpoints"]["authorization"] == (
        f"{SITE}/wp-admin/authorize-application.php"
    )
    # On a production-type install served over http, application passwords are off.
    assert load("connect", "http-rest-route-root")["response"]["json"]["authentication"] == []
    assert load("connect", "http-users-me-app-password")["response"]["json"]["code"] == "rest_not_logged_in"


@pytest.mark.parametrize(
    ("role", "publish", "categories", "pages"),
    [
        ("administrator", True, True, True),
        ("editor", True, True, True),
        ("author", True, False, False),
        ("contributor", False, False, False),
    ],
)
def test_users_me_reports_role_and_capabilities(role, publish, categories, pages):
    me = load("connect", f"users-me-{role}")["response"]["json"]
    assert me["roles"] == [role]
    caps = me["capabilities"]
    assert bool(caps.get("publish_posts")) is publish
    assert bool(caps.get("manage_categories")) is categories
    assert bool(caps.get("publish_pages")) is pages


def test_a_wrong_password_and_a_stripped_header_look_the_same():
    wrong = load("connect", "users-me-wrong-password")["response"]
    stripped = load("faults", "header-stripped-users-me")["response"]
    assert wrong["status"] == stripped["status"] == 401
    assert wrong["json"]["code"] == stripped["json"]["code"] == "rest_not_logged_in"


def test_authorise_screen_redirect_keeps_state_and_hands_over_the_password():
    location = load("authorize", "approve-redirect")["response"]["headers"]["location"]
    query = httpx.URL(location).params
    assert query["state"] == "st-1234"
    assert query["user_login"] == "editor"
    assert query["password"] == "{{APP_PASSWORD}}"
    assert "site_url" in query
    reject = load("authorize", "reject-redirect")["response"]["headers"]["location"]
    assert "password" not in httpx.URL(reject).params and "success=false" in reject


def test_return_address_rule():
    rule = json.loads((CAPTURED / "authorize" / "return-address-rule.json").read_text())
    production = next(r for r in rule["results"] if r["environment"] == "production")["urls"]
    assert production["https://app.example.com/cb"] == "accepted"
    assert production["http://app.example.com/cb"] == "invalid_redirect_scheme"
    assert production["http://localhost:9260/cb"] == "invalid_redirect_scheme"
    assert production["http://127.0.0.1:9260/cb"] == "accepted"


def test_every_draft_node_has_markup_the_editor_accepts():
    markup = json.loads((CAPTURED / "blocks" / "markup.json").read_text())
    cases = markup["cases"]
    needed = {
        "paragraph",
        "marks",
        "hard-break",
        "heading-1",
        "heading-2",
        "heading-6",
        "bulleted-list",
        "numbered-list",
        "quote",
        "code-block",
        "dividing-line",
        "table-header-row",
        "image-caption",
        "image-width-center",
        "image-outside",
    }
    assert needed <= set(cases)
    for case in cases.values():
        assert case["editor"] == {"valid": True, "resaved_identically": True}
    check = json.loads((CAPTURED / "blocks" / "editor-check.json").read_text())
    assert check["result"]["invalid"] == 0 and check["result"]["warnings_shown"] == 0
    sent = load("posts", "create-draft-every-block")
    assert sent["response"]["json"]["content"]["raw"] == sent["request"]["json"]["content"]


def test_media_upload_and_alt_text():
    upload = load("media", "upload-bytes")
    assert upload["request"]["headers"]["Content-Disposition"].startswith("attachment; filename=")
    assert upload["response"]["status"] == 201
    one_go = load("media", "upload-bytes-with-alt-in-query")["response"]["json"]
    assert one_go["alt_text"] == "Chart of results"
    assert one_go["caption"]["raw"] == "Source: our test"
    later = load("media", "set-alt-and-caption")["response"]["json"]
    assert later["alt_text"] == "Pricing table for three plans"
    too_big = load("media", "upload-413-request-body-limit")["response"]
    assert too_big["status"] == 413 and too_big["headers"]["content-type"].startswith("text/html")
    assert load("media", "upload-as-contributor")["response"]["status"] == 403


@pytest.mark.parametrize(
    ("role", "tag", "category"),
    [("administrator", 201, 201), ("editor", 201, 201), ("author", 201, 403), ("contributor", 201, 403)],
)
def test_who_can_make_terms(role, tag, category):
    assert load("terms", f"create-tag-as-{role}")["response"]["status"] == tag
    assert load("terms", f"create-category-as-{role}")["response"]["status"] == category


def test_term_paging_and_duplicates():
    page = load("terms", "categories-page-1")["response"]
    assert page["headers"]["x-wp-totalpages"] == "3"
    assert load("terms", "categories-past-last-page")["response"]["json"] == []
    exists = load("terms", "create-tag-that-exists")["response"]["json"]
    assert exists["code"] == "term_exists" and isinstance(exists["data"]["term_id"], int)


def test_statuses_and_scheduling():
    for status in ("draft", "pending", "publish", "private"):
        assert load("posts", f"create-post-{status}")["response"]["json"]["status"] == status
    future = load("posts", "create-post-future")["response"]["json"]
    assert (future["status"], future["date"], future["date_gmt"]) == (
        "future",
        "2027-03-01T09:30:00",
        "2027-02-28T22:30:00",
    )
    assert load("posts", "create-post-future-no-date")["response"]["json"]["status"] == "publish"
    assert load("posts", "create-post-future-past-date")["response"]["json"]["status"] == "publish"
    assert load("posts", "contributor-publish")["response"]["json"]["code"] == "rest_cannot_publish"


def test_slugs():
    assert load("posts", "slug-taken-publish")["response"]["json"]["slug"] == "pricing-guide-2"
    assert load("posts", "slug-taken-draft")["response"]["json"]["slug"] == "pricing-guide-3"
    assert load("posts", "slug-page-same-as-post")["response"]["json"]["slug"] == "pricing-guide"
    no_slug = load("posts", "draft-no-slug")["response"]["json"]
    assert no_slug["slug"] == "" and no_slug["generated_slug"] == "no-slug-asked-for"


def test_modified_gmt_moves_on_every_edit():
    before = load("posts", "modified-read-before")["response"]["json"]["modified_gmt"]
    after = load("posts", "modified-read-after-wordpress-edit")["response"]["json"]["modified_gmt"]
    ours = load("posts", "update-returns-modified")["response"]["json"]["modified_gmt"]
    again = load("posts", "update-same-content-still-bumps-modified")["response"]["json"]["modified_gmt"]
    assert before < after < ours < again


def test_trashed_and_deleted_posts():
    assert load("posts", "update-trashed")["response"]["json"]["status"] == "trash"
    assert load("posts", "trash-again")["response"]["status"] == 410
    assert load("posts", "update-deleted")["response"]["json"]["code"] == "rest_post_invalid_id"


TITLE = "Pricing guide for 2027 | Spike"


@pytest.mark.parametrize(
    ("plugin", "attempt", "written"),
    [
        ("yoast", "write-core-meta-as-editor", True),
        ("yoast", "write-core-meta-as-author", True),
        ("yoast", "write-core-meta-on-create", True),
        ("rankmath", "write-core-meta-as-editor", False),
        ("rankmath", "write-route-as-editor", True),
        ("rankmath", "write-route-as-author", True),
        ("aioseo", "write-core-meta-as-editor", False),
        ("aioseo", "write-route-as-editor", True),
        ("aioseo", "write-route-as-author", True),
        ("aioseo", "write-rest-field-as-editor", True),
        ("seopress", "write-core-meta-as-editor", True),
        ("seopress", "write-core-meta-as-author", True),
        ("seopress", "write-route-as-editor", True),
        ("tsf", "write-core-meta-as-editor", False),
    ],
)
def test_seo_write_paths(plugin, attempt, written):
    summary = json.loads((CAPTURED / f"seo-{plugin}" / "summary.json").read_text())
    result = summary["attempts"][attempt]
    assert result["written"] is written
    # Every attempt, written or not, answered 2xx: a success code is no proof.
    assert 200 <= result["status"] < 300
    shown = load(f"seo-{plugin}", f"head-{attempt}")["shown"]
    assert (shown["title"] == TITLE) is written


@pytest.mark.parametrize(
    ("plugin", "namespace"),
    [
        ("yoast", "yoast/v1"),
        ("rankmath", "rankmath/v1"),
        ("aioseo", "aioseo/v1"),
        ("seopress", "seopress/v1"),
        ("tsf", None),
    ],
)
def test_seo_plugin_detection_from_the_rest_root(plugin, namespace):
    namespaces = load(f"seo-{plugin}", "detect-rest-root")["response"]["json"]["namespaces"]
    seo = {n for n in namespaces if n.split("/")[0] in {"yoast", "rankmath", "aioseo", "seopress"}}
    if namespace is None:
        assert not seo
    else:
        assert namespace in namespaces
    assert load(f"seo-{plugin}", "detect-plugins-as-editor")["response"]["status"] == 403


def test_faults_have_distinct_signals():
    off = load("faults", "app-passwords-off-rest-root")["response"]["json"]
    assert off["authentication"] == []
    blocked = load("faults", "rest-blocked-logged-out-root")["response"]
    assert blocked["status"] == 401
    assert load("faults", "rest-blocked-logged-out-root-with-password")["response"]["status"] == 200
    assert load("faults", "rest-disabled-users-me")["response"]["status"] == 403
    assert "link" not in load("faults", "link-header-removed-head")["response"]["headers"]
    assert load("faults", "link-header-removed-root")["response"]["status"] == 200


def test_yoast_exposes_its_fields_to_rest_from_27_7():
    results = load("seo-yoast", "rest-meta-by-version")["results"]
    assert {release for release, exposed in results.items() if exposed} == {
        "27.7",
        "27.8",
        "27.9",
        "28.0",
        "29.0",
        "29.1",
    }
