"""Exporting and deleting a workspace (decision 0040): document shapes the Markdown
writer runs together, many keys that hold secrets, the account endpoints during a
delete, an import with a page already paid for, sessions from before the session epoch,
and share link tokens sealed at rest (decision 0042).
"""

import json
import threading
import time

import httpx
import pytest
from django.conf import settings
from django.contrib.sessions.backends.db import SessionStore
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models import Q
from django.test import override_settings
from django.utils.crypto import salted_hmac

from accounts import api as accounts_api
from accounts.models import User
from briefs.models import Brief, Draft, ShareLink
from engine import cache, fetch
from publicapi.models import ApiToken
from workspaces import redact
from workspaces.delete import delete_workspace, lock
from workspaces.redact import Redactor

from .helpers import count_searches, send, work
from .sqlguard import Scope
from .test_url_import import ORIGINAL, PAGE, run_import
from .test_workspace_export_delete import PASSWORD, _export, _sign_in
from .test_workspace_export_delete_races import _plain, _web_only
from .test_workspace_export_delete_races import two_workspaces as _two_workspaces
from .test_workspace_export_delete_races import web as _web

two_workspaces = _two_workspaces
web = _web
_web_only = _web_only

pytestmark = pytest.mark.django_db(transaction=True)


def _markdown(files: dict[str, bytes], brief: Brief) -> str:
    return next(v for k, v in files.items() if k.startswith("drafts/") and str(brief.id) in k).decode()


def _save(client, brief: Brief, doc: dict) -> None:
    revision = Draft.objects.get(brief=brief).revision
    saved = send(client, "put", f"/api/briefs/{brief.id}/draft", {"doc": doc, "revision": revision})
    assert saved.status_code == 200, saved.content


def _text(text: str) -> dict:
    return {"type": "text", "text": text}


# --- shapes the Markdown writer runs together --------------------------------------


def _shapes(token: str) -> dict[str, dict]:
    head, tail = token[:7], token[7:]
    return {
        "split by an inline image": {
            "type": "paragraph",
            "content": [
                _text("key " + head),
                {"type": "image", "attrs": {"src": "https://images.example/a.png"}},
                _text(tail + " end"),
            ],
        },
        "a paragraph inside a paragraph": {
            "type": "paragraph",
            "content": [_text("key " + head), {"type": "paragraph", "content": [_text(tail + " end")]}],
        },
        "a code block of other nodes": {
            "type": "codeBlock",
            "content": [{"type": "mention", "text": head}, {"type": "mention", "text": tail}],
        },
        "a code block of paragraphs with text": {
            "type": "codeBlock",
            "content": [{"type": "paragraph", "text": token[:10]}, {"type": "paragraph", "text": token[10:]}],
        },
    }


@pytest.mark.parametrize("shape", list(_shapes("oo_" + "x" * 30)))
def test_a_credential_the_markdown_runs_together_is_redacted(owner, two_workspaces, shape):
    a, sam = two_workspaces["a"], two_workspaces["sam"]
    brief = Brief.objects.filter(workspace=a, keyword="alpha keyword").get()
    _, access = ApiToken.issue(a, "pasted", sam)
    _save(owner, brief, {"type": "doc", "content": [_shapes(access)[shape]]})
    files, _ = _export(owner)
    markdown = _plain(_markdown(files, brief))
    assert access not in markdown and access[3:] not in markdown
    # The JSON holds the document as written, with every piece of the token taken out.
    assert access[10:].encode() not in files["drafts.json"]


def test_markdown_is_checked_once_more_with_its_escapes_undone():
    token = "oo_" + "A" * 30
    redactor = Redactor()
    assert redactor.markdown("Key oo\\_" + "A" * 30 + " here") == "Key oo\\_redacted here"
    assert redactor.markdown("```\n" + token + "\n```") == "```\noo_redacted\n```"
    assert redactor.markdown("Nothing \\* to see") == "Nothing \\* to see"


# --- many keys that each held a secret ----------------------------------------------


def test_many_keys_that_held_secrets_take_work_in_proportion_to_their_number(monkeypatch):
    def doc(count: int) -> dict:
        return {"type": "doc", "attrs": {f"oo_{n:030d}": n for n in range(count)}}

    redactor = Redactor()
    count_searches(monkeypatch, redact, redactor)

    def steps(count: int) -> int:
        value = doc(count)
        done, out = work(lambda: redactor.deep(value))
        # Every value is kept, under its own key.
        assert sorted(out["attrs"].values()) == list(range(count))
        assert "oo_0" not in json.dumps(out)
        return done

    small, large = steps(250), steps(2000)
    # Eight times the keys is eight times the work, not sixty-four.
    assert large < small * 10, (small, large)


