"""Invites, roles, removing people, changing and resetting passwords."""

import json
from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client
from django.utils import timezone

from accounts.models import Invite, Membership, Organisation, ResetLink, User, Workspace

from .helpers import member_of

pytestmark = pytest.mark.django_db(transaction=True)

OWNER = {"name": "Sam", "email": "sam@example.com", "password": "a long enough passphrase"}
PASSWORD = "another long passphrase"


def send(client: Client, method: str, path: str, body: dict | None = None):
    client.get("/api/session")
    return getattr(client, method)(
        path,
        data=json.dumps(body) if body is not None else None,
        content_type="application/json",
        headers={"X-CSRFToken": client.cookies["csrftoken"].value},
    )


def browser() -> Client:
    return Client(enforce_csrf_checks=True)


@pytest.fixture
def owner() -> Client:
    client = browser()
    assert send(client, "post", "/api/setup", OWNER).status_code == 200
    return client


def invite(owner: Client, email: str, role: str = "member") -> str:
    made = send(owner, "post", "/api/invites", {"email": email, "role": role})
    assert made.status_code == 201, made.content
    return made.json()["token"]


def join(token: str, name: str = "Alex", password: str = PASSWORD) -> tuple[Client, object]:
    client = browser()
    return client, send(client, "post", f"/api/access/invite/{token}", {"name": name, "password": password})


def member(owner: Client, email: str = "alex@example.com", role: str = "member") -> tuple[Client, str]:
    client, joined = join(invite(owner, email, role))
    assert joined.status_code == 200, joined.content
    return client, joined.json()["user"]["id"]


def signed_in(client: Client) -> bool:
    return client.get("/api/session").json().get("user") is not None


def test_an_invite_link_lets_someone_join_once(owner):
    token = invite(owner, "Alex@Example.com")
    assert Invite.objects.get().token_hash != token  # only the hash is kept
    assert token not in Invite.objects.values_list("token_hash", flat=True)

    preview = browser().get(f"/api/access/invite/{token}")
    assert preview.json() == {
        "email": "alex@example.com",
        "workspace": "My workspace",
        "role": "member",
        "has_login": False,
        "signed_in": False,
    }

    weak = join(token, password="short")[1]
    assert weak.status_code == 400
    alex, joined = join(token)
    assert joined.status_code == 200
    assert joined.json()["user"]["name"] == "Alex"
    assert joined.json()["workspace"]["name"] == "My workspace"
    assert alex.get("/api/briefs").status_code == 200

    again = join(token)[1]
    assert again.status_code == 404
    assert browser().get(f"/api/access/invite/{token}").status_code == 404
    roles = {p["email"]: p["role"] for p in owner.get("/api/people").json()["members"]}
    assert roles == {"sam@example.com": "owner", "alex@example.com": "member"}


def test_an_expired_or_revoked_invite_does_not_work(owner):
    old = invite(owner, "old@example.com")
    Invite.objects.filter(email="old@example.com").update(expires=timezone.now() - timedelta(seconds=1))
    assert join(old)[1].status_code == 404

    token = invite(owner, "gone@example.com")
    pending = owner.get("/api/people").json()["invites"]
    assert [i["email"] for i in pending] == ["gone@example.com"]
    assert send(owner, "delete", f"/api/invites/{pending[0]['id']}").status_code == 204
    assert join(token)[1].status_code == 404
    assert owner.get("/api/people").json()["invites"] == []
    assert join("not-a-real-token")[1].status_code == 404


def test_inviting_again_replaces_the_old_link(owner):
    first = invite(owner, "alex@example.com")
    second = invite(owner, "alex@example.com")
    assert join(first)[1].status_code == 404
    assert join(second)[1].status_code == 200
    taken = send(owner, "post", "/api/invites", {"email": "alex@example.com"})
    assert taken.status_code == 409


def test_an_invite_for_an_owner_makes_an_owner(owner):
    _, alex_id = member(owner, role="owner")
    assert Membership.objects.get(user_id=alex_id).role == "owner"


def test_invite_input_is_checked(owner):
    assert send(owner, "post", "/api/invites", {"email": "not an email"}).status_code == 400
    assert send(owner, "post", "/api/invites", {"email": "a@example.com", "role": "boss"}).status_code == 400


def test_members_can_look_but_only_owners_manage(owner):
    alex, _ = member(owner)
    owner_id = owner.get("/api/session").json()["user"]["id"]
    seen = alex.get("/api/people").json()
    assert seen["can_manage"] is False
    assert len(seen["members"]) == 2
    invite(owner, "pending@example.com")
    assert alex.get("/api/people").json()["invites"] == []

    assert send(alex, "post", "/api/invites", {"email": "x@example.com"}).status_code == 403
    assert send(alex, "patch", f"/api/people/{owner_id}", {"role": "member"}).status_code == 403
    assert send(alex, "delete", f"/api/people/{owner_id}").status_code == 403
    assert send(alex, "post", f"/api/people/{owner_id}/reset-link").status_code == 403
    invite_id = Invite.objects.get(email="pending@example.com").id
    assert send(alex, "delete", f"/api/invites/{invite_id}").status_code == 403