# --- names the app chose inside a document -------------------------------------------


def test_short_install_keys_leave_the_app_s_own_attributes_alone(owner, two_workspaces, monkeypatch):
    monkeypatch.setenv("FIRECRAWL_API_KEY", "left")
    monkeypatch.setenv("DATAFORSEO_PASSWORD", "python")
    brief = Brief.objects.filter(workspace=two_workspaces["a"], keyword="alpha keyword").get()
    _save(
        owner,
        brief,
        {
            "type": "doc",
            "content": [
                {"type": "paragraph", "attrs": {"textAlign": "left"}, "content": [_text("turn left here")]},
                {"type": "codeBlock", "attrs": {"language": "python"}, "content": [_text("print(1)")]},
                {"type": "image", "attrs": {"src": "https://images.example/a.png", "alt": "on the left"}},
            ],
        },
    )
    files, _ = _export(owner)
    stored = next(d for d in json.loads(files["drafts.json"]) if d["brief"] == str(brief.id))["doc"]
    paragraph, code, image = stored["content"]
    assert paragraph["attrs"] == {"textAlign": "left"}
    assert paragraph["content"][0]["text"] == "turn redacted here"
    assert code["attrs"] == {"language": "python"}
    assert image["attrs"]["alt"] == "on the redacted"
    assert "```python" in _markdown(files, brief)


# --- the account endpoints while a delete removes the account ------------------------


def _deleted_first(monkeypatch, workspace_id):
    real = accounts_api._held_account

    def held(request):
        # Committed on its own connection, as another owner's request would.
        def delete():
            try:
                with transaction.atomic():
                    delete_workspace(lock(workspace_id))
            finally:
                connection.close()

        worker = threading.Thread(target=delete)
        worker.start()
        worker.join(20)
        return real(request)

    monkeypatch.setattr(accounts_api, "_held_account", held)


def test_changing_a_name_while_the_account_is_deleted_is_answered_as_signed_out(
    owner, two_workspaces, monkeypatch
):
    a, member = two_workspaces["a"], two_workspaces["member"]
    client = _sign_in(member.email)
    _deleted_first(monkeypatch, a.id)
    got = send(client, "patch", "/api/account", {"name": "New name"})
    assert got.status_code == 401, got.content
    assert not User.objects.filter(id=member.id).exists()


def test_changing_a_password_while_the_account_is_deleted_is_answered_as_signed_out(
    owner, two_workspaces, monkeypatch
):
    a, member = two_workspaces["a"], two_workspaces["member"]
    client = _sign_in(member.email)
    _deleted_first(monkeypatch, a.id)
    got = send(
        client, "post", "/api/account/password", {"current": PASSWORD, "new": "another long passphrase 42"}
    )
    assert got.status_code == 401, got.content
    assert not User.objects.filter(id=member.id).exists()


# --- an import whose page was already paid for ---------------------------------------


def test_an_import_with_a_page_already_paid_for_looks_nothing_up(owner, web, monkeypatch):
    answers, requests, replies = web
    monkeypatch.setenv("FIRECRAWL_API_KEY", "test-placeholder")
    workspace = owner.get("/api/session").json()["workspace"]["id"]
    brief = Brief.objects.create(workspace_id=workspace, status=Brief.Status.READY, keyword="starter")
    Draft.objects.create(workspace_id=workspace, brief=brief)
    # Paid for by a build long ago: it stands in only once a fresh read has just failed,
    # which the import finds holding the address's paying lock.
    cache.put_saved(
        "page",
        fetch.cache_key(ORIGINAL),
        {"html": None, "via": "none", "error": "HTTP 503", "fallback_html": PAGE, "fallback_url": ORIGINAL},
        saved=time.time() - fetch.PAID_WINDOW - 60,
    )
    replies["/old"] = httpx.Response(503)
    # The service's address cannot be looked up: it is not needed.
    answers["api.firecrawl.dev"] = []
    got = run_import(owner, f"/api/briefs/{brief.id}/draft/import", {"url": ORIGINAL})
    assert got.status_code == 200, got.json()
    assert [r.url.path for r in requests] == ["/old"]


# --- the scope check -------------------------------------------------------------------


def test_the_scope_check_catches_a_negated_condition(owner, two_workspaces):
    a = two_workspaces["a"]
    scope = Scope(a)
    with scope.watch():
        list(Brief.objects.exclude(workspace=a))
    assert len(scope.problems()) == 1
    fine = Scope(a)
    with fine.watch():
        list(Brief.objects.filter(workspace=a).exclude(Q(status=Brief.Status.READY)))
    assert fine.problems() == []


# --- sessions from before the session epoch ------------------------------------------


def _migrate(to=None) -> None:
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(to or executor.loader.graph.leaf_nodes())


@pytest.mark.no_lock_order_check
def test_a_session_from_before_the_session_epoch_still_signs_in(owner):
    user_id = owner.get("/api/session").json()["user"]["id"]
    _migrate([("accounts", "0005_invite_accepted_by")])
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT password FROM accounts_user WHERE id = %s", [user_id])
            (password,) = cursor.fetchone()
        # A session as Django stored it before accounts had an epoch.
        session = SessionStore()
        session["_auth_user_id"] = str(user_id)
        session["_auth_user_backend"] = "django.contrib.auth.backends.ModelBackend"
        session["_auth_user_hash"] = salted_hmac(
            "django.contrib.auth.models.AbstractBaseUser.get_session_auth_hash", password, algorithm="sha256"
        ).hexdigest()
        session.create()
    finally:
        _migrate()
    from django.test import Client

    browser = Client()
    browser.cookies["sessionid"] = session.session_key
    assert browser.get("/api/session").json()["user"]["id"] == user_id


# --- share link tokens sealed at rest -------------------------------------------------


def test_the_archive_holds_no_form_of_a_share_link_token(owner, two_workspaces):
    a = two_workspaces["a"]
    brief = Brief.objects.filter(workspace=a, keyword="alpha keyword").get()
    link = ShareLink.objects.create(workspace=a, brief=brief, label="For the writer")
    stored = ShareLink.objects.get(id=link.id)
    files, _ = _export(owner)
    listed = json.loads(files["share-links.json"])
    assert [row["label"] for row in listed if row["id"] == str(link.id)] == ["For the writer"]
    for row in listed:
        assert not {"token", "token_hash", "token_sealed"} & set(row)
    everything = b"".join(files.values())
    for secret in (link.token, stored.token_hash, stored.token_sealed):
        assert secret.encode() not in everything


def test_a_token_whose_link_key_has_changed_is_still_redacted(owner, two_workspaces):
    a = two_workspaces["a"]
    brief = Brief.objects.filter(workspace=a, keyword="alpha keyword").get()
    link = ShareLink.objects.create(workspace=a, brief=brief)
    token = link.token
    paragraph = {"type": "paragraph", "content": [_text(f"see {token}")]}
    _save(owner, brief, {"type": "doc", "content": [paragraph]})
    with override_settings(LINK_KEY="a different link key"):
        assert ShareLink.objects.get(id=link.id).token is None
        files, _ = _export(owner)
    assert token.encode() not in b"".join(files.values())
    assert "see redacted" in _markdown(files, brief)


def test_a_link_key_pasted_into_a_draft_is_redacted(owner, two_workspaces):
    # The link key unseals share link tokens and webhook secrets (decision 0042), so it
    # is as secret as the install's other keys. It is set apart from `SECRET_KEY` here, so
    # this fails unless the redactor looks for the link key itself.
    key = "link-key-sentinel-0123456789abcdef"
    brief = Brief.objects.filter(workspace=two_workspaces["a"], keyword="alpha keyword").get()
    paragraph = {"type": "paragraph", "content": [_text(f"my link key is {key}")]}
    with override_settings(LINK_KEY=key):
        assert key != settings.SECRET_KEY
        _save(owner, brief, {"type": "doc", "content": [paragraph]})
        files, _ = _export(owner)
    assert key.encode() not in b"".join(files.values())
    assert "my link key is redacted" in _markdown(files, brief)
    assert b"my link key is redacted" in files["drafts.json"]


# --- the rest of the install's secrets (issue 226) ---------------------------------

# Each is set only for the test and is not a real credential.
_ENV_SECRETS = {
    "OPENOPTIMIZE_MAIL_PASSWORD": "mail-sentinel-7f3a91c2d4",
    "CLOUDFLARE_TUNNEL_TOKEN": "tunnel-sentinel-8b2e64a0f1",
    "OPENOPTIMIZE_CACHE_S3_ACCESS_KEY_ID": "s3id-sentinel-5c9d03e7a8",
    "OPENOPTIMIZE_CACHE_S3_SECRET_ACCESS_KEY": "s3secret-sentinel-1a4f77b3c6",
    "AWS_ACCESS_KEY_ID": "awsid-sentinel-0d5b8e21c7",
    "PGPASSWORD": "pg-sentinel-6a1c93f0b4",
    "AWS_SECRET_ACCESS_KEY": "awssecret-sentinel-92d0e5b1a3",
    "AWS_SESSION_TOKEN": "awssession-sentinel-3e8c16f4d9",
    "DATAFORSEO_PASSWORD": "dfs-sentinel-60b7a2c5e1",
    "FIRECRAWL_API_KEY": "firecrawl-sentinel-47d1f9a8b2",
    "GOOGLE_LANGUAGE_API_KEY": "google-sentinel-b81c5d0e94",
    "GOOGLE_CRUX_API_KEY": "crux-sentinel-7f2ad9031c",
    "DATABASE_URL": "postgres://app:db-sentinel-2c6e80f3a7@db.example/openoptimize",
}