def test_the_last_owner_cannot_be_demoted_or_removed(owner):
    owner_id = owner.get("/api/session").json()["user"]["id"]
    alone = send(owner, "patch", f"/api/people/{owner_id}", {"role": "member"})
    assert alone.status_code == 409
    assert Membership.objects.get(user_id=owner_id).role == "owner"

    alex, alex_id = member(owner)
    assert send(owner, "patch", f"/api/people/{alex_id}", {"role": "owner"}).status_code == 200
    # With two owners, either can step down, but not both.
    assert send(owner, "patch", f"/api/people/{owner_id}", {"role": "member"}).status_code == 200
    assert send(alex, "patch", f"/api/people/{alex_id}", {"role": "member"}).status_code == 409
    assert send(alex, "delete", f"/api/people/{owner_id}").status_code == 204
    assert send(alex, "delete", f"/api/people/{alex_id}").status_code == 409
    assert send(alex, "patch", f"/api/people/{alex_id}", {"role": "boss"}).status_code == 400
    assert not signed_in(owner)


def test_removing_someone_ends_their_sessions(owner):
    alex, alex_id = member(owner)
    elsewhere = browser()
    assert (
        send(elsewhere, "post", "/api/login", {"email": "alex@example.com", "password": PASSWORD}).status_code
        == 200
    )
    reset_token = send(owner, "post", f"/api/people/{alex_id}/reset-link").json()["token"]

    assert send(owner, "delete", f"/api/people/{alex_id}").status_code == 204
    assert not signed_in(alex)
    assert not signed_in(elsewhere)
    assert alex.get("/api/briefs").status_code == 401
    gone = send(browser(), "post", "/api/login", {"email": "alex@example.com", "password": PASSWORD})
    assert gone.status_code == 400
    assert browser().get(f"/api/access/reset/{reset_token}").status_code == 404
    assert [p["email"] for p in owner.get("/api/people").json()["members"]] == ["sam@example.com"]

    # Someone removed is restored, not invited, and signs in as before.
    assert send(owner, "post", "/api/invites", {"email": "alex@example.com"}).status_code == 409
    assert send(owner, "post", f"/api/people/{alex_id}/restore").status_code == 200
    back = send(browser(), "post", "/api/login", {"email": "alex@example.com", "password": PASSWORD})
    assert back.json()["user"]["id"] == alex_id


def test_an_owner_cannot_remove_themselves(owner):
    owner_id = owner.get("/api/session").json()["user"]["id"]
    member(owner, role="owner")
    assert send(owner, "delete", f"/api/people/{owner_id}").status_code == 409


def test_another_workspace_cannot_reach_these_people(owner):
    _, alex_id = member(owner)
    other_org = Organisation.objects.create(name="Other")
    Workspace.objects.create(organisation=other_org, name="Other")
    stranger = User.objects.create_user("lee@example.com", PASSWORD, name="Lee")
    member_of(user=stranger, organisation=other_org, role="owner")
    lee = browser()
    assert (
        send(lee, "post", "/api/login", {"email": "lee@example.com", "password": PASSWORD}).status_code == 200
    )

    seen = lee.get("/api/people").json()
    assert [p["email"] for p in seen["members"]] == ["lee@example.com"]
    pending = Invite.objects.get(email="alex@example.com")
    assert send(lee, "patch", f"/api/people/{alex_id}", {"role": "owner"}).status_code == 404
    assert send(lee, "delete", f"/api/people/{alex_id}").status_code == 404
    assert send(lee, "post", f"/api/people/{alex_id}/reset-link").status_code == 404
    assert send(lee, "delete", f"/api/invites/{pending.id}").status_code == 404
    assert Membership.objects.get(user_id=alex_id).role == "member"


def test_an_invite_for_an_email_with_an_account_does_not_take_it_over(owner):
    other_org = Organisation.objects.create(name="Other")
    User.objects.create_user("lee@example.com", PASSWORD, name="Lee").memberships.create(
        organisation=other_org, role="owner"
    )
    taken = join(invite(owner, "lee@example.com"), password="someone else's passphrase")[1]
    assert taken.status_code == 409
    assert User.objects.get(email="lee@example.com").check_password(PASSWORD)


def test_a_name_can_be_changed(owner):
    renamed = send(owner, "patch", "/api/account", {"name": "  Samantha "})
    assert renamed.json()["name"] == "Samantha"
    assert owner.get("/api/session").json()["user"]["name"] == "Samantha"
    assert send(owner, "patch", "/api/account", {"name": "   "}).status_code == 400


def test_changing_a_password_needs_the_old_one_and_ends_other_sessions(owner):
    elsewhere = browser()
    assert send(elsewhere, "post", "/api/login", OWNER).status_code == 200

    wrong = send(owner, "post", "/api/account/password", {"current": "nope", "new": PASSWORD})
    assert wrong.status_code == 400
    weak = send(owner, "post", "/api/account/password", {"current": OWNER["password"], "new": "short"})
    assert weak.status_code == 400
    common = send(
        owner, "post", "/api/account/password", {"current": OWNER["password"], "new": "password123"}
    )
    assert common.status_code == 400
    assert signed_in(elsewhere)

    done = send(owner, "post", "/api/account/password", {"current": OWNER["password"], "new": PASSWORD})
    assert done.status_code == 204
    assert signed_in(owner)
    assert not signed_in(elsewhere)
    assert send(browser(), "post", "/api/login", OWNER | {"password": PASSWORD}).status_code == 200


def test_wrong_current_passwords_are_limited_like_sign_in(owner):
    for _ in range(5):
        assert (
            send(owner, "post", "/api/account/password", {"current": "nope", "new": PASSWORD}).status_code
            == 400
        )
    locked = send(owner, "post", "/api/account/password", {"current": OWNER["password"], "new": PASSWORD})
    assert locked.status_code == 429


def test_an_owner_reset_link_sets_a_new_password_once(owner):
    alex, alex_id = member(owner)
    made = send(owner, "post", f"/api/people/{alex_id}/reset-link")
    assert made.status_code == 201
    token = made.json()["token"]
    assert not ResetLink.objects.filter(token_hash=token).exists()

    assert browser().get(f"/api/access/reset/{token}").json() == {"email": "alex@example.com"}
    weak = send(browser(), "post", f"/api/access/reset/{token}", {"password": "short"})
    assert weak.status_code == 400
    fresh = browser()
    done = send(fresh, "post", f"/api/access/reset/{token}", {"password": "a fresh long passphrase"})
    assert done.status_code == 200
    assert done.json()["user"]["email"] == "alex@example.com"
    assert signed_in(fresh)
    assert not signed_in(alex)  # the old password's sessions end
    assert send(browser(), "post", f"/api/access/reset/{token}", {"password": PASSWORD}).status_code == 404

    own = send(owner, "post", f"/api/people/{owner.get('/api/session').json()['user']['id']}/reset-link")
    assert own.status_code == 409


def test_a_new_reset_link_replaces_the_old_and_links_expire(owner):
    _, alex_id = member(owner)
    first = send(owner, "post", f"/api/people/{alex_id}/reset-link").json()["token"]
    second = send(owner, "post", f"/api/people/{alex_id}/reset-link").json()["token"]
    assert browser().get(f"/api/access/reset/{first}").status_code == 404
    ResetLink.objects.filter(used__isnull=True).update(expires=timezone.now() - timedelta(seconds=1))
    assert send(browser(), "post", f"/api/access/reset/{second}", {"password": PASSWORD}).status_code == 404


def test_the_server_command_makes_a_reset_link_for_an_owner(owner, settings):
    settings.CSRF_TRUSTED_ORIGINS = ["https://briefs.example.com"]
    out = StringIO()
    call_command("reset_link", "Sam@Example.com", stdout=out)
    url = out.getvalue().splitlines()[0]
    assert url.startswith("https://briefs.example.com/reset/")
    token = url.rsplit("/", 1)[1]
    done = send(browser(), "post", f"/api/access/reset/{token}", {"password": PASSWORD})
    assert done.status_code == 200
    assert not signed_in(owner)
    with pytest.raises(CommandError):
        call_command("reset_link", "nobody@example.com", stdout=StringIO())


def test_the_server_command_ends_every_session(owner, settings):
    # A session copied out of a database backup works from any browser until it ends.
    copied = browser()
    copied.cookies[settings.SESSION_COOKIE_NAME] = owner.cookies[settings.SESSION_COOKIE_NAME].value
    assert signed_in(copied)

    out = StringIO()
    call_command("end_sessions", stdout=out)

    assert out.getvalue().startswith("Ended 1 session and 0 unused password reset links.")
    assert not signed_in(copied)
    assert not signed_in(owner)


def test_ending_every_session_ends_unused_reset_links_too(owner, settings):
    # A copied owner session can make a reset link for anyone and keep it for after recovery.
    _, alex_id = member(owner)
    copied = browser()
    copied.cookies[settings.SESSION_COOKIE_NAME] = owner.cookies[settings.SESSION_COOKIE_NAME].value
    kept = send(copied, "post", f"/api/people/{alex_id}/reset-link").json()["token"]

    out = StringIO()
    call_command("end_sessions", stdout=out)

    assert "and 1 unused password reset link." in out.getvalue()
    assert browser().get(f"/api/access/reset/{kept}").status_code == 404
    assert send(browser(), "post", f"/api/access/reset/{kept}", {"password": PASSWORD}).status_code == 404


def test_link_guessing_is_limited_and_says_nothing_about_accounts(owner, settings):
    settings.SIGN_IN_ATTEMPTS_PER_ADDRESS = 3
    guesser = browser()
    misses = [send(guesser, "post", f"/api/access/reset/guess{n}", {"password": PASSWORD}) for n in range(3)]
    assert {m.status_code for m in misses} == {404}
    assert {m.json()["detail"] for m in misses} == {
        "This link has expired or has already been used. Ask an owner or admin for a new one."
    }
    assert guesser.get("/api/access/invite/another-guess").status_code == 429
    assert (
        send(guesser, "post", "/api/access/invite/x", {"name": "A", "password": PASSWORD}).status_code == 429
    )