def _secret_value(name: str) -> str:
    value = _ENV_SECRETS[name]
    return "db-sentinel-2c6e80f3a7" if name == "DATABASE_URL" else value


@pytest.mark.parametrize("name", list(_ENV_SECRETS))
def test_an_install_secret_pasted_into_a_draft_and_a_note_is_redacted(
    owner, two_workspaces, monkeypatch, name
):
    secret = _secret_value(name)
    for other in _ENV_SECRETS:
        monkeypatch.delenv(other, raising=False)
    monkeypatch.setenv(name, _ENV_SECRETS[name])
    brief = Brief.objects.filter(workspace=two_workspaces["a"], keyword="alpha keyword").get()
    paragraph = {"type": "paragraph", "content": [_text(f"the secret is {secret} ok")]}
    _save(owner, brief, {"type": "doc", "content": [paragraph]})
    Brief.objects.filter(id=brief.id).update(writer_brief={"type": "doc", "content": [paragraph]})
    files, _ = _export(owner)
    assert secret.encode() not in b"".join(files.values())
    assert "the secret is redacted ok" in _markdown(files, brief)
    assert b"the secret is redacted ok" in files["drafts.json"]
    note = next(v for k, v in files.items() if k.startswith("writers-briefs/") and str(brief.id) in k)
    assert b"the secret is redacted ok" in note


def test_a_database_password_in_its_url_form_is_redacted():
    # A password with a character a URL has to escape is also found as the app reads it.
    secret = "p@ss/sentinel word"
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("DATABASE_URL", "postgres://app:p%40ss%2Fsentinel%20word@db.example/openoptimize")
        redactor = Redactor()
    assert redactor.text(f"x {secret} y") == "x redacted y"
    assert redactor.text("x p%40ss%2Fsentinel%20word y") == "x redacted y"


def test_the_shipped_database_password_is_not_looked_for(monkeypatch):
    # It is in the public repository and is the product's name: redacting it would
    # blank the name from every draft.
    monkeypatch.setenv("DATABASE_URL", "postgres://openoptimize:openoptimize@localhost/openoptimize")
    monkeypatch.setenv("PGPASSWORD", "openoptimize")
    assert Redactor().text("Welcome to openoptimize") == "Welcome to openoptimize"


def test_a_secret_with_spaces_around_it_in_the_environment_is_still_found(monkeypatch):
    # The settings strip these values, so the secret itself has no spaces.
    monkeypatch.setenv("OPENOPTIMIZE_MAIL_PASSWORD", "  mail-sentinel-padded-4e7a  ")
    assert Redactor().text("pw mail-sentinel-padded-4e7a.") == "pw redacted."


def test_a_website_password_is_taken_out_of_text_however_it_is_written():
    redactor = Redactor(secrets=["abcdEFGH1234ijklMNOP5678"])

    assert redactor.text("It is abcd EFGH 1234 ijkl MNOP 5678.") == "It is redacted."
    assert redactor.text("it was abcd\u00a0EFGH 1234 ijkl MNOP 5678 then") == "it was redacted then"
    assert redactor.text("abcd EFGH 1234\nijkl MNOP 5678") == "redacted"
    assert redactor.text("abcd EFGH 1234\n        ijkl MNOP 5678") == "redacted"
    assert redactor.text("Join Open Week 2026 this June") == "Join Open Week 2026 this June"
    # Of a site that was disconnected, so no longer known here.
    assert Redactor().text("Use zK3d 9fGh Qw2e Rt5y uI8o Pa1s now") == "Use redacted now"
    assert redactor.text("pw=abcdEFGH1234ijklMNOP5678") == "pw=redacted"
    plain = "this text says what they need from each page then goes home"
    assert redactor.text(plain) == plain
    assert redactor.text("Card 4111 1111 1111 1111 1111 1111") == "Card 4111 1111 1111 1111 1111 1111"
